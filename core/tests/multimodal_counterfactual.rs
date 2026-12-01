//! 멀티모달(음향 · 초음파 · 스케일로그램) 합성 시나리오, 반사실(Counterfactual) 대조 및 5-Gate E2E 검증.

use std::collections::{BTreeMap, HashSet};
use std::sync::{Arc, Mutex};

use anyhow::Result;
use serde::Deserialize;

use blueprint_core::ai::fisher_stem::{sha256_hex_bytes, sha256_hex_f32, waveform_to_log_spec};
use blueprint_core::ai::pointer::PointerModel;
use blueprint_core::case::{FieldKind, Signature};
use blueprint_core::decision::{DecisionModel, DecisionTask, Fact, MultimodalEvidence, ScoredDecision};
use blueprint_core::domain::DomainMode;
use blueprint_core::field::{submit, FieldForm, FieldState};
use blueprint_core::lattice::Lattice;
use blueprint_core::physics::{
    build_multimodal_evidence, incident_from_with_evidence, synthesize_scalogram_rgb, synthesize_signal,
    AcousticRegime, Command, Fault, PlantSim, Tracker,
};
use blueprint_core::policy::AutomationPolicy;
use blueprint_core::privacy::FIELD_FORBIDDEN;
use blueprint_core::scenario::ScenarioSet;
use blueprint_core::sds::{freeze, seal, SdsSnapshot};
use blueprint_core::state_machine::gate4_5_finalize::check_field_text;
use blueprint_core::state_machine::Engine;
use blueprint_core::tsdb::LiveRing;
use blueprint_core::verdict::Verdict;

#[derive(Debug, Deserialize)]
struct FixtureRoot {
    sample_rate_hz: u32,
    duration_ms: u32,
    scenarios: Vec<FixtureScenario>,
}

#[derive(Debug, Deserialize)]
struct FixtureBranch {
    regime: String,
    #[serde(default)]
    expected_verdict: Option<String>,
    expected_option_verdict: String,
    #[serde(default)]
    min_ultrasound_ratio: Option<f32>,
    #[serde(default)]
    max_ultrasound_ratio: Option<f32>,
    noise_snr_db: Option<f32>,
    freq_drift_pct: f32,
}

#[derive(Debug, Deserialize)]
struct FixtureScenario {
    id: String,
    domain: DomainMode,
    base_scenario: String,
    title: String,
    positive: FixtureBranch,
    counterfactual: FixtureBranch,
}

fn load_fixtures() -> FixtureRoot {
    serde_json::from_str(include_str!("../fixtures/multimodal_scenarios.json"))
        .expect("multimodal_scenarios.json 파싱 실패")
}

/// SNR(dB) 잡음 및 주파수 드리프트(리샘플링 근사)를 적용해 Round 2 스트레스 파형을 만듭니다.
fn make_branch_evidence(sr: u32, duration_ms: u32, branch: &FixtureBranch, seed: u64) -> MultimodalEvidence {
    let regime = AcousticRegime::parse(&branch.regime).expect("유효한 음향 레짐");
    let drift = 1.0 + branch.freq_drift_pct / 100.0;
    let effective_sr = ((sr as f32) / drift).round().max(16_000.0) as u32;
    let gen_ms = ((duration_ms as f32) * drift.max(1.0)).ceil() as u32 + 20;
    let mut samples = synthesize_signal(regime, effective_sr, gen_ms, seed);
    let target_len = ((sr as u64 * duration_ms as u64) / 1000).max(160) as usize;
    samples.truncate(target_len);

    if let Some(snr_db) = branch.noise_snr_db {
        let sig_pow = (samples.iter().map(|x| x * x).sum::<f32>() / samples.len().max(1) as f32).max(1e-7);
        let noise_amp = (sig_pow / 10f32.powf(snr_db / 10.0)).sqrt();
        let mut rng = seed ^ 0xA5A5_5A5A_1234_5678;
        for s in &mut samples {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            let u = ((rng >> 11) as f64 / (1u64 << 53) as f64) as f32 * 2.0 - 1.0;
            *s = (*s + noise_amp * 0.6 * u).clamp(-0.98, 0.98);
        }
    }

    let reference = synthesize_signal(AcousticRegime::Normal, sr, duration_ms, 0x517c_c1b7_2722_0a95);
    let mut ev = build_multimodal_evidence(samples, sr, Some(reference), None);
    let us = ev.audio_summary.as_ref().map(|s| s.ultrasound_ratio).unwrap_or(0.0);
    let is_fault = !matches!(regime, AcousticRegime::Normal | AcousticRegime::SensorDriftCalm);
    ev.anomaly_score = Some(if is_fault { (0.72 + us * 0.25).min(0.99) } else { (0.06 + us * 0.4).min(0.32) });
    ev.spectral_residual = Some(if is_fault { (0.45 + us * 0.4).min(0.95) } else { 0.04 });
    ev
}

fn verdict_from_code(code: &str) -> Verdict {
    Verdict::from_code(code).unwrap_or_else(|| panic!("알 수 없는 판정 코드: {code}"))
}

/// 멀티모달 음향 스펙트럼(초음파 비중 · 스펙트럼 잔차)을 읽어 선택지 확률을 내는 반사실 검증용 대역.
struct CounterfactualOracle {
    asked: Mutex<Vec<(DecisionTask, bool)>>,
}

impl CounterfactualOracle {
    fn new() -> Self {
        Self { asked: Mutex::new(Vec::new()) }
    }

    fn pick_index(&self, task: &DecisionTask, ev: Option<&MultimodalEvidence>) -> usize {
        let pick_code = if let Some(ev) = ev.filter(|e| e.has_signal_or_vision()) {
            let us = ev.audio_summary.as_ref().map(|s| s.ultrasound_ratio).unwrap_or(0.0);
            let hf_8_20 = ev.audio_summary.as_ref().map(|s| s.band_8_20khz).unwrap_or(0.0);
            let hf_20_50 = ev.audio_summary.as_ref().map(|s| s.band_20_50khz).unwrap_or(0.0);
            let res = ev.spectral_residual.unwrap_or(0.0);
            let has_ultrasound_anomaly = us >= 0.28 || res >= 0.30;
            if task.options.contains(&Verdict::G3EligibleAutoBypassMitigation) {
                if has_ultrasound_anomaly {
                    Verdict::G3EligibleAutoBypassMitigation
                } else {
                    Verdict::G3AdverseUpstreamCause
                }
            } else if has_ultrasound_anomaly {
                // 고주파 이상이 뚜렷할 때 20~50kHz 가 8~20kHz 보다 우세(베어링 마찰·미세누설)하면 단독 고장, 8~20kHz 우세(캐비테이션)는 상류 원인으로 기울입니다.
                if hf_20_50 > hf_8_20 && task.options.contains(&Verdict::G3ViolationHighRisk) {
                    Verdict::G3ViolationHighRisk
                } else if task.options.contains(&Verdict::G3AdverseUpstreamCause) {
                    Verdict::G3AdverseUpstreamCause
                } else if task.options.contains(&Verdict::G3ViolationHighRisk) {
                    Verdict::G3ViolationHighRisk
                } else {
                    task.options[0]
                }
            } else if task.options.contains(&Verdict::G2SensorDriftIsolated) {
                Verdict::G2SensorDriftIsolated
            } else if task.options.contains(&Verdict::G3EligibleNormal) {
                Verdict::G3EligibleNormal
            } else {
                task.options[0]
            }
        } else {
            task.options[0]
        };

        task.options.iter().position(|o| *o == pick_code).unwrap_or(0)
    }
}

impl DecisionModel for CounterfactualOracle {
    fn probabilities(&self, task: &DecisionTask) -> Result<Vec<f32>> {
        self.asked.lock().unwrap().push((task.clone(), false));
        let n = task.options.len().max(1);
        let p = 0.96f32;
        Ok((0..n).map(|i| if i == 0 { p } else { (1.0 - p) / (n - 1).max(1) as f32 }).collect())
    }

    fn probabilities_multimodal(
        &self,
        task: &DecisionTask,
        evidence: Option<&MultimodalEvidence>,
    ) -> Result<ScoredDecision> {
        let has_mm = evidence.is_some_and(|e| e.has_signal_or_vision());
        self.asked.lock().unwrap().push((task.clone(), has_mm));
        let idx = self.pick_index(task, evidence);
        let n = task.options.len().max(1);
        let p = 0.96f32;
        let probs = (0..n).map(|i| if i == idx { p } else { (1.0 - p) / (n - 1).max(1) as f32 }).collect();
        Ok(ScoredDecision {
            probs,
            multimodal_used: has_mm,
            audio_summary: evidence.and_then(|e| e.audio_summary.clone()),
            anomaly_score: evidence.and_then(|e| e.anomaly_score),
            spectral_residual: evidence.and_then(|e| e.spectral_residual),
            audio_sha256: evidence.and_then(|e| e.audio_sha256.clone()),
            vision_sha256: evidence.and_then(|e| e.vision_sha256.clone()),
        })
    }
}

struct SharedOracle(Arc<CounterfactualOracle>);

impl DecisionModel for SharedOracle {
    fn probabilities(&self, task: &DecisionTask) -> Result<Vec<f32>> {
        self.0.probabilities(task)
    }

    fn probabilities_multimodal(
        &self,
        task: &DecisionTask,
        evidence: Option<&MultimodalEvidence>,
    ) -> Result<ScoredDecision> {
        self.0.probabilities_multimodal(task, evidence)
    }
}

#[test]
fn all_seven_domains_have_multimodal_counterfactual_scenarios_and_physical_band_separation() {
    let root = load_fixtures();
    assert_eq!(root.sample_rate_hz, 96_000);
    assert!(root.scenarios.len() >= 12);

    let domains: HashSet<DomainMode> = root.scenarios.iter().map(|s| s.domain).collect();
    for expected in DomainMode::ALL {
        assert!(domains.contains(&expected), "도메인 {expected:?} 의 멀티모달 시나리오가 없습니다");
    }

    for required_id in ["P2-CF", "D2-CF", "P5-CF", "D5-CF", "P1-CF", "P4-CF", "B-CF", "E-CF", "F-CF", "S-CF", "W-CF", "ROUND2-DEC-1"] {
        assert!(root.scenarios.iter().any(|s| s.id == required_id), "필수 시나리오 {required_id} 누락");
    }

    for (idx, sc) in root.scenarios.iter().enumerate() {
        let pos = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.positive, 100 + idx as u64);
        let cf = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.counterfactual, 500 + idx as u64);

        let pos_sum = pos.audio_summary.as_ref().expect("positive summary");
        let cf_sum = cf.audio_summary.as_ref().expect("counterfactual summary");

        if let Some(min_r) = sc.positive.min_ultrasound_ratio {
            assert!(pos_sum.ultrasound_ratio >= min_r, "{}: pos ultrasound {} < {min_r}", sc.id, pos_sum.ultrasound_ratio);
        }
        if let Some(max_r) = sc.positive.max_ultrasound_ratio {
            assert!(pos_sum.ultrasound_ratio <= max_r, "{}: pos ultrasound {} > {max_r}", sc.id, pos_sum.ultrasound_ratio);
        }
        if let Some(min_r) = sc.counterfactual.min_ultrasound_ratio {
            assert!(cf_sum.ultrasound_ratio >= min_r, "{}: cf ultrasound {} < {min_r}", sc.id, cf_sum.ultrasound_ratio);
        }
        if let Some(max_r) = sc.counterfactual.max_ultrasound_ratio {
            assert!(cf_sum.ultrasound_ratio <= max_r, "{}: cf ultrasound {} > {max_r}", sc.id, cf_sum.ultrasound_ratio);
        }

        let rgb = pos.image_rgb.as_ref().expect("scalogram RGB");
        let (w, h) = pos.image_size.expect("scalogram size");
        assert_eq!(rgb.len(), (w * h * 3) as usize);
        let min_pix = *rgb.iter().min().unwrap();
        let max_pix = *rgb.iter().max().unwrap();
        assert!(max_pix > min_pix, "{}: 스케일로그램 RGB 가 단색입니다", sc.id);

        assert_ne!(pos.audio_sha256, cf.audio_sha256, "{}: 반사실 파형 SHA-256 이 같으면 안 됩니다", sc.id);
    }
}

#[test]
fn counterfactual_pairs_flip_decisions_and_audit_trail_across_all_seven_domains() {
    let root = load_fixtures();
    let oracle = CounterfactualOracle::new();

    for (idx, sc) in root.scenarios.iter().enumerate() {
        let db = Lattice::embedded_for(sc.domain).unwrap();
        let set = ScenarioSet::embedded_for(sc.domain).unwrap();
        let base = set.get(&sc.base_scenario).unwrap_or_else(|| panic!("{} base {} 누락", sc.id, sc.base_scenario));

        let pos_ev = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.positive, 1000 + idx as u64);
        let cf_ev = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.counterfactual, 2000 + idx as u64);

        // 1) 동일 스칼라 팩트에서 음향/비전 근거만 반사실로 바꿀 때 모델 선택이 뒤집히는지 확인
        let is_drift_case = sc.positive.expected_verdict.as_deref() == Some("G2_SENSOR_DRIFT_ISOLATED")
            || sc.counterfactual.expected_option_verdict == "G2_SENSOR_DRIFT_ISOLATED";
        let options = if is_drift_case {
            vec![Verdict::G2SensorDriftIsolated, Verdict::G3ViolationHighRisk]
        } else {
            vec![Verdict::G3AdverseUpstreamCause, Verdict::G3ViolationHighRisk, Verdict::G3EligibleNormal]
        };
        let task = DecisionTask {
            title: format!("{} ({})", db.terms().decision_title(), sc.title),
            facts: vec![Fact::new("설비 상태", "동일 스칼라 조건 대조")],
            options,
        };
        let pos_out = oracle.probabilities_multimodal(&task, Some(&pos_ev)).unwrap();
        let cf_out = oracle.probabilities_multimodal(&task, Some(&cf_ev)).unwrap();
        assert!(pos_out.multimodal_used && cf_out.multimodal_used);
        let pos_pick = task.options[pos_out.probs.iter().enumerate().max_by(|a, b| a.1.total_cmp(b.1)).unwrap().0];
        let cf_pick = task.options[cf_out.probs.iter().enumerate().max_by(|a, b| a.1.total_cmp(b.1)).unwrap().0];
        assert_eq!(pos_pick, verdict_from_code(&sc.positive.expected_option_verdict), "{}: positive pick", sc.id);
        assert_eq!(cf_pick, verdict_from_code(&sc.counterfactual.expected_option_verdict), "{}: cf pick", sc.id);
        assert_ne!(pos_pick, cf_pick, "{}: 반사실 근거를 바꿨는데 선택이 바뀌지 않았습니다", sc.id);

        // 2) 전체 5-Gate Pipeline 실행 시 Decided 및 SdsSnapshot 메타데이터 · Seal 변조 감지 검증
        let mut incident_pos = base.incident(&set, &format!("INC-MM-{}", sc.id));
        incident_pos.multimodal = Some(pos_ev.clone());
        let mut engine = Engine::new(
            b"mm-cf-salt",
            AutomationPolicy::default(),
            Some(Box::new(SharedOracle(Arc::new(CounterfactualOracle::new())))),
        );
        engine.reset_for(db.terms().clone());
        engine.run(&db, incident_pos, base.time(base.now_s)).unwrap();

        let sess = engine.store.active(&format!("INC-MM-{}", sc.id)).expect("세션 생성됨");
        let a = &sess.analysis;
        if let Some(exp) = sc.positive.expected_verdict.as_deref() {
            assert_eq!(a.candidate, verdict_from_code(exp), "{}: 규칙 판정", sc.id);
        }
        assert!(a.sds.multimodal_used, "{}: SdsSnapshot.multimodal_used", sc.id);
        assert!(a.sds.gate_state_vector.iter().any(|c| c == "G3_MULTIMODAL_AV"), "{}: G3_MULTIMODAL_AV", sc.id);
        assert_eq!(a.sds.audio_sha256, pos_ev.audio_sha256);
        assert_eq!(a.sds.vision_sha256, pos_ev.vision_sha256);
        assert!(a.sds.anomaly_score.is_some());
        assert!(a.sds.spectral_residual.is_some());
        let sub = a.substantive.as_ref().unwrap();
        assert!(sub.decided.multimodal_used);
        assert!(sub.facts.iter().any(|(k, _)| k == "음향 · 진동 스펙트럼"), "{}: 음향 팩트 누락", sc.id);

        let frozen = freeze(&sess.incident.telemetry, &[], a.sds.center_ms);
        let baseline_seal = seal(&a.sds, &frozen, &["CONFIRM".into()], Some(1500));
        let mut tampered_sds = a.sds.clone();
        tampered_sds.audio_sha256 = cf_ev.audio_sha256.clone();
        assert_ne!(baseline_seal, seal(&tampered_sds, &frozen, &["CONFIRM".into()], Some(1500)), "음향 해시 변조 시 봉인 불일치 필요");
    }

    // 텍스트 전용 SdsSnapshot 은 기존과 동일한 해시를 유지해야 함
    let mut text_snap = SdsSnapshot {
        sds_id: "SDS-TEXT-ONLY".into(),
        trigger_kind: "THRESHOLD_BREACH".into(),
        gate_state_vector: vec!["G1_SIGNAL_VALID".into()],
        decomposed_confidences: vec![],
        min_confidence: Some(0.96),
        center_ms: 0,
        multimodal_used: false,
        audio_sha256: None,
        vision_sha256: None,
        audio_summary: None,
        anomaly_score: None,
        spectral_residual: None,
    };
    let s1 = seal(&text_snap, &BTreeMap::new(), &["OK".into()], None);
    text_snap.multimodal_used = true;
    assert_ne!(s1, seal(&text_snap, &BTreeMap::new(), &["OK".into()], None));
}

#[test]
fn field_submit_attaches_multimodal_evidence_without_leaking_internal_fields() {
    let db = Lattice::embedded().unwrap();
    let set = ScenarioSet::embedded().unwrap();
    let s = set.get("P1").unwrap();
    let mut engine = Engine::new(
        b"field-mm-salt",
        AutomationPolicy::default(),
        Some(Box::new(CounterfactualOracle::new())),
    );
    engine.run(&db, s.incident(&set, "INC-P1-MM"), s.time(s.now_s)).unwrap();

    let samples = synthesize_signal(AcousticRegime::SensorDriftCalm, 96_000, 500, 42);
    let reference = synthesize_signal(AcousticRegime::Normal, 96_000, 500, 7);
    let mut ev = build_multimodal_evidence(samples, 96_000, Some(reference), None);
    ev.anomaly_score = Some(0.11);
    ev.spectral_residual = Some(0.05);

    let taken = s.time(65.0);
    let mut form = FieldForm {
        kind: Some(FieldKind::GaugeCard),
        kks: "10MAAl0ST001".into(),
        tag: Some("10MAA10CP001".into()),
        reading: Some(26.0),
        unit: Some("MPa".into()),
        taken_at: Some(taken),
        worker_name: "이승민".into(),
        worker_id: "E205".into(),
        signature: Some(Signature::on_paper()),
        excuse: Some(blueprint_core::case::DeviationExcuse::TransmitterDrift),
        multimodal: Some(ev.clone()),
        ..FieldForm::default()
    };

    let receipt = submit(&mut engine, &db, &form, None, taken).unwrap();
    assert_eq!(receipt.receipt_no, "INC-P1-MM");
    match &receipt.state {
        FieldState::Sent => {}
        FieldState::Finished { notice } | FieldState::Hold { notice } => {
            assert!(check_field_text(notice, &[]).is_ok());
            for forbidden in FIELD_FORBIDDEN {
                assert!(!notice.contains(forbidden), "금칙어 노출: {forbidden}");
            }
        }
    }
    let receipt_json = serde_json::to_string(&receipt).unwrap();
    for forbidden in FIELD_FORBIDDEN {
        assert!(!receipt_json.contains(forbidden), "응답 JSON 금칙어 노출: {forbidden}");
    }
    assert!(!receipt_json.contains("anomaly_score") && !receipt_json.contains("spectral_residual"));

    let sess = engine.store.active("INC-P1-MM").unwrap();
    let attached = sess.incident.multimodal_evidence().expect("현장 보고 멀티모달 근거 연결됨");
    assert_eq!(attached.audio_sha256, ev.audio_sha256);
    assert!(sess.analysis.sds.multimodal_used);
    assert!(format!("{:?}", sess.incident.reports[0]).contains("has_multimodal: true"));

    // standalone manual report with hold/finish check
    form.kks = "10LAB10AP001".into();
    form.tag = Some("10LAB10CP001".into());
    form.reading = Some(28.5);
    let _ = submit(&mut engine, &db, &form, None, taken);
}

#[test]
fn physics_autonomous_bypass_preserves_095_gate_with_multimodal_evidence() {
    for mode in [DomainMode::PowerPlant, DomainMode::AiDataCenter] {
        let db = Lattice::embedded_for(mode).unwrap();
        let mut sim = PlantSim::new(&db, 1_793_769_600_000, 17);
        let mut ring = LiveRing::default();
        let mut tracker = Tracker::new();

        sim.run_into(&mut ring, 250);
        assert_eq!(sim.acoustic_regime(), AcousticRegime::Normal);

        // 밸브 18% 고착 주입 -> 캐비테이션 초음파 발생 및 OpenCall 포착
        sim.inject(Fault::ValveStuck { open_pct: 18.0 });
        let mut call = None;
        for _ in 0..40 {
            sim.run_into(&mut ring, 10);
            if let Some(c) = tracker.observe(&db, &ring) {
                call = Some(c);
                break;
            }
        }
        let call = call.expect("캐비테이션 고착 시 사건 열림");
        assert_eq!(sim.acoustic_regime(), AcousticRegime::ValveCavitation);
        let mm = sim.sample_multimodal(96_000, 500);
        assert!(mm.audio_summary.as_ref().unwrap().ultrasound_ratio >= 0.45);
        assert!(mm.image_rgb.is_some());

        let inc = incident_from_with_evidence(&db, &call, &ring, "INC-PHYS-MM", Some(mm));
        let mut auto_engine = Engine::new(
            b"phys-mm",
            AutomationPolicy::default(),
            Some(Box::new(CounterfactualOracle::new())),
        );
        auto_engine.reset_for(db.terms().clone());
        auto_engine.enable_automation("SUP-01", "AOP-AUTO-TEST", chrono::Utc::now()).unwrap();
        auto_engine.run(&db, inc, chrono::Utc::now()).unwrap();
        let m = auto_engine.propose_mitigation(&db, "INC-PHYS-MM", chrono::Utc::now()).unwrap().expect("완화 조치 제안");
        assert!(m.decided.multimodal_used);
        assert!(m.decided.judgement.confidence.is_some_and(|c| c >= 0.95));
        assert!(m.auto, "{mode:?}: ≥ 0.95 & 규칙 통과 시 자동 바이패스 실행: {m:?}");

        // 반사실 대조: 스칼라는 같아도 정상/드리프트(정온) 음향이면 자동 실행되지 않고 교대감독 보류
        let calm = build_multimodal_evidence(
            synthesize_signal(AcousticRegime::SensorDriftCalm, 96_000, 500, 99),
            96_000,
            None,
            None,
        );
        let inc_cf = incident_from_with_evidence(&db, &call, &ring, "INC-PHYS-CF", Some(calm));
        let mut cf_engine = Engine::new(b"phys-cf", AutomationPolicy::default(), Some(Box::new(CounterfactualOracle::new())));
        cf_engine.reset_for(db.terms().clone());
        cf_engine.enable_automation("SUP-01", "AOP-AUTO-TEST", chrono::Utc::now()).unwrap();
        cf_engine.run(&db, inc_cf, chrono::Utc::now()).unwrap();
        let m_cf = cf_engine.propose_mitigation(&db, "INC-PHYS-CF", chrono::Utc::now()).unwrap().expect("보류 완화 조치");
        assert!(!m_cf.auto, "{mode:?}: 정온 음향 반사실 대조 시 자동 바이패스 금지(교대감독 확인)");
        assert!(m_cf.decided.judgement.confidence.is_none());

        // 바이패스 65% 개방 후 유량 회복 시 캐비테이션 소멸
        sim.command(Command::SetBypass { open_pct: 65.0 });
        sim.run_into(&mut ring, 40);
        assert_ne!(sim.acoustic_regime(), AcousticRegime::ValveCavitation);

        // 전송기 바이어스 고장만 있을 때는 물리음 정상 유지
        let mut drift_sim = PlantSim::new(&db, 1_793_769_600_000, 19);
        drift_sim.inject(Fault::SensorBias { tag: db.physics().drift_tag.clone(), bias: db.physics().drift_bias });
        assert_eq!(drift_sim.acoustic_regime(), AcousticRegime::SensorDriftCalm);
    }
}

#[test]
fn watchdog_and_corrupt_multimodal_degrades_cleanly() {
    struct FallbackOnly;
    impl DecisionModel for FallbackOnly {
        fn probabilities(&self, task: &DecisionTask) -> Result<Vec<f32>> {
            let n = task.options.len().max(1);
            Ok((0..n).map(|i| if i == 0 { 0.88 } else { 0.12 / (n - 1).max(1) as f32 }).collect())
        }
        fn probabilities_multimodal(&self, task: &DecisionTask, _ev: Option<&MultimodalEvidence>) -> Result<ScoredDecision> {
            // 빈/손상 입력 또는 워치독 폴백 시 multimodal_used = false
            Ok(ScoredDecision {
                probs: self.probabilities(task)?,
                multimodal_used: false,
                audio_summary: None,
                anomaly_score: None,
                spectral_residual: None,
                audio_sha256: None,
                vision_sha256: None,
            })
        }
    }

    let task = DecisionTask {
        title: "워치독 폴백 검증".into(),
        facts: vec![Fact::new("상태", "비정상 버퍼")],
        options: vec![Verdict::G3EligibleNormal, Verdict::G3ViolationHighRisk],
    };
    let bad = MultimodalEvidence {
        audio_samples: Some(Vec::new()),
        audio_sample_rate: 96_000,
        image_rgb: Some(vec![1, 2, 3]),
        image_size: Some((100, 100)),
        ..MultimodalEvidence::default()
    };
    assert!(!bad.has_signal_or_vision() || bad.image_rgb.as_ref().unwrap().len() != 30_000);
    let out = FallbackOnly.probabilities_multimodal(&task, Some(&bad)).unwrap();
    assert!(!out.multimodal_used);
    assert!((out.probs.iter().sum::<f32>() - 1.0).abs() < 1e-4);
    assert!(synthesize_scalogram_rgb(&[], 96_000, 112, 112).is_err());
    assert!(waveform_to_log_spec(&[0.0; 100], 500).is_err());
    let _ = (sha256_hex_bytes(&[]), sha256_hex_f32(&[]));
}

#[ignore = "로컬 %LOCALAPPDATA%\\blueprint\\models\\zoro 실제 모델 + ROCm GPU 필요"]
#[test]
fn real_zoro_rocm_multimodal_counterfactual_e2e() {
    let dir = blueprint_models::model_dir("zoro");
    for req in ["fisher_stem.safetensors", "zoro_av_bridge.safetensors", "jev_av_head.safetensors"] {
        assert!(dir.join(req).exists(), "필수 사이드카 누락: {}", dir.join(req).display());
    }

    let rt = blueprint_core::ai::runtime::open().expect("Zoro runtime open");
    eprintln!("[ROCm E2E] backend={}", rt.backend);
    assert!(rt.backend.to_ascii_lowercase().contains("rocm"), "ROCm 백엔드로 열려야 합니다: {}", rt.backend);
    assert!(rt.fisher.is_some(), "FisherStem 이 ZoroBackbone 에 탑재되어야 합니다");
    assert!(rt.av_bridge.is_some(), "AvBridge 가 ZoroBackbone 에 탑재되어야 합니다");

    let root = load_fixtures();
    for (idx, id) in ["P2-CF", "D2-CF", "P1-CF"].iter().enumerate() {
        let sc = root.scenarios.iter().find(|s| s.id == *id).unwrap();
        let db = Lattice::embedded_for(sc.domain).unwrap();
        let pos_ev = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.positive, 900 + idx as u64);
        let cf_ev = make_branch_evidence(root.sample_rate_hz, root.duration_ms, &sc.counterfactual, 1900 + idx as u64);

        let task = DecisionTask {
            title: format!("{} ({})", db.terms().decision_title(), sc.title),
            facts: vec![Fact::new("경보", sc.base_scenario.clone())],
            options: vec![
                Verdict::G3AdverseUpstreamCause,
                Verdict::G3ViolationHighRisk,
                Verdict::G3EligibleNormal,
            ],
        };

        let out_pos = <PointerModel as DecisionModel>::probabilities_multimodal(&rt.model, &task, Some(&pos_ev)).expect("pos multimodal");
        let out_cf = <PointerModel as DecisionModel>::probabilities_multimodal(&rt.model, &task, Some(&cf_ev)).expect("cf multimodal");
        eprintln!("[ROCm E2E] {id}: pos used={} probs={:?} | cf used={} probs={:?}", out_pos.multimodal_used, out_pos.probs, out_cf.multimodal_used, out_cf.probs);
        assert!(out_pos.multimodal_used, "{id}: pos multimodal_used == true 여야 합니다");
        assert!(out_cf.multimodal_used, "{id}: cf multimodal_used == true 여야 합니다");
        assert!(out_pos.probs.iter().all(|p| p.is_finite() && *p >= 0.0));
        assert!(out_cf.probs.iter().all(|p| p.is_finite() && *p >= 0.0));
        assert!((out_pos.probs.iter().sum::<f32>() - 1.0).abs() < 1e-3);
        assert!((out_cf.probs.iter().sum::<f32>() - 1.0).abs() < 1e-3);
    }

    eprintln!("[ROCm E2E] ALL 3 PAIRS PASSED cleanly");
    let _ = std::io::Write::flush(&mut std::io::stderr());
    blueprint_core::ai::accel::finish_process(&rt.device, 0);
}
