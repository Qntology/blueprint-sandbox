//! 판단 한 번의 입력(사실 · 선택지)과 모델 인터페이스 (zoro-gravity 와 같은 약속).
//!
//! 규칙 엔진은 계측 · 원장 · 계통 그래프에서 판정을 정하고, 모델은 같은 질문에 선택지별 확률을 냅니다.
//! 모델에 주는 `facts` 에는 근무자 이름 · 사번을 넣지 않습니다. 설비 코드와 계측값, 규칙이 찾은 결과만 넣습니다.

use anyhow::Result;

use crate::verdict::Verdict;

/// 모델에 주는 사실 한 줄
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Fact {
    pub key: String,
    pub value: String,
}

impl Fact {
    pub fn new(key: impl Into<String>, value: impl Into<String>) -> Self {
        Self { key: key.into(), value: value.into() }
    }
}

/// 판단 질문: 제목, 사실, 선택지. 선택지 순서가 확률 벡터의 순서입니다.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DecisionTask {
    pub title: String,
    pub facts: Vec<Fact>,
    pub options: Vec<Verdict>,
}

/// Gate 3 및 자율 바이패스 포인터 판단에 함께 전달되는 비전 · 음향 · 진동 근거.
#[derive(Debug, Clone, PartialEq, serde::Serialize, serde::Deserialize, Default)]
pub struct MultimodalEvidence {
    /// 모노 정규화 파형 (`-1.0..=1.0`), 보통 0.5~2.0 초.
    #[serde(default)]
    pub audio_samples: Option<Vec<f32>>,
    /// 파형 샘플레이트 (Hz, 예: 16_000 또는 44_100 / 100_000).
    #[serde(default)]
    pub audio_sample_rate: u32,
    /// 정상 기준(베이스라인) 파형. 존재하면 기준선 대비 잔차(`residual_gap`) 산출.
    #[serde(default)]
    pub reference_audio: Option<Vec<f32>>,
    /// 사용할 FISHER 서브밴드 범위 `[start, end)`.
    #[serde(default)]
    pub band_range: Option<(usize, usize)>,
    /// RGB8 열화상 · 게이지 · 스케일로그램 픽셀 버퍼 (`w * h * 3`).
    #[serde(default)]
    pub image_rgb: Option<Vec<u8>>,
    /// `image_rgb` 가로 · 세로 해상도 `(width, height)`.
    #[serde(default)]
    pub image_size: Option<(u32, u32)>,
    /// 사전 계산된 서브밴드 에너지 요약.
    #[serde(default)]
    pub audio_summary: Option<crate::ai::fisher_stem::SubbandEnergySummary>,
    /// 파형 SHA-256 해시 (SDS 봉인 감사 추적용).
    #[serde(default)]
    pub audio_sha256: Option<String>,
    /// 비전 이미지 SHA-256 해시 (SDS 봉인 감사 추적용).
    #[serde(default)]
    pub vision_sha256: Option<String>,
    /// 256d MRL 선행 이상치 점수 (`[0, 1]`).
    #[serde(default)]
    pub anomaly_score: Option<f32>,
    /// 정상 기준 파형 대비 스펙트럼 잔차 (`[0, 1]`).
    #[serde(default)]
    pub spectral_residual: Option<f32>,
}

impl MultimodalEvidence {
    /// 오디오 파형 또는 RGB 이미지 근거가 하나 이상 들어있는지 반환합니다.
    pub fn has_signal_or_vision(&self) -> bool {
        self.audio_samples.as_ref().is_some_and(|s| !s.is_empty())
            || self.image_rgb.as_ref().is_some_and(|img| !img.is_empty())
    }
}

/// 포인터 확률 산출 결과와 함께 기록되는 멀티모달 계측 감사 정보.
#[derive(Debug, Clone, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct ScoredDecision {
    pub probs: Vec<f32>,
    pub multimodal_used: bool,
    pub audio_summary: Option<crate::ai::fisher_stem::SubbandEnergySummary>,
    pub anomaly_score: Option<f32>,
    pub spectral_residual: Option<f32>,
    pub audio_sha256: Option<String>,
    pub vision_sha256: Option<String>,
}

pub trait DecisionModel: Send + Sync {
    /// `task.options` 순서대로의 확률. 합은 1 입니다.
    fn probabilities(&self, task: &DecisionTask) -> Result<Vec<f32>>;

    /// 비전(`mmproj`) · 음향/진동(`FISHER` + `AvBridge`) 근거를 함께 평가합니다.
    fn probabilities_multimodal(
        &self,
        task: &DecisionTask,
        evidence: Option<&MultimodalEvidence>,
    ) -> Result<ScoredDecision> {
        let probs = self.probabilities(task)?;
        Ok(ScoredDecision {
            probs,
            multimodal_used: false,
            audio_summary: evidence.and_then(|e| e.audio_summary.clone()),
            anomaly_score: evidence.and_then(|e| e.anomaly_score),
            spectral_residual: evidence.and_then(|e| e.spectral_residual),
            audio_sha256: evidence.and_then(|e| e.audio_sha256.clone()),
            vision_sha256: evidence.and_then(|e| e.vision_sha256.clone()),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn facts_keep_their_order() {
        let task = DecisionTask {
            title: "t".into(),
            facts: vec![Fact::new("b", "2"), Fact::new("a", "1")],
            options: vec![Verdict::G3EligibleNormal],
        };
        assert_eq!(task.facts[0].key, "b");
        assert_eq!(task.facts[1], Fact::new("a", "1"));
    }
}
