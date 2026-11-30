"""합성 P&ID 마스터 도면 · Red-line 수기 수정 도면 · 현장 계기 점검표 생성기 (발전소 · AI 데이터센터).

    python scripts/gen_pid_drawings.py [마스터 폴더] [현장 스캔 폴더] [시드]
    python scripts/gen_pid_drawings.py --domain aidc [마스터 폴더] [현장 스캔 폴더] [시드]
                                                 AI 데이터센터 MEP · SLD 마스터 5장, D1 점검표 · D3/D3F Red-line, MEP-100-ALL-A0
    python scripts/gen_pid_drawings.py --symbols     심볼 표본(학습 · 시험)과 명판 훼손 도면만 out/symbols 에
    python scripts/gen_pid_drawings.py --a0-dpi 300  같은 A0 종합도를 2 배 해상도로 다시 그려 out/a0/PID-100-ALL-A0@300dpi.png 에
    python scripts/gen_pid_drawings.py --a0-delta    A0 델타 실측용: 다시 스캔한 A0(바뀐 곳 없음)와 PID-103-LAB 칸에 Red-line 을 그린 A0 (out/a0)
    python scripts/gen_pid_drawings.py --lang en [--domain aidc]
                                                 영어 화면용 마스터 도면만 core/fixtures/drawings/en 에 (같은 배치 · 같은 좌표, 글만 영어)

기본값은 core/fixtures/drawings (마스터 도면, 저장소에 들어갑니다) 와 out/field (현장 스캔, 저장소 밖) 입니다.
설비 상자의 위치는 시드 대장(core/fixtures/synthetic_db.json)의 `bbox`(정규화 좌표)를 그대로 씁니다. 그래서 대장이 곧 정답 좌표입니다.

출력
  <마스터>/PID-10x-XXX.png · .json   마스터 도면과 정답 영역 (스캔 잡음 없음, 앱의 도면 뷰가 씁니다)
  <현장>/P3_redline.png · .json        Red-line: PID-103-LAB 에 붉은 펜으로 MOC 번호 · 새 경보 한계 · 서명
  <현장>/P3F_redline.png · .json       같은 Red-line 의 위조 수치 (35.0 MPa)
  <현장>/P3_redline_clean.png 등        스캔 잡음 · 기울기 없는 Red-line (델타 판독 실측의 정답: 마스터와의 차이가 곧 바뀐 곳)
  <현장>/P1_gauge.png · .json          현장 계기 점검표 (102동 주증기 압력 26.0 MPa, 손글씨)

정답 영역의 kind 는 zoro-gravity 의 합성 서식과 같은 이름을 씁니다.
  title  표제란, value  읽어야 하는 값(설비 상자 · 도면 간 연결 · 수기 기입), table  운전 기준치 일람표,
  label  배관 이름처럼 값 옆의 고정 인쇄, guide  고정 범례(읽지 않아도 됨), sign  서명 · 직인
손글씨 글꼴이 없어서 붓 글꼴(궁서)을 글자마다 흔들어 찍습니다. 실제 사람 · 설비가 아닙니다.
"""

import json
import math
import os
import random
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, "core", "fixtures", "synthetic_db.json")
AIDC_SEED = os.path.join(ROOT, "core", "fixtures", "aidc_db.json")
BME_SEED = os.path.join(ROOT, "core", "fixtures", "building_mep_db.json")
ELC_SEED = os.path.join(ROOT, "core", "fixtures", "electrical_db.json")
FPD_SEED = os.path.join(ROOT, "core", "fixtures", "fire_safety_db.json")
SEM_SEED = os.path.join(ROOT, "core", "fixtures", "semiconductor_fab_db.json")
WTP_SEED = os.path.join(ROOT, "core", "fixtures", "water_plant_db.json")

FONT_DIR = r"C:\Windows\Fonts" if os.name == "nt" else "/usr/share/fonts"
GOTHIC = os.path.join(FONT_DIR, "malgun.ttf")
BOLD = os.path.join(FONT_DIR, "malgunbd.ttf")
SERIF = os.path.join(FONT_DIR, "batang.ttc")
GULIM = os.path.join(FONT_DIR, "gulim.ttc")

DW, DH = 2000, 1400  # 도면 (가로)
PW, PH = 1240, 1754  # 점검표 (A4 세로 150 DPI)
INK = (20, 20, 25)
BLUE = (25, 35, 120)
RED = (205, 25, 25)
GRAY = (130, 130, 135)
SHADE = (236, 238, 241)

TITLE_BOX = (0.030, 0.020, 0.970, 0.095)
TABLE_BOX = (0.035, 0.665, 0.660, 0.870)
GUIDE_BOX = (0.035, 0.895, 0.660, 0.975)
SIGN_BOX = (0.720, 0.860, 0.970, 0.975)

# 설비 상자 격자 (synthetic_db.json 의 bbox 와 같은 값). 배관은 상자를 가로지르지 않고 상자 사이 통로로만 지나갑니다.
COL_X = [0.140, 0.325, 0.510, 0.695]
COL_W = 0.165
ROW_Y = [0.130, 0.310, 0.490]
ROW_H = 0.125
OPC_IN_X1 = 0.118  # 왼쪽 인입 점프 상자의 오른쪽 끝
OPC_OUT_X0 = 0.882  # 오른쪽 점프 상자의 왼쪽 끝
# 열 통로 j 는 j 번째 열의 왼쪽 (j = 4 는 마지막 열의 오른쪽, 점프 상자 앞). 폭 0.02 (40 px)
COL_GUTTER = [(OPC_IN_X1 + COL_X[0]) / 2] + [(COL_X[j - 1] + COL_W + COL_X[j]) / 2 for j in range(1, 4)] + [(COL_X[3] + COL_W + OPC_OUT_X0) / 2]
# 행 통로 i 는 i 번째 행의 위 (i = 3 은 마지막 행의 아래, 일람표 앞). 높이 0.035 ~ 0.055
ROW_GUTTER = [(TITLE_BOX[3] + ROW_Y[0]) / 2] + [(ROW_Y[i - 1] + ROW_H + ROW_Y[i]) / 2 for i in range(1, 3)] + [(ROW_Y[2] + ROW_H + TABLE_BOX[1]) / 2]
LANE_X = 7 / DW  # 같은 열 통로를 지나는 선끼리 띄우는 간격
LANE_Y = 10 / DH

MEDIUM_STYLE = {
    "power": ("dash", 2),
    "gas": ("dashdot", 3),
    "draft": ("dashdot", 3),
    "oil": ("dot", 3),
    "shaft": ("solid", 2),
    # AI 데이터센터: 냉각수 · 냉수는 실선, 공조 냉기는 일점쇄선, 광 네트워크는 짧은 점선
    "airflow": ("dashdot", 3),
    "network": ("dot", 2),
    # 소방 · 전기 · 건축 MEP
    "fire_water": ("solid", 3),
    "hot_water": ("solid", 3),
    "signal": ("dot", 2),
    "smoke": ("dashdot", 3),
}

GUIDE_LINES = [
    "1. 모든 설비 식별 코드는 KKS 표준 규격을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
    "2. 실선은 급수 · 증기, 점선은 전력, 일점쇄선은 연소가스 · 통풍, 짧은 점선은 윤활유 계통을 나타낸다.",
    "3. 이 도면은 합성 시험용이며 실제 발전소 설비와 관계가 없다. 무단 복제를 금한다.",
]

# 도메인마다 다른 글 (발전소 값은 처음 만든 도면과 같아야 합니다: 바꾸면 마스터 · Red-line 그림이 바뀌어 판독 실측을 다시 해야 합니다)
DOMAINS = {
    "plant": {
        "seed": SEED,
        "scenarios": "plant_scenarios.json",
        "guide": GUIDE_LINES,
        "code_head": "KKS",
        "trip_head": "트립한계",
        "card_code": "설비 KKS",
        "card_sub": "제1발전소 1호기 · 현장 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 현장 단말로 주제어실에 전송한다.",
            "2. 현장 실측치는 아날로그 게이지 바늘이 가리키는 값을 그대로 적는다.",
            "3. 정비 작업이 있으면 안전작업허가서(PTW)와 잠금표지(LOTO)를 확인한다.",
        ],
        "card_memo": ["아날로그 게이지 정상", "전송기 표시와 다름"],
        "a0_note": "마스터 계통도 5장을 한 장에 모은 종합도입니다. 각 칸의 표제란은 원 도면의 것입니다.",
        "en": {
            "guide": [
                "1. All equipment codes follow the KKS standard. The letter after C in a sensor tag is the measured quantity.",
                "2. Solid: feedwater · steam, dashed: power, dash-dot: flue gas · draft, short dots: lube oil.",
                "3. Synthetic test drawing, unrelated to any real power plant equipment. Do not copy.",
            ],
            "code_head": "KKS",
            "trip_head": "Trip limit",
        },
    },
    "aidc": {
        "seed": AIDC_SEED,
        "scenarios": "aidc_scenarios.json",
        "guide": [
            "1. 모든 자산 코드는 DCIM 12자리 규격을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 실선은 냉각수 · 냉수, 점선은 전력, 일점쇄선은 공조 냉기, 짧은 점선은 광 네트워크를 나타낸다.",
            "3. 이 도면은 합성 시험용이며 실제 데이터센터 설비와 관계가 없다. 무단 복제를 금한다.",
        ],
        "code_head": "자산",
        "trip_head": "셧다운한계",
        "card_code": "자산 코드",
        "card_sub": "AI 데이터센터 A캠퍼스 센터A · 현장 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 현장 단말로 NOC 관제실에 전송한다.",
            "2. 현장 실측치는 매니폴드 아날로그 압력계 바늘이 가리키는 값을 그대로 적는다.",
            "3. 정비 작업이 있으면 작업 절차서(MOP)와 수냉 밸브 잠금표지(LoTo)를 확인한다.",
        ],
        "card_memo": ["아날로그 압력계 정상", "BMC 표시와 다름"],
        "a0_note": "MEP · SLD 계통도 5장을 한 장에 모은 종합도입니다. 각 칸의 표제란은 원 도면의 것입니다.",
        "en": {
            "guide": [
                "1. All asset codes follow the 12-character DCIM format. The letter after C in a sensor tag is the measured quantity.",
                "2. Solid: condenser · chilled water, dashed: power, dash-dot: cooling air, short dots: optical network.",
                "3. Synthetic test drawing, unrelated to any real data center equipment. Do not copy.",
            ],
            "code_head": "Asset",
            "trip_head": "Shutdown limit",
        },
    },
    "building_mep": {
        "seed": BME_SEED,
        "scenarios": "building_mep_scenarios.json",
        "guide": [
            "1. 모든 설비 코드는 BIM 12자리 규격(BM1...)을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 실선은 냉온수 · 냉수, 점선은 전력, 일점쇄선은 공조 · 제연 기류를 나타낸다.",
            "3. 이 도면은 합성 시험용(산업 도면 1위 건축·MEP)이며 실제 건물과 관계가 없다.",
        ],
        "code_head": "BIM",
        "trip_head": "정지한계",
        "card_code": "BIM 코드",
        "card_sub": "스마트 빌딩 랜드마크 A동 · 공조·설비 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 BMS 중앙감시실로 전송한다.",
            "2. 아날로그 차압계 실측값을 그대로 기입한다.",
            "3. 정비 시 PTW 및 LOTO 잠금표지를 확인한다.",
        ],
        "card_memo": ["현장 차압계 정상", "BMS 표시와 다름"],
        "a0_note": "건축 코어 · 공조 · 배관 · BMS 계통도 종합도입니다.",
        "en": {
            "guide": [
                "1. All equipment codes follow the 12-char BIM format (BM1...). The letter after C indicates the measured quantity.",
                "2. Solid: chilled/hot water, dashed: power, dash-dot: HVAC airflow.",
                "3. Synthetic test drawing (#1 Building MEP), unrelated to any real facility.",
            ],
            "code_head": "BIM",
            "trip_head": "Trip limit",
        },
    },
    "electrical": {
        "seed": ELC_SEED,
        "scenarios": "electrical_scenarios.json",
        "guide": [
            "1. 모든 설비 코드는 IEC 12자리 규격(EL1...)을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 점선은 특고압/저압 전력선, 실선은 변압기 유냉, 일점쇄선은 환기 제연을 나타낸다.",
            "3. 이 도면은 합성 시험용(산업 도면 2위 전기·수변전)이며 실제 계통과 관계가 없다.",
        ],
        "code_head": "IEC",
        "trip_head": "차단한계",
        "card_code": "IEC 코드",
        "card_sub": "제1산업 변전·배선 계통 · 전기안전 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 전력제어실로 전송한다.",
            "2. 현장 클램프미터 실측 전류값을 그대로 기입한다.",
            "3. 활선 · 차단 작업 시 PTW 및 활선 LOTO를 확인한다.",
        ],
        "card_memo": ["현장 클램프미터 정상", "SCADA 표시와 다름"],
        "a0_note": "수변전 · 주배전반 · MCC · 분전 · 비상발전 종합 결선도입니다.",
        "en": {
            "guide": [
                "1. All circuit codes follow the 12-char IEC format (EL1...). The letter after C indicates the measured quantity.",
                "2. Dashed: power feeder, solid: cooling oil, dash-dot: ventilation airflow.",
                "3. Synthetic test drawing (#2 Electrical SLD & Wiring), unrelated to any real substation.",
            ],
            "code_head": "IEC",
            "trip_head": "Trip limit",
        },
    },
    "fire_safety": {
        "seed": FPD_SEED,
        "scenarios": "fire_safety_scenarios.json",
        "guide": [
            "1. 모든 소방 설비 코드는 NFPA 12자리 규격(FP1...)을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 실선은 소화수 배관, 점선은 R형 감지기 신호·전원, 일점쇄선은 제연 풍량을 나타낸다.",
            "3. 이 도면은 합성 시험용(산업 도면 3위 소방·방재)이며 실제 소방시설과 관계가 없다.",
        ],
        "code_head": "NFPA",
        "trip_head": "동작한계",
        "card_code": "NFPA 코드",
        "card_sub": "방재센터 종합 소방설비 · 현장 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 종합방재센터로 전송한다.",
            "2. 현장 압력계 실측값을 그대로 기입한다.",
            "3. 소방 배관 차단 시 화기·차단허가(LOTO)를 확인한다.",
        ],
        "card_memo": ["현장 압력계 정상", "R형 수신반 표시와 다름"],
        "a0_note": "소화펌프 · 스프링클러 · 옥내소화전 · R형 수신반 · 제연 종합도입니다.",
        "en": {
            "guide": [
                "1. All fire protection codes follow the 12-char NFPA format (FP1...). The letter after C indicates quantity.",
                "2. Solid: fire-water piping, dotted: R-panel alarm signal, dash-dot: smoke control airflow.",
                "3. Synthetic test drawing (#3 Fire Protection & Alarm), unrelated to any real building.",
            ],
            "code_head": "NFPA",
            "trip_head": "Trip limit",
        },
    },
    "semiconductor_fab": {
        "seed": SEM_SEED,
        "scenarios": "semiconductor_fab_scenarios.json",
        "guide": [
            "1. 모든 팹 설비 코드는 SEMI 12자리 규격(SF1...)을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 실선은 초순수(UPW)·PCW 냉각수, 점선은 GMS 가스 인터록·전원, 일점쇄선은 클린룸 배기·차압을 나타낸다.",
            "3. 이 도면은 합성 시험용(산업 도면 6위 반도체 팹·클린룸)이며 실제 팹 설비와 관계가 없다.",
        ],
        "code_head": "SEMI",
        "trip_head": "차단한계",
        "card_code": "SEMI 코드",
        "card_sub": "Fab-1 클린룸 · 초순수 유틸리티 · 현장 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 FMCS 중앙제어실로 전송한다.",
            "2. 현장 압력·온도 게이지 실측값을 그대로 기입한다.",
            "3. 특수가스·PCW 차단 시 PTW 및 LOTO 잠금표지를 확인한다.",
        ],
        "card_memo": ["현장 PCW 압력계 정상", "FMCS 표시와 다름"],
        "a0_note": "초순수 RO · 클린룸 FFU · PCW 냉각 · 특수가스 · 스크러버 종합도입니다.",
        "en": {
            "guide": [
                "1. All fab equipment codes follow the 12-char SEMI format (SF1...). The letter after C indicates quantity.",
                "2. Solid: UPW & PCW coolant, dotted: GMS interlock & power, dash-dot: cleanroom exhaust.",
                "3. Synthetic test drawing (#6 Semiconductor Fab Utilities), unrelated to any real fab.",
            ],
            "code_head": "SEMI",
            "trip_head": "Trip limit",
        },
    },
    "water_plant": {
        "seed": WTP_SEED,
        "scenarios": "water_plant_scenarios.json",
        "guide": [
            "1. 모든 수처리 설비 코드는 ISA 12자리 규격(WT1...)을 따른다. 센서 태그의 C 다음 글자는 측정 종류를 뜻한다.",
            "2. 실선은 원수·UF 여과·송수 본관, 점선은 오존 인터록 신호·전원을 나타낸다.",
            "3. 이 도면은 합성 시험용(산업 도면 7위 정수·폐수 수처리)이며 실제 정수장과 관계가 없다.",
        ],
        "code_head": "ISA",
        "trip_head": "정지한계",
        "card_code": "ISA 코드",
        "card_sub": "제1광역 고도정수 · 폐수처리장 · 현장 순시 기록 (합성)",
        "card_guide": [
            "1. 점검표는 순시 직후 작성하고 수운영 중앙제어실로 전송한다.",
            "2. 현장 아날로그 압력·수위 실측값을 그대로 기입한다.",
            "3. 막여과·오존 설비 차단 시 PTW 및 LOTO 잠금표지를 확인한다.",
        ],
        "card_memo": ["현장 UF 압력계 정상", "SCADA 표시와 다름"],
        "a0_note": "취수 · 응집침전 · 막여과 UF · 오존소독 · 광역송수 종합도입니다.",
        "en": {
            "guide": [
                "1. All water plant codes follow the 12-char ISA format (WT1...). The letter after C indicates quantity.",
                "2. Solid: raw, UF permeate & supply mains, dotted: ozone interlock signal & power.",
                "3. Synthetic test drawing (#7 Water & Wastewater Plant), unrelated to any real utility.",
            ],
            "code_head": "ISA",
            "trip_head": "Trip limit",
        },
    },
}
CFG = DOMAINS["plant"]

# 화면 언어. "en" 이면 마스터 도면의 글을 영어로 씁니다 (앱 영어 화면의 번역 표 app/src/i18n/en.json 을 그대로 씀).
# 한국어 도면은 이 값이 "ko" 일 때의 그림 그대로입니다 (글을 바꾸는 곳은 Canvas 의 글 쓰기 함수 넷뿐).
LANG = "ko"
EN_TABLE = os.path.join(ROOT, "app", "src", "i18n", "en.json")
_HANGUL = re.compile("[가-힣]")
_tr_cache = {}


def L(ko, en):
    """생성기 자체 글 (표제란 머리 · 일람표 머리 · 서명란)"""
    return en if LANG == "en" else ko


def cfg(key):
    return CFG["en"][key] if LANG == "en" and key in CFG.get("en", {}) else CFG[key]


def _load_table():
    t = json.load(open(EN_TABLE, encoding="utf-8"))
    phrases = {**t.get("names", {}), **t.get("phrases", {})}
    keys = sorted(phrases, key=len, reverse=True)
    # 자바스크립트 바꾸기 글($1 · $& · $$)을 파이썬 글(\g<1> · \g<0> · $)로
    js = lambda r: re.sub(r"\$(\$|&|\d+)", lambda m: "$" if m.group(1) == "$" else "\\g<0>" if m.group(1) == "&" else f"\\g<{m.group(1)}>", r.replace("\\", "\\\\"))
    pats = [(re.compile(p), js(r)) for p, r in t["patterns"]]
    spans = t.get("spans", {})
    span_re = re.compile("|".join(re.escape(k) for k in sorted(spans, key=len, reverse=True))) if spans else None
    return t["exact"], pats, phrases, re.compile("|".join(re.escape(k) for k in keys)), spans, span_re


def tr(s):
    """원장 글(설비 · 센서 · 배관 이름, 동 · 층)을 영어로. translate.ts 와 같은 순서: 통째 → 이름 · 긴 글 → 틀 → 낱말."""
    if LANG != "en" or not _HANGUL.search(s):
        return s
    if s in _tr_cache:
        return _tr_cache[s]
    if "table" not in _tr_cache:
        _tr_cache["table"] = _load_table()
    exact, pats, phrases, phrase_re, spans, span_re = _tr_cache["table"]
    out = exact.get(s.strip())
    if out is None:
        out = span_re.sub(lambda m: spans[m.group(0)], s) if span_re else s
        for p, rep in pats:
            out = p.sub(rep, out)
        out = exact.get(out.strip()) or re.sub(" {2,}", " ", phrase_re.sub(lambda m: phrases[m.group(0)], out))
    if _HANGUL.search(out):
        print(f"  번역 없음: {s} → {out}")
    _tr_cache[s] = out
    return out


def font(path, size, index=0):
    return ImageFont.truetype(path, size, index=index)


class ScaledDraw:
    """`s` 배 그림에 그리되 좌표 · 굵기 · 글꼴 크기는 1 배 값으로 받습니다 (300 DPI 합성). 배치는 1 배 그대로이고,
    글자 폭 · 상자 같은 측정은 1 배 값을 돌려줘서 1 배 도면과 같은 자리에 같은 모양이 2 배 해상도로 그려집니다."""

    def __init__(self, img, s):
        self.s = s
        self.d = ImageDraw.Draw(img)
        self.m = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        self.fonts = {}

    def _xy(self, xy):
        if xy and isinstance(xy[0], (list, tuple)):
            return [(x * self.s, y * self.s) for x, y in xy]
        return [v * self.s for v in xy]

    def _kw(self, kw):
        kw = dict(kw)
        if "width" in kw:
            kw["width"] = max(1, int(round(kw["width"] * self.s)))
        if "radius" in kw:
            kw["radius"] = kw["radius"] * self.s
        if "font" in kw:
            f = kw["font"]
            key = (f.path, f.size, f.index)
            if key not in self.fonts:
                self.fonts[key] = ImageFont.truetype(f.path, int(round(f.size * self.s)), index=f.index)
            kw["font"] = self.fonts[key]
        return kw

    def line(self, xy, **kw):
        self.d.line(self._xy(xy), **self._kw(kw))

    def rectangle(self, xy, **kw):
        self.d.rectangle(self._xy(xy), **self._kw(kw))

    def rounded_rectangle(self, xy, **kw):
        self.d.rounded_rectangle(self._xy(xy), **self._kw(kw))

    def polygon(self, xy, **kw):
        self.d.polygon(self._xy(xy), **self._kw(kw))

    def ellipse(self, xy, **kw):
        self.d.ellipse(self._xy(xy), **self._kw(kw))

    def chord(self, xy, start, end, **kw):
        self.d.chord(self._xy(xy), start, end, **self._kw(kw))

    def text(self, xy, text, **kw):
        self.d.text(self._xy(xy), text, **self._kw(kw))

    def textbbox(self, xy, text, **kw):
        return self.m.textbbox(xy, text, **kw)

    def textlength(self, text, **kw):
        return self.m.textlength(text, **kw)


class Canvas:
    def __init__(self, w, h, rng, scale=1):
        """`w × h` 는 1 배 배치 크기입니다. `scale` 이 1 이 아니면 그림만 그 배율로 그립니다 (ScaledDraw)."""
        self.w, self.h = w, h
        self.rng = rng
        self.scale = scale
        self.img = Image.new("RGB", (w * scale, h * scale), (255, 255, 255))
        self.d = ImageDraw.Draw(self.img) if scale == 1 else ScaledDraw(self.img, scale)
        self.gt = []

    def px(self, box):
        x0, y0, x1, y1 = box
        return (x0 * self.w, y0 * self.h, x1 * self.w, y1 * self.h)

    def add(self, kind, box, text=""):
        self.gt.append({"kind": kind, "box": [int(round(v)) for v in box], "text": text})

    def text(self, x, y, s, size=20, path=GOTHIC, fill=INK, kind=None):
        s = tr(s)
        f = font(path, size)
        self.d.text((x, y), s, font=f, fill=fill)
        l, t, r, b = self.d.textbbox((x, y), s, font=f)
        if kind:
            self.add(kind, (l, t, r, b), s)
        return r, b

    def width(self, s, size, path=GOTHIC):
        return self.d.textlength(tr(s), font=font(path, size))

    def hand(self, x, y, s, size=30, color=BLUE, kind="value"):
        """글자마다 크기 · 기울기 · 위치를 흔들어 찍는 손글씨"""
        rng = self.rng
        cx = x
        tilt = rng.uniform(-2.5, 2.5)
        x0, y0, x1, y1 = x, y, x, y
        for ch in s:
            if ch == " ":
                cx += size * 0.45
                continue
            sz = int(size * rng.uniform(0.92, 1.1))
            f = font(SERIF, sz, index=2)  # 궁서
            pad = sz // 2
            tile = Image.new("RGBA", (sz * 2, sz * 2), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((pad // 2, pad // 2), ch, font=f, fill=color + (235,))
            tile = tile.rotate(rng.uniform(-7, 7) + tilt, resample=Image.BICUBIC)
            bbox = tile.getbbox()
            if bbox is None:
                cx += sz * 0.6
                continue
            drop = bbox[1] - pad // 2
            tile = tile.crop(bbox)
            py = int(y + drop + rng.uniform(-3, 3))
            self.img.paste(tile, (int(cx), py), tile)
            x1 = max(x1, cx + tile.width)
            y0, y1 = min(y0, py), max(y1, py + tile.height)
            cx += tile.width + rng.uniform(1, 6)
        if kind:
            self.add(kind, (x0, y0, x1, y1), s)
        return x1, y1

    def scribble(self, x, y, w, h, color=INK, kind="sign", text=""):
        """곡선을 겹친 서명"""
        rng = self.rng
        pts = []
        for _ in range(rng.randint(3, 5)):
            a = (x + rng.uniform(0, w), y + rng.uniform(0, h))
            b = (x + rng.uniform(0, w), y + rng.uniform(0, h))
            c = (x + rng.uniform(0, w), y + rng.uniform(0, h))
            for t in np.linspace(0, 1, 40):
                pts.append((((1 - t) ** 2) * a[0] + 2 * (1 - t) * t * b[0] + t * t * c[0], ((1 - t) ** 2) * a[1] + 2 * (1 - t) * t * b[1] + t * t * c[1]))
        self.d.line(pts, fill=color, width=3)
        if kind:
            self.add(kind, (x, y, x + w, y + h), text)

    def stamp(self, cx, cy, name, r=40, kind="sign"):
        self.d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=RED, width=4)
        f = font(BOLD, 24)
        tw = self.d.textlength(name[:3], font=f)
        self.d.text((cx - tw / 2, cy - 15), name[:3], font=f, fill=RED)
        if kind:
            self.add(kind, (cx - r, cy - r, cx + r, cy + r), name)

    def line(self, pts, style="solid", width=3, fill=INK):
        if style == "solid":
            self.d.line(pts, fill=fill, width=width)
            return
        pattern = {"dash": [18, 10], "dot": [4, 8], "dashdot": [22, 7, 4, 7]}[style]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            length = math.hypot(bx - ax, by - ay)
            if length == 0:
                continue
            ux, uy = (bx - ax) / length, (by - ay) / length
            pos, k, draw = 0.0, 0, True
            while pos < length:
                seg = min(pattern[k % len(pattern)], length - pos)
                if draw:
                    self.d.line([(ax + ux * pos, ay + uy * pos), (ax + ux * (pos + seg), ay + uy * (pos + seg))], fill=fill, width=width)
                pos += seg
                k += 1
                draw = not draw

    def arrow(self, x, y, direction, size=14, fill=INK):
        if direction == "right":
            pts = [(x, y), (x - size, y - size * 0.6), (x - size, y + size * 0.6)]
        elif direction == "left":
            pts = [(x, y), (x + size, y - size * 0.6), (x + size, y + size * 0.6)]
        elif direction == "down":
            pts = [(x, y), (x - size * 0.6, y - size), (x + size * 0.6, y - size)]
        else:
            pts = [(x, y), (x - size * 0.6, y + size), (x + size * 0.6, y + size)]
        self.d.polygon(pts, fill=fill)

    def tag(self, cx, cy, s, size=15, path=GOTHIC, fill=GRAY, kind=None):
        """배관 이름. 흰 바탕을 깔아 그 자리의 선을 끊고 씁니다 (P&ID 의 선 위 이름표). (cx, cy) 가 글 가운데입니다."""
        s = tr(s)
        f = font(path, size)
        l, t, r, b = self.d.textbbox((0, 0), s, font=f)
        x, y = cx - (r - l) / 2 - l, cy - (b - t) / 2 - t
        self.d.rectangle((x + l - 3, y + t - 2, x + r + 3, y + b + 2), fill=(255, 255, 255))
        self.d.text((x, y), s, font=f, fill=fill)
        if kind:
            self.add(kind, (x + l, y + t, x + r, y + b), s)

    def vtext(self, cx, cy, s, size=13, path=GOTHIC, fill=GRAY, kind=None):
        """세로 통로에 90도 돌려 쓰는 이름표 (아래에서 위로 읽음, 흰 바탕). (cx, cy) 가 글 가운데입니다."""
        s = tr(s)
        f = font(path, size)
        l, t, r, b = self.d.textbbox((0, 0), s, font=f)
        tile = Image.new("RGBA", (r - l + 4, b - t + 4), (255, 255, 255, 255))
        ImageDraw.Draw(tile).text((2 - l, 2 - t), s, font=f, fill=fill + (255,))
        tile = tile.rotate(90, expand=True)
        x, y = int(cx - tile.width / 2), int(cy - tile.height / 2)
        if self.scale == 1:
            self.img.paste(tile, (x, y), tile)
        else:
            # 배율 그림: 같은 글을 배율 글꼴로 다시 써서 같은 가운데에 붙입니다.
            k = self.scale
            fk = font(path, int(round(size * k)))
            l2, t2, r2, b2 = ImageDraw.Draw(Image.new("RGB", (8, 8))).textbbox((0, 0), s, font=fk)
            big = Image.new("RGBA", (r2 - l2 + 4 * k, b2 - t2 + 4 * k), (255, 255, 255, 255))
            ImageDraw.Draw(big).text((2 * k - l2, 2 * k - t2), s, font=fk, fill=fill + (255,))
            big = big.rotate(90, expand=True)
            self.img.paste(big, (int(cx * k - big.width / 2), int(cy * k - big.height / 2)), big)
        if kind:
            self.add(kind, (x, y, x + tile.width, y + tile.height), s)


def cell(box):
    """정규화 상자의 (행, 열). 왼쪽 인입 점프 상자는 열 -1, 오른쪽 점프 상자는 열 4 입니다."""
    row = min(range(3), key=lambda i: abs(box[1] - ROW_Y[i]))
    if box[2] <= OPC_IN_X1 + 1e-6:
        return row, -1
    if box[0] >= OPC_OUT_X0 - 1e-6:
        return row, 4
    return row, min(range(4), key=lambda j: abs(box[0] - COL_X[j]))


class Router:
    """상자 사이 통로로만 가는 직각 배관 경로. 같은 통로를 여러 선이 지나가면 차례로 옆 줄(0, +1, -1, +2, -2)로 띄웁니다."""

    def __init__(self):
        self.cols = {}
        self.rows = {}
        self.sides = {}

    def _side(self, box, side):
        step = 16 / DH if side in ("left", "right") else 16 / DW
        return self._lane(self.sides, (tuple(box), side), step)

    @staticmethod
    def _lane(use, key, step):
        n = use.get(key, 0)
        use[key] = n + 1
        k = ((n + 1) // 2) * (1 if n % 2 else -1)
        k = max(-2, min(2, k))
        return k * step

    def route(self, a, b):
        """정규화 상자 a → b 의 꺾은선. (점들, 화살 방향, 행 통로를 지나는 가로 구간 또는 None)"""
        (ra, ca), (rb, cb) = cell(a), cell(b)
        acx, acy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
        bcy = (b[1] + b[3]) / 2
        if ca == cb and abs(ra - rb) == 1:  # 바로 위아래 칸: 행 통로를 곧게 건넙니다
            x = acx + self._side(a, "bottom" if rb > ra else "top")
            if rb > ra:
                return [(x, a[3]), (x, b[1])], "down", None
            return [(x, a[1]), (x, b[3])], "up", None
        if cb > ca:
            g1, g2 = ca + 1, cb
            sides, arrow = ("right", "left"), "right"
        elif cb < ca:
            g1, g2 = ca, cb + 1
            sides, arrow = ("left", "right"), "left"
        else:  # 같은 열, 한 칸 이상 떨어짐: 오른쪽 열 통로로 내려가 오른쪽에서 들어갑니다
            g1 = g2 = ca + 1
            sides, arrow = ("right", "right"), "left"
        # 한 상자의 같은 변에 선이 여럿 붙으면 붙는 자리를 위아래로 벌립니다 (들고 나는 화살이 겹치지 않게).
        start = (a[2] if sides[0] == "right" else a[0], acy + self._side(a, sides[0]))
        end = (b[2] if sides[1] == "right" else b[0], bcy + self._side(b, sides[1]))
        x1 = COL_GUTTER[g1] + self._lane(self.cols, g1, LANE_X)
        if g1 == g2:  # 한 열 통로 안에서 꺾습니다
            return [start, (x1, start[1]), (x1, end[1]), end], arrow, None
        x2 = COL_GUTTER[g2] + self._lane(self.cols, g2, LANE_X)
        gi = ra if rb < ra else ra + 1  # a 행 바로 아래 통로 (b 가 위 행이면 바로 위 통로)
        y = ROW_GUTTER[gi] + self._lane(self.rows, gi, LANE_Y)
        return [start, (x1, start[1]), (x1, y), (x2, y), (x2, end[1]), end], arrow, ((x1, y), (x2, y))


def short_tag(tag):
    """센서 태그의 측정 코드부터 끝까지 (KKS 10LAB20CG102 → CG102, DCIM DC1CDU20CG02 → CG02)"""
    return tag[7:] if tag[:1].isdigit() else tag[8:]


def fmt(v):
    return f"{v:,.1f}" if abs(v) >= 1000 else f"{v:.1f}" if abs(v) >= 1 or v == 0 else f"{v:.2f}"


# 설비 심볼 (원장 `symbol_legend`). 상자 오른쪽 위 빈칸(글자 끝에서 30 px 이상 떨어진 자리)에 한 변 60 px 로 그립니다.
SYMBOL_SIZE = 60
SYMBOL_PAD = 12
WHITE = (255, 255, 255)


def draw_symbol(d, cls, cx, cy, s, w=3, fill=INK, variant=0):
    """(cx, cy) 가운데, 한 변 s 인 심볼. 발전기의 사인파 말고는 획이 모두 이어져 한 덩어리입니다.
    variant 1 은 같은 종류의 다른 모양 (밸브: 구동기 달린 조절밸브, 펌프: 토출구 왼쪽, 팬: 날개 넷)."""

    def circle(x, y, r, inside=None):
        d.ellipse((x - r, y - r, x + r, y + r), fill=inside, outline=fill, width=w)

    if cls == "pump":
        r, y = 0.32 * s, cy - 0.06 * s
        d.polygon([(cx - 0.38 * s, cy + 0.44 * s), (cx + 0.38 * s, cy + 0.44 * s), (cx, y)], fill=WHITE, outline=fill, width=w)
        circle(cx, y, r, WHITE)
        side = -1 if variant == 1 else 1
        d.line([(cx, y - r + w / 2), (cx + side * (r + 0.14 * s), y - r + w / 2)], fill=fill, width=w)
        d.line([(cx + side * (r + 0.14 * s), y - r - 0.07 * s), (cx + side * (r + 0.14 * s), y - r + 0.07 * s)], fill=fill, width=w)
    elif cls == "valve":
        top = cy + (0.08 * s if variant == 1 else 0)
        d.polygon([(cx - 0.44 * s, top - 0.26 * s), (cx - 0.44 * s, top + 0.26 * s), (cx, top)], outline=fill, width=w)
        d.polygon([(cx + 0.44 * s, top - 0.26 * s), (cx + 0.44 * s, top + 0.26 * s), (cx, top)], outline=fill, width=w)
        if variant == 1:  # 조절밸브: 줄기 + 반원 구동기
            d.line([(cx, top), (cx, cy - 0.28 * s)], fill=fill, width=w)
            d.chord((cx - 0.22 * s, cy - 0.5 * s, cx + 0.22 * s, cy - 0.06 * s), 180, 360, outline=fill, width=w)
    elif cls == "turbine":
        d.polygon([(cx - 0.4 * s, cy - 0.16 * s), (cx + 0.4 * s, cy - 0.44 * s), (cx + 0.4 * s, cy + 0.44 * s), (cx - 0.4 * s, cy + 0.16 * s)], outline=fill, width=w)
    elif cls == "fan":
        r = 0.42 * s
        circle(cx, cy, r)
        blades = 4 if variant == 1 else 3
        for k in range(blades):
            a = math.radians(90 + k * 360 / blades)
            tip = (cx + r * math.cos(a), cy - r * math.sin(a))
            side = (cx + 0.5 * r * math.cos(a + 0.5), cy - 0.5 * r * math.sin(a + 0.5))
            d.polygon([(cx, cy), side, tip], outline=fill, width=max(2, w - 1))
    elif cls == "exchanger":
        r = 0.4 * s
        circle(cx, cy, r)
        # 관: 왼쪽 위 밖에서 들어와 원 안을 지그재그로 지나 오른쪽 아래 밖으로
        pts = [(cx - 0.5 * s, cy - 0.3 * s), (cx - 0.26 * s, cy - 0.3 * s)]
        for k in range(5):
            x = cx - 0.26 * s + (k + 1) * 0.104 * s
            pts.append((x, cy + (0.18 if k % 2 == 0 else -0.18) * s))
        pts += [(cx + 0.26 * s, cy + 0.3 * s), (cx + 0.5 * s, cy + 0.3 * s)]
        d.line(pts, fill=fill, width=w, joint="curve")
    elif cls == "vessel":
        d.rounded_rectangle((cx - 0.22 * s, cy - 0.46 * s, cx + 0.22 * s, cy + 0.46 * s), radius=0.2 * s, outline=fill, width=w)
        if variant == 1:  # 노즐
            d.line([(cx, cy - 0.46 * s), (cx, cy - 0.5 * s)], fill=fill, width=w)
    elif cls == "breaker":
        h = 0.32 * s
        d.rectangle((cx - h, cy - h, cx + h, cy + h), outline=fill, width=w)
        d.line([(cx - h, cy - h), (cx + h, cy + h)], fill=fill, width=w)
        d.line([(cx - h, cy + h), (cx + h, cy - h)], fill=fill, width=w)
    elif cls == "transformer":
        circle(cx - 0.15 * s, cy, 0.27 * s)
        circle(cx + 0.15 * s, cy, 0.27 * s)
    elif cls == "generator":
        circle(cx, cy, 0.42 * s)
        pts = [(cx - 0.24 * s + 0.48 * s * t / 24, cy - 0.12 * s * math.sin(2 * math.pi * t / 24)) for t in range(25)]
        d.line(pts, fill=fill, width=w, joint="curve")
    elif cls == "panel":
        d.rectangle((cx - 0.4 * s, cy - 0.3 * s, cx + 0.4 * s, cy + 0.3 * s), outline=fill, width=w)
        for y in (cy - 0.1 * s, cy + 0.1 * s):
            d.line([(cx - 0.4 * s, y), (cx + 0.4 * s, y)], fill=fill, width=max(2, w - 1))
    else:
        raise ValueError(cls)


def symbol_ink_box(cls, cx, cy, s, w, variant):
    """그린 심볼의 잉크 상자 (정답 좌표). 같은 소수점 위치로 따로 그려 잉크 끝을 잽니다."""
    ox, oy = int(math.floor(cx - s)), int(math.floor(cy - s))
    tile = Image.new("RGB", (int(2 * s) + 4, int(2 * s) + 4), WHITE)
    draw_symbol(ImageDraw.Draw(tile), cls, cx - ox, cy - oy, s, w, INK, variant)
    l, t, r, b = ImageOps.invert(tile.convert("L")).getbbox()
    return [ox + l, oy + t, ox + r, oy + b]


def symbol_class(db, kind):
    """설비 종류의 심볼 이름. 범례에 없는 종류(미분탄기 · 버너 · 베어링)는 심볼을 그리지 않습니다."""
    return next((s["class"] for s in db.get("symbol_legend", []) if kind in s["kinds"]), None)


class Plant:
    def __init__(self, db):
        self.db = db
        self.eq = {e["kks"]: e for e in db["equipment"]}
        self.sectors = {s["key"]: s for s in db["sectors"]}
        self.floors = {f["code"]: f for f in db["floors"]}
        self.drawings = {d["id"]: d for d in db["drawings"]}
        self.people = {p["id"]: p for p in db["personnel"]}

    def location(self, e):
        s = self.sectors[e["sector"]]
        f = self.floors[e["floor"]]
        if e["floor"] == "OUT":
            return f"{s['building']} 옥외"
        el = f["elevation_m"]
        return f"{s['building']} {f['code']} (EL.{el:+.1f}m)"

    def sensors_of(self, kks):
        return [s for s in self.db["sensors"] if s["kks"] == kks]


def hatch(c, box):
    """명판 훼손: 글자 자리를 옅은 빗금으로 덮습니다 (글자는 남지 않음)"""
    x0, y0, x1, y1 = box
    c.d.rectangle(box, fill=(232, 232, 236))
    x = x0 - (y1 - y0)
    while x < x1:
        c.d.line([(max(x, x0), y0 + max(0, x0 - x)), (min(x + (y1 - y0), x1), y1 - max(0, x + (y1 - y0) - x1))], fill=(196, 196, 202), width=2)
        x += 9


def draw_master(plant, drawing_id, rng, value_overrides=None, damage=0, scale=1):
    """마스터 도면 한 장. `value_overrides` 는 태그별로 상자에 적을 현재값입니다 (없으면 정상치).
    `damage` 는 KKS 없는 판독 시험용 명판 훼손 정도입니다: 1 KKS 줄, 2 KKS · 이름 줄, 3 상자 글자 전부 (심볼만 남음).
    `scale` 은 그림 배율입니다 (2 = 300 DPI, 배치 · 정답 좌표는 1 배 그대로)."""
    c = Canvas(DW, DH, rng, scale)
    c.symbols = []
    d = plant.drawings[drawing_id]
    sector = plant.sectors[d["sector"]]
    values = value_overrides or {}
    # 테두리
    c.d.rectangle((14, 14, DW - 14, DH - 14), outline=INK, width=3)
    c.d.rectangle((22, 22, DW - 22, DH - 22), outline=INK, width=1)

    # 표제란
    x0, y0, x1, y1 = c.px(TITLE_BOX)
    c.d.rectangle((x0, y0, x1, y1), outline=INK, width=3)
    cells = [f"{L('도면번호', 'Drawing No.')}: {d['id']} ({d['rev']})", d["title"], f"{sector['building']} {sector['label']} ({sector['kks']})"]
    widths = [0.30, 0.42, 0.28]
    cx = x0
    for text, share in zip(cells, widths):
        w = (x1 - x0) * share
        size = 28
        while c.width(text, size, BOLD) > w - 30 and size > 16:
            size -= 1
        c.text(cx + (w - c.width(text, size, BOLD)) / 2, y0 + (y1 - y0 - size * 1.3) / 2, text, size, BOLD)
        cx += w
        if cx < x1 - 2:
            c.d.line((cx, y0, cx, y1), fill=INK, width=2)
    c.add("title", (x0, y0, x1, y1), " | ".join(cells))

    on_sheet = [e for e in plant.db["equipment"] if e["drawing"] == drawing_id]
    for e in on_sheet:
        bx0, by0, bx1, by1 = c.px(e["bbox"])
        c.d.rectangle((bx0, by0, bx1, by1), fill=(255, 255, 255), outline=INK, width=3)
        lines = [(f"{cfg('code_head')}: {e['kks']}", 21, BOLD), (e["name"], 21, GOTHIC), (f"{L('위치', 'Location')}: {plant.location(e)}", 16, GOTHIC)]
        for s in plant.sensors_of(e["kks"])[:2]:
            v = values.get(s["tag"], s["normal"])
            lines.append((f"{short_tag(s['tag'])} {s['label']} {fmt(v)} {s['unit']}", 16, GOTHIC))
        cls = symbol_class(plant.db, e["kind"])
        sym = (bx1 - SYMBOL_PAD - SYMBOL_SIZE, by0 + SYMBOL_PAD, bx1 - SYMBOL_PAD, by0 + SYMBOL_PAD + SYMBOL_SIZE)
        ty = by0 + 10
        text_parts = []
        for i, (text, size, path) in enumerate(lines):
            # 심볼 옆 줄은 심볼 앞 16 px 까지만 씁니다.
            room = (bx1 - bx0) - 22 - ((SYMBOL_SIZE + SYMBOL_PAD + 16) if cls and ty < sym[3] + 4 else 0)
            while c.width(text, size, path) > room and size > 12:
                size -= 1
            if damage >= 3 or (damage >= 1 and i == 0) or (damage >= 2 and i == 1):
                hatch(c, (bx0 + 9, ty - 1, bx0 + 13 + c.width(text, size, path), ty + size * 1.3))
            else:
                c.text(bx0 + 11, ty, text, size, path)
                text_parts.append(text)
            ty += size * 1.45
        c.add("value", (bx0, by0, bx1, by1), "\n".join(text_parts))
        if cls:
            variant = 1 if (cls == "valve" and "조절" in e["name"]) or (cls == "pump" and e["kks"].endswith("2")) else 0
            cx, cy = (sym[0] + sym[2]) / 2, (sym[1] + sym[3]) / 2
            draw_symbol(c.d, cls, cx, cy, SYMBOL_SIZE, 3, INK, variant)
            c.symbols.append({"kks": e["kks"], "class": cls, "box": symbol_ink_box(cls, cx, cy, SYMBOL_SIZE, 3, variant), "cell": [int(v) for v in sym]})

    # 같은 도면 안의 배관 · 전력선. 상자 사이 통로로만 가고, 앱 오버레이가 같은 선을 쓰도록 경로를 JSON 에 남깁니다.
    router = Router()
    norm = {e["kks"]: e["bbox"] for e in on_sheet}
    c.pipes = []

    def draw_pipe(edge, a_box, b_box, via=None):
        style, width = MEDIUM_STYLE.get(edge["medium"], ("solid", 4))
        pts, arrow, run = router.route(a_box, b_box)
        px_pts = [(x * DW, y * DH) for x, y in pts]
        c.line(px_pts, style, width)
        c.arrow(*px_pts[-1], arrow)
        pipe = {"from": edge["from"], "to": edge["to"], "points": [[round(x, 4), round(y, 4)] for x, y in pts]}
        if via:
            pipe["via"] = via
        c.pipes.append(pipe)
        return px_pts, run

    placed = []

    def free(rect):
        """이미 쓴 배관 이름과 겹치면 쓰지 않습니다 (모선처럼 한 통로에 같은 이름이 여러 줄 지나갈 때)."""
        if any(r[0] < rect[2] and rect[0] < r[2] and r[1] < rect[3] and rect[1] < r[3] for r in placed):
            return False
        placed.append(rect)
        return True

    for edge in plant.db["edges"]:
        a, b = edge["from"], edge["to"]
        if a not in norm or b not in norm:
            continue
        px_pts, run = draw_pipe(edge, norm[a], norm[b])
        label = edge["label"]
        if run:  # 행 통로를 지나는 가로 구간 가운데 위
            (x1, y), (x2, _) = run
            w = c.width(label, 15, GOTHIC)
            mx, my = (x1 + x2) / 2 * DW, y * DH
            if free((mx - w / 2, my - 10, mx + w / 2, my + 10)):
                c.tag(mx, my, label, kind="label")
        elif len(px_pts) == 2:  # 바로 위아래 칸: 선 오른쪽, 행 통로 윗머리 (가운데는 가로 배관이 지나갑니다)
            lx, ly = px_pts[0][0] + 8, min(px_pts[0][1], px_pts[1][1]) + 3
            if free((lx, ly, lx + c.width(label, 15, GOTHIC), ly + 19)):
                c.text(lx, ly, label, 15, GOTHIC, fill=GRAY, kind="label")
        else:  # 열 통로 안에서 꺾음: 세로 구간 옆이나 위에 돌려 씁니다
            x = px_pts[1][0]
            top, bottom = sorted((px_pts[1][1], px_pts[2][1]))
            length = c.width(label, 13, GOTHIC)
            if bottom - top >= length + 16:
                gutter = min(COL_GUTTER, key=lambda g: abs(g * DW - x)) * DW
                cx, cy = (x - 10 if x >= gutter else x + 10), (top + bottom) / 2
            else:
                cx, cy = x, top - 8 - length / 2
            if free((cx - 9, cy - length / 2, cx + 9, cy + length / 2)):
                c.vtext(cx, cy, label, kind="label")

    # 도면 간 점프 커넥터 (OPC)
    for con in plant.db["connectors"]:
        src, dst = plant.eq[con["from"]], plant.eq[con["to"]]
        edge = next(e for e in plant.db["edges"] if e["from"] == con["from"] and e["to"] == con["to"])
        if src["drawing"] == drawing_id:
            box, other, kind = con["out_bbox"], dst, "out"
        elif dst["drawing"] == drawing_id:
            box, other, kind = con["in_bbox"], src, "in"
        else:
            continue
        ox0, oy0, ox1, oy1 = c.px(box)
        notch = 22
        if kind == "out":
            shape = [(ox0, oy0), (ox1 - notch, oy0), (ox1, (oy0 + oy1) / 2), (ox1 - notch, oy1), (ox0, oy1)]
            head = f"{L('점프', 'Jump')} → {other['drawing']}"
        else:
            shape = [(ox0 + notch, oy0), (ox1, oy0), (ox1, oy1), (ox0 + notch, oy1), (ox0, (oy0 + oy1) / 2)]
            head = f"{other['drawing']} → {L('인입', 'In')}"
        c.d.polygon(shape, fill=SHADE, outline=INK)
        lines = [(head, 15, BOLD), (plant.sectors[other["sector"]]["building"] + " " + other["name"], 14, GOTHIC), (f"({edge['label']})", 13, GOTHIC)]
        ty = oy0 + 8
        for text, size, path in lines:
            while c.width(text, size, path) > (ox1 - ox0) - 26 and size > 10:
                size -= 1
            c.text(ox0 + (14 if kind == "out" else notch + 4), ty, text, size, path)
            ty += size * 1.4
        c.add("value", (ox0, oy0, ox1, oy1), " ".join(t for t, _, _ in lines))
        # 상자와 잇는 선 (이름은 점프 상자에 적혀 있어 따로 쓰지 않습니다)
        if kind == "out":
            draw_pipe(edge, norm[con["from"]], box, via=con["id"])
        else:
            draw_pipe(edge, box, norm[con["to"]], via=con["id"])

    # 운전 기준치 일람표
    sensors = [s for s in plant.db["sensors"] if plant.eq[s["kks"]]["drawing"] == drawing_id]
    tx0, ty0, tx1, ty1 = c.px(TABLE_BOX)
    c.text(tx0, ty0 - 2, L("운전 기준치 일람표", "Operating Reference Values"), 20, BOLD)
    head_y = ty0 + 32
    header = [L("설비코드", "Code"), L("센서태그", "Sensor tag"), L("항목", "Item"), L("정상치", "Normal"), L("경보한계", "Alarm limit"), cfg("trip_head")]
    shares = [0.18, 0.18, 0.22, 0.13, 0.15, 0.14]
    rows = len(sensors) + 1
    row_h = min(34, (ty1 - head_y) / max(rows, 1))
    c.d.rectangle((tx0, head_y, tx1, head_y + row_h * rows), outline=INK, width=2)
    c.d.rectangle((tx0, head_y, tx1, head_y + row_h), fill=SHADE, outline=INK, width=2)
    xs = [tx0]
    for share in shares:
        xs.append(xs[-1] + (tx1 - tx0) * share)
    for x in xs[1:-1]:
        c.d.line((x, head_y, x, head_y + row_h * rows), fill=INK, width=1)
    table_text = [" | ".join(header)]
    for r in range(1, rows):
        c.d.line((tx0, head_y + row_h * r, tx1, head_y + row_h * r), fill=INK, width=1)
    for i, h in enumerate(header):
        c.text(xs[i] + 8, head_y + 6, h, 16, BOLD)
    for r, s in enumerate(sensors, start=1):
        def limit(*keys):
            for k in keys:
                if s.get(k) is not None:
                    return f"{fmt(s[k])} {s['unit']}"
            return "-"
        cells = [s["kks"], s["tag"], s["label"], f"{fmt(s['normal'])} {s['unit']}", limit("alarm_high", "alarm_low"), limit("trip_high", "trip_low")]
        for i, cell in enumerate(cells):
            size = 15
            while c.width(cell, size) > (xs[i + 1] - xs[i]) - 12 and size > 10:
                size -= 1
            c.text(xs[i] + 6, head_y + row_h * r + 7, cell, size)
        table_text.append(" | ".join(cells))
    c.add("table", (tx0, head_y, tx1, head_y + row_h * rows), "\n".join(table_text))

    # 고정 범례 (읽지 않아도 되는 안내문)
    gx0, gy0, gx1, gy1 = c.px(GUIDE_BOX)
    c.line([(gx0, gy0), (gx1, gy0), (gx1, gy1), (gx0, gy1), (gx0, gy0)], "dash", 1, fill=GRAY)
    gy = gy0 + 8
    for line_text in cfg("guide"):
        c.text(gx0 + 10, gy, line_text, 14, GOTHIC, fill=GRAY)
        gy += 20
    c.add("guide", (gx0, gy0, gx1, gy1), "\n".join(cfg("guide")))

    # 서명란
    sx0, sy0, sx1, sy1 = c.px(SIGN_BOX)
    signer = plant.people[d["signer"]]
    c.d.rectangle((sx0, sy0, sx1, sy1), outline=INK, width=2)
    c.text(sx0 + 12, sy0 + 10, f"{L('기술책임자', 'Technical lead')}: {signer['name']} ({signer['id']})", 18, BOLD, kind="label")
    c.text(sx0 + 12, sy1 - 34, f"{L('검토일', 'Reviewed')} {d['issued']}", 16, GOTHIC, kind="label")
    c.scribble(sx0 + 250, sy0 + 40, 170, 60, text=signer["name"])
    return c


def redline(plant, rng, new_value, drawing="PID-103-LAB", moc_no="MOC-2026-1104"):
    """마스터 도면 위에 붉은 펜으로 고친 Red-line 도면 (발전소 PID-103-LAB · MOC, 데이터센터 MEP-103-CDU · MOP)"""
    c = draw_master(plant, drawing, rng)
    moc = next(m for m in plant.db["moc"] if m["moc_no"] == moc_no)
    engineer = plant.people[moc["approved_by"]]
    label = next(s["label"] for s in plant.db["sensors"] if s["tag"] == moc["tag"]).replace(" ", "")
    unit = moc["unit"]
    # 일람표에서 토출 압력 줄의 경보한계를 긋고 새 값을 적습니다.
    table = next(g for g in c.gt if g["kind"] == "table")
    rows = table["text"].split("\n")
    row = next(i for i, r in enumerate(rows) if r.split(" | ")[1] == moc["tag"])
    tx0, ty0, tx1, ty1 = table["box"]
    row_h = (ty1 - ty0) / len(rows)
    xs = [tx0]
    for share in [0.18, 0.18, 0.22, 0.13, 0.15, 0.14]:
        xs.append(xs[-1] + (tx1 - tx0) * share)
    ry = ty0 + row_h * row + row_h / 2
    c.d.line((xs[4] + 4, ry + 2, xs[5] - 6, ry - 3), fill=RED, width=4)
    c.hand(xs[5] - 70, ty0 + row_h * row - 22, f"{new_value:.1f}", 26, RED)
    # 펌프 상자를 구름으로 두르고 빈 자리에 변경 내용을 적습니다.
    eq = plant.eq[moc["kks"]]
    bx0, by0, bx1, by1 = c.px(eq["bbox"])
    for k in range(2):
        c.d.rounded_rectangle((bx0 - 12 - k * 3, by0 - 12 - k * 3, bx1 + 12 + k * 3, by1 + 12 + k * 3), radius=26, outline=RED, width=3)
    # 메모는 3행 왼쪽의 빈 칸 안에 씁니다. 행 사이 통로에는 배관이 지나가서 글과 선이 겹칩니다.
    nx0, ny0 = c.px((COL_X[0], ROW_Y[2] + 0.012, 0.0, 0.0))[:2]
    note = [moc["moc_no"], f"{moc['kks']} {label} 경보", f"{moc['old']:.1f} {unit} → {new_value:.1f} {unit}", f"2026-11-04 {engineer['name']}"]
    y = ny0
    x_end = nx0
    start = len(c.gt)
    for line_text in note:
        x1, y1 = c.hand(nx0, y, line_text, 30, RED, kind=None)
        x_end = max(x_end, x1)
        y = y1 + 10
    c.add("value", (nx0 - 6, ny0 - 6, x_end + 6, y), "\n".join(note))
    del c.gt[start + 1 :]
    c.scribble(x_end + 30, ny0 + 30, 160, 60, color=RED, text=engineer["name"])
    c.stamp(x_end + 260, ny0 + 70, engineer["name"], r=42)
    # 수기 메모 근처로 화살표
    c.line([(x_end + 10, ny0 + 20), (bx0 - 20, by1 + 16)], "solid", 3, fill=RED)
    return c, {"moc_no": moc["moc_no"], "kks": moc["kks"], "tag": moc["tag"], "old": moc["old"], "new": new_value, "unit": moc["unit"], "worker": engineer["id"], "drawing": drawing, "rev": plant.drawings[drawing]["rev"]}


def taken_at(t0, at_s):
    """시나리오 기준 시각(`2026-11-04T14:20:00+09:00`) + 초 → 점검표의 현지 시각 `2026-11-04 14:21:05`"""
    import datetime

    t = datetime.datetime.fromisoformat(t0) + datetime.timedelta(seconds=at_s)
    return t.strftime("%Y-%m-%d %H:%M:%S")


def gauge_card(plant, rng, scan, when="2026-11-04 14:21:05"):
    """현장 계기 점검표 (손글씨 값 + 아날로그 게이지)"""
    c = Canvas(PW, PH, rng)
    worker = plant.people[scan["worker"]]
    eq = plant.eq[scan["kks"]]
    sector = plant.sectors[scan["sector"]]
    title = "현장 계기 점검표"
    f = font(BOLD, 44)
    tw = c.d.textlength(title, font=f)
    c.text((PW - tw) / 2, 90, title, 44, BOLD, kind="title")
    c.text(90, 165, CFG["card_sub"], 20, GOTHIC, fill=GRAY, kind="label")
    rows = [
        ("점검 일시", when),
        ("점검자", worker["name"]),
        ("사번", worker["id"]),
        ("관할 섹터", f"{sector['building']} {sector['label']}"),
        (CFG["card_code"], scan["kks"]),
        ("센서 태그", scan["tag"]),
        ("현장 실측치", f"{scan['value']:.1f}"),
        ("단위", scan["unit"]),
    ]
    x0, y0, label_w, value_w, row_h = 90, 230, 260, 800, 78
    c.d.rectangle((x0, y0, x0 + label_w + value_w, y0 + row_h * len(rows)), outline=INK, width=3)
    for i, (label, value) in enumerate(rows):
        y = y0 + row_h * i
        c.d.rectangle((x0, y, x0 + label_w, y + row_h), fill=SHADE, outline=INK, width=1)
        c.d.rectangle((x0 + label_w, y, x0 + label_w + value_w, y + row_h), outline=INK, width=1)
        c.text(x0 + 18, y + 24, label, 24, BOLD, kind="label")
        c.hand(x0 + label_w + 24, y + 18, value, 34, BLUE)
    # 아날로그 게이지
    gx, gy, r = 380, 1080, 190
    c.d.ellipse((gx - r, gy - r, gx + r, gy + r), outline=INK, width=5)
    # 눈금: MPa 는 0 ~ 40 (5 간격), bar 는 0 ~ 4 (0.5 간격)
    vmax, step = (4.0, 0.5) if scan["unit"] == "bar" else (40.0, 5)
    for i in range(int(round(vmax / step)) + 1):
        k = i * step
        a = math.radians(225 - 270 * k / vmax)
        c.d.line((gx + (r - 30) * math.cos(a), gy - (r - 30) * math.sin(a), gx + (r - 6) * math.cos(a), gy - (r - 6) * math.sin(a)), fill=INK, width=4)
        lx, ly = gx + (r - 58) * math.cos(a), gy - (r - 58) * math.sin(a)
        c.text(lx - 12, ly - 12, str(k) if isinstance(k, int) else f"{k:g}", 20, GOTHIC)
    a = math.radians(225 - 270 * scan["value"] / vmax)
    c.d.line((gx, gy, gx + (r - 40) * math.cos(a), gy - (r - 40) * math.sin(a)), fill=RED, width=6)
    c.d.ellipse((gx - 12, gy - 12, gx + 12, gy + 12), fill=INK)
    c.text(gx - 30, gy + 60, scan["unit"], 24, BOLD)
    c.add("label", (gx - r, gy - r, gx + r, gy + r), "게이지")
    c.text(640, 930, "현장 판독 메모", 24, BOLD, kind="label")
    c.hand(640, 980, CFG["card_memo"][0], 30, BLUE)
    c.hand(640, 1040, CFG["card_memo"][1], 30, BLUE)
    # 안내문
    guide = CFG["card_guide"]
    gy0 = 1330
    for i, line_text in enumerate(guide):
        c.text(90, gy0 + i * 30, line_text, 18, GOTHIC, fill=GRAY)
    c.add("guide", (90, gy0, 1150, gy0 + 90), "\n".join(guide))
    c.d.rectangle((760, 1480, 1150, 1620), outline=INK, width=2)
    c.text(780, 1490, "점검자 서명", 20, BOLD, kind="label")
    c.scribble(820, 1525, 260, 70, color=BLUE, text=worker["name"])
    return c


def scan_noise(a, rng):
    h, w = a.shape[:2]
    if rng.random() < 0.4:
        edge = rng.randint(6, 26)
        fade = np.linspace(rng.uniform(0.6, 0.85), 1.0, edge, dtype=np.float32)
        a[:, :edge] *= fade[None, :, None]
    if rng.random() < 0.25:
        y = rng.randint(h // 3, 2 * h // 3)
        a[y : y + 2] *= 0.88
    return a


def rotate_box(box, deg, w, h):
    cx, cy = w / 2, h / 2
    a = math.radians(-deg)
    xs, ys = [], []
    for x, y in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
        dx, dy = x - cx, y - cy
        xs.append(cx + dx * math.cos(a) - dy * math.sin(a))
        ys.append(cy + dx * math.sin(a) + dy * math.cos(a))
    return [int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1]


def scanned(canvas, rng):
    deg = rng.uniform(-0.8, 0.8)
    out = canvas.img.rotate(deg, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    out = out.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 0.5)))
    a = np.asarray(out).astype(np.float32)
    tint = np.array([rng.uniform(246, 255), rng.uniform(245, 254), rng.uniform(240, 252)], dtype=np.float32) / 255.0
    noise = np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, 2.0, a.shape)
    a = scan_noise(a * tint + noise, rng)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    gt = [{**g, "box": rotate_box(g["box"], deg, canvas.w, canvas.h)} for g in canvas.gt]
    return img, gt, deg


def save(path, img, gt, extra):
    img.save(path)
    with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({**extra, "width": img.width, "height": img.height, "gt": gt}, f, ensure_ascii=False, indent=1)
        f.write("\n")


def scan_effects(img, rng):
    """기울기 없이 스캐너 흐림 · 색조 · 잡음만 (A0 를 다시 스캔한 그림)"""
    out = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 0.4)))
    a = np.asarray(out).astype(np.float32)
    tint = np.array([rng.uniform(246, 255), rng.uniform(245, 254), rng.uniform(240, 252)], dtype=np.float32) / 255.0
    noise = np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, 2.0, a.shape)
    return Image.fromarray(np.clip(a * tint + noise, 0, 255).astype(np.uint8))


def a0_delta(plant, db, masters, field_seed=20261104):
    """A0 델타 실측용 그림 두 장 (out/a0): 바뀐 곳 없이 다시 스캔한 A0, PID-103-LAB 칸에 P3 Red-line 을 그려 다시 스캔한 A0.
    Red-line 은 현장 스캔(P3)과 같은 시드로 다시 그린 것이고, 바탕 A0 는 저장된 마스터 A0 그림입니다."""
    a0_dir = os.path.join(ROOT, "out", "a0")
    os.makedirs(a0_dir, exist_ok=True)
    for a0 in db.get("a0_drawings", []):
        base = Image.open(os.path.join(a0_dir, f"{a0['id']}.png")).convert("RGB")
        rescan = scan_effects(base, random.Random(f"{a0['id']}/rescan"))
        rescan.save(os.path.join(a0_dir, f"{a0['id']}-rescan.jpg"), quality=92)
        marked = base.copy()
        scan = next(x for s in json.load(open(os.path.join(ROOT, "core", "fixtures", "plant_scenarios.json"), encoding="utf-8"))["scenarios"] if s["id"] == "P3" for x in s["scans"])
        c, _ = redline(plant, random.Random(f"{field_seed}/P3/redline"), scan["new"])
        sheet = next(sh for sh in a0["sheets"] if sh["drawing"] == "PID-103-LAB")
        marked.paste(c.img, (sheet["x"], sheet["y"]))
        marked = scan_effects(marked, random.Random(f"{a0['id']}/redline"))
        marked.save(os.path.join(a0_dir, f"{a0['id']}-redline.jpg"), quality=92)
        print(f"A0 델타: {a0_dir}/{a0['id']}-rescan.jpg · -redline.jpg ({base.width} × {base.height} px)")


def a0_sheet(plant, a0, masters_dir, scale=1, seed=20261104):
    """A0 종합 도면 (Part 8-4). 마스터 도면들을 원장 배치(`a0_drawings`)대로 한 장에 앉힙니다.
    글자 크기는 마스터 그대로라 A0 전체 높이의 0.4 % 쯤입니다 (실제 A0 도면의 KKS 글씨 2.5 ~ 3.5 mm 와 같은 비율).
    `scale` 이 2 면 마스터를 같은 시드로 2 배 해상도로 다시 그려 앉힙니다 (300 DPI, 150 DPI 그림을 키우지 않음)."""
    W, H = a0["pixel_size"]
    c = Canvas(W, H, random.Random(a0["id"]), scale)
    c.d.rectangle((20, 20, W - 20, H - 20), outline=INK, width=6)
    c.d.rectangle((40, 40, W - 40, H - 40), outline=INK, width=2)
    c.text(160, 260, f"{a0['title']}  ·  A0 {a0['size_mm'][0]} × {a0['size_mm'][1]} mm  ·  {a0['dpi']} DPI", 64, BOLD, kind="label")
    c.text(160, 380, CFG["a0_note"], 40, GOTHIC, fill=GRAY, kind="label")
    gt = []
    for sh in a0["sheets"]:
        if scale == 1:
            img = Image.open(os.path.join(masters_dir, f"{sh['drawing']}.png")).convert("RGB")
        else:
            img = draw_master(plant, sh["drawing"], random.Random(f"{seed}/{sh['drawing']}"), scale=scale).img
        c.img.paste(img, (sh["x"] * scale, sh["y"] * scale))
        sw, shh = img.width // scale, img.height // scale
        c.d.rectangle((sh["x"] - 4, sh["y"] - 4, sh["x"] + sw + 4, sh["y"] + shh + 4), outline=INK, width=3)
    for e in plant.db["equipment"]:
        sh = next((s for s in a0["sheets"] if s["drawing"] == e["drawing"]), None)
        if sh is None:
            continue
        sw, shh = a0["sheet_px"]
        x0, y0, x1, y1 = e["bbox"]
        gt.append({"kks": e["kks"], "bbox": [round((sh["x"] + x0 * sw) / W, 5), round((sh["y"] + y0 * shh) / H, 5), round((sh["x"] + x1 * sw) / W, 5), round((sh["y"] + y1 * shh) / H, 5)]})
    # A0 자체 표제란 (오른쪽 아래, 비어 있는 칸)
    tx0, ty0, tx1, ty1 = 4846, 2630, 6846, 4030
    c.d.rectangle((tx0, ty0, tx1, ty1), outline=INK, width=4)
    c.text(tx0 + 60, ty0 + 80, f"도면번호: {a0['id']} ({a0['rev']})", 60, BOLD, kind="title")
    c.text(tx0 + 60, ty0 + 200, a0["title"], 48, BOLD, kind="label")
    c.text(tx0 + 60, ty0 + 300, f"격자 {a0['grid']['rows']} × {a0['grid']['cols']} 타일 · 겹침 {int(a0['grid']['overlap'] * 100)}%", 40, GOTHIC, fill=GRAY, kind="label")
    for i, line in enumerate(CFG["guide"]):
        c.text(tx0 + 60, ty0 + 520 + i * 70, line, 30, GOTHIC, fill=GRAY, kind="guide")
    return c, gt


NONE_TEXTS = ["주급수 유량", "KKS: 10LAB", "위치: 103동", "토출압력 28.5", "개도 65.0 %", "MPa", "급수동 2F", "AA102", "Rev.3", "도면번호", "연결점", "PID-103", "과열기", "°C", "t/h"]


def none_sample(d, rng, side):
    """심볼이 아닌 조각 (글자 · 배관 · 화살표 · 상자 모서리 · 점선 · 표 칸). 후보 추출이 도면에서 함께 건지는 것들입니다."""
    kind = rng.choice(["text", "text", "lines", "corner", "dashed", "table", "arrow"])
    w = rng.choice([1, 2, 3])
    if kind == "text":
        size = rng.randint(15, 30)
        y = rng.uniform(0.15, 0.55) * side
        for _ in range(rng.choice([1, 1, 2])):
            s = rng.choice(NONE_TEXTS)
            d.text((rng.uniform(-0.4, 0.1) * side, y), s, font=font(rng.choice([GOTHIC, BOLD]), size), fill=rng.choice([INK, INK, GRAY]))
            y += size * 1.45
    elif kind == "lines":
        for _ in range(rng.randint(1, 3)):
            if rng.random() < 0.5:
                y = rng.uniform(0.1, 0.9) * side
                d.line([(0, y), (side, y)], fill=INK, width=w + 1)
            else:
                x = rng.uniform(0.1, 0.9) * side
                d.line([(x, 0), (x, side)], fill=INK, width=w + 1)
    elif kind == "corner":
        x, y = rng.uniform(0.2, 0.6) * side, rng.uniform(0.2, 0.6) * side
        d.line([(x, side), (x, y), (side, y)], fill=INK, width=3)
        if rng.random() < 0.6:
            d.text((x + 10, y + 8), rng.choice(NONE_TEXTS), font=font(BOLD, 18), fill=INK)
    elif kind == "dashed":
        y = rng.uniform(0.3, 0.7) * side
        x = 0.0
        while x < side:
            d.line([(x, y), (x + 18, y)], fill=INK, width=2)
            x += 28
        if rng.random() < 0.5:
            d.line([(side / 2, 0), (side / 2, side)], fill=INK, width=3)
    elif kind == "table":
        step = rng.uniform(0.25, 0.45) * side
        y = rng.uniform(0, step)
        while y < side:
            d.line([(0, y), (side, y)], fill=INK, width=1)
            y += step
        d.line([(side * 0.45, 0), (side * 0.45, side)], fill=INK, width=1)
        d.text((4, step * 0.3), rng.choice(NONE_TEXTS), font=font(GOTHIC, 15), fill=INK)
    else:
        y = rng.uniform(0.3, 0.7) * side
        d.line([(0, y), (side * 0.7, y)], fill=INK, width=3)
        size = 14
        d.polygon([(side * 0.7 + size, y), (side * 0.7, y - size * 0.6), (side * 0.7, y + size * 0.6)], fill=INK)
        if rng.random() < 0.5:
            d.line([(side * 0.7 + size, y), (side * 0.7 + size, side)], fill=INK, width=3)


def symbol_samples(db, out_dir, split, seed, per_class, none_count):
    """SigLIP2 그림 사전용 심볼 표본. 크기 44 ~ 80 px · 획 2 ~ 4 px · 회전(밸브 · 차단기 · 변압기 · 터빈) · 흐림 · 잡음을 섞고,
    상자 테두리 · 글자 조각 · 배관이 가장자리에 걸린 표본도 둡니다. 학습(train)과 시험(test)은 시드가 다릅니다."""
    classes = [s["class"] for s in db["symbol_legend"]]
    rows = []
    for cls in classes + ["none"]:
        os.makedirs(os.path.join(out_dir, split, cls), exist_ok=True)
        for i in range(none_count if cls == "none" else per_class):
            rng = random.Random(f"{seed}/{split}/{cls}/{i}")
            s = rng.uniform(44, 80)
            side = int(s * rng.uniform(1.25, 1.6))
            big = side * 2
            tile = Image.new("RGB", (big, big), WHITE)
            d = ImageDraw.Draw(tile)
            if cls == "none":
                none_sample(d, rng, big)
            else:
                draw_symbol(d, cls, big / 2, big / 2, s, rng.choice([2, 3, 3, 4]), INK, rng.choice([0, 0, 1]))
                ctx = rng.random()
                if ctx < 0.2:  # 상자 테두리가 가장자리에 걸림
                    m = big / 2 + side / 2 - rng.uniform(2, 8)
                    d.line([(0, m), (big, m)], fill=INK, width=3) if rng.random() < 0.5 else d.line([(m, 0), (m, big)], fill=INK, width=3)
                elif ctx < 0.4:  # 왼쪽에 글자 조각
                    d.text((big / 2 - side / 2 - rng.uniform(30, 60), big / 2 - side * 0.35), rng.choice(NONE_TEXTS), font=font(GOTHIC, rng.randint(15, 21)), fill=INK)
                elif ctx < 0.5:  # 배관이 심볼에 붙음
                    d.line([(0, big / 2), (big / 2 - s * 0.4, big / 2)], fill=INK, width=3)
            angle = 0.0
            if cls in ("valve", "breaker", "transformer") and rng.random() < 0.3:
                angle = 90.0
            elif cls == "turbine" and rng.random() < 0.3:
                tile = tile.transpose(Image.FLIP_LEFT_RIGHT)
            angle += rng.uniform(-4, 4)
            tile = tile.rotate(angle, resample=Image.BICUBIC, fillcolor=WHITE)
            jx, jy = rng.uniform(-0.06, 0.06) * side, rng.uniform(-0.06, 0.06) * side
            x0, y0 = int(big / 2 - side / 2 + jx), int(big / 2 - side / 2 + jy)
            img = tile.crop((x0, y0, x0 + side, y0 + side))
            img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.0, 0.7)))
            a = np.asarray(img).astype(np.float32) + np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, rng.uniform(0, 4), (side, side, 3))
            img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
            rel = f"{split}/{cls}/{i:03d}.png"
            img.save(os.path.join(out_dir, rel))
            rows.append({"path": rel, "class": cls, "size": round(s, 1)})
    with open(os.path.join(out_dir, f"{split}.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"split": split, "seed": seed, "classes": classes + ["none"], "samples": rows}, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return len(rows)


def damaged_sheets(plant, out_dir, seed):
    """명판 훼손 도면 (KKS 없는 판독 시험용). 마스터와 같은 배치에 훼손 정도 1 ~ 3 을 모든 상자에 적용하고 스캔 잡음(회전 없음)을 더합니다."""
    for level in (1, 2, 3):
        folder = os.path.join(out_dir, "damaged", f"L{level}")
        os.makedirs(folder, exist_ok=True)
        for d in plant.db["drawings"]:
            rng = random.Random(f"{seed}/{d['id']}")
            c = draw_master(plant, d["id"], rng, damage=level)
            nrng = random.Random(f"{seed}/{d['id']}/noise/{level}")
            img = c.img.filter(ImageFilter.GaussianBlur(nrng.uniform(0.2, 0.5)))
            a = np.asarray(img).astype(np.float32) + np.random.default_rng(nrng.randint(0, 1 << 30)).normal(0, 2.0, (c.h, c.w, 3))
            img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
            eq = [{"kks": e["kks"], "kind": e["kind"], "bbox": e["bbox"]} for e in plant.db["equipment"] if e["drawing"] == d["id"]]
            save(os.path.join(folder, f"{d['id']}.png"), img, c.gt, {"drawing": d["id"], "level": level, "equipment": eq, "symbols": c.symbols})


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--a0-dpi":
        # A0 종합도만 배율을 바꿔 다시 그립니다 (마스터 · 현장 스캔은 그대로)
        dpi = int(sys.argv[2])
        db = json.load(open(SEED, encoding="utf-8"))
        plant = Plant(db)
        a0_dir = os.path.join(ROOT, "out", "a0")
        os.makedirs(a0_dir, exist_ok=True)
        for a0 in db.get("a0_drawings", []):
            scale = dpi // a0["dpi"]
            assert scale * a0["dpi"] == dpi and scale >= 1, "A0 원장 DPI 의 정수배만 됩니다"
            c, gt = a0_sheet(plant, a0, os.path.join(ROOT, "core", "fixtures", "drawings"), scale)
            img = c.img.convert("P", palette=Image.ADAPTIVE, colors=64)
            path = os.path.join(a0_dir, f"{a0['id']}@{dpi}dpi.png")
            save(path, img, c.gt, {"drawing": a0["id"], "rev": a0["rev"], "dpi": dpi, "scale": scale, "equipment": gt, "grid": a0["grid"]})
            print(f"A0 {dpi} DPI: {path} ({img.width} × {img.height} px)")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--a0-delta":
        db = json.load(open(SEED, encoding="utf-8"))
        a0_delta(Plant(db), db, os.path.join(ROOT, "core", "fixtures", "drawings"))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--symbols":
        # 심볼 표본과 훼손 도면만 (마스터 도면은 그대로)
        db = json.load(open(SEED, encoding="utf-8"))
        out = os.path.join(ROOT, "out", "symbols")
        n_train = symbol_samples(db, out, "train", 20261104, 40, 120)
        n_test = symbol_samples(db, out, "test", 20261231, 20, 60)
        damaged_sheets(Plant(db), out, 20261104)
        print(f"심볼 표본: 학습 {n_train} · 시험 {n_test} · 훼손 도면 3단계 × {len(db['drawings'])}장 → {out}")
        return
    global CFG, LANG
    raw_args = sys.argv[1:]
    args = []
    i = 0
    while i < len(raw_args):
        if raw_args[i] == "--lang" and i + 1 < len(raw_args):
            LANG = raw_args[i + 1]
            i += 2
        elif raw_args[i] == "--domain" and i + 1 < len(raw_args):
            CFG = DOMAINS[raw_args[i + 1]]
            i += 2
        else:
            args.append(raw_args[i])
            i += 1
    if LANG == "en":
        # 영어 화면용 마스터만 (그림만: 배관 · 심볼 좌표와 판독 정답은 한국어 마스터의 JSON 이 그대로 맞습니다)
        masters = args[0] if len(args) > 0 else os.path.join(ROOT, "core", "fixtures", "drawings", "en")
        seed = int(args[1]) if len(args) > 1 else 20261104
        os.makedirs(masters, exist_ok=True)
        db = json.load(open(CFG["seed"], encoding="utf-8"))
        plant = Plant(db)
        for d in db["drawings"]:
            c = draw_master(plant, d["id"], random.Random(f"{seed}/{d['id']}"))
            c.img.convert("P", palette=Image.ADAPTIVE, colors=64).save(os.path.join(masters, f"{d['id']}.png"))
        print(f"영어 마스터 도면 {len(db['drawings'])}장: {masters}")
        return
    masters = args[0] if len(args) > 0 else os.path.join(ROOT, "core", "fixtures", "drawings")
    field = args[1] if len(args) > 1 else os.path.join(ROOT, "out", "field")
    seed = int(args[2]) if len(args) > 2 else 20261104
    os.makedirs(masters, exist_ok=True)
    os.makedirs(field, exist_ok=True)
    db = json.load(open(CFG["seed"], encoding="utf-8"))
    plant = Plant(db)
    for d in db["drawings"]:
        c = draw_master(plant, d["id"], random.Random(f"{seed}/{d['id']}"))
        # 앱에 들어가는 파일이라 팔레트로 줄여 저장합니다.
        img = c.img.convert("P", palette=Image.ADAPTIVE, colors=64)
        save(os.path.join(masters, f"{d['id']}.png"), img, c.gt, {"drawing": d["id"], "rev": d["rev"], "pipes": c.pipes, "symbols": c.symbols})
    # A0 종합 도면은 크고(수 MB) 마스터에서 다시 만들 수 있어 저장소에 넣지 않습니다 (out/a0).
    a0_dir = os.path.join(os.path.dirname(field), "a0")
    os.makedirs(a0_dir, exist_ok=True)
    for a0 in db.get("a0_drawings", []):
        c, gt = a0_sheet(plant, a0, masters)
        img = c.img.convert("P", palette=Image.ADAPTIVE, colors=64)
        save(os.path.join(a0_dir, f"{a0['id']}.png"), img, c.gt, {"drawing": a0["id"], "rev": a0["rev"], "equipment": gt, "grid": a0["grid"]})
    scenarios = json.load(open(os.path.join(ROOT, "core", "fixtures", CFG["scenarios"]), encoding="utf-8"))["scenarios"]
    for s in scenarios:
        for scan in s["scans"]:
            rng = random.Random(f"{seed}/{s['id']}/{scan['kind']}")
            if scan["kind"] == "redline":
                c, truth = redline(plant, rng, scan["new"], scan["drawing"], scan["moc_no"])
                # 스캔 잡음 · 기울기 없는 원본 (델타 판독의 정답). 난수를 쓰지 않아 스캔 그림은 그대로입니다.
                c.img.save(os.path.join(field, os.path.splitext(scan["image"])[0] + "_clean.png"))
            else:
                c = gauge_card(plant, rng, scan, taken_at(s["t0"], scan["at_s"]))
                truth = {k: scan[k] for k in ("kks", "tag", "value", "unit", "worker", "sector")}
            img, gt, deg = scanned(c, rng)
            save(os.path.join(field, scan["image"]), img, gt, {"scenario": s["id"], "kind": scan["kind"], "skew": round(deg, 3), "truth": truth})
    print(f"마스터 도면 {len(db['drawings'])}장: {masters}")
    print(f"현장 스캔: {field}")
    print(f"A0 종합 도면: {a0_dir}")


if __name__ == "__main__":
    main()
