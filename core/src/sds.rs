//! SDS (Selective Decision/State Snapshot & Decomposition) 로직 (기획 Part 8-3).
//!
//! - SDS-Trigger: 평시 흔들림(데드밴드 안)은 버리고, 세 조건 중 하나일 때만 사건 세션을 엽니다.
//!   1) 정적 임계 돌파 (`x ≥ 경보 한계`), 2) 동적 기울기 돌파 (경보 전이지만 트립까지 `TTF ≤ 30초`), 3) 현장 스캔 투입
//!   한 표본 튐(물리적으로 불가능한 속도로 경보선을 넘은 한 점)은 다음 표본이 확인할 때까지 열지 않고, TTF 는 1 · 2차 중 이른 것입니다.
//! - SDS-Snapshot: 변곡점 전후 ±30초 시계열을 정수로 동결하고, 게이트별 상태 코드와 축별 확신도를 한 패킷으로 묶습니다.
//! - 블랙박스 봉인: 확정할 때 동결한 시계열 · 상태 전이 · 판단 기록 · 사람의 반응 시간을 SHA-256 으로 봉인해 감사 로그에 남깁니다.
//!   같은 입력은 언제나 같은 해시라서 나중에 원본으로 다시 계산해 바뀌지 않았음을 확인할 수 있습니다.

use std::collections::BTreeMap;

use serde::Serialize;
use sha2::{Digest, Sha256};

use crate::lattice::SensorRow;
use crate::timeseries::{ttf_conservative, Series, Telemetry, BASELINE_SECS, MILLI, QUAD_SAMPLES, SLOPE_SAMPLES};

/// 동적 기울기 트리거의 기준 (트립 도달 예상 시간, 초)
pub const PRE_ALARM_TTF_SECS: f64 = 30.0;
/// 스냅샷이 동결하는 변곡점 앞뒤 길이 (초)
pub const FREEZE_HALF_SECS: i64 = 30;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum TriggerKind {
    ThresholdBreach,
    HighSlopePreAlarm,
    FieldScanInjected,
}

impl TriggerKind {
    pub fn code(self) -> &'static str {
        match self {
            TriggerKind::ThresholdBreach => "THRESHOLD_BREACH",
            TriggerKind::HighSlopePreAlarm => "HIGH_SLOPE_PRE_ALARM",
            TriggerKind::FieldScanInjected => "FIELD_SCAN_INJECTED",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            TriggerKind::ThresholdBreach => "정적 임계 돌파",
            TriggerKind::HighSlopePreAlarm => "동적 기울기 돌파 (선행 경보)",
            TriggerKind::FieldScanInjected => "현장 스캔 투입",
        }
    }
}

/// 사건을 연 이유
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SdsTrigger {
    pub kind: TriggerKind,
    pub tag: Option<String>,
    pub at_ms: i64,
    pub value: Option<f64>,
    /// 초당 변화율
    pub slope: Option<f64>,
    /// 트립 도달 예상 잔여 시간 (초)
    pub ttf_secs: Option<f64>,
}

/// `at_ms` 에서 이 센서가 사건을 열어야 하는가. 데드밴드 안의 흔들림은 열지 않습니다.
///
/// - 한 표본 튐 막기: 직전 표본이 경보 밖이었는데 물리적으로 불가능한 속도(`max_slew` 초과)로 경보선을 넘었으면 이 표본으로는 열지 않습니다.
///   다음 표본도 경보 쪽이면 그때 엽니다 (진짜 계단은 1초 늦게, 전자기 잡음 한 점은 열지 않음).
/// - 선행 경보의 TTF 는 1차(지금 기울기) · 2차(가속) 중 이른 것입니다 ([`ttf_conservative`]). 기울기 · 곡률을 재는 창(10초)에 튄 표본이 있으면 선행 경보를 내지 않습니다.
pub fn trigger_at(sensor: &SensorRow, series: &Series, at_ms: i64) -> Option<SdsTrigger> {
    let value = series.value_at(at_ms)?;
    let slope = series.slope_at(at_ms, SLOPE_SAMPLES);
    let remain = ttf_conservative(sensor, series, at_ms);
    let base = |kind| SdsTrigger { kind, tag: Some(sensor.tag.clone()), at_ms, value: Some(value), slope, ttf_secs: remain };
    if sensor.alarm_side(value).is_some() {
        let dt = series.period_ms as f64 / 1000.0;
        let leapt = series.value_at(at_ms - series.period_ms).is_some_and(|p| sensor.alarm_side(p).is_none() && (value - p).abs() / dt > sensor.max_slew);
        return (!leapt).then(|| base(TriggerKind::ThresholdBreach));
    }
    let window = QUAD_SAMPLES as i64 * series.period_ms;
    if !series.spikes(sensor.max_slew, at_ms - window, at_ms).is_empty() {
        return None;
    }
    let departed = series.departure(sensor.deadband, series.t0_ms + BASELINE_SECS * 1000, at_ms).is_some();
    (departed && remain.is_some_and(|r| r <= PRE_ALARM_TTF_SECS)).then(|| base(TriggerKind::HighSlopePreAlarm))
}

/// `from_ms` 부터 표본마다 보아 처음으로 사건을 여는 순간
pub fn first_trigger(sensor: &SensorRow, series: &Series, from_ms: i64, until_ms: i64) -> Option<SdsTrigger> {
    let mut t = from_ms.max(series.t0_ms + BASELINE_SECS * 1000);
    while t <= until_ms {
        if let Some(found) = trigger_at(sensor, series, t) {
            return Some(found);
        }
        t += series.period_ms;
    }
    None
}

fn is_false(v: &bool) -> bool {
    !*v
}

/// SDS 스냅샷 패킷 (기획안 `SdsSnapshot`)
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SdsSnapshot {
    pub sds_id: String,
    pub trigger_kind: String,
    /// 게이트별 압축 상태 코드 (예: `G1_SIGNAL_VALID`, `SDS_CH_A_DRIFT`, `G3_CAUSAL_LAG_MATCH`)
    pub gate_state_vector: Vec<String>,
    /// 직교 분할 질문별 Zoro-1 확신도 (시간축 / 물리축 / 센서축)
    pub decomposed_confidences: Vec<(String, f32)>,
    /// 최소 확신도. 모델이 없거나 어느 축이 반대로 기울면 None
    pub min_confidence: Option<f32>,
    pub center_ms: i64,
    #[serde(default, skip_serializing_if = "is_false")]
    pub multimodal_used: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub audio_sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vision_sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub audio_summary: Option<crate::ai::fisher_stem::SubbandEnergySummary>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub anomaly_score: Option<f32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub spectral_residual: Option<f32>,
}

/// 변곡점 `center_ms` 앞뒤 30초를 ×1000 정수로 동결합니다. 시계열 밖의 시각은 빠집니다.
pub fn freeze(telemetry: &Telemetry, tags: &[&str], center_ms: i64) -> BTreeMap<String, Vec<i64>> {
    let mut out = BTreeMap::new();
    for tag in tags {
        let Some(series) = telemetry.get(tag) else { continue };
        let values: Vec<i64> = (-FREEZE_HALF_SECS..=FREEZE_HALF_SECS)
            .filter_map(|s| series.value_at(center_ms + s * 1000))
            .map(|v| (v * MILLI).round() as i64)
            .collect();
        out.insert(tag.to_string(), values);
    }
    out
}

/// 블랙박스 봉인 해시 (소문자 hex 64자). 순서가 정해진 입력만 씁니다.
pub fn seal(snapshot: &SdsSnapshot, frozen: &BTreeMap<String, Vec<i64>>, decisions: &[String], response_latency_ms: Option<i64>) -> String {
    let mut h = Sha256::new();
    h.update(snapshot.sds_id.as_bytes());
    h.update(snapshot.trigger_kind.as_bytes());
    for code in &snapshot.gate_state_vector {
        h.update(code.as_bytes());
        h.update([0]);
    }
    for (axis, p) in &snapshot.decomposed_confidences {
        h.update(axis.as_bytes());
        h.update(((*p as f64) * 1e6).round().to_le_bytes());
    }
    for (tag, values) in frozen {
        h.update(tag.as_bytes());
        for v in values {
            h.update(v.to_le_bytes());
        }
    }
    for d in decisions {
        h.update(d.as_bytes());
        h.update([0]);
    }
    h.update(response_latency_ms.unwrap_or(-1).to_le_bytes());
    let has_mm = snapshot.multimodal_used
        || snapshot.audio_sha256.is_some()
        || snapshot.vision_sha256.is_some()
        || snapshot.audio_summary.is_some()
        || snapshot.anomaly_score.is_some()
        || snapshot.spectral_residual.is_some();
    if has_mm {
        h.update(b"MM1\0");
        h.update([u8::from(snapshot.multimodal_used)]);
        if let Some(s) = &snapshot.audio_sha256 {
            h.update(s.as_bytes());
        }
        h.update([0]);
        if let Some(s) = &snapshot.vision_sha256 {
            h.update(s.as_bytes());
        }
        h.update([0]);
        if let Some(v) = snapshot.anomaly_score {
            h.update(((v as f64) * 1e6).round().to_le_bytes());
        }
        h.update([0]);
        if let Some(v) = snapshot.spectral_residual {
            h.update(((v as f64) * 1e6).round().to_le_bytes());
        }
        h.update([0]);
        if let Some(summary) = &snapshot.audio_summary {
            h.update(summary.sample_rate.to_le_bytes());
            h.update(((summary.ultrasound_ratio as f64) * 1e6).round().to_le_bytes());
            h.update(((summary.peak_freq_hz as f64) * 1e3).round().to_le_bytes());
        }
    }
    hex::encode(h.finalize())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lattice::Lattice;

    fn series(f: impl Fn(f64) -> f64) -> Series {
        Series::new(-60_000, 1000, (0..151).map(|i| f((i - 60) as f64)).collect())
    }

    #[test]
    fn noise_inside_the_deadband_never_opens_a_session() {
        let db = Lattice::embedded().unwrap();
        let s = db.sensor("10HAH10CT001").unwrap();
        let noisy = series(|t| 610.0 + (t * 1.3).sin() * 0.4);
        assert!(first_trigger(s, &noisy, -40_000, 90_000).is_none());
    }

    #[test]
    fn a_threshold_breach_opens_with_its_value() {
        let db = Lattice::embedded().unwrap();
        let s = db.sensor("10HAH10CT001").unwrap();
        // 초당 0.5 도로는 트립(645)까지 늘 30초보다 멀어서 선행 경보 없이 경보 한계(625)에서 열립니다.
        let rising = series(|t| if t < 0.0 { 610.0 } else { 610.0 + 0.5 * t });
        let found = first_trigger(s, &rising, -40_000, 90_000).unwrap();
        assert_eq!(found.kind, TriggerKind::ThresholdBreach);
        assert_eq!(found.at_ms, 30_000);
        let fast = series(|t| if t < 0.0 { 610.0 } else { 610.0 + 3.0 * t });
        assert_eq!(first_trigger(s, &fast, -40_000, 90_000).unwrap().kind, TriggerKind::HighSlopePreAlarm, "초당 3 도면 경보 전에 먼저 알립니다");
    }

    #[test]
    fn a_steep_rise_below_the_alarm_opens_a_pre_alarm() {
        // 기획안 3.1절: 경보선 아래라도 트립까지 30초 안이면 먼저 알립니다 (P7 노내 압력).
        let db = Lattice::embedded().unwrap();
        let s = db.sensor("10HAD10CP101").unwrap();
        let furnace = series(|t| if t < 2.0 { -0.1 } else { -0.1 + 0.06 * (t - 2.0) });
        let found = first_trigger(s, &furnace, -40_000, 90_000).unwrap();
        assert_eq!(found.kind, TriggerKind::HighSlopePreAlarm);
        assert!(found.value.unwrap() < s.alarm_high.unwrap());
        assert!(found.ttf_secs.unwrap() <= PRE_ALARM_TTF_SECS);
        assert_eq!(found.at_ms, 5_000);
    }

    #[test]
    fn a_one_sample_spike_over_the_alarm_never_opens_but_a_held_step_opens_a_second_later() {
        let db = Lattice::embedded().unwrap();
        let s = db.sensor("10HAH10CT001").unwrap();
        // 전자기 잡음: t = 10 초 한 표본만 640 °C (초당 30 도 > max_slew 20)
        let spike = series(|t| 610.0 + (t * 1.3).sin() * 0.3 + if t == 10.0 { 30.0 } else { 0.0 });
        assert_eq!(first_trigger(s, &spike, -40_000, 90_000), None, "튐 한 점으로는 사건을 열지 않습니다");
        // 같은 크기의 계단이 머물면 다음 표본에서 엽니다.
        let step = series(|t| 610.0 + (t * 1.3).sin() * 0.3 + if t >= 10.0 { 30.0 } else { 0.0 });
        let found = first_trigger(s, &step, -40_000, 90_000).unwrap();
        assert_eq!((found.kind, found.at_ms), (TriggerKind::ThresholdBreach, 11_000));
        // 허용 속도 안에서 넘으면 그 표본에서 바로 엽니다.
        let ramp = series(|t| if t < 0.0 { 610.0 } else { 610.0 + 0.5 * t });
        assert_eq!(first_trigger(s, &ramp, -40_000, 90_000).unwrap().at_ms, 30_000);
    }

    #[test]
    fn an_accelerating_rise_pre_alarms_before_the_linear_ttf_would() {
        let db = Lattice::embedded().unwrap();
        let s = db.sensor("10HAH10CT001").unwrap();
        // 610 + 0.02·t² (t ≥ 0): 경보 625 °C 는 t = 27.4 초, 트립 645 °C 는 t = 41.8 초
        let accel = series(|t| 610.0 + (t * 1.3).sin() * 0.05 + if t > 0.0 { 0.02 * t * t } else { 0.0 });
        let found = first_trigger(s, &accel, -40_000, 90_000).unwrap();
        assert_eq!(found.kind, TriggerKind::HighSlopePreAlarm, "{found:?}");
        // 1차식만 썼다면 TTF ≤ 30 초가 되는 때는 기울기 · 거리로 계산해 더 늦습니다.
        let linear_first = (-40..=90)
            .map(|t| t * 1000)
            .find(|&t| {
                let v = accel.value_at(t).unwrap();
                let slope = accel.slope_at(t, SLOPE_SAMPLES).unwrap_or(0.0);
                s.alarm_side(v).is_some() || crate::timeseries::ttf(s, v, slope).is_some_and(|r| r <= PRE_ALARM_TTF_SECS)
            })
            .unwrap();
        assert!(found.at_ms < linear_first, "가속을 보면 더 일찍: {} ms vs 1차식 {} ms", found.at_ms, linear_first);
        assert!(found.value.unwrap() < s.alarm_high.unwrap());
    }

    #[test]
    fn the_seal_changes_when_any_frozen_sample_changes() {
        let mut t = Telemetry::default();
        t.series.insert("A".into(), series(|x| x));
        let snap = SdsSnapshot {
            sds_id: "SDS-20261104-0001".into(),
            trigger_kind: "THRESHOLD_BREACH".into(),
            gate_state_vector: vec!["G1_SIGNAL_VALID".into()],
            decomposed_confidences: vec![("시간 선후".into(), 0.988)],
            min_confidence: Some(0.988),
            center_ms: 0,
            multimodal_used: false,
            audio_sha256: None,
            vision_sha256: None,
            audio_summary: None,
            anomaly_score: None,
            spectral_residual: None,
        };
        let frozen = freeze(&t, &["A", "없음"], 0);
        assert_eq!(frozen["A"].len(), 61);
        assert!(!frozen.contains_key("없음"));
        let a = seal(&snap, &frozen, &["확정".into()], Some(222_000));
        assert_eq!(a, seal(&snap, &frozen, &["확정".into()], Some(222_000)));
        let mut tampered = frozen.clone();
        tampered.get_mut("A").unwrap()[30] += 1;
        assert_ne!(a, seal(&snap, &tampered, &["확정".into()], Some(222_000)));
        assert_ne!(a, seal(&snap, &frozen, &["확정".into()], Some(1)));

        let mut mm_snap = snap.clone();
        mm_snap.multimodal_used = true;
        mm_snap.audio_sha256 = Some("abc123".into());
        mm_snap.anomaly_score = Some(0.875);
        let mm_seal = seal(&mm_snap, &frozen, &["확정".into()], Some(222_000));
        assert_ne!(a, mm_seal);
        mm_snap.audio_sha256 = Some("abc124".into());
        assert_ne!(mm_seal, seal(&mm_snap, &frozen, &["확정".into()], Some(222_000)));
    }
}
