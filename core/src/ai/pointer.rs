//! 발전소 이상 진단 포인터 판단 프로토콜.
//!
//! 공용 포인터 프로토콜 타입(`PointerPrompt`, `PointerHidden`, `Backbone`, `PointerModel`)은
//! `zoro_model::pointer` (`zorogravity_ai::pointer`) 에서 가져오고,
//! 여기서는 발전소 진단용 [`SYSTEM_PROMPT`] 와 [`DecisionModel`] 구현만 둡니다.

use anyhow::Result;

use crate::ai::fisher_stem::{sha256_hex_bytes, sha256_hex_f32, waveform_to_log_spec};
use crate::ai::zoro::vision::MAX_PIXELS;
use crate::decision::{DecisionModel, DecisionTask, MultimodalEvidence, ScoredDecision};

pub use zorogravity_ai::pointer::{
    AudioSlotInput, Backbone, MultimodalInput, PointerHidden, PointerModel, PointerPrompt, VisionSlotInput,
};

/// 시스템 지시문. 형식이 바뀌면 점수의 의미가 달라지므로 이곳 한 군데에만 둡니다.
pub const SYSTEM_PROMPT: &str = "발전소 계통 이상 진단 보조입니다. 사실을 보고 zoro_jev_head_options 중 하나를 고르세요.";

/// [`DecisionTask`] 를 발전소 포인터 프롬프트로 렌더링합니다.
pub fn render(task: &DecisionTask) -> PointerPrompt {
    let facts: Vec<(&str, &str)> = task.facts.iter().map(|f| (f.key.as_str(), f.value.as_str())).collect();
    let codes: Vec<&str> = task.options.iter().map(|o| o.code()).collect();
    PointerPrompt::render_raw(SYSTEM_PROMPT, &task.title, &facts, &codes)
}

impl DecisionModel for PointerModel {
    fn probabilities(&self, task: &DecisionTask) -> Result<Vec<f32>> {
        let facts: Vec<(&str, &str)> = task.facts.iter().map(|f| (f.key.as_str(), f.value.as_str())).collect();
        let codes: Vec<&str> = task.options.iter().map(|o| o.code()).collect();
        self.probabilities_raw(SYSTEM_PROMPT, &task.title, &facts, &codes)
    }

    fn probabilities_multimodal(
        &self,
        task: &DecisionTask,
        evidence: Option<&MultimodalEvidence>,
    ) -> Result<ScoredDecision> {
        let Some(ev) = evidence.filter(|e| e.has_signal_or_vision()) else {
            let probs = self.probabilities(task)?;
            return Ok(ScoredDecision {
                probs,
                multimodal_used: false,
                audio_summary: evidence.and_then(|e| e.audio_summary.clone()),
                anomaly_score: evidence.and_then(|e| e.anomaly_score),
                spectral_residual: evidence.and_then(|e| e.spectral_residual),
                audio_sha256: evidence.and_then(|e| e.audio_sha256.clone()),
                vision_sha256: evidence.and_then(|e| e.vision_sha256.clone()),
            });
        };

        let mut audio_summary = ev.audio_summary.clone();
        let mut audio_sha256 = ev.audio_sha256.clone();
        let audio = ev.audio_samples.as_deref().filter(|s| !s.is_empty()).map(|samples| {
            let sample_rate = ev.audio_sample_rate.max(16_000);
            if audio_summary.is_none() {
                if let Ok(spec) = waveform_to_log_spec(samples, sample_rate) {
                    audio_summary = Some(spec.summary);
                }
            }
            if audio_sha256.is_none() {
                audio_sha256 = Some(sha256_hex_f32(samples));
            }
            AudioSlotInput {
                samples: samples.to_vec(),
                sample_rate,
                band_range: ev.band_range,
                reference_samples: ev.reference_audio.clone().filter(|r| !r.is_empty()),
            }
        });

        let mut vision_sha256 = ev.vision_sha256.clone();
        let vision = match (ev.image_rgb.as_deref(), ev.image_size) {
            (Some(rgb), Some((w, h))) if !rgb.is_empty() && w > 0 && h > 0 => {
                image::RgbImage::from_raw(w, h, rgb.to_vec()).map(|img| {
                    if vision_sha256.is_none() {
                        vision_sha256 = Some(sha256_hex_bytes(rgb));
                    }
                    VisionSlotInput { image: img, max_pixels: MAX_PIXELS }
                })
            }
            _ => None,
        };

        let mm = MultimodalInput { vision, audio };
        if mm.is_empty() {
            let probs = self.probabilities(task)?;
            return Ok(ScoredDecision {
                probs,
                multimodal_used: false,
                audio_summary,
                anomaly_score: ev.anomaly_score,
                spectral_residual: ev.spectral_residual,
                audio_sha256,
                vision_sha256,
            });
        }

        let facts: Vec<(&str, &str)> = task.facts.iter().map(|f| (f.key.as_str(), f.value.as_str())).collect();
        let codes: Vec<&str> = task.options.iter().map(|o| o.code()).collect();
        match zorogravity_ai::pointer::PointerModel::probabilities_multimodal(
            self,
            SYSTEM_PROMPT,
            &task.title,
            &facts,
            &codes,
            &mm,
        ) {
            Ok((probs, used))
                if probs.len() == task.options.len()
                    && probs.iter().all(|p| p.is_finite() && *p >= 0.0)
                    && probs.iter().sum::<f32>() > 0.0 =>
            {
                Ok(ScoredDecision {
                    probs,
                    multimodal_used: used,
                    audio_summary,
                    anomaly_score: ev.anomaly_score,
                    spectral_residual: ev.spectral_residual,
                    audio_sha256,
                    vision_sha256,
                })
            }
            Ok(_) | Err(_) => {
                // 워치독/브리지 미탑재/비정상 출력 시 텍스트 전용 경로로 안전하게 폴백합니다.
                let probs = self.probabilities(task)?;
                Ok(ScoredDecision {
                    probs,
                    multimodal_used: false,
                    audio_summary,
                    anomaly_score: ev.anomaly_score,
                    spectral_residual: ev.spectral_residual,
                    audio_sha256,
                    vision_sha256,
                })
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ai::jev_head::{JevHead, HIDDEN, QK_DIM};
    use crate::decision::Fact;
    use crate::verdict::Verdict;
    use candle_core::{DType, Device, Tensor};

    fn task() -> DecisionTask {
        DecisionTask {
            title: "발전소 계통 이상 근본 원인 판정".into(),
            facts: vec![
                Fact::new("가까운 연결 경로", "있음 (1홉)"),
                Fact::new("메모", "따옴표 \" 와 줄바꿈\n포함"),
            ],
            options: vec![
                Verdict::G3AdverseUpstreamCause,
                Verdict::G3ViolationHighRisk,
                Verdict::G3EligibleNormal,
            ],
        }
    }

    /// 앞쪽 256 차원을 그대로 투영하는 시험용 헤드 (질의와 키가 같은 방향을 보면 점수가 높음)
    fn aligned_head() -> Result<JevHead> {
        let mut w = vec![0f32; QK_DIM * HIDDEN];
        for i in 0..QK_DIM {
            w[i * HIDDEN + i] = 1.0;
        }
        let proj = Tensor::from_vec(w, (QK_DIM, HIDDEN), &Device::Cpu)?;
        let zeros = Tensor::zeros(QK_DIM, DType::F32, &Device::Cpu)?;
        JevHead::from_tensors(proj.clone(), zeros.clone(), proj, zeros)
    }

    /// 지정한 선택지의 은닉 상태가 질의와 같은 방향을 보게 만드는 시험용 백본
    struct Scripted {
        prefer: usize,
    }

    impl Backbone for Scripted {
        fn encode(&self, prompt: &PointerPrompt) -> Result<PointerHidden> {
            let n = prompt.option_bytes.len();
            let mut query = vec![0f32; HIDDEN];
            query[3] = 8.0;
            let mut options = vec![0f32; n * HIDDEN];
            for i in 0..n {
                options[i * HIDDEN + if i == self.prefer { 3 } else { 10 }] = 8.0;
            }
            Ok(PointerHidden { query, options })
        }
    }

    struct WrongSize;

    impl Backbone for WrongSize {
        fn encode(&self, _prompt: &PointerPrompt) -> Result<PointerHidden> {
            Ok(PointerHidden { query: vec![0.0; HIDDEN], options: vec![0.0; HIDDEN] })
        }
    }

    #[test]
    fn option_positions_point_at_the_quote_closing_each_code() {
        let t = task();
        let p = render(&t);
        assert!(p.text.starts_with("<|im_start|>system\n"));
        assert!(p.text.ends_with("<|im_start|>assistant\n"));
        assert_eq!(p.query_byte, p.text.len() - 1);
        assert_eq!(p.option_bytes.len(), t.options.len());
        for (i, option) in t.options.iter().enumerate() {
            let end = p.option_bytes[i];
            assert!(p.text[..end].ends_with(option.code()), "선택지 {i}: {}", option.code());
            assert_eq!(&p.text[end..end + 1], "\"", "코드 바로 뒤의 닫는 따옴표를 가리켜야 합니다");
        }
        assert!(p.option_bytes.windows(2).all(|w| w[0] < w[1]), "선택지는 프롬프트 순서대로");
    }

    #[test]
    fn the_embedded_json_is_valid_and_keeps_facts_and_options() {
        let t = task();
        let p = render(&t);
        let start = p.text.find("<|im_start|>user\n").unwrap() + "<|im_start|>user\n".len();
        let end = p.text.find("<|im_end|>\n<|im_start|>assistant").unwrap();
        let json: serde_json::Value = serde_json::from_str(&p.text[start..end]).expect("JSON 이어야 합니다");
        assert_eq!(json["task"], "발전소 계통 이상 근본 원인 판정");
        assert_eq!(json["facts"]["메모"], "따옴표 \" 와 줄바꿈\n포함");
        let options: Vec<&str> = json["zoro_jev_head_options"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        assert_eq!(options, t.options.iter().map(|v| v.code()).collect::<Vec<_>>());
    }

    #[test]
    fn a_pointer_model_returns_probabilities_in_option_order() -> Result<()> {
        let t = task();
        for prefer in 0..t.options.len() {
            let model = PointerModel::new(Box::new(Scripted { prefer }), aligned_head()?);
            let p = model.probabilities(&t)?;
            assert_eq!(p.len(), t.options.len());
            assert!((p.iter().sum::<f32>() - 1.0).abs() < 1e-5);
            let best = p.iter().enumerate().max_by(|a, b| a.1.total_cmp(b.1)).map(|(i, _)| i);
            assert_eq!(best, Some(prefer), "{p:?}");
        }
        Ok(())
    }

    #[test]
    fn wrong_sized_hidden_states_and_empty_options_are_errors() -> Result<()> {
        let model = PointerModel::new(Box::new(WrongSize), aligned_head()?);
        assert!(model.probabilities(&task()).is_err());
        let mut empty = task();
        empty.options.clear();
        assert!(model.probabilities(&empty).is_err());
        Ok(())
    }
}
