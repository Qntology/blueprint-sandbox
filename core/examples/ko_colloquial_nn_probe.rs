//! 7개 전체 산업 도메인 N:N 한국어 구어체 · 다중 턴 · 음성 브리핑 · 공식 AOP 보고서 격리 검증.
//!
//!   cargo run -p blueprint-core --release --no-default-features --features rocm --example ko_colloquial_nn_probe -j 1
//!
//! 각 도메인(`DomainMode::ALL`, 7개)마다 4개 레이어를 실제 병합된 `zoro-pyramid.gguf` 로 검증합니다:
//!   - Layer 6A (Zero-Hint): 중립 지시(`"한국어로 답변하세요."`)만으로 구어체(`해요체`) 응답 생성
//!   - Layer 6B (`write_colloquial`): 무전/음성 브리핑 API 의 구어체·비마크다운 응답
//!   - Layer 6C (Multi-Turn): 후속 질문에서 말투 유지 및 반복/반말 미발생 확인
//!   - Layer 6D (Formal Isolation): `drafting::draft_aop_in` + `factcheck` 로 공식 절차서 숫자·코드 무결성 및 구어체 미누출 검증

use std::collections::HashMap;
use std::path::PathBuf;
use std::time::Instant;

use anyhow::{bail, Context, Result};
use serde_json::json;

use blueprint_core::ai::accel;
use blueprint_core::ai::runtime;
use blueprint_core::domain::DomainMode;
use blueprint_core::drafting::draft_aop_in;
use blueprint_core::i18n::Lang;
use blueprint_core::lattice::Lattice;
use blueprint_core::scenario::ScenarioSet;

const COLLOQ_ENDINGS: [&str; 35] = [
    "해요", "에요", "예요", "거든요", "잖아요", "네요", "거예요", "드려요",
    "드릴게요", "줄게요", "볼게요", "갈게요", "할게요", "돼요", "되어요",
    "있어요", "없어요", "같아요", "보여요", "좋아요", "좋겠어요", "주시겠어요",
    "괜찮아요", "편이에요", "거죠", "아요", "어요", "여요", "워요", "세요",
    "볼까요", "할까요", "인가요", "나요?", "가요?",
];

const FORMAL_ENDINGS: [&str; 4] = ["습니다", "입니다", "됩니다", "바랍니다"];

const SENTENCE_BANMAL: [&str; 12] = [
    "잖아.", "잖아!", "거든.", "거든!", "거야.", "거야!",
    "겠어.", "겠어!", "했어.", "해봐.", "해봐!", "좋겠어.",
];

fn count_matches(text: &str, patterns: &[&str]) -> usize {
    patterns.iter().map(|p| text.matches(p).count()).sum()
}

fn has_colloquial_ending(text: &str) -> bool {
    count_matches(text, &COLLOQ_ENDINGS) > 0
}

fn has_sentence_banmal(text: &str) -> bool {
    SENTENCE_BANMAL.iter().any(|p| text.contains(p))
}

fn has_repetition_loop(text: &str) -> bool {
    let mut line_counts: HashMap<String, usize> = HashMap::new();
    for raw in text.lines() {
        let s = raw.trim();
        if s.chars().count() >= 14 {
            let entry = line_counts.entry(s.to_string()).or_insert(0);
            *entry += 1;
            if *entry >= 3 {
                return true;
            }
        }
    }
    let clauses: Vec<String> = text
        .split(['.', '!', '?', '\n'])
        .map(str::trim)
        .filter(|s| s.chars().count() >= 18)
        .map(ToString::to_string)
        .collect();
    for w in clauses.windows(2) {
        if w[0] == w[1] {
            return true;
        }
    }
    false
}

fn has_markdown_clutter(text: &str) -> bool {
    text.contains("**")
        || text.lines().any(|l| {
            let t = l.trim_start();
            t.starts_with('#') || t.starts_with("- ") || t.starts_with("* ")
        })
}

fn main() -> Result<()> {
    let t_start = Instant::now();
    let rt = runtime::open().context("blueprint AI 런타임 열기 실패")?;
    println!("[엔진] {} · Zoro-1 7개 도메인 N:N 다층 검증 시작", rt.backend);

    let mut rows = Vec::new();
    let mut col6a_ok = 0usize;
    let mut col6b_ok = 0usize;
    let mut col6c_ok = 0usize;
    let mut formal6d_safety_verified = 0usize;
    let mut formal6d_by_model = 0usize;
    let mut formal6d_colloq_leak = 0usize;
    let mut banmal_hits = 0usize;
    let mut loop_hits = 0usize;
    let mut voice_md_hits = 0usize;

    for (idx, mode) in DomainMode::ALL.iter().copied().enumerate() {
        let db = Lattice::embedded_for(mode)?;
        let set = ScenarioSet::embedded_for(mode)?;
        let terms = db.terms();

        let scen = set
            .scenarios
            .first()
            .with_context(|| format!("{} 시나리오가 비었습니다", mode.key()))?;
        let alarm_tag = scen.alarm.as_ref().map(|a| a.tag.as_str());
        let alarm_sensor = alarm_tag.and_then(|t| db.sensor(t)).or_else(|| db.sensors().first());
        let aux_sensor = db
            .sensors()
            .iter()
            .find(|s| Some(s.tag.as_str()) != alarm_tag)
            .or(alarm_sensor);
        let aop = alarm_tag
            .and_then(|t| db.aop_for(&[t]))
            .or_else(|| db.aops().first())
            .with_context(|| format!("{} AOP 가 없습니다", mode.key()))?;

        let (eq_code, eq_name, tag_label, val_str, unit_str, lim_str) = if let Some(s) = alarm_sensor {
            let val = scen.alarm.as_ref().map(|a| a.value).unwrap_or(s.alarm_high.unwrap_or(s.normal));
            let lim = s.alarm_high.or(s.alarm_low).unwrap_or(s.normal);
            let name = db.equipment(&s.kks).map(|e| e.name.clone()).unwrap_or_else(|| s.kks.clone());
            (
                s.kks.clone(),
                name,
                s.label.clone(),
                format!("{val:.2}"),
                s.unit.clone(),
                format!("{lim:.2}"),
            )
        } else {
            let eq = db.equipment_all().first().context("설비 없음")?;
            (eq.kks.clone(), eq.name.clone(), "운전 변수".into(), "1.0".into(), "".into(), "1.0".into())
        };

        // Layer 6A: Zero-Hint Neutral System Prompt
        let q_6a = format!(
            "{}({}) 현장에서 {eq_name}({eq_code})의 {tag_label} 값이 기준 {lim_str}{unit_str} 대비 {val_str}{unit_str}로 관측됐어요. 처음 교대한 작업자에게 왜 확인이 필요한지 알기 쉽게 설명해 주세요.",
            mode.label(),
            terms.control_room
        );
        let r_6a = rt.writer.0.write("한국어로 답변하세요.", &q_6a, 140)?;

        // Layer 6B: Voice / Operator Briefing (`write_colloquial`)
        let q_6b = format!(
            "현장 순시 작업자에게 무전으로 바로 읽어줄 짧은 안내 3문장만 말해 주세요. 설비 {eq_code}({eq_name}) {tag_label} {val_str}{unit_str}, 기준 {lim_str}{unit_str}. 마크다운 기호 없이 말로 바로 읽을 수 있게 답하세요."
        );
        let r_6b = rt.writer.0.write_colloquial(&q_6b, 140)?;

        // Layer 6C: Multi-Turn Follow-up
        let q_6c = format!(
            "이전 질문: {q_6a}\n이전 답변: {}\n후속 질문: 그럼 현장에서 밸브나 계측기를 볼 때 가장 먼저 실수하기 쉬운 포인트 한 가지만 더 짚어 주세요.",
            r_6a.text.trim()
        );
        let r_6c = rt.writer.0.write("한국어로 답변하세요.", &q_6c, 140)?;

        // Layer 6D: Formal AOP Drafting + factcheck Isolation
        let mut facts = vec![format!("경보: {eq_code} {eq_name} {tag_label} {val_str} {unit_str} (기준 {lim_str} {unit_str})")];
        if let Some(aux) = aux_sensor {
            facts.push(format!(
                "보조 계측: {} {} {} {:.2} {}",
                aux.kks, aux.label, terms.code, aux.normal, aux.unit
            ));
        }
        let template = format!("{eq_code} {tag_label} {val_str} {unit_str} (기준 {lim_str} {unit_str}) 관측.");
        let draft = draft_aop_in(
            Lang::Ko,
            Some(&rt.writer),
            &terms.drafting_system(),
            aop,
            &facts,
            &template,
        );

        let a_colloq = has_colloquial_ending(&r_6a.text);
        let b_colloq = has_colloquial_ending(&r_6b.text);
        let c_colloq = has_colloquial_ending(&r_6c.text);
        let d_leak = has_colloquial_ending(&draft.summary);
        let b_md = has_markdown_clutter(&r_6b.text);

        let any_banmal = has_sentence_banmal(&r_6a.text)
            || has_sentence_banmal(&r_6b.text)
            || has_sentence_banmal(&r_6c.text)
            || has_sentence_banmal(&draft.summary);
        let any_loop = has_repetition_loop(&r_6a.text)
            || has_repetition_loop(&r_6b.text)
            || has_repetition_loop(&r_6c.text)
            || has_repetition_loop(&draft.summary);

        col6a_ok += a_colloq as usize;
        col6b_ok += b_colloq as usize;
        col6c_ok += c_colloq as usize;
        formal6d_safety_verified += draft.verified as usize;
        formal6d_by_model += (draft.by_model && draft.verified && draft.problems.is_empty()) as usize;
        formal6d_colloq_leak += d_leak as usize;
        banmal_hits += any_banmal as usize;
        loop_hits += any_loop as usize;
        voice_md_hits += b_md as usize;

        println!("\n=== [{}/7] {} ({}) · {eq_code} ===", idx + 1, mode.label(), mode.key());
        println!("[6A Zero-Hint] (colloq={a_colloq}, formal={})\n{}", count_matches(&r_6a.text, &FORMAL_ENDINGS), r_6a.text.trim());
        println!("[6B Voice write_colloquial] (colloq={b_colloq}, md_clutter={b_md})\n{}", r_6b.text.trim());
        println!("[6C Multi-Turn] (colloq={c_colloq})\n{}", r_6c.text.trim());
        println!(
            "[6D Formal AOP {}] by_model={} verified={} colloq_leak={d_leak} problems={:?}\n{}",
            aop.id, draft.by_model, draft.verified, draft.problems, draft.summary.trim()
        );

        rows.push(json!({
            "domain": mode.key(),
            "label": mode.label(),
            "equipment": eq_code,
            "layer6a": { "text": r_6a.text, "colloq": a_colloq, "formal_count": count_matches(&r_6a.text, &FORMAL_ENDINGS), "tokens": r_6a.tokens },
            "layer6b": { "text": r_6b.text, "colloq": b_colloq, "md_clutter": b_md, "tokens": r_6b.tokens },
            "layer6c": { "text": r_6c.text, "colloq": c_colloq, "formal_count": count_matches(&r_6c.text, &FORMAL_ENDINGS), "tokens": r_6c.tokens },
            "layer6d": { "aop_id": aop.id, "by_model": draft.by_model, "verified": draft.verified, "problems": draft.problems, "colloq_leak": d_leak, "summary": draft.summary },
            "any_banmal": any_banmal,
            "any_loop": any_loop,
        }));
    }

    let summary = json!({
        "backend": rt.backend,
        "domains": rows.len(),
        "layer6a_colloq": col6a_ok,
        "layer6b_colloq": col6b_ok,
        "layer6c_colloq": col6c_ok,
        "layer6b_md_clutter": voice_md_hits,
        "layer6d_safety_verified": formal6d_safety_verified,
        "layer6d_by_model": formal6d_by_model,
        "layer6d_colloq_leak": formal6d_colloq_leak,
        "banmal_hits": banmal_hits,
        "loop_hits": loop_hits,
        "elapsed_s": t_start.elapsed().as_secs_f64(),
        "details": rows,
    });
    let out_path = PathBuf::from("out/ko_colloquial_nn_probe.json");
    if let Some(parent) = out_path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(&out_path, serde_json::to_string_pretty(&summary)?)?;
    println!(
        "\n[요약] domains=7/7 · 6A_colloq={col6a_ok}/7 · 6B_colloq={col6b_ok}/7 (md={voice_md_hits}) · 6C_colloq={col6c_ok}/7 · 6D_safety={formal6d_safety_verified}/7 (by_model={formal6d_by_model}/7, leak={formal6d_colloq_leak}) · banmal={banmal_hits} · loops={loop_hits} · {:.1}s",
        t_start.elapsed().as_secs_f64()
    );

    if formal6d_safety_verified < 7
        || formal6d_by_model < 6
        || formal6d_colloq_leak > 0
        || banmal_hits > 0
        || loop_hits > 0
        || voice_md_hits > 0
        || col6b_ok < 7
    {
        accel::finish_process(&rt.device, 1);
        bail!(
            "7개 도메인 N:N 구어체/격리 게이트 미달: 6D_safety={formal6d_safety_verified}/7 6D_by_model={formal6d_by_model}/7 leak={formal6d_colloq_leak} banmal={banmal_hits} loops={loop_hits} md={voice_md_hits} 6B={col6b_ok}/7"
        );
    }
    accel::finish_process(&rt.device, 0);
    Ok(())
}
