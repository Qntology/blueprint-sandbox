//! 모델 폴더 · 모델 목록 · 상태 · 삭제 · zoro-gravity 에서 가져오기.
//!
//! - 공식 Hugging Face 원본(`trillionlabs/Zoro-1`, `trillionlabs/GravityOCR-KO`)을 `<모델>/bf16/` 에 먼저 내려받고,
//!   앱/런타임이 처음 쓸 때 또는 다운로드 직후 로컬 스트리밍 변환으로 Q8_0 GGUF · BF16 mmproj · 피라미드 GGUF 를 만듭니다.
//! - zoro-gravity 가 이미 받아 둔 모델이 있으면 큰 가중치(GGUF · safetensors)는 하드 링크로 공유하고, 작은 파일만 복사합니다.
//! - SigLIP 2 대신 `GravityOCR-KO` CogViT 14×14 격자 위 경량 GLM-SigLiT 헤드(`siglit_head.safetensors`) 로 도면 크롭 · 심볼 · 델타를 처리합니다.

use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{bail, Context, Result};

#[cfg(feature = "download")]
mod download;
#[cfg(feature = "download")]
pub use download::{download, Progress, MIRROR_ENV};

pub const APP_DIR: &str = "blueprint";
pub const MODELS_DIR_ENV: &str = "BLUEPRINT_MODELS_DIR";
pub const IMPORT_FROM_ENV: &str = "BLUEPRINT_IMPORT_FROM";
pub const ZOROGRAVITY_APP_DIR: &str = "zorogravity";
pub const LOGIS_APP_DIR: &str = "logis-center";
pub const EMBED_FROM_ENV: &str = "BLUEPRINT_EMBED_FROM";
pub const STANZA_FROM_ENV: &str = "BLUEPRINT_STANZA_FROM";

pub const ZORO_MODEL: &str = "zoro";
pub const GRAVITY_OCR_MODEL: &str = "GravityOCR-KO";
pub const GRAVITY_OCR_BASE_MODEL: &str = "GravityOCR";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Source {
    ZoroGravity,
    LogisCenter(&'static str),
    StanzaExport,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ModelFile {
    pub name: &'static str,
    pub bytes: u64,
}

const fn file(name: &'static str, bytes: u64) -> ModelFile {
    ModelFile { name, bytes }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ModelEntry {
    pub name: &'static str,
    pub label: &'static str,
    pub license: &'static str,
    pub repo: Option<&'static str>,
    pub files: &'static [ModelFile],
    pub extras: &'static [&'static str],
    pub required: bool,
    pub source: Source,
}

impl ModelEntry {
    pub fn total_bytes(&self) -> u64 {
        self.files.iter().map(|f| f.bytes).sum()
    }
}

const GRAVITY_OCR_EXTRAS: &[&str] = &[
    "siglit_head.safetensors",
    "crop_probe.bin",
    "symbol_dict.bin",
    "READY.json",
    "block_diffusion.json",
    "precision-q8.json",
    "bf16/model.safetensors",
    "bf16/config.json",
    "bf16/processor_config.json",
    "bf16/tokenizer.json",
    "bf16/tokenizer_config.json",
    "bf16/block_diffusion.json",
    "bf16/generation_config.json",
    "bf16/chat_template.jinja",
];

const ZORO_EXTRAS: &[&str] = &[
    "READY.json",
    "block_diffusion.json",
    "precision-q8.json",
    "bf16/model-00000.safetensors",
    "bf16/model-00001.safetensors",
    "bf16/model-00002.safetensors",
    "bf16/model-00003.safetensors",
    "bf16/model-00004.safetensors",
    "bf16/model-00005.safetensors",
    "bf16/model-00006.safetensors",
    "bf16/model-00007.safetensors",
    "bf16/model-00008.safetensors",
    "bf16/model-00009.safetensors",
    "bf16/model-00010.safetensors",
    "bf16/model-00011.safetensors",
    "bf16/model-00012.safetensors",
    "bf16/model-00013.safetensors",
    "bf16/model-00014.safetensors",
    "bf16/model-00015.safetensors",
    "bf16/model-00016.safetensors",
    "bf16/model.safetensors.index.json",
    "bf16/decision_head.pt",
    "bf16/config.json",
    "bf16/tokenizer.json",
    "bf16/tokenizer_config.json",
    "bf16/block_diffusion.json",
    "bf16/generation_config.json",
    "bf16/preprocessor_config.json",
    "bf16/temperature.json",
    "bf16/chat_template.jinja",
    "fisher_stem.safetensors",
    "zoro_av_bridge.safetensors",
    "jev_av_head.safetensors",
    "zoro-ko-lora.safetensors",
];

pub const CATALOG: [ModelEntry; 5] = [
    ModelEntry {
        name: ZORO_MODEL,
        label: "Zoro-1 판단 · 글쓰기",
        license: "Apache-2.0",
        repo: Some("trillionlabs/Zoro-1"),
        files: &[
            file("bf16/model-00000.safetensors", 528_545_176),
            file("bf16/model-00001.safetensors", 138_516_184),
            file("bf16/model-00002.safetensors", 1_270_159_488),
            file("bf16/model-00003.safetensors", 535_990_248),
            file("bf16/model-00004.safetensors", 535_192_320),
            file("bf16/model-00005.safetensors", 519_861_888),
            file("bf16/model-00006.safetensors", 504_134_672),
            file("bf16/model-00007.safetensors", 535_192_288),
            file("bf16/model-00008.safetensors", 498_951_056),
            file("bf16/model-00009.safetensors", 525_045_544),
            file("bf16/model-00010.safetensors", 451_698_984),
            file("bf16/model-00011.safetensors", 535_192_344),
            file("bf16/model-00012.safetensors", 519_861_920),
            file("bf16/model-00013.safetensors", 504_134_704),
            file("bf16/model-00014.safetensors", 535_192_344),
            file("bf16/model-00015.safetensors", 498_951_056),
            file("bf16/model-00016.safetensors", 440_759_416),
            file("bf16/model.safetensors.index.json", 56_758),
            file("bf16/decision_head.pt", 5_247_335),
            file("bf16/config.json", 2_876),
            file("bf16/tokenizer.json", 19_989_510),
            file("bf16/tokenizer_config.json", 1_172),
            file("bf16/block_diffusion.json", 34),
            file("bf16/generation_config.json", 134),
            file("bf16/preprocessor_config.json", 443),
            file("bf16/temperature.json", 30),
            file("bf16/chat_template.jinja", 7_816),
        ],
        extras: ZORO_EXTRAS,
        required: true,
        source: Source::ZoroGravity,
    },
    ModelEntry {
        name: GRAVITY_OCR_MODEL,
        label: "GravityOCR-KO 문서 인식 · 도면 크롭",
        license: "MIT",
        repo: Some("trillionlabs/GravityOCR-KO"),
        files: &[
            file("bf16/model.safetensors", 2_214_202_856),
            file("bf16/config.json", 1_746),
            file("bf16/processor_config.json", 1_334),
            file("bf16/tokenizer.json", 6_838_959),
            file("bf16/tokenizer_config.json", 448),
            file("bf16/block_diffusion.json", 237),
            file("bf16/generation_config.json", 172),
            file("bf16/chat_template.jinja", 4_606),
        ],
        extras: GRAVITY_OCR_EXTRAS,
        required: true,
        source: Source::ZoroGravity,
    },
    ModelEntry {
        name: GRAVITY_OCR_BASE_MODEL,
        label: "GravityOCR 다국어 기반 OCR (선택 · Qntology/GravityOCR-gguf)",
        license: "MIT",
        repo: Some("trillionlabs/GravityOCR"),
        files: &[
            file("bf16/model.safetensors", 2_214_202_856),
            file("bf16/config.json", 1_769),
            file("bf16/processor_config.json", 1_334),
            file("bf16/tokenizer.json", 6_838_959),
            file("bf16/tokenizer_config.json", 369),
            file("bf16/block_diffusion.json", 237),
            file("bf16/generation_config.json", 173),
            file("bf16/chat_template.jinja", 4_606),
        ],
        extras: GRAVITY_OCR_EXTRAS,
        required: false,
        source: Source::ZoroGravity,
    },
    ModelEntry {
        name: "embed",
        label: "검색 임베딩 (granite-embedding-97m)",
        license: "Apache-2.0",
        repo: Some("ibm-granite/granite-embedding-97m-multilingual-r2"),
        files: &[file("config.json", 1_261), file("tokenizer.json", 27_136_500), file("model.safetensors", 194_889_568)],
        extras: &[],
        required: false,
        source: Source::LogisCenter("granite-embedding-97m-multilingual-r2"),
    },
    ModelEntry {
        name: "stanza",
        label: "검색 품사 · 원형 (Stanza ONNX: en · ko + 있으면 de · fr · es · it · pt · nl · cs · ar · ja · zh-hans)",
        license: "Apache-2.0",
        repo: None,
        files: &[
            file("en/pos.onnx", 176_310_517),
            file("en/pretrain_vocab.json", 2_833_253),
            file("en/lemma_encoder.onnx", 630_677),
            file("en/lemma_decoder.onnx", 1_563_390),
            file("en/lemma_dict.json", 15_011_754),
            file("ko/pos.onnx", 121_091_769),
            file("ko/pretrain_vocab.json", 3_389_054),
            file("ko/lemma_encoder.onnx", 1_045_877),
            file("ko/lemma_decoder.onnx", 3_664_307),
            file("ko/lemma_dict.json", 2_835_424),
            file("en/vocab.json", 197_296),
            file("ko/vocab.json", 272_693),
        ],
        extras: STANZA_EXTRA_FILES,
        required: false,
        source: Source::StanzaExport,
    },
];

const STANZA_EXTRA_FILES: &[&str] = &[
    "de/pos.onnx", "de/pretrain_vocab.json", "de/lemma_encoder.onnx", "de/lemma_decoder.onnx", "de/lemma_dict.json", "de/vocab.json",
    "fr/pos.onnx", "fr/pretrain_vocab.json", "fr/lemma_encoder.onnx", "fr/lemma_decoder.onnx", "fr/lemma_dict.json", "fr/vocab.json",
    "es/pos.onnx", "es/pretrain_vocab.json", "es/lemma_encoder.onnx", "es/lemma_decoder.onnx", "es/lemma_dict.json", "es/vocab.json",
    "it/pos.onnx", "it/pretrain_vocab.json", "it/lemma_encoder.onnx", "it/lemma_decoder.onnx", "it/lemma_dict.json", "it/vocab.json",
    "pt/pos.onnx", "pt/pretrain_vocab.json", "pt/lemma_encoder.onnx", "pt/lemma_decoder.onnx", "pt/lemma_dict.json", "pt/vocab.json",
    "nl/pos.onnx", "nl/pretrain_vocab.json", "nl/lemma_encoder.onnx", "nl/lemma_decoder.onnx", "nl/lemma_dict.json", "nl/vocab.json",
    "cs/pos.onnx", "cs/pretrain_vocab.json", "cs/lemma_encoder.onnx", "cs/lemma_decoder.onnx", "cs/lemma_dict.json", "cs/vocab.json",
    "ar/pos.onnx", "ar/pretrain_vocab.json", "ar/lemma_encoder.onnx", "ar/lemma_decoder.onnx", "ar/lemma_dict.json", "ar/vocab.json",
    "ja/tokenizer.onnx", "ja/tokenize_lexicon.json", "ja/pos.onnx", "ja/pretrain_vocab.json", "ja/lemma_encoder.onnx", "ja/lemma_decoder.onnx", "ja/lemma_dict.json", "ja/vocab.json",
    "zh-hans/tokenizer.onnx", "zh-hans/tokenize_lexicon.json", "zh-hans/pos.onnx", "zh-hans/pretrain_vocab.json", "zh-hans/lemma_encoder.onnx", "zh-hans/lemma_decoder.onnx", "zh-hans/lemma_dict.json", "zh-hans/vocab.json",
];

pub fn canonical_name(name: &str) -> &str {
    if name == "gocr" {
        GRAVITY_OCR_MODEL
    } else {
        name
    }
}

pub fn entry(name: &str) -> Option<&'static ModelEntry> {
    let canon = canonical_name(name);
    CATALOG.iter().find(|e| e.name == canon)
}

pub fn app_dir() -> PathBuf {
    match dirs::data_local_dir() {
        Some(dir) => dir.join(APP_DIR),
        None => PathBuf::from("blueprint-data"),
    }
}

pub fn models_dir() -> PathBuf {
    match std::env::var_os(MODELS_DIR_ENV) {
        Some(dir) if !dir.is_empty() => PathBuf::from(dir),
        _ => app_dir().join("models"),
    }
}

pub fn model_dir(name: &str) -> PathBuf {
    models_dir().join(canonical_name(name))
}

pub fn import_source() -> Option<PathBuf> {
    match std::env::var_os(IMPORT_FROM_ENV) {
        Some(dir) if !dir.is_empty() => Some(PathBuf::from(dir)),
        _ => dirs::data_local_dir().map(|d| d.join(ZOROGRAVITY_APP_DIR).join("models")),
    }
}

pub fn source_dir(entry: &ModelEntry) -> Option<PathBuf> {
    let env = |k: &str| std::env::var_os(k).filter(|v| !v.is_empty()).map(PathBuf::from);
    match entry.source {
        Source::ZoroGravity => import_source().map(|s| s.join(entry.name)),
        Source::LogisCenter(folder) => env(EMBED_FROM_ENV).or_else(|| dirs::data_local_dir().map(|d| d.join(LOGIS_APP_DIR).join("models").join(folder))),
        Source::StanzaExport => env(STANZA_FROM_ENV),
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ModelStatus {
    pub entry: &'static ModelEntry,
    pub installed: bool,
    pub bytes_on_disk: u64,
    pub importable: bool,
}

fn has_file(dir: &Path, name: &str) -> bool {
    fs::metadata(dir.join(name)).is_ok_and(|m| m.len() > 0)
}

pub fn originals_present(dir: &Path, entry: &ModelEntry) -> bool {
    entry.files.iter().all(|f| has_file(dir, f.name))
}

/// 런타임 준비 완료 여부 (`zoro`, `GravityOCR-KO` 는 `active.json` + GGUF + mmproj + tokenizer, 나머지는 파일 목록)
pub fn runtime_ready(dir: &Path, entry: &ModelEntry) -> bool {
    if matches!(entry.name, ZORO_MODEL | GRAVITY_OCR_MODEL | GRAVITY_OCR_BASE_MODEL) {
        let Ok(raw) = fs::read_to_string(dir.join("active.json")) else {
            return false;
        };
        let Ok(rec) = serde_json::from_str::<serde_json::Value>(&raw) else {
            return false;
        };
        let Some(file) = rec["file"].as_str() else {
            return false;
        };
        if !has_file(dir, file) || !has_file(dir, "tokenizer.json") {
            return false;
        }
        if let Some(mm) = rec["mmproj"].as_str() {
            if !has_file(dir, mm) {
                return false;
            }
        }
        if entry.name == ZORO_MODEL && !has_file(dir, "jev_head.safetensors") {
            return false;
        }
        return true;
    }
    if entry.files.is_empty() {
        return has_file(dir, "active.json");
    }
    entry.files.iter().all(|f| has_file(dir, f.name))
}

fn installed(dir: &Path, entry: &ModelEntry) -> bool {
    runtime_ready(dir, entry)
}

fn source_has_model(from: &Path, entry: &ModelEntry) -> bool {
    if matches!(entry.name, ZORO_MODEL | GRAVITY_OCR_MODEL) {
        runtime_ready(from, entry) || originals_present(from, entry)
    } else {
        installed(from, entry)
    }
}

fn dir_bytes(dir: &Path) -> u64 {
    let Ok(entries) = fs::read_dir(dir) else { return 0 };
    entries
        .flatten()
        .filter_map(|e| e.metadata().ok().map(|m| (e.path(), m)))
        .map(|(p, m)| if m.is_dir() { dir_bytes(&p) } else { m.len() })
        .sum()
}

pub fn status() -> Vec<ModelStatus> {
    CATALOG
        .iter()
        .map(|entry| {
            let dir = model_dir(entry.name);
            let here = installed(&dir, entry);
            let importable = !here && source_dir(entry).is_some_and(|s| s != dir && source_has_model(&s, entry));
            ModelStatus { entry, installed: here, bytes_on_disk: dir_bytes(&dir), importable }
        })
        .collect()
}

pub fn pyramid_plan(name: &str) -> Option<String> {
    let dir = model_dir(name);
    let record: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("active.json")).ok()?).ok()?;
    let p = &record["pyramid"];
    p["recipe"].as_u64()?;
    let file = p["file"].as_str()?;
    let vision_ok = p["mmproj"].as_str().is_none_or(|m| dir.join(m).exists());
    (dir.join(file).exists() && vision_ok).then(|| p["plan"].as_str().unwrap_or("?").to_string())
}

pub fn has_original(name: &str) -> bool {
    let dir = model_dir(name).join("bf16");
    dir.join("model.safetensors").exists() || dir.join("model.safetensors.index.json").exists()
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ImportReport {
    pub linked: Vec<String>,
    pub copied: Vec<String>,
    pub kept: Vec<String>,
    pub bytes: u64,
}

fn link_worthy(name: &str) -> bool {
    name.ends_with(".gguf") || name.ends_with(".safetensors") || name.ends_with(".onnx") || name.ends_with(".pt")
}

fn bring(from: &Path, to: &Path, name: &str, report: &mut ImportReport) -> Result<()> {
    let src = from.join(name);
    let dst = to.join(name);
    let size = fs::metadata(&src).with_context(|| format!("가져올 파일이 없습니다: {}", src.display()))?.len();
    if fs::metadata(&dst).is_ok_and(|m| m.len() == size) {
        report.kept.push(name.to_string());
        return Ok(());
    }
    if dst.exists() {
        fs::remove_file(&dst).with_context(|| format!("모델 파일을 바꿀 수 없습니다 (쓰는 중일 수 있습니다): {}", dst.display()))?;
    }
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent)?;
    }
    if link_worthy(name) && fs::hard_link(&src, &dst).is_ok() {
        report.linked.push(name.to_string());
    } else {
        let tmp = to.join(format!("{name}.tmp"));
        if let Some(parent) = tmp.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::copy(&src, &tmp).with_context(|| format!("복사할 수 없습니다: {} → {}", src.display(), tmp.display()))?;
        fs::rename(&tmp, &dst)?;
        report.copied.push(name.to_string());
    }
    report.bytes += size;
    Ok(())
}

pub fn import_from(source: &Path, name: &str) -> Result<ImportReport> {
    let Some(entry) = entry(name) else { bail!("모르는 모델입니다: {name}") };
    import_dir(&source.join(entry.name), entry.name)
}

pub fn import_auto(name: &str) -> Result<ImportReport> {
    let Some(entry) = entry(name) else { bail!("모르는 모델입니다: {name}") };
    let env = match entry.source {
        Source::StanzaExport => STANZA_FROM_ENV,
        Source::LogisCenter(_) => EMBED_FROM_ENV,
        Source::ZoroGravity => IMPORT_FROM_ENV,
    };
    let Some(from) = source_dir(entry) else { bail!("{} 을 가져올 곳을 모릅니다 ({env})", entry.name) };
    import_dir(&from, entry.name)
}

pub fn import_dir(from: &Path, name: &str) -> Result<ImportReport> {
    let Some(entry) = entry(name) else { bail!("모르는 모델입니다: {name}") };
    let from = from.to_path_buf();
    let to = model_dir(entry.name);
    if from == to {
        bail!("가져올 곳과 모델 폴더가 같습니다: {}", to.display());
    }
    if !source_has_model(&from, entry) {
        bail!("가져올 곳에 {} 모델이 다 있지 않습니다: {}", entry.name, from.display());
    }
    fs::create_dir_all(&to).with_context(|| format!("모델 폴더를 만들 수 없습니다: {}", to.display()))?;
    let mut report = ImportReport::default();

    if matches!(entry.name, ZORO_MODEL | GRAVITY_OCR_MODEL | GRAVITY_OCR_BASE_MODEL) {
        // 1. 런타임 파일 (active.json 이 가리키는 GGUF · mmproj · sidecar + pyramid/bonsai/nvidia + tokenizer · jev_head) — active.json 은 맨 마지막
        if runtime_ready(&from, entry) {
            if let Ok(raw) = fs::read_to_string(from.join("active.json")) {
                if let Ok(rec) = serde_json::from_str::<serde_json::Value>(&raw) {
                    fn collect_refs<'a>(
                        slot: &'a serde_json::Value,
                        out: &mut std::collections::BTreeSet<&'a str>,
                    ) {
                        for key in ["file", "mmproj", "sidecar", "sidecar_nvfp8"] {
                            if let Some(p) = slot.get(key).and_then(|v| v.as_str()) {
                                out.insert(p);
                            }
                        }
                    }
                    let mut refs = std::collections::BTreeSet::<&str>::new();
                    collect_refs(&rec, &mut refs);
                    collect_refs(&rec["pyramid"], &mut refs);
                    collect_refs(&rec["bonsai"], &mut refs);
                    if let Some(nvidia) = rec.get("nvidia").and_then(|v| v.as_object()) {
                        for tier in nvidia.values() {
                            collect_refs(tier, &mut refs);
                        }
                    }
                    for rel in refs {
                        if from.join(rel).exists() {
                            bring(&from, &to, rel, &mut report)?;
                        }
                    }
                }
            }
            if from.join("tokenizer.json").exists() {
                bring(&from, &to, "tokenizer.json", &mut report)?;
            }
            if entry.name == ZORO_MODEL && from.join("jev_head.safetensors").exists() {
                bring(&from, &to, "jev_head.safetensors", &mut report)?;
            }
        }
        // 2. 원본 bf16/ 및 증류·부속 extras (있는 것만 가져옴, 큰 safetensors 는 하드 링크)
        for f in entry.files {
            if from.join(f.name).exists() {
                bring(&from, &to, f.name, &mut report)?;
            }
        }
        for extra in entry.extras.iter().filter(|x| from.join(x).exists()) {
            bring(&from, &to, extra, &mut report)?;
        }
        if from.join("active.json").exists() {
            bring(&from, &to, "active.json", &mut report)?;
        }
        return Ok(report);
    }

    let (record, rest): (Vec<&ModelFile>, Vec<&ModelFile>) = entry.files.iter().partition(|f| f.name == "active.json");
    for f in rest {
        bring(&from, &to, f.name, &mut report)?;
    }
    for extra in entry.extras.iter().filter(|x| from.join(x).exists()) {
        bring(&from, &to, extra, &mut report)?;
    }
    for f in record {
        bring(&from, &to, f.name, &mut report)?;
    }
    Ok(report)
}

pub fn import_missing() -> Result<Vec<(&'static str, ImportReport)>> {
    let mut out = Vec::new();
    for s in status().into_iter().filter(|s| s.importable) {
        out.push((s.entry.name, import_auto(s.entry.name)?));
    }
    Ok(out)
}

pub fn delete_model(name: &str) -> Result<()> {
    let Some(entry) = entry(name) else { bail!("모르는 모델입니다: {name}") };
    let dir = model_dir(entry.name);
    if dir.exists() {
        fs::remove_dir_all(&dir).with_context(|| format!("모델 폴더를 지울 수 없습니다: {}", dir.display()))?;
    }
    Ok(())
}

pub fn delete_all() -> Result<()> {
    CATALOG.iter().try_for_each(|e| delete_model(e.name))
}

#[cfg(test)]
pub(crate) mod testing {
    use std::path::{Path, PathBuf};
    use std::sync::{Mutex, MutexGuard};

    static ENV: Mutex<()> = Mutex::new(());

    pub struct TempModels {
        pub dir: PathBuf,
        pub source: PathBuf,
        _guard: MutexGuard<'static, ()>,
    }

    impl TempModels {
        pub fn new(tag: &str) -> Self {
            let guard = ENV.lock().unwrap_or_else(|p| p.into_inner());
            let root = std::env::temp_dir().join(format!("blueprint-models-{tag}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&root);
            let dir = root.join("models");
            let source = root.join("zorogravity-models");
            std::fs::create_dir_all(&dir).unwrap();
            std::fs::create_dir_all(&source).unwrap();
            std::env::set_var(super::MODELS_DIR_ENV, &dir);
            std::env::set_var(super::IMPORT_FROM_ENV, &source);
            std::env::set_var(super::EMBED_FROM_ENV, root.join("logis-embed"));
            std::env::remove_var(super::STANZA_FROM_ENV);
            Self { dir, source, _guard: guard }
        }

        pub fn path(&self) -> &Path {
            &self.dir
        }
    }

    impl Drop for TempModels {
        fn drop(&mut self) {
            std::env::remove_var(super::MODELS_DIR_ENV);
            std::env::remove_var(super::IMPORT_FROM_ENV);
            std::env::remove_var(super::EMBED_FROM_ENV);
            std::env::remove_var(super::STANZA_FROM_ENV);
            if let Some(root) = self.dir.parent() {
                let _ = std::fs::remove_dir_all(root);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::testing::TempModels;
    use super::*;

    fn fill_runtime(dir: &Path, name: &str) {
        fs::create_dir_all(dir).unwrap();
        let file = format!("{name}-q8.gguf");
        let mm = format!("mmproj-{name}-bf16.gguf");
        fs::write(dir.join(&file), format!("gguf {name}")).unwrap();
        fs::write(dir.join(&mm), format!("mm {name}")).unwrap();
        fs::write(dir.join("tokenizer.json"), "{}").unwrap();
        if name == ZORO_MODEL {
            fs::write(dir.join("jev_head.safetensors"), "head").unwrap();
        }
        fs::write(
            dir.join("active.json"),
            serde_json::json!({ "model": name, "active": "q8", "file": file, "mmproj": mm }).to_string(),
        )
        .unwrap();
    }

    fn names(e: &ModelEntry) -> Vec<&'static str> {
        e.files.iter().map(|f| f.name).collect()
    }

    #[test]
    fn models_live_in_the_os_app_data_folder() {
        let dir = app_dir();
        assert_eq!(dir.file_name().unwrap(), APP_DIR);
        if let Some(base) = dirs::data_local_dir() {
            assert!(dir.starts_with(base));
        }
        #[cfg(windows)]
        assert!(dir.to_string_lossy().to_ascii_lowercase().contains("appdata"));
        #[cfg(target_os = "macos")]
        assert!(dir.to_string_lossy().contains("Application Support"));
    }

    #[test]
    fn the_environment_can_move_the_models_folder() {
        let t = TempModels::new("env");
        assert_eq!(models_dir(), t.path());
        assert_eq!(model_dir("zoro"), t.path().join("zoro"));
        assert_eq!(model_dir("GravityOCR-KO"), t.path().join("GravityOCR-KO"));
        assert_eq!(import_source().as_deref(), Some(t.source.as_path()));
    }

    #[test]
    fn the_catalog_uses_upstream_originals_and_has_no_siglip2() {
        assert_eq!(entry("zoro").unwrap().repo, Some("trillionlabs/Zoro-1"));
        assert_eq!(entry("GravityOCR-KO").unwrap().repo, Some("trillionlabs/GravityOCR-KO"));
        assert_eq!(entry("GravityOCR").unwrap().repo, Some("trillionlabs/GravityOCR"));
        assert!(!entry("GravityOCR").unwrap().required);
        assert_eq!(entry("gocr").unwrap().name, GRAVITY_OCR_MODEL);
        assert!(entry("siglip2").is_none());
        assert!(entry("없음").is_none());
        for e in CATALOG.iter().filter(|e| e.repo.is_some_and(|r| r.starts_with("trillionlabs/"))) {
            assert!(e.files.iter().all(|f| f.name.starts_with("bf16/")), "{}", e.name);
            assert!(e.total_bytes() > 1_000_000_000);
            assert_eq!(e.required, matches!(e.name, ZORO_MODEL | GRAVITY_OCR_MODEL), "{}", e.name);
        }
        assert!(!entry("embed").unwrap().required && !entry("stanza").unwrap().required);
        assert_eq!(entry("embed").unwrap().repo, Some("ibm-granite/granite-embedding-97m-multilingual-r2"));
        assert!(entry("stanza").unwrap().repo.is_none());
    }

    #[test]
    fn search_models_import_from_their_own_sources_with_subfolders() {
        let t = TempModels::new("search-models");
        let export = t.source.parent().unwrap().join("onnx_final");
        for n in names(entry("stanza").unwrap()) {
            let p = export.join(n);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(&p, format!("data of {n}")).unwrap();
        }
        std::env::set_var(STANZA_FROM_ENV, &export);
        let st = status();
        assert!(st.iter().find(|s| s.entry.name == "stanza").unwrap().importable);
        let r = import_auto("stanza").unwrap();
        assert!(r.linked.contains(&"ko/pos.onnx".to_string()), "ONNX 는 하드 링크 {r:?}");
        assert!(r.copied.contains(&"ko/vocab.json".to_string()));
        assert!(t.path().join("stanza/en/lemma_dict.json").exists());
        assert!(status().iter().find(|s| s.entry.name == "stanza").unwrap().bytes_on_disk > 0);
        std::env::remove_var(STANZA_FROM_ENV);
        assert!(import_auto("stanza").is_err());
    }

    #[test]
    fn a_model_counts_as_installed_only_when_runtime_ready() {
        let t = TempModels::new("status");
        let zoro = t.path().join("zoro");
        fs::create_dir_all(&zoro).unwrap();
        fs::write(zoro.join("zoro-q8.gguf"), "partial").unwrap();
        assert!(!status()[0].installed);
        assert!(status()[0].bytes_on_disk > 0);
        fill_runtime(&zoro, "zoro");
        assert!(status()[0].installed);
        assert!(!status()[0].importable);
    }

    #[test]
    fn a_model_complete_in_zoro_gravity_is_importable_and_arrives_whole() {
        let t = TempModels::new("import");
        fill_runtime(&t.source.join(GRAVITY_OCR_MODEL), GRAVITY_OCR_MODEL);
        let gocr_src = t.source.join(GRAVITY_OCR_MODEL);
        fs::write(gocr_src.join("siglit_head.safetensors"), "head").unwrap();
        fs::write(gocr_src.join("crop_probe.bin"), "probe").unwrap();
        fs::create_dir_all(t.source.join("zoro")).unwrap();
        fs::write(t.source.join("zoro/zoro-q8.gguf"), "partial").unwrap();

        let st = status();
        assert!(st.iter().find(|s| s.entry.name == GRAVITY_OCR_MODEL).unwrap().importable);
        assert!(!st.iter().find(|s| s.entry.name == "zoro").unwrap().importable);

        let report = import_from(&t.source, GRAVITY_OCR_MODEL).unwrap();
        let here = t.path().join(GRAVITY_OCR_MODEL);
        assert!(installed(&here, entry(GRAVITY_OCR_MODEL).unwrap()));
        assert!(here.join("siglit_head.safetensors").exists());
        assert!(here.join("crop_probe.bin").exists());
        assert!(report.copied.contains(&"active.json".to_string()));
        assert!(!report.linked.contains(&"crop_probe.bin".to_string()));
        assert_eq!(fs::read_to_string(here.join("GravityOCR-KO-q8.gguf")).unwrap(), format!("gguf {GRAVITY_OCR_MODEL}"));

        let again = import_from(&t.source, GRAVITY_OCR_MODEL).unwrap();
        assert!(again.bytes == 0);
    }

    #[test]
    fn a_small_file_changed_here_does_not_change_the_source() {
        let t = TempModels::new("isolated");
        fill_runtime(&t.source.join(GRAVITY_OCR_MODEL), GRAVITY_OCR_MODEL);
        fs::write(t.source.join(GRAVITY_OCR_MODEL).join("crop_probe.bin"), "data of crop_probe.bin").unwrap();
        import_from(&t.source, GRAVITY_OCR_MODEL).unwrap();
        fs::write(t.path().join(GRAVITY_OCR_MODEL).join("crop_probe.bin"), b"retrained for drawings").unwrap();
        assert_eq!(
            fs::read_to_string(t.source.join(GRAVITY_OCR_MODEL).join("crop_probe.bin")).unwrap(),
            "data of crop_probe.bin"
        );
    }

    #[test]
    fn import_missing_brings_only_what_is_missing() {
        let t = TempModels::new("missing");
        fill_runtime(&t.source.join("zoro"), "zoro");
        fill_runtime(&t.source.join(GRAVITY_OCR_MODEL), GRAVITY_OCR_MODEL);
        fill_runtime(&t.path().join(GRAVITY_OCR_MODEL), GRAVITY_OCR_MODEL);
        let done = import_missing().unwrap();
        assert_eq!(done.iter().map(|(n, _)| *n).collect::<Vec<_>>(), vec!["zoro"]);
        assert!(status()[0].installed);
    }

    #[test]
    fn importing_refuses_unknown_names_and_incomplete_sources() {
        let t = TempModels::new("refuse");
        assert!(import_from(&t.source, "..").is_err());
        assert!(import_from(&t.source, "zoro").is_err());
        assert!(!t.path().join("zoro").exists());
    }

    #[test]
    fn deleting_removes_only_known_model_folders() {
        let t = TempModels::new("delete");
        fs::create_dir_all(t.path().join("zoro")).unwrap();
        fs::write(t.path().join("zoro/a.gguf"), "a").unwrap();
        fs::create_dir_all(t.path().join(GRAVITY_OCR_MODEL)).unwrap();
        fs::write(t.path().join(format!("{GRAVITY_OCR_MODEL}/b.gguf")), "b").unwrap();
        fs::create_dir_all(t.path().join("my-notes")).unwrap();
        fs::write(t.path().join("my-notes/keep.txt"), "k").unwrap();
        assert!(delete_model("..").is_err());
        assert!(delete_model("my-notes").is_err());
        delete_model("zoro").unwrap();
        assert!(!t.path().join("zoro").exists());
        assert!(t.path().join(GRAVITY_OCR_MODEL).exists());
        delete_model("zoro").unwrap();
        delete_all().unwrap();
        assert!(!t.path().join(GRAVITY_OCR_MODEL).exists());
        assert!(t.path().join("my-notes/keep.txt").exists());
    }

    #[test]
    fn deleting_an_imported_model_keeps_the_zoro_gravity_files() {
        let t = TempModels::new("keep-source");
        fill_runtime(&t.source.join("zoro"), "zoro");
        import_from(&t.source, "zoro").unwrap();
        delete_model("zoro").unwrap();
        assert!(installed(&t.source.join("zoro"), entry("zoro").unwrap()));
    }

    #[test]
    fn import_dir_copies_pyramid_bonsai_and_nvidia_sidecars() {
        let t = TempModels::new("nv-sidecars");
        let src = t.source.join(GRAVITY_OCR_BASE_MODEL);
        fill_runtime(&src, GRAVITY_OCR_BASE_MODEL);
        for rel in [
            "GravityOCR-pyramid.gguf",
            "mmproj-GravityOCR-pyramid.gguf",
            "GravityOCR-bonsai.gguf",
            "GravityOCR-sidecar-bf16.safetensors",
            "GravityOCR-nvfp8.gguf",
            "GravityOCR-nvfp8.safetensors",
            "GravityOCR-nvfp4.gguf",
            "GravityOCR-nvfp4.safetensors",
        ] {
            fs::write(src.join(rel), format!("data {rel}")).unwrap();
        }
        fs::write(
            src.join("active.json"),
            serde_json::json!({
                "model": GRAVITY_OCR_BASE_MODEL,
                "active": "q8",
                "file": format!("{GRAVITY_OCR_BASE_MODEL}-q8.gguf"),
                "mmproj": format!("mmproj-{GRAVITY_OCR_BASE_MODEL}-bf16.gguf"),
                "pyramid": {
                    "plan": "vision-q8+head",
                    "file": "GravityOCR-pyramid.gguf",
                    "mmproj": "mmproj-GravityOCR-pyramid.gguf",
                    "recipe": 5
                },
                "bonsai": {
                    "plan": "bonsai-text+head",
                    "file": "GravityOCR-bonsai.gguf",
                    "mmproj": "mmproj-GravityOCR-pyramid.gguf",
                    "sidecar": "GravityOCR-sidecar-bf16.safetensors"
                },
                "nvidia": {
                    "nvfp8": {
                        "plan": "gocr-nvfp8",
                        "file": "GravityOCR-nvfp8.gguf",
                        "mmproj": "mmproj-GravityOCR-pyramid.gguf",
                        "sidecar": "GravityOCR-nvfp8.safetensors"
                    },
                    "nvfp4": {
                        "plan": "gocr-nvfp4",
                        "file": "GravityOCR-nvfp4.gguf",
                        "mmproj": "mmproj-GravityOCR-pyramid.gguf",
                        "sidecar": "GravityOCR-nvfp4.safetensors"
                    }
                }
            })
            .to_string(),
        )
        .unwrap();

        let report = import_from(&t.source, GRAVITY_OCR_BASE_MODEL).unwrap();
        let dst = t.path().join(GRAVITY_OCR_BASE_MODEL);
        for rel in [
            "GravityOCR-pyramid.gguf",
            "mmproj-GravityOCR-pyramid.gguf",
            "GravityOCR-bonsai.gguf",
            "GravityOCR-sidecar-bf16.safetensors",
            "GravityOCR-nvfp8.gguf",
            "GravityOCR-nvfp8.safetensors",
            "GravityOCR-nvfp4.gguf",
            "GravityOCR-nvfp4.safetensors",
        ] {
            assert!(dst.join(rel).exists(), "missing imported {rel}");
            assert!(report.linked.contains(&rel.to_string()), "expected linked {rel} in {report:?}");
        }
    }
}
