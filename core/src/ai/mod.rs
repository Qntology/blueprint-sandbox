//! candle 기반 AI 엔진. 공용 모델 · 런타임 · OCR 라이브러리는 `zoro-gravity` (`zorogravity-ai`) 를 참조하고,
//! 여기서는 발전소 · AIDC 도메인 어휘(`init`) · 문서 판독(`document`) · 포인터 판단(`pointer`) · 임베딩 검색(`embed`) · 런타임(`runtime`)만 연결합니다.

pub use zorogravity_ai::{
    accel, attention, av_bridge, cpu_kernels, env, fisher_stem, fused_attention, gguf_model, gocr, head, jev_head,
    kquant, kv_turbo, ocr, original, prepare, pyramid, residency, resolve_ocr_dir, siglip2, speculative, tokenizer,
    trace, trim, verify, vision_prune, weights, writer, zoro,
};

pub mod document;
pub mod embed;
pub mod pointer;
pub mod runtime;

/// 모델 폴더 위치 (`%LOCALAPPDATA%\blueprint\models` 등). `blueprint-models` 크레이트입니다.
pub use blueprint_models as model_store;

/// 공용 런타임에 발전소 · AIDC 환경 변수 접두사(`BLUEPRINT_*`)와 도메인 어휘 말뭉치를 한 번 등록합니다.
pub fn init() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        zorogravity_ai::env::set_prefix("BLUEPRINT");
        zorogravity_ai::pyramid::set_domain_corpus_provider(runtime::domain_corpus);
    });
}

#[cfg(test)]
mod device_bridge {
    use anyhow::Result;

    #[test]
    #[ignore]
    fn device_decoder_matches_the_cpu() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::ocr::gocr_decoder_matches_cpu()
    }

    #[test]
    #[ignore]
    fn device_vision_matches_the_cpu() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::ocr::gocr_vision_matches_cpu()
    }

    #[test]
    #[ignore]
    fn device_towers_match_the_cpu() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::ocr::siglip2_towers_match_cpu()
    }

    #[test]
    #[ignore]
    fn device_text_matches_the_scalar_reference() {
        super::init();
        zorogravity_ai::device_checks::model::text_matches_scalar_reference();
    }

    #[test]
    #[ignore]
    fn device_basic_ops_match_the_cpu() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::runtime::basic_ops()
    }

    #[test]
    #[ignore]
    fn device_cuda_flash_kv_and_fused_rope_match_cpu() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::runtime::flash_kv_and_fused_rope()
    }

    #[test]
    #[ignore]
    fn device_fp8_matches_the_cpu_codec() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::runtime::kv_fp8()
    }

    #[test]
    #[ignore]
    fn device_loading_is_measured_and_releasing_returns_the_memory() -> Result<()> {
        super::init();
        zorogravity_ai::device_checks::runtime::residency_loading()
    }

    #[cfg(feature = "metal")]
    #[test]
    #[ignore]
    fn metal_is_refused() {
        super::init();
        zorogravity_ai::device_checks::runtime::metal_is_refused();
    }
}
