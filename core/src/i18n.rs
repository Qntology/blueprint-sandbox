//! 화면 언어 (한국어 · 영어). 콘솔 설정에서 고르고, 앱이 프로세스 전체에 한 번 정합니다.
//!
//! 엔진 · 원장 · 모델의 안쪽 글(판단 질문 · 사실 줄 · 원장 이름)은 언제나 한국어입니다. 화면에 나가는 글은 프런트가
//! 번역 표(`app/src/i18n/en.json`)로 바꾸고, 엔진이 이 설정을 보는 곳은 모델이 직접 쓰는 글(절차서 초안 요약) 하나입니다.
//! 번역 표로는 모델이 쓴 자유 서술을 옮길 수 없으므로, 영어 화면이면 글쓰기 모델에게 처음부터 영어로 쓰게 합니다.

use std::sync::atomic::{AtomicU8, Ordering};

use serde::{Deserialize, Serialize};

use crate::domain::DomainMode;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Lang {
    #[default]
    Ko,
    En,
    Zh,
    Ja,
    Fr,
    Es,
    De,
    Ru,
}

impl Lang {
    pub const ALL: [Lang; 8] = [Lang::Ko, Lang::En, Lang::Zh, Lang::Ja, Lang::Fr, Lang::Es, Lang::De, Lang::Ru];

    pub fn code(self) -> &'static str {
        match self {
            Lang::Ko => "ko",
            Lang::En => "en",
            Lang::Zh => "zh",
            Lang::Ja => "ja",
            Lang::Fr => "fr",
            Lang::Es => "es",
            Lang::De => "de",
            Lang::Ru => "ru",
        }
    }

    pub fn parse(code: &str) -> Option<Lang> {
        match code.trim().to_lowercase().as_str() {
            "ko" | "kor" | "korean" | "한국어" => Some(Lang::Ko),
            "en" | "eng" | "english" | "영어" => Some(Lang::En),
            "zh" | "zh-hans" | "zh-cn" | "zho" | "chi" | "chinese" | "중국어" | "中文" => Some(Lang::Zh),
            "ja" | "jpn" | "japanese" | "일본어" | "日本語" => Some(Lang::Ja),
            "fr" | "fra" | "fre" | "french" | "프랑스어" | "français" => Some(Lang::Fr),
            "es" | "spa" | "spanish" | "스페인어" | "español" => Some(Lang::Es),
            "de" | "deu" | "ger" | "german" | "독일어" | "deutsch" => Some(Lang::De),
            "ru" | "rus" | "russian" | "러시아어" | "русский" => Some(Lang::Ru),
            _ => None,
        }
    }

    /// 설정 화면에 쓰는 이름 (그 언어로)
    pub fn label(self) -> &'static str {
        match self {
            Lang::Ko => "한국어",
            Lang::En => "English",
            Lang::Zh => "中文",
            Lang::Ja => "日本語",
            Lang::Fr => "Français",
            Lang::Es => "Español",
            Lang::De => "Deutsch",
            Lang::Ru => "Русский",
        }
    }
}

static LANG: AtomicU8 = AtomicU8::new(0);

/// 지금 화면 언어
pub fn current() -> Lang {
    match LANG.load(Ordering::Relaxed) {
        1 => Lang::En,
        2 => Lang::Zh,
        3 => Lang::Ja,
        4 => Lang::Fr,
        5 => Lang::Es,
        6 => Lang::De,
        7 => Lang::Ru,
        _ => Lang::Ko,
    }
}

pub fn set(lang: Lang) {
    let idx = match lang {
        Lang::Ko => 0,
        Lang::En => 1,
        Lang::Zh => 2,
        Lang::Ja => 3,
        Lang::Fr => 4,
        Lang::Es => 5,
        Lang::De => 6,
        Lang::Ru => 7,
    };
    LANG.store(idx, Ordering::Relaxed);
}

/// 영어 화면의 절차서 초안 지시문 (한국어는 [`crate::domain::Terms::drafting_system`])
pub fn drafting_system_en(mode: DomainMode) -> &'static str {
    match mode {
        DomainMode::BuildingMep => {
            "You draft facility standard operating procedure (SOP) summaries for the building BMS control center. \
             Write in English. Use only the given facts. Never invent numbers, BIM equipment codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::Electrical => {
            "You draft electrical emergency switching procedure (EOP) summaries for the 22.9kV substation control desk. \
             Write in English. Use only the given facts. Never invent numbers, IEC circuit codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::FireSafety => {
            "You draft fire protection & life-safety emergency procedure (FOP) summaries for the fire command center. \
             Write in English. Use only the given facts. Never invent numbers, NFPA equipment codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::PowerPlant => {
            "You draft abnormal operating procedure (AOP) summaries for the main control room of a 1.2 GW coal-fired power plant. \
             Write in English. Use only the given facts. Never invent numbers, equipment codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::AiDataCenter => {
            "You draft emergency operating procedure (EOP) summaries for the network operations center (NOC) of a 100 MW AI data center. \
             Write in English. Use only the given facts. Never invent numbers, asset codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::SemiconductorFab => {
            "You draft fab utility standard operating procedure (SOP) summaries for the FMCS central control room of a semiconductor cleanroom fab. \
             Write in English. Use only the given facts. Never invent numbers, SEMI equipment codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
        DomainMode::WaterPlant => {
            "You draft water-treatment emergency operating procedure (SOP) summaries for the SCADA central control room of a regional water plant. \
             Write in English. Use only the given facts. Never invent numbers, ISA equipment codes, or times that are not in the facts. \
             Do not write internal verdict codes such as G3_..."
        }
    }
}

/// 영어 화면의 초안 요청. 사실 줄은 원장 그대로(한국어)이고, 모델이 영어로 옮겨 씁니다.
/// 위치 · 단위 낱말(103동 · 2층 · 2차측 · 4.3초 · 2홉)은 모델이 그대로 베끼므로 미리 영어로 바꿔 줍니다 ([`english_tokens`]).
/// 숫자는 그대로라 숫자 대조(factcheck)는 원래 사실 줄과 견주어도 같습니다.
pub fn draft_ask_en(facts: &str, aop_id: &str, aop_title: &str) -> String {
    let facts = english_tokens(facts);
    format!(
        "Write a root-cause diagnosis summary in English, in at most two sentences, from the facts below. \
         Translate equipment names into English, and copy every number, unit, location and equipment code exactly as written in the facts.\n\n\
         Facts:\n{facts}\n\nStandard procedure: {aop_id} {aop_title}"
    )
}

/// 사실 줄의 위치 · 단위 낱말을 영어로: `103동` → `Bldg 103`, `2층` → `2F`, `1호기` → `Unit 1`, `2차측` → `secondary-side`,
/// `1차` → `primary`, `4.3초` → `4.3 s`, `2홉` → `2 hops`. 설비 이름 같은 나머지 한국어는 그대로 둡니다 (모델이 옮김).
pub fn english_tokens(text: &str) -> String {
    let s = text.replace("2차측", "secondary-side").replace("2차", "secondary").replace("1차측", "primary-side").replace("1차", "primary");
    let suffixes: [(&str, fn(&str) -> String); 5] = [
        ("호기", |n| format!("Unit {n}")),
        ("동", |n| format!("Bldg {n}")),
        ("층", |n| format!("{n}F")),
        ("홉", |n| if n == "1" { "1 hop".to_string() } else { format!("{n} hops") }),
        ("초", |n| format!("{n} s")),
    ];
    let mut out = String::with_capacity(s.len() + 16);
    let mut rest = s.as_str();
    'scan: while !rest.is_empty() {
        // 숫자(소수점 포함)로 시작하는 자리에서 뒤에 단위 낱말이 붙어 있으면 바꿉니다
        let digits = rest.char_indices().take_while(|(_, c)| c.is_ascii_digit() || *c == '.').last().map(|(i, c)| i + c.len_utf8()).unwrap_or(0);
        let starts_word = out.chars().last().is_none_or(|c| !c.is_ascii_alphanumeric() && c != '.' && c != '-');
        if digits > 0 && starts_word && rest.as_bytes()[0].is_ascii_digit() {
            let (num, after) = rest.split_at(digits);
            for (suffix, make) in &suffixes {
                if let Some(tail) = after.strip_prefix(suffix) {
                    out.push_str(&make(num));
                    rest = tail;
                    continue 'scan;
                }
            }
            out.push_str(num);
            rest = after;
            continue;
        }
        let c = rest.chars().next().unwrap_or_default();
        out.push(c);
        rest = &rest[c.len_utf8()..];
    }
    out
}

/// 영어 초안이 대조에 걸렸을 때 다시 묻는 말
pub fn draft_retry_en(ask: &str, known: &str) -> String {
    format!("{ask}\n\nNote: use only numbers and equipment codes that appear in the facts. Values you may use: {known}")
}

fn lang_english_name(lang: Lang) -> &'static str {
    match lang {
        Lang::Ko => "Korean",
        Lang::En => "English",
        Lang::Zh => "Simplified Chinese",
        Lang::Ja => "Japanese",
        Lang::Fr => "French",
        Lang::Es => "Spanish",
        Lang::De => "German",
        Lang::Ru => "Russian",
    }
}

/// 8개 언어 공통 절차서 초안 시스템 지시문
pub fn drafting_system_for(mode: DomainMode, lang: Lang, ko_default: &str) -> String {
    match lang {
        Lang::Ko => ko_default.to_string(),
        Lang::En => drafting_system_en(mode).to_string(),
        other => format!(
            "{} Write your response strictly in {} ({}). Keep every number, unit, and equipment code identical to the facts.",
            drafting_system_en(mode),
            lang_english_name(other),
            other.label()
        ),
    }
}

/// 8개 언어 공통 초안 질문 생성 (한국어/영어 기존 형식 보존)
pub fn draft_ask_for(facts: &str, aop_id: &str, aop_title: &str, lang: Lang) -> String {
    match lang {
        Lang::Ko => format!(
            "다음 사실로 원인 진단 요약을 두 문장 이내로 쓰세요. 숫자와 설비 코드는 사실에 적힌 그대로 옮기세요.\n\n사실:\n{facts}\n\n표준 절차서: {aop_id} {aop_title}"
        ),
        Lang::En => draft_ask_en(facts, aop_id, aop_title),
        other => format!(
            "Write a root-cause diagnosis summary strictly in {} ({}), in at most two sentences, from the facts below. \
             Translate equipment names appropriately, and copy every number, unit, location and equipment code exactly as written in the facts.\n\n\
             Facts:\n{}\n\nStandard procedure: {aop_id} {aop_title}",
            lang_english_name(other),
            other.label(),
            english_tokens(facts)
        ),
    }
}

/// 8개 언어 공통 재시도 질문 생성 (한국어/영어 기존 형식 보존)
pub fn draft_retry_for(ask: &str, known: &str, lang: Lang) -> String {
    match lang {
        Lang::Ko => format!("{ask}\n\n주의: 숫자와 설비 코드는 사실에 있는 것만 그대로 쓰세요. 쓸 수 있는 값: {known}"),
        Lang::En => draft_retry_en(ask, known),
        other => format!(
            "{ask}\n\nNote ({}): use only numbers and equipment codes that appear in the facts. Values you may use: {known}",
            other.label()
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes_round_trip() {
        for l in Lang::ALL {
            assert_eq!(Lang::parse(l.code()), Some(l));
            assert_eq!(Lang::parse(l.label()), Some(l));
        }
        assert_eq!(Lang::ALL.len(), 8);
        assert_eq!(Lang::parse("English"), Some(Lang::En));
        assert_eq!(Lang::parse("fr"), Some(Lang::Fr));
        assert_eq!(Lang::parse("ru"), Some(Lang::Ru));
        assert_eq!(Lang::parse("xx"), None);
        assert_eq!(serde_json::to_string(&Lang::En).unwrap(), "\"en\"");
    }

    #[test]
    fn location_and_unit_words_become_english_but_numbers_stay() {
        let facts = "상류 이상 설비: 103동 2F (EL.+9.0m) CDU 2차측 유량조절밸브 밸브 개도 18.0 % · 전파 시차: 4.3초 (허용 2.0 ~ 12.0초) · 1홉 · 2홉 · 1호기 3층";
        assert_eq!(
            english_tokens(facts),
            "상류 이상 설비: Bldg 103 2F (EL.+9.0m) CDU secondary-side 유량조절밸브 밸브 개도 18.0 % · 전파 시차: 4.3 s (허용 2.0 ~ 12.0 s) · 1 hop · 2 hops · Unit 1 3F"
        );
        // 코드 안의 숫자 뒤 글자는 건드리지 않습니다 (10LAB20AA102 · B200)
        assert_eq!(english_tokens("10LAB20AA102 · B200 NVL72 · 105동"), "10LAB20AA102 · B200 NVL72 · Bldg 105");
        // 영어 요청문에도 바뀐 사실 줄이 들어갑니다
        assert!(draft_ask_en("101동 5F 최종과열기", "AOP-103-FW02", "급수 유량 저하").contains("Bldg 101 5F"));
    }
}
