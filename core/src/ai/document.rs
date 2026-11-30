//! 문서 한 장 읽기: 기울기 보정 → GravityOCR-KO GLM-SigLiT 크롭 계획 → GravityOCR-KO 조각 인식 (Stage 1 ~ 3).
//!
//! 단계마다 필요한 가중치만 올라옵니다. GravityOCR-KO 비전 → (내림) → GravityOCR-KO 언어 순서이고,
//! 모델 전환은 상주 관리자가 맡습니다. 시각 앵커 파일이 없으면 버리는 조각 없이 잉크 조각을 모두 읽습니다.
//!
//! 여러 장은 [`DocumentReader::read_pages`] 로 함께 읽어야 합니다. 모델을 장마다 오가지 않고 단계마다 한 번만 올립니다.
//! 픽셀 계산은 페이지 · 조각 단위로 병렬이고, 모델 계산은 한 번에 한 묶음입니다.
//!
//! 마스터 도면을 알면 [`DocumentReader::read_pages_delta`] 로 바뀐 조각만 읽습니다 (SDS 델타 패치, `siglip2::delta`).
//! 어느 마스터인지는 계획 단계에서 이미 뽑는 `GravityOCR-KO` (`GLM-SigLiT`) 특징 격자로, 무엇이 바뀌었는지는 잉크로 가리므로 추가 비전 계산이 들지 않습니다.

use std::path::Path;
use std::time::Instant;

use anyhow::{anyhow, Result};
use image::imageops::{resize, FilterType};
use image::{GrayImage, RgbImage};
use rayon::prelude::*;
use serde_json::json;

use crate::symbols::{candidates, crop_square, CandidateParams, Feature, SymbolDict, SymbolHit, DICT_FILE};
use super::gocr::image::{prepare_ocr_crop as gocr_prepare_ocr, OcrTask};
use super::gocr::siglit::{SiglitHead, DEFAULT_SCAN_PATCHES, SIGLIT_HEAD_FILE};
use super::gocr::{open as open_gocr, GocrEngine, GocrInput, OcrOutput, Strategy, EARLY_EXIT, TEXT_PROMPT};
use super::prepare::find_bundled_asset;
use super::residency::SharedResidency;
use super::siglip2::delta::{clip_to_changes_keeping, ink_changes, moved, retain_changed, trim_ignored, DeltaParams, Master, MasterSet, MatchMethod};
use super::siglip2::ink::{deskew, estimate_skew, Bbox, InkPage};
use super::siglip2::plan::{plan_page, plan_unfiltered, protected, CropKind, CropPlan, PagePlan, PlanParams, Scores};
use super::siglip2::probe::ProbeBank;
use super::siglip2::PatchGrid;
use super::trace;
use super::zoro::{vision as zoro_vision, ImageReading, ZoroBackbone, TRANSCRIBE};

/// 시각 앵커 파일 이름 (`GravityOCR-KO` 모델 폴더 안)
pub const PROBE_FILE: &str = "crop_probe.bin";
const TABLE_PROMPT: &str = "Table Recognition:";
/// 조각 하나에서 읽을 최대 토큰 수
const MAX_TOKENS: usize = 1024;
const GOCR_PATCH: usize = 14;
const GOCR_MERGE: usize = 2;

/// 조각 하나를 읽은 결과
#[derive(Debug, Clone, PartialEq)]
pub struct CropReading {
    pub kind: CropKind,
    /// 곧게 편 페이지의 좌표
    pub bbox: Bbox,
    pub output: OcrOutput,
    /// gocr 대신 Zoro-1 비전이 읽었는가 ([`VlmFallback`])
    pub by_vlm: bool,
}

/// gocr 가 읽은 조각을 Zoro-1 비전(mmproj)으로 다시 읽을 조건. 기본은 꺼짐입니다 (`BLUEPRINT_VLM`).
/// Zoro-1 은 다국어 어휘(248,078)를 가진 비전 언어 모델이라 한국어 · 영어 밖 문서와 gocr 가 확신하지 못한 조각을 맡습니다
/// (`docs/verification.md` 15절의 12개 언어 실측). 판단 프롬프트(jev_head)는 이 경로와 상관없이 한국어 고정입니다.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub enum VlmFallback {
    #[default]
    Off,
    /// gocr 의 최소 토큰 확신이 이 값 밑인 조각만
    Below(f32),
    /// 모든 조각 (외국어 문서)
    All,
}

/// `BLUEPRINT_VLM`: `off`(기본) · `all` · 확신 기준 숫자(예: `0.5`)
pub const VLM_ENV: &str = "BLUEPRINT_VLM";

impl VlmFallback {
    pub fn from_env() -> Self {
        match std::env::var(VLM_ENV).map(|v| v.trim().to_ascii_lowercase()) {
            Ok(v) if v == "all" => Self::All,
            Ok(v) => v.parse::<f32>().ok().filter(|t| *t > 0.0 && *t <= 1.0).map_or(Self::Off, Self::Below),
            Err(_) => Self::Off,
        }
    }

    fn wants(self, o: &OcrOutput) -> bool {
        match self {
            Self::Off => false,
            Self::All => true,
            Self::Below(t) => o.min_confidence < t,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Timings {
    pub layout_ms: f64,
    pub siglip2_ms: f64,
    pub ocr_ms: f64,
    /// 심볼 후보 추출 + 그림 사전 대조 (켰을 때만)
    pub symbol_ms: f64,
}

#[derive(Debug, Clone)]
pub struct PageReading {
    /// 곧게 펴려고 돌린 각도 (도)
    pub skew: f32,
    pub plan: PagePlan,
    pub crops: Vec<CropReading>,
    /// 심볼 후보와 그림 사전 결과 (`ReadOptions::symbols` 를 켜고 사전이 있을 때). 버린 후보도 들어 있습니다 (`class == None`).
    pub symbols: Vec<SymbolHit>,
    pub timings: Timings,
    /// 마스터와 견준 결과 (`read_pages_delta` 일 때만)
    pub delta: Option<DeltaReading>,
}

/// 마스터 대조 기준 (SDS 델타 패치)
pub enum Baseline<'a> {
    /// 페이지마다 가장 닮은 마스터를 고릅니다 (현장 스캔)
    Best(&'a MasterSet),
    /// 페이지마다 정해 둔 마스터 (A0 타일처럼 자리를 아는 경우). 없는 페이지는 전부 읽습니다.
    Each(&'a [Option<&'a Master>]),
}

/// 마스터와 견준 결과 (페이지 하나)
#[derive(Debug, Clone, PartialEq)]
pub struct DeltaReading {
    /// 견준 마스터
    pub master: Option<String>,
    /// SigLIP2 패치 코사인 평균 (마스터를 고른 근거)
    pub similarity: f32,
    /// 두 번째로 닮은 마스터와의 평균 코사인 차이 (정해 둔 마스터면 0)
    pub margin: f32,
    /// 잉크가 바뀐 칸 수 · 전체 칸 수
    pub changed: usize,
    pub blocks: usize,
    /// 마스터와 같아 읽지 않은 조각
    pub skipped: Vec<Bbox>,
    /// 바뀐 곳 둘레로 좁혀 읽은 조각 수와, 좁힌 뒤 글자가 없어 뺀 조각
    pub clipped: usize,
    pub clipped_blank: Vec<Bbox>,
    /// 델타를 쓰지 않고 전부 읽은 까닭
    pub fallback: Option<String>,
    /// 패치마다 마스터와의 SigLIP2 코사인 (진단용)
    pub cosines: Vec<f32>,
    /// 바뀐 칸 상자 (진단용)
    pub changed_boxes: Vec<Bbox>,
    /// 고정 안내문 자리(`ignore_zones`)를 잘라 낸 조각 수
    pub trimmed: usize,
    /// 마스터 고르기 방식마다 (방식, 고른 마스터, 유사도, 2위와의 차이). 진단용 (`MatchMethod`)
    pub methods: Vec<(String, String, f32, f32)>,
    /// 표제란 · 서명란 자리라서 통째로 읽은 조각 수 (`DeltaParams::protect`)
    pub protected: usize,
}

/// 계획까지 마친 페이지
struct Planned {
    image: RgbImage,
    skew: f32,
    plan: PagePlan,
    timings: Timings,
    delta: Option<DeltaReading>,
}

/// 기울기를 바로잡고 잉크를 분석합니다 (페이지마다 병렬).
fn straighten(pages: &[&RgbImage]) -> Vec<(RgbImage, f32, InkPage)> {
    pages
        .par_iter()
        .map(|page| {
            let skew = estimate_skew(&gray_of(page));
            let image = deskew(page, skew);
            // 유채색 잉크(붉은 · 푸른 펜)를 따로 표시해 델타가 흑백 획에 겹친 수정선도 봅니다 (개선안 1-2).
            let ink = InkPage::new(&gray_of(&image)).with_color(&image);
            (image, skew, ink)
        })
        .collect()
}

/// 바뀐 곳에 걸치지 않는 조각을 계획에서 뺍니다. 마스터를 고르지 못했거나 너무 많이 바뀌었으면 계획을 그대로 둡니다.
fn apply_delta(plan: &mut PagePlan, grid: &PatchGrid, ink: &InkPage, baseline: &Baseline<'_>, page: usize, p: &DeltaParams) -> DeltaReading {
    let mut out = DeltaReading { master: None, similarity: 0.0, margin: 0.0, changed: 0, blocks: 0, skipped: Vec::new(), clipped: 0, clipped_blank: Vec::new(), fallback: None, cosines: Vec::new(), changed_boxes: Vec::new(), trimmed: 0, methods: Vec::new(), protected: 0 };
    let master = match baseline {
        Baseline::Best(set) => {
            let mut picked = None;
            for method in [MatchMethod::Mean, MatchMethod::Centered, MatchMethod::Chamfer] {
                if let Some(m) = set.best_match_by(grid, method) {
                    out.methods.push((format!("{method:?}"), set.pages[m.index].id().to_string(), m.similarity, m.margin));
                    if method == p.method {
                        picked = Some(m);
                    }
                }
            }
            let Some(m) = picked else {
                out.fallback = Some("격자가 같은 마스터가 없습니다".into());
                return out;
            };
            (out.similarity, out.margin) = (m.similarity, m.margin);
            let master = &set.pages[m.index];
            out.master = Some(master.id().to_string());
            out.cosines = master.patches.cosines(grid).unwrap_or_default();
            if m.margin < p.min_margin {
                out.fallback = Some(format!("어느 마스터인지 확신하지 못했습니다 (패치 코사인 차이 {:.3})", m.margin));
                return out;
            }
            master
        }
        Baseline::Each(list) => {
            let Some(master) = list.get(page).copied().flatten() else {
                out.fallback = Some("정해 둔 마스터가 없습니다".into());
                return out;
            };
            out.master = Some(master.id().to_string());
            out.cosines = master.patches.cosines(grid).unwrap_or_default();
            out.similarity = out.cosines.iter().sum::<f32>() / out.cosines.len().max(1) as f32;
            master
        }
    };
    let Some(diff) = ink_changes(master, ink, p) else {
        out.fallback = Some("마스터와 크기가 다릅니다".into());
        return out;
    };
    out.blocks = diff.diff.len();
    out.changed = diff.changed(p.ink_threshold);
    out.changed_boxes = diff.changed_boxes(p.ink_threshold);
    if out.changed as f32 > out.blocks as f32 * p.max_changed {
        out.fallback = Some(format!("바뀐 칸이 {}/{} 로 많아 전부 읽습니다", out.changed, out.blocks));
        return out;
    }
    // 표제란 · 서명란 자리는 바뀌지 않았어도 통째로 읽습니다 (스캔 한 장일 때만: A0 타일의 위 띠 · 오른쪽 아래는 표제란이 아님).
    let (w, h) = (plan.width, plan.height);
    let protect = p.protect && matches!(baseline, Baseline::Best(_));
    let whole = move |b: Bbox| protect && protected(b, w, h);
    out.skipped = retain_changed(plan, |b| diff.touches(b, p.ink_threshold) || whole(b));
    out.protected = plan.crops.iter().filter(|c| whole(c.bbox)).count();
    if p.clip {
        (out.clipped, out.clipped_blank) = clip_to_changes_keeping(plan, ink, &diff, p.ink_threshold, &whole);
    }
    // 고정 안내문 자리는 서명란과 한 띠로 묶여도 읽지 않습니다 (개선안 1-1). 자리는 마스터 좌표라 도각 이동만큼 옮겨 댑니다.
    out.trimmed = trim_ignored(plan, ink, &moved(&master.ignore, diff.offset));
    out
}

/// 읽는 방식
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ReadOptions {
    pub plan: PlanParams,
    /// 입력란도 표 프롬프트로 읽습니다. 항목과 값이 칸으로 묶여 나오고, 값을 건너뛰는 일이 줄어듭니다.
    pub forms_as_tables: bool,
    /// 도면의 설비 심볼을 찾습니다 (곧게 편 페이지의 잉크 후보 → SigLIP2 → 그림 사전). 비전 타워가 올라와 있는 계획 단계 바로 뒤에 돕니다.
    pub symbols: bool,
    /// 사전 감지한 문서 언어 힌트 (`Some` 이면 첫 조각 전체 어휘 판독 · 출력 투영 재적재를 건너뜁니다)
    pub lang_hint: Option<zorogravity_ai::zoro_runtime::trim::Langs>,
    /// 저신뢰·조기중단 조각을 `1.6x` 업스케일로 1회 일괄 재시도합니다.
    pub adaptive_retry: bool,
}

impl Default for ReadOptions {
    fn default() -> Self {
        Self {
            plan: PlanParams::default(),
            forms_as_tables: true,
            symbols: false,
            lang_hint: None,
            adaptive_retry: true,
        }
    }
}

fn needs_adaptive_retry(kind: CropKind, output: &OcrOutput, upscale: f32) -> bool {
    kind != CropKind::Sign
        && upscale < 1.59
        && (output.halted
            || output.truncated
            || output.text.trim().is_empty()
            || (output.min_confidence < 0.45 && output.mean_confidence < 0.78))
}

fn retry_is_better(orig: &OcrOutput, retry: &OcrOutput) -> bool {
    !retry.halted
        && !retry.text.trim().is_empty()
        && (orig.halted
            || orig.truncated
            || orig.text.trim().is_empty()
            || retry.mean_confidence > orig.mean_confidence + 0.02)
}

/// Zoro-1 비전이 읽은 글을 조각 판독 결과 모양으로. 글자별 확신은 최소 토큰 확신을 고르게 둡니다 (대안 조각 없음).
fn vlm_output(r: ImageReading) -> OcrOutput {
    let chars = r.text.chars().count();
    OcrOutput {
        char_confidence: vec![r.min_confidence; chars],
        text: r.text,
        tokens: Vec::new(),
        mean_confidence: r.min_confidence,
        min_confidence: r.min_confidence,
        alt_pieces: Vec::new(),
        truncated: !r.finished,
        halted: false,
        drafts: 0,
        verifies: 0,
        early_exit: false,
        image_tokens: r.image_tokens,
        vision_ms: r.vision_ms,
        prefill_ms: r.prefill_ms,
        decode_ms: r.decode_ms,
    }
}

/// 이미지 한 장의 SigLIP2 벡터 (모두 L2 정규화)
#[derive(Debug, Clone, PartialEq)]
pub struct ImageVectors {
    pub pooled: Vec<f32>,
    pub mean_patch: Vec<f32>,
}

impl ImageVectors {
    pub fn get(&self, feature: Feature) -> &[f32] {
        match feature {
            Feature::Pooled => &self.pooled,
            Feature::MeanPatch => &self.mean_patch,
        }
    }
}

/// 심볼 조각을 GravityOCR-KO (GLM-SigLiT) 에 넣을 때의 패치 상한. 조각은 한 변 90 px 안팎이라 8 × 8 패치(64)면 모양이 다 들어갑니다.
pub const SYMBOL_MAX_PATCHES: usize = 64;

pub struct DocumentReader {
    siglit: Option<SiglitHead>,
    probes: Option<ProbeBank>,
    symbols: Option<SymbolDict>,
    gocr: GocrEngine,
    options: ReadOptions,
    /// GravityOCR-KO 조각을 다시 읽는 Zoro-1 비전과 그 조건
    vlm: Option<(std::sync::Arc<ZoroBackbone>, VlmFallback)>,
}

/// 이미지의 상자를 잘라 배율만큼 키웁니다.
pub fn cut(img: &RgbImage, (x0, y0, x1, y1): Bbox, upscale: f32) -> RgbImage {
    let piece = image::imageops::crop_imm(img, x0, y0, x1 - x0, y1 - y0).to_image();
    if upscale <= 1.01 {
        return piece;
    }
    let (w, h) = (((x1 - x0) as f32 * upscale).round() as u32, ((y1 - y0) as f32 * upscale).round() as u32);
    resize(&piece, w.max(1), h.max(1), FilterType::Lanczos3)
}

fn gray_of(img: &RgbImage) -> GrayImage {
    GrayImage::from_fn(img.width(), img.height(), |x, y| {
        let p = img.get_pixel(x, y).0;
        image::Luma([((p[0] as u32 * 77 + p[1] as u32 * 150 + p[2] as u32 * 29) >> 8) as u8])
    })
}

impl DocumentReader {
    /// `models_dir` 아래의 OCR 모델(`BLUEPRINT_OCR_MODEL` 또는 `GravityOCR-KO` / `gocr` → `GravityOCR`)을 엽니다.
    pub fn open(models_dir: &Path, residency: SharedResidency) -> Result<Self> {
        let dir = resolve_ocr_dir(models_dir);
        let siglit_path = dir.join(SIGLIT_HEAD_FILE);
        let siglit = if siglit_path.exists() { Some(siglit_path) } else { find_bundled_asset(SIGLIT_HEAD_FILE) }
            .map(|p| SiglitHead::from_file(&p))
            .transpose()?;
        let probe_path = dir.join(PROBE_FILE);
        let probes = if probe_path.exists() { Some(probe_path) } else { find_bundled_asset(PROBE_FILE) }
            .map(|p| ProbeBank::from_file(&p))
            .transpose()?;
        let dict_path = dir.join(DICT_FILE);
        let dict_fallback = if dict_path.exists() {
            Some(dict_path)
        } else if let Some(b) = find_bundled_asset(DICT_FILE) {
            Some(b)
        } else {
            let legacy = models_dir.join("siglip2").join(DICT_FILE);
            legacy.exists().then_some(legacy)
        };
        let symbols = dict_fallback.map(|p| SymbolDict::from_file(&p)).transpose()?;
        let gocr = open_gocr(&dir, residency, MAX_TOKENS, Strategy::Speculative { early_exit: Some(EARLY_EXIT) })?;
        Ok(Self { siglit, probes, symbols, gocr, options: ReadOptions::default(), vlm: None })
    }

    /// gocr 조각을 Zoro-1 비전으로 다시 읽게 합니다 ([`VlmFallback`]). 백본은 판단 · 글쓰기와 같은 것이고 상주 관리자를 함께 씁니다.
    pub fn with_vlm(mut self, backbone: std::sync::Arc<ZoroBackbone>, when: VlmFallback) -> Self {
        self.vlm = (when != VlmFallback::Off).then_some((backbone, when));
        self
    }

    /// 문서 인식 엔진 (진단 · 측정)
    pub fn gocr(&self) -> &GocrEngine {
        &self.gocr
    }

    pub fn with_options(mut self, options: ReadOptions) -> Self {
        self.options = options;
        self
    }

    pub fn options(&self) -> ReadOptions {
        self.options
    }

    pub fn set_options(&mut self, options: ReadOptions) {
        self.options = options;
    }

    /// 그림 사전을 바꿉니다 (사전을 새로 만든 직후 시험할 때)
    pub fn set_symbol_dict(&mut self, dict: Option<SymbolDict>) {
        self.symbols = dict;
    }

    pub fn symbol_dict(&self) -> Option<&SymbolDict> {
        self.symbols.as_ref()
    }

    /// 이미지마다 GravityOCR-KO GLM-SigLiT 풀링 벡터와 패치 평균 벡터. 그림 사전을 만들고 대조할 때 씁니다.
    pub fn embed_images(&self, images: &[RgbImage], max_patches: usize) -> Result<Vec<ImageVectors>> {
        let refs: Vec<&RgbImage> = images.iter().collect();
        let grids = self.gocr.encode_vision_grids(&refs, max_patches, self.siglit.as_ref())?;
        Ok(grids
            .into_iter()
            .map(|g| {
                let mut mean = vec![0.0f32; g.dim];
                for p in g.patches.chunks(g.dim) {
                    mean.iter_mut().zip(p).for_each(|(a, b)| *a += b);
                }
                crate::symbols::normalize(&mut mean);
                ImageVectors { pooled: g.pooled, mean_patch: mean }
            })
            .collect())
    }

    /// 페이지의 정해진 영역만 다시 읽습니다 (부분 재판독). 도면은 조각 계획이 한 행의 상자들을 가로 띠 하나로 읽어서
    /// 상자별 글자를 떼어 낼 수 없으므로, KKS 를 못 읽은 상자는 그 상자만 글자 프롬프트로 다시 읽습니다.
    /// 영역은 테두리 괘선이 글자로 읽히지 않게 안쪽으로 `inset` 화소 줄여 자릅니다.
    /// `scale` 이 1 보다 작으면 자른 영역을 그만큼 줄여 읽습니다 (300 DPI 도면의 글자를 150 DPI 크기로: gocr 이미지 토큰이 넓이에 비례).
    pub fn read_regions(&self, page: &RgbImage, regions: &[Bbox], inset: u32, scale: f32) -> Result<Vec<OcrOutput>> {
        let inputs: Vec<GocrInput> = regions
            .par_iter()
            .map(|&(x0, y0, x1, y1)| {
                let b = (x0 + inset, y0 + inset, x1.saturating_sub(inset).max(x0 + inset + 1), y1.saturating_sub(inset).max(y0 + inset + 1));
                let piece = cut(page, b, 1.0);
                let piece = if scale < 0.99 {
                    let (w, h) = (((piece.width() as f32) * scale).round().max(1.0) as u32, ((piece.height() as f32) * scale).round().max(1.0) as u32);
                    resize(&piece, w, h, FilterType::Lanczos3)
                } else {
                    piece
                };
                Ok(GocrInput::text(gocr_prepare_ocr(&piece, GOCR_PATCH, GOCR_MERGE, OcrTask::Text)?))
            })
            .collect::<Result<_>>()?;
        self.gocr.recognize_document(&inputs)
    }

    /// 페이지마다 심볼 후보를 찾아 그림 사전에 댑니다. 사전이 없으면 빈 결과입니다.
    pub fn find_symbols(&self, pages: &[&RgbImage]) -> Result<Vec<Vec<SymbolHit>>> {
        let Some(dict) = &self.symbols else { return Ok(vec![Vec::new(); pages.len()]) };
        let t = Instant::now();
        let params = CandidateParams::default();
        let found: Vec<Vec<_>> = pages.par_iter().map(|p| candidates(p, &params)).collect();
        let crops: Vec<RgbImage> = found.iter().zip(pages).flat_map(|(cs, p)| cs.iter().map(move |c| crop_square(p, c.bbox))).collect();
        let vectors = self.embed_images(&crops, SYMBOL_MAX_PATCHES)?;
        let mut it = vectors.iter();
        let hits: Vec<Vec<SymbolHit>> = found
            .iter()
            .map(|cs| cs.iter().zip(it.by_ref()).map(|(c, v)| SymbolHit { bbox: c.bbox, matched: dict.classify(v.get(dict.feature)) }).collect())
            .collect();
        if trace::enabled() {
            // 받아들인 심볼만 좌표 · 종류 · 유사도 · 마진을 남깁니다 (시연 영상의 그림 사전 장면)
            let accepted: Vec<_> = hits
                .iter()
                .enumerate()
                .flat_map(|(i, hs)| hs.iter().filter(|h| h.matched.class.is_some()).map(move |h| json!({ "page": i, "bbox": h.bbox, "class": h.matched.class, "sim": h.matched.sim, "margin": h.matched.margin })))
                .collect();
            trace::record("GravityOCR-KO", "심볼 그림 사전", t.elapsed().as_secs_f64() * 1e3, json!({ "pages": pages.len(), "candidates": crops.len(), "accepted": accepted.len(), "hits": accepted }));
        }
        Ok(hits)
    }

    /// 페이지를 곧게 펴고 읽을 조각을 정합니다. GravityOCR-KO 비전 타워만 씁니다.
    pub fn plan(&self, page: &RgbImage) -> Result<(RgbImage, f32, PagePlan, Timings)> {
        let p = self.plan_pages(std::slice::from_ref(page), None)?.pop().ok_or_else(|| anyhow!("페이지 결과가 없습니다"))?;
        Ok((p.image, p.skew, p.plan, p.timings))
    }

    /// 마스터 도면(또는 A0 타일)의 특징 격자와 잉크를 만들어 둡니다 (델타 판독의 기준). 읽을 때와 같게 곧게 편 뒤에 만듭니다.
    pub fn index_masters(&self, pages: &[(String, RgbImage)], p: &DeltaParams) -> Result<MasterSet> {
        let refs: Vec<&RgbImage> = pages.iter().map(|(_, p)| p).collect();
        let straight = straighten(&refs);
        let grids = self.grids_of(&straight.iter().map(|s| &s.0).collect::<Vec<_>>())?;
        let masters = straight.into_par_iter().zip(grids).zip(pages.par_iter()).map(|(((_, _, ink), grid), (id, _))| Master::new(id.clone(), &grid, ink, p.radius)).collect();
        Ok(MasterSet::from_pages(masters))
    }

    fn grids_of(&self, images: &[&RgbImage]) -> Result<Vec<PatchGrid>> {
        let max_patches = self.siglit.as_ref().map_or(DEFAULT_SCAN_PATCHES, |h| h.config().default_max_patches);
        let t = Instant::now();
        let grids = self.gocr.encode_vision_grids(images, max_patches, self.siglit.as_ref())?;
        trace::record("GravityOCR-KO", "패치 특징 (GLM-SigLiT)", t.elapsed().as_secs_f64() * 1e3, json!({ "pages": images.len(), "patches": grids.iter().map(|g| g.len()).sum::<usize>() }));
        Ok(grids)
    }

    /// 픽셀 계산은 페이지마다 병렬로 하고, SigLIP2 는 격자가 같은 페이지를 묶어 한 번만 올려 계산합니다.
    /// `delta` 가 있으면 마스터와 견주어 바뀌지 않은 조각을 계획에서 뺍니다.
    fn plan_pages(&self, pages: &[RgbImage], delta: Option<(&Baseline<'_>, &DeltaParams)>) -> Result<Vec<Planned>> {
        let t = Instant::now();
        let straight = straighten(&pages.iter().collect::<Vec<_>>());
        let per_page = |t: Instant| t.elapsed().as_secs_f64() * 1e3 / pages.len().max(1) as f64;
        let layout_ms = per_page(t);
        trace::record("규칙", "기울기 보정 · 잉크 분석", t.elapsed().as_secs_f64() * 1e3, json!({ "pages": pages.len() }));

        if self.probes.is_none() && delta.is_none() {
            let plan = |(image, skew, ink): (RgbImage, f32, InkPage)| Planned { plan: plan_unfiltered(&ink, &self.options.plan), image, skew, timings: Timings { layout_ms, ..Timings::default() }, delta: None };
            return Ok(straight.into_iter().map(plan).collect());
        }
        let t = Instant::now();
        let grids = self.grids_of(&straight.iter().map(|s| &s.0).collect::<Vec<_>>())?;
        let siglip2_ms = per_page(t);
        let t = Instant::now();
        let planned: Vec<Planned> = straight
            .into_par_iter()
            .zip(grids)
            .enumerate()
            .map(|(i, ((image, skew, ink), grid))| {
                let mut plan = match &self.probes {
                    Some(bank) => plan_page(&ink, &Scores::new(bank, &grid)?, &self.options.plan),
                    None => plan_unfiltered(&ink, &self.options.plan),
                };
                let delta = delta.map(|(baseline, params)| apply_delta(&mut plan, &grid, &ink, baseline, i, params));
                Ok(Planned { image, skew, plan, timings: Timings::default(), delta })
            })
            .collect::<Result<_>>()?;
        let layout_ms = layout_ms + per_page(t);
        if trace::enabled() {
            let pages: Vec<_> = planned
                .iter()
                .map(|p| {
                    json!({
                        "skew": p.skew,
                        "crops": p.plan.crops.iter().map(|c| json!({ "kind": c.kind.name(), "bbox": [c.bbox.0, c.bbox.1, c.bbox.2, c.bbox.3] })).collect::<Vec<_>>(),
                        // 버린 조각: 안내문(dropped) · 글자 없는 띠(blank). 시연 영상이 계획의 버림 규칙을 그립니다.
                        "dropped": p.plan.dropped.iter().map(|b| [b.0, b.1, b.2, b.3]).collect::<Vec<_>>(),
                        "blank": p.plan.blank.iter().map(|b| [b.0, b.1, b.2, b.3]).collect::<Vec<_>>(),
                        "delta": p.delta.as_ref().map(|d| json!({
                            "master": d.master, "similarity": d.similarity, "margin": d.margin, "changed": d.changed, "blocks": d.blocks,
                            "skipped": d.skipped.len(), "clipped": d.clipped, "fallback": d.fallback, "trimmed": d.trimmed,
                            "skipped_boxes": d.skipped.iter().map(|b| [b.0, b.1, b.2, b.3]).collect::<Vec<_>>(),
                            "changed_boxes": d.changed_boxes.iter().map(|b| [b.0, b.1, b.2, b.3]).collect::<Vec<_>>(),
                        })),
                    })
                })
                .collect();
            trace::record("규칙", "조각 계획", t.elapsed().as_secs_f64() * 1e3, json!({ "pages": pages }));
        }
        Ok(planned.into_iter().map(|p| Planned { timings: Timings { layout_ms, siglip2_ms, ..Timings::default() }, ..p }).collect())
    }

    fn prompt_of(&self, kind: CropKind) -> &'static str {
        match kind {
            CropKind::Table => TABLE_PROMPT,
            CropKind::Form if self.options.forms_as_tables => TABLE_PROMPT,
            _ => TEXT_PROMPT,
        }
    }

    pub fn read(&self, page: &RgbImage) -> Result<PageReading> {
        let mut out = self.read_pages(std::slice::from_ref(page))?;
        out.pop().ok_or_else(|| anyhow!("페이지 결과가 없습니다"))
    }

    /// 페이지들을 읽습니다. 모델을 페이지마다 오가지 않도록 계획을 모두 세운 뒤 조각을 한꺼번에 읽습니다.
    /// 서명 조각은 글자로 읽지 않고 좌표만 계획에 남깁니다.
    pub fn read_pages(&self, pages: &[RgbImage]) -> Result<Vec<PageReading>> {
        let planned = self.plan_pages(pages, None)?;
        self.read_planned(planned)
    }

    /// 마스터와 견주어 바뀐 조각만 읽습니다 (SDS 델타 패치). 표제란 · 서명은 늘 읽고,
    /// 닮은 마스터가 없거나 너무 많이 바뀐 페이지는 [`read_pages`](Self::read_pages) 와 같이 전부 읽습니다.
    pub fn read_pages_delta(&self, pages: &[RgbImage], baseline: &Baseline<'_>, params: &DeltaParams) -> Result<Vec<PageReading>> {
        let planned = self.plan_pages(pages, Some((baseline, params)))?;
        self.read_planned(planned)
    }

    fn read_planned(&self, planned: Vec<Planned>) -> Result<Vec<PageReading>> {
        let pages = planned.len();
        // 심볼은 비전 타워가 올라와 있을 때(gocr 로 넘어가기 전) 찾습니다.
        let t = Instant::now();
        let mut symbols = if self.options.symbols { self.find_symbols(&planned.iter().map(|p| &p.image).collect::<Vec<_>>())? } else { vec![Vec::new(); planned.len()] }.into_iter();
        let symbol_ms = t.elapsed().as_secs_f64() * 1e3 / pages.max(1) as f64;
        let t = Instant::now();
        let crops: Vec<(&RgbImage, &CropPlan)> = planned.iter().flat_map(|p| p.plan.crops.iter().filter(|c| c.kind != CropKind::Sign).map(move |c| (&p.image, c))).collect();
        let task_of = |kind: CropKind| match kind {
            CropKind::Table => OcrTask::Table,
            CropKind::Form if self.options.forms_as_tables => OcrTask::Table,
            _ => OcrTask::Text,
        };
        let inputs: Vec<GocrInput> = crops
            .par_iter()
            .map(|(straight, c)| {
                Ok(GocrInput::new(gocr_prepare_ocr(&cut(straight, c.bbox, c.upscale), GOCR_PATCH, GOCR_MERGE, task_of(c.kind))?, self.prompt_of(c.kind)))
            })
            .collect::<Result<_>>()?;
        let hint = if self.options.lang_hint.is_some() || pages <= 1 {
            self.options.lang_hint
        } else {
            Some(zorogravity_ai::zoro_runtime::trim::Langs::all())
        };
        let mut outputs = self.gocr.recognize_document_with_hint(&inputs, hint)?;
        if self.options.adaptive_retry {
            let retry_idxs: Vec<usize> = outputs
                .iter()
                .zip(&crops)
                .enumerate()
                .filter(|(_, (o, (_, c)))| needs_adaptive_retry(c.kind, o, c.upscale))
                .map(|(i, _)| i)
                .collect();
            if !retry_idxs.is_empty() {
                let retry_inputs: Vec<GocrInput> = retry_idxs
                    .par_iter()
                    .map(|&i| {
                        let (straight, c) = crops[i];
                        let next_scale = (c.upscale * 1.6).min(2.0);
                        Ok(GocrInput::new(
                            gocr_prepare_ocr(&cut(straight, c.bbox, next_scale), GOCR_PATCH, GOCR_MERGE, task_of(c.kind))?,
                            self.prompt_of(c.kind),
                        ))
                    })
                    .collect::<Result<_>>()?;
                let retried = self.gocr.recognize(&retry_inputs)?;
                for (&i, r) in retry_idxs.iter().zip(retried) {
                    if retry_is_better(&outputs[i], &r) {
                        outputs[i] = r;
                    }
                }
            }
        }
        // 다시 읽을 조각은 Zoro-1 비전으로 (비전 단계 한 번 → 텍스트 블록 한 번, 상주 관리자가 gocr 를 먼저 내림)
        let mut by_vlm = vec![false; outputs.len()];
        if let Some((zoro, when)) = &self.vlm {
            let picks: Vec<usize> = outputs.iter().enumerate().filter(|(_, o)| when.wants(o)).map(|(i, _)| i).collect();
            if !picks.is_empty() {
                let tz = Instant::now();
                let images: Vec<RgbImage> = picks.par_iter().map(|&i| cut(crops[i].0, crops[i].1.bbox, crops[i].1.upscale)).collect();
                let read = zoro.read_images(&images, TRANSCRIBE, MAX_TOKENS, zoro_vision::MAX_PIXELS)?;
                for (&i, r) in picks.iter().zip(read) {
                    outputs[i] = vlm_output(r);
                    by_vlm[i] = true;
                }
                trace::record("zoro", "조각 다시 읽기", tz.elapsed().as_secs_f64() * 1e3, json!({ "crops": picks.len() }));
            }
        }
        let mut by_vlm = by_vlm.into_iter();
        let ocr_ms = t.elapsed().as_secs_f64() * 1e3 / pages.max(1) as f64;
        if trace::enabled() {
            let texts: Vec<_> = if trace::with_text() { outputs.iter().map(|o| json!({ "text": o.text, "conf": o.min_confidence })).collect() } else { Vec::new() };
            let detail = json!({
                "crops": outputs.len(),
                "tokens": outputs.iter().map(|o| o.tokens.len()).sum::<usize>(),
                "image_tokens": outputs.iter().map(|o| o.image_tokens).sum::<usize>(),
                "drafts": outputs.iter().map(|o| o.drafts).sum::<usize>(),
                "verifies": outputs.iter().map(|o| o.verifies).sum::<usize>(),
                "texts": texts,
            });
            trace::record("GravityOCR-KO", "결과", 0.0, detail);
        }
        let mut outputs = outputs.into_iter();
        Ok(planned
            .into_iter()
            .map(|Planned { skew, plan, mut timings, delta, .. }| {
                timings.ocr_ms = ocr_ms;
                timings.symbol_ms = if self.options.symbols { symbol_ms } else { 0.0 };
                let crops = plan
                    .crops
                    .iter()
                    .filter(|c| c.kind != CropKind::Sign)
                    .zip(outputs.by_ref())
                    .map(|(c, output)| CropReading { kind: c.kind, bbox: c.bbox, output, by_vlm: by_vlm.next().unwrap_or(false) })
                    .collect();
                PageReading { skew, plan, crops, symbols: symbols.next().unwrap_or_default(), timings, delta }
            })
            .collect())
    }
}

pub use zorogravity_ai::resolve_ocr_dir;

#[cfg(test)]
mod tests {
    use super::*;
    use image::Rgb;

    #[test]
    fn cutting_keeps_the_box_and_enlarges_on_request() {
        let mut img = RgbImage::from_pixel(100, 80, Rgb([255, 255, 255]));
        img.put_pixel(20, 10, Rgb([0, 0, 0]));
        let piece = cut(&img, (20, 10, 60, 30), 1.0);
        assert_eq!(piece.dimensions(), (40, 20));
        assert_eq!(piece.get_pixel(0, 0), &Rgb([0, 0, 0]));
        assert_eq!(cut(&img, (20, 10, 60, 30), 2.5).dimensions(), (100, 50));
    }

    #[test]
    fn grayscale_matches_the_usual_weights() {
        let img = RgbImage::from_pixel(1, 1, Rgb([255, 0, 0]));
        let v = gray_of(&img).get_pixel(0, 0)[0];
        assert!((75..=78).contains(&v), "{v}");
    }

    #[test]
    fn adaptive_retry_triggers_and_selects_clean_improvement() {
        let dummy = OcrOutput {
            text: "abc".into(),
            tokens: vec![1, 2, 3],
            mean_confidence: 0.70,
            min_confidence: 0.40,
            char_confidence: vec![0.7; 3],
            alt_pieces: Vec::new(),
            truncated: false,
            halted: false,
            drafts: 1,
            verifies: 1,
            early_exit: false,
            image_tokens: 16,
            vision_ms: 1.0,
            prefill_ms: 1.0,
            decode_ms: 1.0,
        };
        assert!(needs_adaptive_retry(CropKind::Form, &dummy, 1.0));
        assert!(!needs_adaptive_retry(CropKind::Form, &dummy, 1.6));
        assert!(!needs_adaptive_retry(CropKind::Sign, &dummy, 1.0));

        let better = OcrOutput { mean_confidence: 0.85, min_confidence: 0.65, ..dummy.clone() };
        assert!(retry_is_better(&dummy, &better));

        let empty_retry = OcrOutput { text: "  ".into(), mean_confidence: 0.99, ..dummy.clone() };
        assert!(!retry_is_better(&dummy, &empty_retry));

        let halted_orig = OcrOutput { halted: true, text: "x".into(), mean_confidence: 0.95, ..dummy.clone() };
        let clean_retry = OcrOutput { halted: false, text: "x".into(), mean_confidence: 0.80, ..dummy };
        assert!(retry_is_better(&halted_orig, &clean_retry));
    }
}
