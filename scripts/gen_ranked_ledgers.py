"""산업 도면 사용 순위 1~3위 도메인 원장 시드 생성기 (`building_mep`, `electrical`, `fire_safety`).

각 시드는 `blueprint-sandbox/core/src/lattice.rs` 및 `scenario.rs` 의 모든 불변식을 만족합니다:
  - 5개 섹터가 `Sector::from_key` 1~5번 슬롯과 1:1 대응
  - 5개 마스터 도면 (각 도면별 `ignore_zones` 포함)
  - >= 30개 설비 (12글자 BIM/IEC/NFPA 코드 규칙 준수)
  - 모든 센서의 `&tag[..8] == &kks[..8]`
  - 도면 간 모든 간선(`from.drawing != to.drawing`)마다 `connectors` 점프 연결점 포함
  - `aop` 에 `role: "flatline"` 과 `role: "spike"` 공통 절차서 포함
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "core" / "fixtures"

FLOORS = [
    {"code": "B1F", "label": "지하 1층", "elevation_m": -5.0},
    {"code": "1F", "label": "1층", "elevation_m": 0.0},
    {"code": "2F", "label": "2층", "elevation_m": 6.0},
    {"code": "3F", "label": "3층", "elevation_m": 12.0},
    {"code": "RF", "label": "옥상", "elevation_m": 18.0},
    {"code": "OUT", "label": "옥외", "elevation_m": 0.0},
]

SYMBOL_LEGEND = [
    {"class": "pump", "label": "펌프", "shape": "원 + 삼각 받침 + 토출구", "kinds": ["pump", "fire_pump"]},
    {"class": "valve", "label": "밸브", "shape": "나비넥타이 (▷◁)", "kinds": ["valve", "sprinkler", "hydrant"]},
    {"class": "fan", "label": "팬 · 공조기", "shape": "원 + 날개", "kinds": ["fan", "ahu", "damper"]},
    {"class": "exchanger", "label": "열교환기 · 칠러", "shape": "원 + 지그재그 관", "kinds": ["exchanger", "chiller"]},
    {"class": "vessel", "label": "용기 · 탱크 · 헤드", "shape": "세로 캡슐", "kinds": ["tank", "manifold", "sensor"]},
    {"class": "breaker", "label": "차단기 · 개폐기", "shape": "사각 + X", "kinds": ["breaker"]},
    {"class": "transformer", "label": "변압기", "shape": "겹친 원 두 개", "kinds": ["transformer"]},
    {"class": "generator", "label": "발전기", "shape": "원 + 사인파", "kinds": ["generator"]},
    {"class": "panel", "label": "배전반 · 수신기 · 제어반", "shape": "사각 + 가로줄", "kinds": ["panel", "motor", "alarm_panel"]},
]

# Grid positions matching scripts/gen_pid_drawings.py COL_X / ROW_Y
BOXES = [
    [0.14, 0.13, 0.305, 0.255],
    [0.325, 0.13, 0.49, 0.255],
    [0.51, 0.13, 0.675, 0.255],
    [0.695, 0.13, 0.86, 0.255],
    [0.14, 0.31, 0.305, 0.435],
    [0.325, 0.31, 0.49, 0.435],
    [0.51, 0.31, 0.675, 0.435],
    [0.695, 0.31, 0.86, 0.435],
    [0.14, 0.49, 0.305, 0.615],
    [0.325, 0.49, 0.49, 0.615],
    [0.51, 0.49, 0.675, 0.615],
    [0.695, 0.49, 0.86, 0.615],
]


def add_connectors(eq_list, edges):
    eq_map = {e["kks"]: e for e in eq_list}
    seen = set()
    conns = []
    idx = 1
    for ed in edges:
        a, b = eq_map[ed["from"]], eq_map[ed["to"]]
        if a["drawing"] != b["drawing"]:
            pair = (a["kks"], b["kks"])
            if pair in seen:
                continue
            seen.add(pair)
            conns.append({
                "id": f"OPC-{idx:03d}",
                "from": a["kks"],
                "to": b["kks"],
                "out_bbox": [0.882, 0.13 + ((idx - 1) % 3) * 0.18, 0.988, 0.23 + ((idx - 1) % 3) * 0.18],
                "in_bbox": [0.012, 0.13 + ((idx - 1) % 3) * 0.18, 0.118, 0.23 + ((idx - 1) % 3) * 0.18],
            })
            idx += 1
    return conns


def build_building_mep():
    sectors = [
        {"key": "arch_struct", "code": "Sector01Arch", "building": "본관 코어", "label": "건축 코어·기계실", "kks": "BM1Z01", "drawing": "ARC-401-COR", "blurb": "지하 기계실 코어 · 열교환기 · 급수 가압부스터"},
        {"key": "hvac_ahu", "code": "Sector02Hvac", "building": "공조기실", "label": "공조기(AHU)·덕트", "kks": "BM1Z02", "drawing": "HVC-402-AHU", "blurb": "메인 공조기 AHU · 급기/배기팬 · VAV 댐퍼"},
        {"key": "chilled_plumb", "code": "Sector03Plumb", "building": "열원배관실", "label": "냉온수·위생 배관", "kks": "BM1Z03", "drawing": "PLB-403-CHW", "blurb": "냉온수 펌프 · 유량조절밸브 · 바이패스 · 환수 헤더"},
        {"key": "bms_power", "code": "Sector04Bms", "building": "중앙감시실", "label": "빌딩 자동제어·수배전", "kks": "BM1Z04", "drawing": "BMS-404-PWR", "blurb": "BMS 중앙감시반 · 동력 MCC · 저압 분전반"},
        {"key": "safety_env", "code": "Sector05Env", "building": "지하주차장", "label": "환기·배수·환경", "kks": "BM1Z05", "drawing": "ENV-405-FAN", "blurb": "제트팬 급배기 · CO 감지기 · 집수정 배수펌프"},
    ]
    drawings = [
        {"id": "ARC-401-COR", "sector": "arch_struct", "title": "건축 코어 및 기계실 장비 배치도", "rev": "Rev.2", "issued": "2026-08-12", "signer": "FE-402", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "HVC-402-AHU", "sector": "hvac_ahu", "title": "공조기(AHU) 급배기 덕트 계통도", "rev": "Rev.3", "issued": "2026-09-05", "signer": "FE-402", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "PLB-403-CHW", "sector": "chilled_plumb", "title": "냉온수 배관 및 유량조절 계통도", "rev": "Rev.4", "issued": "2026-09-18", "signer": "FE-402", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "BMS-404-PWR", "sector": "bms_power", "title": "빌딩 자동제어(BMS) 및 수배전 계통도", "rev": "Rev.2", "issued": "2026-06-20", "signer": "FE-418", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "ENV-405-FAN", "sector": "safety_env", "title": "지하주차장 환기 · 배수 설비 계통도", "rev": "Rev.2", "issued": "2026-07-09", "signer": "FE-418", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
    ]
    raw_eq = [
        # ARC-401-COR (6)
        ("BM1COR10HX01", "중앙 판형 열교환기 A", "arch_struct", "B1F", "ARC-401-COR", "exchanger"),
        ("BM1COR10CH01", "터보 냉동기 A", "arch_struct", "B1F", "ARC-401-COR", "chiller"),
        ("BM1COR10TK01", "축열조 팽창탱크", "arch_struct", "B1F", "ARC-401-COR", "tank"),
        ("BM1COR10AP01", "급수 부스터 펌프", "arch_struct", "B1F", "ARC-401-COR", "pump"),
        ("BM1COR20HX01", "열교환기 B (예비)", "arch_struct", "B1F", "ARC-401-COR", "exchanger"),
        ("BM1COR20AP01", "생활용수 순환펌프", "arch_struct", "B1F", "ARC-401-COR", "pump"),
        # HVC-402-AHU (6)
        ("BM1AHU10AN01", "메인 공조기 AHU-01", "hvac_ahu", "2F", "HVC-402-AHU", "ahu"),
        ("BM1AHU20AN01", "보조 공조기 AHU-02", "hvac_ahu", "3F", "HVC-402-AHU", "ahu"),
        ("BM1AHU10DM01", "전외기 댐퍼", "hvac_ahu", "2F", "HVC-402-AHU", "damper"),
        ("BM1AHU10VV01", "실내 VAV 가변풍량 박스", "hvac_ahu", "2F", "HVC-402-AHU", "valve"),
        ("BM1AHU10FN01", "환기 배기팬", "hvac_ahu", "RF", "HVC-402-AHU", "fan"),
        ("BM1AHU10MF01", "공조 급기헤더", "hvac_ahu", "2F", "HVC-402-AHU", "manifold"),
        # PLB-403-CHW (7)
        ("BM1CHW10AP01", "냉온수 1차 순환펌프 A", "chilled_plumb", "B1F", "PLB-403-CHW", "pump"),
        ("BM1CHW20AA02", "AHU 코일 유량조절밸브", "chilled_plumb", "2F", "PLB-403-CHW", "valve"),
        ("BM1CHW20AA03", "냉온수 우회(바이패스)밸브", "chilled_plumb", "2F", "PLB-403-CHW", "valve"),
        ("BM1CHW10MF01", "냉수 공급 헤더", "chilled_plumb", "B1F", "PLB-403-CHW", "manifold"),
        ("BM1CHW20MF01", "냉수 환수 헤더", "chilled_plumb", "B1F", "PLB-403-CHW", "manifold"),
        ("BM1CHW20AP01", "냉온수 순환펌프 B", "chilled_plumb", "B1F", "PLB-403-CHW", "pump"),
        ("BM1CHW10TK01", "배관 밀폐팽창탱크", "chilled_plumb", "1F", "PLB-403-CHW", "tank"),
        # BMS-404-PWR (6)
        ("BM1BMS10PN01", "BMS 중앙감시 제어반", "bms_power", "1F", "BMS-404-PWR", "panel"),
        ("BM1PWR10TR01", "수전 변압기 TR-1", "bms_power", "B1F", "BMS-404-PWR", "transformer"),
        ("BM1PWR10CB01", "저압 주배전반 ACB", "bms_power", "B1F", "BMS-404-PWR", "breaker"),
        ("BM1PWR20CB01", "기계실 동력 MCC반", "bms_power", "B1F", "BMS-404-PWR", "panel"),
        ("BM1PWR10GN01", "비상 디젤 발전기", "bms_power", "OUT", "BMS-404-PWR", "generator"),
        ("BM1PWR20TR01", "조명 변압기 TR-2", "bms_power", "1F", "BMS-404-PWR", "transformer"),
        # ENV-405-FAN (6) -> total 31
        ("BM1ENV10FN01", "지하주차장 배기팬 A", "safety_env", "B1F", "ENV-405-FAN", "fan"),
        ("BM1ENV20FN01", "지하주차장 급기팬 B", "safety_env", "B1F", "ENV-405-FAN", "fan"),
        ("BM1ENV10AP01", "집수정 배수펌프 A", "safety_env", "B1F", "ENV-405-FAN", "pump"),
        ("BM1ENV10SN01", "주차장 CO 농도 감지기", "safety_env", "B1F", "ENV-405-FAN", "sensor"),
        ("BM1ENV20AP01", "집수정 배수펌프 B", "safety_env", "B1F", "ENV-405-FAN", "pump"),
        ("BM1ENV10TK01", "우수 저류조", "safety_env", "B1F", "ENV-405-FAN", "tank"),
    ]
    by_drw = {}
    equipment = []
    for kks, name, sec, flr, drw, kind in raw_eq:
        i = by_drw.get(drw, 0)
        by_drw[drw] = i + 1
        equipment.append({"kks": kks, "name": name, "sector": sec, "floor": flr, "drawing": drw, "kind": kind, "bbox": BOXES[i]})

    sensors = [
        {"tag": "BM1CHW10CP01", "kks": "BM1CHW10AP01", "label": "냉온수 펌프 토출압", "unit": "bar", "normal": 3.4, "alarm_high": 3.8, "trip_high": 4.8, "deadband": 0.03, "max_slew": 1.0},
        {"tag": "BM1CHW20CG02", "kks": "BM1CHW20AA02", "label": "코일 조절밸브 개도", "unit": "%", "normal": 78.0, "alarm_low": 45.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "BM1CHW20CF01", "kks": "BM1CHW20AA02", "label": "AHU 냉온수 유량", "unit": "LPM", "normal": 950.0, "alarm_low": 700.0, "deadband": 10.0, "max_slew": 500.0},
        {"tag": "BM1CHW20CG03", "kks": "BM1CHW20AA03", "label": "우회밸브 개도", "unit": "%", "normal": 0.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "BM1AHU10CT01", "kks": "BM1AHU10AN01", "label": "공조기 급기 온도", "unit": "°C", "normal": 16.0, "alarm_high": 23.0, "trip_high": 28.0, "deadband": 0.2, "max_slew": 3.0},
        {"tag": "BM1AHU10CP01", "kks": "BM1AHU10AN01", "label": "공조기 덕트 정압", "unit": "Pa", "normal": 240.0, "alarm_low": 160.0, "trip_low": 100.0, "deadband": 3.0, "max_slew": 150.0},
        {"tag": "BM1COR10CT01", "kks": "BM1COR10CH01", "label": "냉동기 출구 냉수 온도", "unit": "°C", "normal": 7.0, "alarm_high": 11.5, "trip_high": 15.0, "deadband": 0.15, "max_slew": 2.5},
        {"tag": "BM1COR10CP01", "kks": "BM1COR10AP01", "label": "급수 부스터 토출압", "unit": "bar", "normal": 4.8, "alarm_low": 3.2, "deadband": 0.05, "max_slew": 1.5},
        {"tag": "BM1AHU20CT01", "kks": "BM1AHU20AN01", "label": "보조 AHU 급기 온도", "unit": "°C", "normal": 16.5, "alarm_high": 24.0, "deadband": 0.2, "max_slew": 3.0},
        {"tag": "BM1PWR20CE01", "kks": "BM1PWR20CB01", "label": "MCC 동력반 전류", "unit": "A", "normal": 320.0, "alarm_high": 420.0, "trip_high": 480.0, "deadband": 4.0, "max_slew": 180.0},
        {"tag": "BM1ENV10CE01", "kks": "BM1ENV10FN01", "label": "주차장 배기팬 전류", "unit": "A", "normal": 180.0, "alarm_low": 120.0, "deadband": 3.0, "max_slew": 120.0},
        {"tag": "BM1ENV10CQ01", "kks": "BM1ENV10SN01", "label": "주차장 CO 농도", "unit": "ppm", "normal": 8.0, "alarm_high": 25.0, "trip_high": 50.0, "deadband": 0.4, "max_slew": 8.0},
        {"tag": "BM1ENV10CL01", "kks": "BM1ENV10AP01", "label": "집수정 수위", "unit": "%", "normal": 35.0, "alarm_high": 75.0, "trip_high": 90.0, "deadband": 0.5, "max_slew": 10.0},
    ]
    edges = [
        {"from": "BM1PWR10TR01", "to": "BM1PWR10CB01", "medium": "power", "label": "저압 간선", "lag": [0.0, 0.2]},
        {"from": "BM1PWR10CB01", "to": "BM1PWR20CB01", "medium": "power", "label": "MCC 전원", "lag": [0.0, 0.2]},
        {"from": "BM1PWR20CB01", "to": "BM1CHW10AP01", "medium": "power", "label": "펌프 동력", "lag": [0.0, 0.5]},
        {"from": "BM1PWR20CB01", "to": "BM1ENV10FN01", "medium": "power", "label": "배기팬 동력", "lag": [0.0, 0.5]},
        {"from": "BM1COR10CH01", "to": "BM1COR10HX01", "medium": "chilled_water", "label": "1차 냉수", "lag": [1.0, 6.0]},
        {"from": "BM1COR10HX01", "to": "BM1CHW10AP01", "medium": "hot_water", "label": "냉온수 순환", "lag": [1.0, 5.0]},
        {"from": "BM1CHW10AP01", "to": "BM1CHW20AA02", "medium": "hot_water", "label": "공조 코일 공급", "lag": [0.4, 2.5]},
        {"from": "BM1CHW10AP01", "to": "BM1CHW20AA03", "medium": "hot_water", "label": "우회 공급", "lag": [0.4, 2.5]},
        {"from": "BM1CHW20AA02", "to": "BM1AHU10AN01", "medium": "hot_water", "label": "AHU 냉수 코일", "lag": [2.0, 8.0], "flow_tag": "BM1CHW20CF01"},
        {"from": "BM1CHW20AA03", "to": "BM1AHU10AN01", "medium": "hot_water", "label": "우회 냉수 코일", "lag": [2.0, 8.0]},
        {"from": "BM1AHU10AN01", "to": "BM1AHU10VV01", "medium": "airflow", "label": "주덕트 급기", "lag": [1.0, 7.0]},
        {"from": "BM1ENV10FN01", "to": "BM1ENV10SN01", "medium": "airflow", "label": "주차장 환기", "lag": [2.0, 12.0]},
    ]
    return {
        "version": 1,
        "as_of": "2026-11-04",
        "note": "합성 건축·공조 MEP 원장 시드 (산업 도면 순위 1위). 실제 건물이 아닙니다.",
        "plant": {
            "name": "스마트 빌딩 랜드마크 A동 (합성)",
            "kind": "1위 · 건축 · 구조 · 공조 설비 (BIM MEP)",
            "units": [{"code": "BM1", "label": "본관타워", "capacity_mw": 45}, {"code": "BM2", "label": "별관", "capacity_mw": 15}],
            "domain": "building_mep",
            "code_scheme": "bim",
            "terms": {
                "code": "BIM 설비코드",
                "procedure": "SOP",
                "procedure_long": "설비 표준운영절차서(SOP)",
                "change": "MOP",
                "telemetry": "BMS",
                "control_room": "중앙감시실(BMS)",
                "drawing": "BIM·MEP",
                "site": "스마트 빌딩",
                "field_worker": "설비 기사",
                "trip": "정지",
                "supervisor": "시설팀장",
                "archive_prefix": "BMS",
                "permit": "PTW · LOTO",
                "bypass": "냉온수 우회밸브",
                "console_title": "건축 · 공조 MEP 중앙감시 콘솔",
                "kiosk_title": "건축 · 공조 설비 현장 점검 단말",
            },
        },
        "sectors": sectors,
        "floors": FLOORS,
        "drawings": drawings,
        "equipment": equipment,
        "sensors": sensors,
        "edges": edges,
        "connectors": add_connectors(equipment, edges),
        "voting": [{"tag": "BM1AHU10CP01", "logic": "2oo3", "channels": ["A", "B", "C"], "tolerance": 12.0}],
        "moc": [
            {"moc_no": "MOP-2026-4104", "kks": "BM1CHW10AP01", "tag": "BM1CHW10CP01", "param": "alarm_high", "old": 3.8, "new": 4.2, "unit": "bar", "design_limit": 4.8, "approved_by": "FE-402", "approved_on": "2026-11-03", "status": "approved", "reason": "동계 난방·가압 펌프 양정 상향에 따른 펌프 토출압 경보 기준 조정"}
        ],
        "personnel": [
            {"id": "BM-201", "name": "김시설", "role": "시설팀장", "authorized_sectors": ["*"]},
            {"id": "FE-402", "name": "오준석", "role": "건축기계 책임자", "authorized_sectors": ["arch_struct", "hvac_ahu", "chilled_plumb"]},
            {"id": "FE-418", "name": "한수진", "role": "전기·BMS 책임자", "authorized_sectors": ["bms_power", "safety_env"]},
            {"id": "FE-405", "name": "이현장", "role": "설비 기사", "authorized_sectors": ["*"]},
        ],
        "aop": [
            {"id": "SOP-402-AHU", "title": "공조기 급기 온도 상승 · 냉온수 조절밸브 고착", "sectors": ["hvac_ahu", "chilled_plumb"], "triggers": ["BM1AHU10CT01", "BM1CHW20CG02"], "steps": ["냉온수 우회밸브를 열어 코일 유량을 회복한다", "조절밸브 액추에이터를 점검한다"], "risk_actions": ["냉온수 우회밸브 개방"], "high_risk": True},
            {"id": "SOP-402-DUC", "title": "공조기 덕트 정압 전송기 편차", "sectors": ["hvac_ahu"], "triggers": ["BM1AHU10CP01"], "steps": ["덕트 정압 전송기 채널 편차 보정 및 현장 차압계 확인"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-401-COR", "title": "급수 부스터 · 코어 열원 이상 (고위험)", "sectors": ["arch_struct", "bms_power"], "triggers": ["BM1PWR20CE01"], "steps": ["동력 MCC 차단기 과전류 원인을 현장 점검하고 예비 계통으로 절체한다"], "risk_actions": ["MCC 주간선 차단"], "high_risk": True},
            {"id": "SOP-405-ENV", "title": "주차장 배기팬 전류 저하 · 실내 CO 상승 선행 경보", "sectors": ["safety_env"], "triggers": ["BM1ENV10CE01", "BM1ENV10CQ01"], "steps": ["예비 배기팬을 기동하고 급기 댐퍼를 전면 개방한다"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-COM-FLT", "title": "BMS 계측값 고정 (동결)", "sectors": ["*"], "triggers": [], "steps": ["고정된 BMS 포인트를 감시 제외 후 현장 점검"], "risk_actions": [], "high_risk": False, "role": "flatline"},
            {"id": "SOP-COM-SPK", "title": "순간 잡음 (스파이크)", "sectors": ["*"], "triggers": [], "steps": ["잡음 필터링 후 배선 접지 점검"], "risk_actions": [], "high_risk": False, "role": "spike"},
        ],
        "a0_drawings": [],
        "interlocks": [
            {
                "aop_id": "SOP-402-AHU",
                "target": "BM1CHW20AA02",
                "fault": "VALVE_STUCK_LOW",
                "steps": [
                    {"no": 1, "req_depth": -1, "kks": "BM1CHW10AP01", "check": {"kind": "below", "tag": "BM1CHW10CP01", "value": 4.5}, "text": "상류 순환펌프 토출압 4.5 bar 이하 확인"},
                    {"no": 2, "req_depth": 0, "kks": "BM1CHW20AA03", "check": {"kind": "at_least", "tag": "BM1CHW20CG03", "value": 50.0}, "text": "우회밸브 50% 이상 개방 확인"},
                    {"no": 3, "req_depth": 0, "kks": "BM1CHW20AA02", "check": {"kind": "loto"}, "text": "현장 LOTO 점검표 서명 확인"},
                ],
            }
        ],
        "symbol_legend": SYMBOL_LEGEND,
        "history": [{"date": "2026-09-18", "drawing": "PLB-403-CHW", "kind": "revision", "rev": "Rev.4", "note": "공조 냉수 코일 밸브 사양 개정"}],
        "physics": {
            "valve": "BM1CHW20AA02",
            "bypass": "BM1CHW20AA03",
            "tag_valve": "BM1CHW20CG02",
            "tag_bypass": "BM1CHW20CG03",
            "tag_flow": "BM1CHW20CF01",
            "tag_pump": "BM1CHW10CP01",
            "tag_hot": "BM1AHU10CT01",
            "qd": 950.0,
            "u0": 0.78,
            "kb": 0.42,
            "p0": 3.4,
            "p_gain": 0.7,
            "t0": 16.0,
            "tin": 6.0,
            "m": 12000.0,
            "advection_ms": 4000,
            "shown": ["BM1CHW20CG02", "BM1CHW20CG03", "BM1CHW20CF01", "BM1CHW10CP01", "BM1AHU10CT01"],
            "drift_tag": "BM1AHU10CP01",
            "drift_bias": -110.0,
        },
    }


def build_electrical():
    sectors = [
        {"key": "hv_substation", "code": "Sector01HV", "building": "특고압 수변전동", "label": "22.9kV 수변전실", "kks": "EL1Z01", "drawing": "SLD-201-HV", "blurb": "22.9kV 수전 VCB · 주변압기 TR · MOF 계기"},
        {"key": "main_switchgear", "code": "Sector02SWG", "building": "주배전반실", "label": "저압 주배전반", "kks": "EL1Z02", "drawing": "SLD-202-SWG", "blurb": "주모선 ACB · 역률 콘덴서 · 계통 연계반"},
        {"key": "mcc_motor", "code": "Sector03MCC", "building": "동력반실", "label": "동력 MCC · 모터 부하", "kks": "EL1Z03", "drawing": "WIR-203-MCC", "blurb": "전동기 제어반(MCC) · 인버터 VFD · 유압밸브/부하"},
        {"key": "lighting_panel", "code": "Sector04PNL", "building": "분전반 구역", "label": "전등 · 전열 분전반", "kks": "EL1Z04", "drawing": "WIR-204-PNL", "blurb": "층별 분전반 · 누전차단기 ELB · 변압기 냉각팬"},
        {"key": "emergency_ground", "code": "Sector05EMG", "building": "비상발전동", "label": "비상발전 · UPS · 접지", "kks": "EL1Z05", "drawing": "SLD-205-EMG", "blurb": "비상 디젤발전기 · ATS · UPS · 접지 감시반"},
    ]
    drawings = [
        {"id": "SLD-201-HV", "sector": "hv_substation", "title": "22.9kV 특고압 수변전 단선결선도", "rev": "Rev.3", "issued": "2026-08-25", "signer": "FE-202", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "SLD-202-SWG", "sector": "main_switchgear", "title": "380V 주배전반 · 모선 결선도", "rev": "Rev.2", "issued": "2026-09-01", "signer": "FE-202", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WIR-203-MCC", "sector": "mcc_motor", "title": "동력 MCC 및 VFD 배선 계통도", "rev": "Rev.4", "issued": "2026-09-22", "signer": "FE-202", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WIR-204-PNL", "sector": "lighting_panel", "title": "전등 · 전열 분전반 배선 계통도", "rev": "Rev.2", "issued": "2026-07-14", "signer": "FE-218", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "SLD-205-EMG", "sector": "emergency_ground", "title": "비상 발전 · UPS · 접지 계통도", "rev": "Rev.2", "issued": "2026-06-30", "signer": "FE-218", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
    ]
    raw_eq = [
        ("EL1HVS10CB01", "22.9kV 인입 VCB-01", "hv_substation", "1F", "SLD-201-HV", "breaker"),
        ("EL1HVS10TR01", "주변압기 #1 (22.9kV/380V)", "hv_substation", "1F", "SLD-201-HV", "transformer"),
        ("EL1HVS20TR01", "주변압기 #2 (예비)", "hv_substation", "1F", "SLD-201-HV", "transformer"),
        ("EL1HVS10FN01", "변압기 강제유냉 팬", "hv_substation", "1F", "SLD-201-HV", "fan"),
        ("EL1HVS10HX01", "변압기 유냉 열교환기", "hv_substation", "1F", "SLD-201-HV", "exchanger"),
        ("EL1HVS10PN01", "특고압 계기 보호반", "hv_substation", "1F", "SLD-201-HV", "panel"),

        ("EL1SWG10CB01", "저압 주모선 ACB-01", "main_switchgear", "1F", "SLD-202-SWG", "breaker"),
        ("EL1SWG20CB01", "모선연결 ACB-TIE", "main_switchgear", "1F", "SLD-202-SWG", "breaker"),
        ("EL1SWG10PN01", "자동 역률조정반 APFC", "main_switchgear", "1F", "SLD-202-SWG", "panel"),
        ("EL1SWG10FN01", "배전반 냉각 송풍기", "main_switchgear", "1F", "SLD-202-SWG", "fan"),
        ("EL1SWG10TK01", "차단기 가스 절연조", "main_switchgear", "1F", "SLD-202-SWG", "tank"),
        ("EL1SWG20PN01", "전력품질 계측반", "main_switchgear", "1F", "SLD-202-SWG", "panel"),

        ("EL1MCC10AP01", "변압기 오일 순환펌프", "mcc_motor", "1F", "WIR-203-MCC", "pump"),
        ("EL1MCC20AA02", "냉각유 제어밸브", "mcc_motor", "1F", "WIR-203-MCC", "valve"),
        ("EL1MCC20AA03", "냉각유 우회밸브", "mcc_motor", "1F", "WIR-203-MCC", "valve"),
        ("EL1MCC10MT01", "주동력 인버터 모터 M1", "mcc_motor", "1F", "WIR-203-MCC", "motor"),
        ("EL1MCC10CB01", "MCC 피더 배선용차단기", "mcc_motor", "1F", "WIR-203-MCC", "breaker"),
        ("EL1MCC20PN01", "MCC 기동 계전기반", "mcc_motor", "1F", "WIR-203-MCC", "panel"),

        ("EL1PNL10CB01", "전등 메인 차단기 MCCB", "lighting_panel", "2F", "WIR-204-PNL", "breaker"),
        ("EL1PNL10PN01", "2층 분전반 LP-2F", "lighting_panel", "2F", "WIR-204-PNL", "panel"),
        ("EL1PNL20PN01", "3층 동력 전열반 PP-3F", "lighting_panel", "3F", "WIR-204-PNL", "panel"),
        ("EL1PNL10TR01", "조명 절연변압기", "lighting_panel", "2F", "WIR-204-PNL", "transformer"),
        ("EL1PNL20CB01", "비상조명 분기 ELB", "lighting_panel", "2F", "WIR-204-PNL", "breaker"),
        ("EL1PNL30PN01", "전기실 계장 분전반", "lighting_panel", "1F", "WIR-204-PNL", "panel"),

        ("EL1EMG10GN01", "비상 디젤 발전기 G1", "emergency_ground", "OUT", "SLD-205-EMG", "generator"),
        ("EL1EMG10CB01", "자동절체스위치 ATS", "emergency_ground", "B1F", "SLD-205-EMG", "breaker"),
        ("EL1EMG10PN01", "대용량 UPS 제어반", "emergency_ground", "B1F", "SLD-205-EMG", "panel"),
        ("EL1EMG10FN01", "발전기실 급기팬", "emergency_ground", "B1F", "SLD-205-EMG", "fan"),
        ("EL1EMG10TK01", "발전기 주연료 탱크", "emergency_ground", "B1F", "SLD-205-EMG", "tank"),
        ("EL1EMG20PN01", "공통 접지 감시반", "emergency_ground", "B1F", "SLD-205-EMG", "panel"),
    ]
    by_drw = {}
    equipment = []
    for kks, name, sec, flr, drw, kind in raw_eq:
        i = by_drw.get(drw, 0)
        by_drw[drw] = i + 1
        equipment.append({"kks": kks, "name": name, "sector": sec, "floor": flr, "drawing": drw, "kind": kind, "bbox": BOXES[i]})

    sensors = [
        {"tag": "EL1SWG10CE01", "kks": "EL1SWG10CB01", "label": "저압 주모선 전류", "unit": "A", "normal": 1450.0, "alarm_high": 1700.0, "trip_high": 2000.0, "deadband": 8.0, "max_slew": 600.0},
        {"tag": "EL1HVS10CT01", "kks": "EL1HVS10TR01", "label": "주변압기 권선 온도", "unit": "°C", "normal": 64.0, "alarm_high": 88.0, "trip_high": 100.0, "deadband": 0.3, "max_slew": 4.0},
        {"tag": "EL1HVS10CE01", "kks": "EL1HVS10CB01", "label": "22.9kV 수전 전류", "unit": "A", "normal": 180.0, "alarm_high": 230.0, "deadband": 1.5, "max_slew": 80.0},
        {"tag": "EL1MCC10CP01", "kks": "EL1MCC10AP01", "label": "오일 순환펌프 토출압", "unit": "bar", "normal": 3.1, "alarm_high": 3.5, "trip_high": 4.5, "deadband": 0.03, "max_slew": 1.0},
        {"tag": "EL1MCC20CG02", "kks": "EL1MCC20AA02", "label": "냉각유 제어밸브 개도", "unit": "%", "normal": 78.0, "alarm_low": 45.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "EL1MCC20CF01", "kks": "EL1MCC20AA02", "label": "냉각유 순환 유량", "unit": "LPM", "normal": 620.0, "alarm_low": 460.0, "deadband": 8.0, "max_slew": 300.0},
        {"tag": "EL1MCC20CG03", "kks": "EL1MCC20AA03", "label": "냉각유 우회밸브 개도", "unit": "%", "normal": 0.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "EL1MCC10CY01", "kks": "EL1MCC10MT01", "label": "인버터 모터 진동", "unit": "mm/s", "normal": 1.8, "alarm_high": 6.5, "trip_high": 10.5, "deadband": 0.1, "max_slew": 3.0},
        {"tag": "EL1PNL10CT01", "kks": "EL1PNL10PN01", "label": "분전반 부스바 온도", "unit": "°C", "normal": 42.0, "alarm_high": 65.0, "deadband": 0.3, "max_slew": 3.0},
        {"tag": "EL1EMG10CE01", "kks": "EL1EMG10FN01", "label": "발전기실 급기팬 전류", "unit": "A", "normal": 140.0, "alarm_low": 90.0, "deadband": 2.0, "max_slew": 80.0},
        {"tag": "EL1EMG10CP01", "kks": "EL1EMG10PN01", "label": "발전기실 차압", "unit": "Pa", "normal": 120.0, "alarm_low": 60.0, "trip_low": 20.0, "deadband": 2.0, "max_slew": 60.0},
    ]
    edges = [
        {"from": "EL1HVS10CB01", "to": "EL1HVS10TR01", "medium": "power", "label": "22.9kV 수전", "lag": [0.0, 0.2]},
        {"from": "EL1HVS10TR01", "to": "EL1SWG10CB01", "medium": "power", "label": "380V 주모선", "lag": [0.0, 0.2]},
        {"from": "EL1EMG10GN01", "to": "EL1EMG10CB01", "medium": "power", "label": "비상 전원", "lag": [0.0, 0.5]},
        {"from": "EL1EMG10CB01", "to": "EL1SWG10CB01", "medium": "power", "label": "ATS 절체", "lag": [0.0, 0.3]},
        {"from": "EL1SWG10CB01", "to": "EL1MCC10CB01", "medium": "power", "label": "동력 피더", "lag": [0.0, 0.2]},
        {"from": "EL1SWG10CB01", "to": "EL1PNL10CB01", "medium": "power", "label": "전등 간선", "lag": [0.0, 0.2]},
        {"from": "EL1PNL10CB01", "to": "EL1PNL10PN01", "medium": "power", "label": "분전 공급", "lag": [0.0, 0.2]},
        {"from": "EL1MCC10CB01", "to": "EL1MCC10MT01", "medium": "power", "label": "VFD 인버터", "lag": [0.0, 0.2]},
        {"from": "EL1MCC10AP01", "to": "EL1MCC20AA02", "medium": "oil", "label": "변압기 유냉 공급", "lag": [0.4, 2.0]},
        {"from": "EL1MCC10AP01", "to": "EL1MCC20AA03", "medium": "oil", "label": "우회 유냉", "lag": [0.4, 2.0]},
        {"from": "EL1MCC20AA02", "to": "EL1HVS10TR01", "medium": "coolant", "label": "권선 유냉 귀환", "lag": [2.0, 8.0], "flow_tag": "EL1MCC20CF01"},
        {"from": "EL1MCC20AA03", "to": "EL1HVS10TR01", "medium": "coolant", "label": "우회 냉각유", "lag": [2.0, 8.0]},
        {"from": "EL1EMG10FN01", "to": "EL1EMG10PN01", "medium": "smoke", "label": "급기 환기", "lag": [1.0, 6.0]},
    ]
    return {
        "version": 1,
        "as_of": "2026-11-04",
        "note": "합성 전기 배선 · 수변전 원장 시드 (산업 도면 순위 2위). 실제 계통이 아닙니다.",
        "plant": {
            "name": "제1산업 변전·배선 계통 (합성)",
            "kind": "2위 · 전기 배선 · 수변전 (IEC 단선결선도)",
            "units": [{"code": "EL1", "label": "제1수변전", "capacity_mw": 60}],
            "domain": "electrical",
            "code_scheme": "iec",
            "terms": {
                "code": "IEC 전기코드",
                "procedure": "EOP",
                "procedure_long": "전력계통 비상조작절차서(EOP)",
                "change": "MOP",
                "telemetry": "SCADA·ECMS",
                "control_room": "전력제어실",
                "drawing": "SLD·배선도",
                "site": "수변전 계통",
                "field_worker": "전기 안전관리자",
                "trip": "차단(트립)",
                "supervisor": "전력감독",
                "archive_prefix": "ELC",
                "permit": "PTW · 활선LOTO",
                "bypass": "냉각유 우회밸브",
                "console_title": "전기 배선 · 수변전 자율 관제 콘솔",
                "kiosk_title": "전기 배선 · 차단기 현장 점검 단말",
            },
        },
        "sectors": sectors,
        "floors": FLOORS,
        "drawings": drawings,
        "equipment": equipment,
        "sensors": sensors,
        "edges": edges,
        "connectors": add_connectors(equipment, edges),
        "voting": [{"tag": "EL1SWG10CE01", "logic": "2oo3", "channels": ["A", "B", "C"], "tolerance": 45.0}],
        "moc": [
            {"moc_no": "MOP-2026-2104", "kks": "EL1MCC10AP01", "tag": "EL1MCC10CP01", "param": "alarm_high", "old": 3.5, "new": 3.9, "unit": "bar", "design_limit": 4.5, "approved_by": "FE-202", "approved_on": "2026-11-03", "status": "approved", "reason": "변압기 부하 증설에 따른 오일 순환펌프 압력 상한 변경 (IEC 승인)"}
        ],
        "personnel": [
            {"id": "EL-201", "name": "강전력", "role": "전력감독", "authorized_sectors": ["*"]},
            {"id": "FE-202", "name": "권태호", "role": "특고압 기술책임자", "authorized_sectors": ["hv_substation", "main_switchgear", "mcc_motor"]},
            {"id": "FE-218", "name": "남기훈", "role": "배선·접지 담당", "authorized_sectors": ["lighting_panel", "emergency_ground"]},
            {"id": "FE-205", "name": "박전기", "role": "전기 안전관리자", "authorized_sectors": ["*"]},
        ],
        "aop": [
            {"id": "EOP-201-TR01", "title": "주변압기 과열 · 상류 유냉 조절밸브 고착", "sectors": ["hv_substation", "mcc_motor"], "triggers": ["EL1HVS10CT01", "EL1MCC20CG02"], "steps": ["냉각유 우회밸브를 열어 변압기 권선 온도를 낮춘다", "부하가 계속 오르면 모선연결 차단기를 절체한다"], "risk_actions": ["우회밸브 개방", "모선 절체"], "high_risk": True},
            {"id": "EOP-202-CT01", "title": "주모선 CT 전류 채널 편차", "sectors": ["main_switchgear"], "triggers": ["EL1SWG10CE01"], "steps": ["편차 난 CT 채널을 보팅에서 우회하고 현장 클램프미터로 실측한다"], "risk_actions": [], "high_risk": False},
            {"id": "EOP-203-MT01", "title": "MCC 인버터 모터 진동 급등 (고위험)", "sectors": ["mcc_motor"], "triggers": ["EL1MCC10CY01"], "steps": ["즉시 MCC 피더 차단 및 예비 전동기 절체"], "risk_actions": ["피더 VFD 비상정지"], "high_risk": True},
            {"id": "EOP-205-FAN", "title": "발전기실 급기팬 전류 저하 · 실내 차압 하락", "sectors": ["emergency_ground"], "triggers": ["EL1EMG10CE01", "EL1EMG10CP01"], "steps": ["예비 급기팬을 투입하고 발전기실 환기 루버를 확인한다"], "risk_actions": [], "high_risk": False},
            {"id": "EOP-COM-FLT", "title": "SCADA 전류·온도 계측 고정", "sectors": ["*"], "triggers": [], "steps": ["통신 RCU 리셋 및 현장 계기 확인"], "risk_actions": [], "high_risk": False, "role": "flatline"},
            {"id": "EOP-COM-SPK", "title": "개폐 서지 순간 잡음 (스파이크)", "sectors": ["*"], "triggers": [], "steps": ["차폐 케이블 접지 및 서지보호기 점검"], "risk_actions": [], "high_risk": False, "role": "spike"},
        ],
        "a0_drawings": [],
        "interlocks": [
            {
                "aop_id": "EOP-201-TR01",
                "target": "EL1MCC20AA02",
                "fault": "VALVE_STUCK_LOW",
                "steps": [
                    {"no": 1, "req_depth": -1, "kks": "EL1MCC10AP01", "check": {"kind": "below", "tag": "EL1MCC10CP01", "value": 4.2}, "text": "오일 순환펌프 토출압 4.2 bar 이하 확인"},
                    {"no": 2, "req_depth": 0, "kks": "EL1MCC20AA03", "check": {"kind": "at_least", "tag": "EL1MCC20CG03", "value": 50.0}, "text": "우회밸브 50% 이상 개방 확인"},
                    {"no": 3, "req_depth": 0, "kks": "EL1MCC20AA02", "check": {"kind": "loto"}, "text": "활선 LOTO 잠금표지 서명 확인"},
                ],
            }
        ],
        "symbol_legend": SYMBOL_LEGEND,
        "history": [{"date": "2026-09-22", "drawing": "WIR-203-MCC", "kind": "revision", "rev": "Rev.4", "note": "VFD MCC 유냉 제어 루프 개정"}],
        "physics": {
            "valve": "EL1MCC20AA02",
            "bypass": "EL1MCC20AA03",
            "tag_valve": "EL1MCC20CG02",
            "tag_bypass": "EL1MCC20CG03",
            "tag_flow": "EL1MCC20CF01",
            "tag_pump": "EL1MCC10CP01",
            "tag_hot": "EL1HVS10CT01",
            "qd": 620.0,
            "u0": 0.78,
            "kb": 0.42,
            "p0": 3.1,
            "p_gain": 0.65,
            "t0": 64.0,
            "tin": 22.0,
            "m": 12000.0,
            "advection_ms": 4200,
            "shown": ["EL1MCC20CG02", "EL1MCC20CG03", "EL1MCC20CF01", "EL1MCC10CP01", "EL1HVS10CT01"],
            "drift_tag": "EL1SWG10CE01",
            "drift_bias": -420.0,
        },
    }


def build_fire_safety():
    sectors = [
        {"key": "fire_pump", "code": "Sector01Pump", "building": "지하 소화펌프실", "label": "소화펌프 · 저수조", "kks": "FP1Z01", "drawing": "FPD-301-PMP", "blurb": "주 소화펌프 · 충압펌프 · 고가수조 · 기동용 압력챔버"},
        {"key": "sprinkler_riser", "code": "Sector02Spr", "building": "층별 스프링클러", "label": "스프링클러 입상관", "kks": "FP1Z02", "drawing": "FPD-302-SPR", "blurb": "알람밸브(유수검지장치) · 입상배관 · 폐쇄형 헤드 구역"},
        {"key": "hydrant_hose", "code": "Sector03Hyd", "building": "소화전 · 연결송수", "label": "옥내소화전 · 송수관", "kks": "FP1Z03", "drawing": "FPD-303-HYD", "blurb": "옥내소화전 펌프 · 감압밸브 · 연결송수관 체크밸브"},
        {"key": "alarm_panel", "code": "Sector04Alm", "building": "방재센터(R형)", "label": "R형 화재수신기 · 감지기", "kks": "FP1Z04", "drawing": "FAD-304-ALM", "blurb": "R형 수신반 · 연기/열 감지기 루프 · 연동 정지 계전기"},
        {"key": "smoke_control", "code": "Sector05Smk", "building": "전실 제연실", "label": "제연덕트 · 방화댐퍼", "kks": "FP1Z05", "drawing": "FSD-305-SMK", "blurb": "계단실/전실 제연팬 · 차압조절 댐퍼 · 방화 셔터"},
    ]
    drawings = [
        {"id": "FPD-301-PMP", "sector": "fire_pump", "title": "지하 소화펌프실 배관 계통도", "rev": "Rev.3", "issued": "2026-08-19", "signer": "FE-302", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "FPD-302-SPR", "sector": "sprinkler_riser", "title": "습식 스프링클러 입상 및 헤드 계통도", "rev": "Rev.4", "issued": "2026-09-25", "signer": "FE-302", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "FPD-303-HYD", "sector": "hydrant_hose", "title": "옥내소화전 · 연결송수관 계통도", "rev": "Rev.2", "issued": "2026-07-30", "signer": "FE-302", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "FAD-304-ALM", "sector": "alarm_panel", "title": "R형 자동화재탐지 및 감지기 루프도", "rev": "Rev.2", "issued": "2026-06-18", "signer": "FE-318", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "FSD-305-SMK", "sector": "smoke_control", "title": "특별피난계단 제연 · 댐퍼 계통도", "rev": "Rev.2", "issued": "2026-08-05", "signer": "FE-318", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
    ]
    raw_eq = [
        ("FP1PMP10AP01", "주 전동 소화펌프 P1", "fire_pump", "B1F", "FPD-301-PMP", "fire_pump"),
        ("FP1PMP20AP01", "엔진 예비 소화펌프 P2", "fire_pump", "B1F", "FPD-301-PMP", "fire_pump"),
        ("FP1PMP10TK01", "지하 소화수 저수조", "fire_pump", "B1F", "FPD-301-PMP", "tank"),
        ("FP1PMP20TK01", "기동용 압력챔버", "fire_pump", "B1F", "FPD-301-PMP", "tank"),
        ("FP1PMP20AA02", "성능시험 주유량 밸브", "fire_pump", "B1F", "FPD-301-PMP", "valve"),
        ("FP1PMP20AA03", "소화수 우회 순환밸브", "fire_pump", "B1F", "FPD-301-PMP", "valve"),

        ("FP1SPR10MF01", "스프링클러 주입상 헤더", "sprinkler_riser", "1F", "FPD-302-SPR", "manifold"),
        ("FP1SPR10VV01", "알람밸브(유수검지장치)", "sprinkler_riser", "1F", "FPD-302-SPR", "valve"),
        ("FP1SPR20VV01", "2층 구역 개폐밸브", "sprinkler_riser", "2F", "FPD-302-SPR", "valve"),
        ("FP1SPR10HX01", "미스트 냉각 헤더 열교환", "sprinkler_riser", "2F", "FPD-302-SPR", "exchanger"),
        ("FP1SPR30VV01", "말단 시험밸브함", "sprinkler_riser", "3F", "FPD-302-SPR", "valve"),
        ("FP1SPR10TK01", "옥상 고가보충수조", "sprinkler_riser", "RF", "FPD-302-SPR", "tank"),

        ("FP1HYD10AP01", "옥내소화전 가압펌프", "hydrant_hose", "B1F", "FPD-303-HYD", "pump"),
        ("FP1HYD10VV01", "감압밸브(PRV)", "hydrant_hose", "2F", "FPD-303-HYD", "valve"),
        ("FP1HYD10MF01", "연결송수관 입상헤더", "hydrant_hose", "1F", "FPD-303-HYD", "manifold"),
        ("FP1HYD20VV01", "옥외 송수구 체크밸브", "hydrant_hose", "OUT", "FPD-303-HYD", "valve"),
        ("FP1HYD20AP01", "충압(조키) 펌프", "hydrant_hose", "B1F", "FPD-303-HYD", "pump"),
        ("FP1HYD30VV01", "릴리프 팽창방출밸브", "hydrant_hose", "B1F", "FPD-303-HYD", "valve"),

        ("FP1ALM10PN01", "방재센터 R형 화재수신기", "alarm_panel", "1F", "FAD-304-ALM", "alarm_panel"),
        ("FP1ALM10SN01", "연기 감지기 루프 #1", "alarm_panel", "2F", "FAD-304-ALM", "sensor"),
        ("FP1ALM20SN01", "차동식 열감지기 루프 #2", "alarm_panel", "2F", "FAD-304-ALM", "sensor"),
        ("FP1ALM10CB01", "예비축전지 전원반", "alarm_panel", "1F", "FAD-304-ALM", "breaker"),
        ("FP1ALM20PN01", "감시제어 중계반", "alarm_panel", "2F", "FAD-304-ALM", "panel"),
        ("FP1ALM10GN01", "방재용 무정전 발전기", "alarm_panel", "OUT", "FAD-304-ALM", "generator"),

        ("FP1SMK10FN01", "부속실 급기 제연팬", "smoke_control", "RF", "FSD-305-SMK", "fan"),
        ("FP1SMK10DM01", "자동차압 과압방지 댐퍼", "smoke_control", "2F", "FSD-305-SMK", "damper"),
        ("FP1SMK20FN01", "복도 배연 팬", "smoke_control", "RF", "FSD-305-SMK", "fan"),
        ("FP1SMK10CB01", "제연팬 인버터MCC반", "smoke_control", "RF", "FSD-305-SMK", "breaker"),
        ("FP1SMK20DM01", "방화 셔터 연동 댐퍼", "smoke_control", "2F", "FSD-305-SMK", "damper"),
        ("FP1SMK10PN01", "제연 차압 현장 조작함", "smoke_control", "2F", "FSD-305-SMK", "panel"),
    ]
    by_drw = {}
    equipment = []
    for kks, name, sec, flr, drw, kind in raw_eq:
        i = by_drw.get(drw, 0)
        by_drw[drw] = i + 1
        equipment.append({"kks": kks, "name": name, "sector": sec, "floor": flr, "drawing": drw, "kind": kind, "bbox": BOXES[i]})

    sensors = [
        {"tag": "FP1PMP10CP01", "kks": "FP1PMP10AP01", "label": "소화펌프 토출압", "unit": "bar", "normal": 8.5, "alarm_high": 9.8, "trip_high": 12.0, "deadband": 0.05, "max_slew": 2.5},
        {"tag": "FP1PMP20CG02", "kks": "FP1PMP20AA02", "label": "성능시험 밸브 개도", "unit": "%", "normal": 78.0, "alarm_low": 45.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "FP1PMP20CF01", "kks": "FP1PMP20AA02", "label": "성능시험 방수 유량", "unit": "LPM", "normal": 1600.0, "alarm_low": 1150.0, "deadband": 20.0, "max_slew": 800.0},
        {"tag": "FP1PMP20CG03", "kks": "FP1PMP20AA03", "label": "우회 순환밸브 개도", "unit": "%", "normal": 0.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "FP1SPR10CT01", "kks": "FP1SPR10HX01", "label": "화재구역 헤드 주위 온도", "unit": "°C", "normal": 24.0, "alarm_high": 45.0, "trip_high": 68.0, "deadband": 0.3, "max_slew": 5.0},
        {"tag": "FP1SPR10CP01", "kks": "FP1SPR10VV01", "label": "스프링클러 2차 압력", "unit": "bar", "normal": 7.2, "alarm_low": 5.5, "trip_low": 4.0, "deadband": 0.05, "max_slew": 2.0},
        {"tag": "FP1PMP10CL01", "kks": "FP1PMP10TK01", "label": "저수조 수위", "unit": "%", "normal": 92.0, "alarm_low": 75.0, "deadband": 0.5, "max_slew": 5.0},
        {"tag": "FP1ALM10CQ01", "kks": "FP1ALM10SN01", "label": "연기감지기 광전농도", "unit": "%/m", "normal": 0.4, "alarm_high": 3.5, "trip_high": 8.0, "deadband": 0.05, "max_slew": 2.5},
        {"tag": "FP1SMK10CE01", "kks": "FP1SMK10FN01", "label": "제연팬 운전 전류", "unit": "A", "normal": 210.0, "alarm_low": 140.0, "deadband": 3.0, "max_slew": 100.0},
        {"tag": "FP1SMK10CP01", "kks": "FP1SMK10DM01", "label": "부속실 제연 차압", "unit": "Pa", "normal": 52.0, "alarm_low": 40.0, "trip_low": 25.0, "deadband": 1.0, "max_slew": 30.0},
    ]
    edges = [
        {"from": "FP1ALM10CB01", "to": "FP1ALM10PN01", "medium": "power", "label": "R형 DC 24V", "lag": [0.0, 0.2]},
        {"from": "FP1ALM10SN01", "to": "FP1ALM10PN01", "medium": "signal", "label": "화재 경보 신호", "lag": [0.0, 0.5]},
        {"from": "FP1ALM10PN01", "to": "FP1SMK10FN01", "medium": "signal", "label": "제연 기동 연동", "lag": [0.2, 1.0]},
        {"from": "FP1PMP10TK01", "to": "FP1PMP10AP01", "medium": "fire_water", "label": "소화수 흡입", "lag": [0.5, 2.0]},
        {"from": "FP1PMP10AP01", "to": "FP1PMP20AA02", "medium": "fire_water", "label": "토출 본관", "lag": [0.3, 1.5]},
        {"from": "FP1PMP10AP01", "to": "FP1PMP20AA03", "medium": "fire_water", "label": "우회 순환관", "lag": [0.3, 1.5]},
        {"from": "FP1PMP20AA02", "to": "FP1SPR10HX01", "medium": "hot_water", "label": "소화냉각 살수", "lag": [1.5, 8.0], "flow_tag": "FP1PMP20CF01"},
        {"from": "FP1PMP20AA03", "to": "FP1SPR10HX01", "medium": "hot_water", "label": "우회 살수", "lag": [1.5, 8.0]},
        {"from": "FP1PMP10AP01", "to": "FP1SPR10VV01", "medium": "fire_water", "label": "입상관 가압수", "lag": [0.5, 3.0]},
        {"from": "FP1SPR10VV01", "to": "FP1SPR20VV01", "medium": "fire_water", "label": "2층 스프링클러", "lag": [0.5, 2.0]},
        {"from": "FP1HYD10AP01", "to": "FP1HYD10VV01", "medium": "fire_water", "label": "옥내소화전 본관", "lag": [0.5, 2.5]},
        {"from": "FP1SMK10FN01", "to": "FP1SMK10DM01", "medium": "smoke", "label": "제연 급기 차압", "lag": [1.0, 6.0]},
    ]
    return {
        "version": 1,
        "as_of": "2026-11-04",
        "note": "합성 소방 · 방재 설비 원장 시드 (산업 도면 순위 3위). 실제 소방 계통이 아닙니다.",
        "plant": {
            "name": "방재센터 종합 소방설비 (합성)",
            "kind": "3위 · 소방 · 방재 설비 (NFPA · NFSC)",
            "units": [{"code": "FP1", "label": "방재1구역", "capacity_mw": 10}],
            "domain": "fire_safety",
            "code_scheme": "nfpa",
            "terms": {
                "code": "NFPA 소방코드",
                "procedure": "FOP",
                "procedure_long": "소방 방재 비상대응절차서(FOP)",
                "change": "MOP",
                "telemetry": "R형 방재반",
                "control_room": "종합방재센터",
                "drawing": "소방계통도",
                "site": "소방방재 구역",
                "field_worker": "소방 안전관리자",
                "trip": "동작 차단",
                "supervisor": "방재감독",
                "archive_prefix": "FPD",
                "permit": "화기·차단허가(LOTO)",
                "bypass": "우회 순환밸브",
                "console_title": "소방 · 방재 설비 자율 관제 콘솔",
                "kiosk_title": "소방 펌프 · 감지기 현장 점검 단말",
            },
        },
        "sectors": sectors,
        "floors": FLOORS,
        "drawings": drawings,
        "equipment": equipment,
        "sensors": sensors,
        "edges": edges,
        "connectors": add_connectors(equipment, edges),
        "voting": [{"tag": "FP1SPR10CP01", "logic": "2oo3", "channels": ["A", "B", "C"], "tolerance": 0.4}],
        "moc": [
            {"moc_no": "MOP-2026-3104", "kks": "FP1PMP10AP01", "tag": "FP1PMP10CP01", "param": "alarm_high", "old": 9.8, "new": 10.6, "unit": "bar", "design_limit": 12.0, "approved_by": "FE-302", "approved_on": "2026-11-03", "status": "approved", "reason": "고층부 헤드 증설에 따른 주 소화펌프 정격 양정 경보 상한 조정"}
        ],
        "personnel": [
            {"id": "FP-201", "name": "최방재", "role": "방재감독", "authorized_sectors": ["*"]},
            {"id": "FE-302", "name": "서지혜", "role": "소방기계 기술사", "authorized_sectors": ["fire_pump", "sprinkler_riser", "hydrant_hose"]},
            {"id": "FE-318", "name": "윤안전", "role": "소방전기 책임자", "authorized_sectors": ["alarm_panel", "smoke_control"]},
            {"id": "FE-305", "name": "박소방", "role": "소방 안전관리자", "authorized_sectors": ["*"]},
        ],
        "aop": [
            {"id": "FOP-301-SPR", "title": "스프링클러 냉각살수 부족 · 성능시험밸브 고착", "sectors": ["fire_pump", "sprinkler_riser"], "triggers": ["FP1SPR10CT01", "FP1PMP20CG02"], "steps": ["소화수 우회 순환밸브를 열어 유량을 회복한다", "고착된 시험밸브를 수동 개방 후 점검한다"], "risk_actions": ["우회 순환밸브 개방"], "high_risk": True},
            {"id": "FOP-302-PRT", "title": "스프링클러 2차 압력스위치 채널 편차", "sectors": ["sprinkler_riser"], "triggers": ["FP1SPR10CP01"], "steps": ["편차 채널 우회 후 현장 압력계 실측 확인"], "risk_actions": [], "high_risk": False},
            {"id": "FOP-304-ALM", "title": "광전식 연기감지기 농도 급등 (고위험 화재 전조)", "sectors": ["alarm_panel"], "triggers": ["FP1ALM10CQ01"], "steps": ["즉시 방재센터 경보 발령 및 방화구획 셔터 연동 확인"], "risk_actions": ["전구역 방화셔터 강제 연동"], "high_risk": True},
            {"id": "FOP-305-SMK", "title": "제연팬 운전 전류 저하 · 부속실 차압 하락", "sectors": ["smoke_control"], "triggers": ["FP1SMK10CE01", "FP1SMK10CP01"], "steps": ["예비 배연·제연팬 기동 및 자동차압 댐퍼 개방 확인"], "risk_actions": [], "high_risk": False},
            {"id": "FOP-COM-FLT", "title": "R형 수신기 감지기 포인트 값 고정", "sectors": ["*"], "triggers": [], "steps": ["중계기 통신 점검 및 예비 감지기 전환"], "risk_actions": [], "high_risk": False, "role": "flatline"},
            {"id": "FOP-COM-SPK", "title": "감지 루프 순간 잡음 (스파이크)", "sectors": ["*"], "triggers": [], "steps": ["실드 배선 절연저항 점검"], "risk_actions": [], "high_risk": False, "role": "spike"},
        ],
        "a0_drawings": [],
        "interlocks": [
            {
                "aop_id": "FOP-301-SPR",
                "target": "FP1PMP20AA02",
                "fault": "VALVE_STUCK_LOW",
                "steps": [
                    {"no": 1, "req_depth": -1, "kks": "FP1PMP10AP01", "check": {"kind": "below", "tag": "FP1PMP10CP01", "value": 11.2}, "text": "주 소화펌프 토출압 11.2 bar 이하 확인"},
                    {"no": 2, "req_depth": 0, "kks": "FP1PMP20AA03", "check": {"kind": "at_least", "tag": "FP1PMP20CG03", "value": 50.0}, "text": "소화수 우회 순환밸브 50% 이상 개방 확인"},
                    {"no": 3, "req_depth": 0, "kks": "FP1PMP20AA02", "check": {"kind": "loto"}, "text": "소방 차단 LOTO 점검표 서명 확인"},
                ],
            }
        ],
        "symbol_legend": SYMBOL_LEGEND,
        "history": [{"date": "2026-09-25", "drawing": "FPD-302-SPR", "kind": "revision", "rev": "Rev.4", "note": "NFPA 스프링클러 알람밸브 계통 개정"}],
        "physics": {
            "valve": "FP1PMP20AA02",
            "bypass": "FP1PMP20AA03",
            "tag_valve": "FP1PMP20CG02",
            "tag_bypass": "FP1PMP20CG03",
            "tag_flow": "FP1PMP20CF01",
            "tag_pump": "FP1PMP10CP01",
            "tag_hot": "FP1SPR10CT01",
            "qd": 1600.0,
            "u0": 0.78,
            "kb": 0.42,
            "p0": 8.5,
            "p_gain": 1.4,
            "t0": 24.0,
            "tin": 12.0,
            "m": 11000.0,
            "advection_ms": 4000,
            "shown": ["FP1PMP20CG02", "FP1PMP20CG03", "FP1PMP20CF01", "FP1PMP10CP01", "FP1SPR10CT01"],
            "drift_tag": "FP1SPR10CP01",
            "drift_bias": -3.1,
        },
    }


def build_semiconductor_fab():
    sectors = [
        {"key": "upw_ro", "code": "Sector01Upw", "building": "UPW 초순수동", "label": "초순수(UPW) · RO막", "kks": "SF1Z01", "drawing": "UPW-501-RO", "blurb": "역삼투(RO) 펌프 · EDI 수질계통 · 초순수 저장탱크 · 루프 밸브"},
        {"key": "cleanroom_ffu", "code": "Sector02Ffu", "building": "클린룸 B1F·3F", "label": "클린룸 FFU · 차압", "kks": "SF1Z02", "drawing": "FFU-502-CLN", "blurb": "팬필터유닛(FFU) 뱅크 · MAU 외기공조 · Class-100 양압 댐퍼"},
        {"key": "pcw_chiller", "code": "Sector03Pcw", "building": "공정냉각(PCW)실", "label": "공정냉각수(PCW) 루프", "kks": "SF1Z03", "drawing": "PCW-503-CHL", "blurb": "PCW 순환펌프 · 노광기 판형 열교환기 · 비례유량 밸브 · 바이패스"},
        {"key": "specialty_gas", "code": "Sector04Gas", "building": "특수가스 벙커", "label": "특수가스 · 누출감지", "kks": "SF1Z04", "drawing": "GAS-504-BKR", "blurb": "실란(SiH4)·NF3 가스 캐비닛 · GMS 누출 감지기 · 긴급 차단 밸브"},
        {"key": "scrubber_exhaust", "code": "Sector05Scb", "building": "스크러버 배기동", "label": "산·유기 배기 스크러버", "kks": "SF1Z05", "drawing": "EXH-505-SCB", "blurb": "산성/VOC Wet 스크러버 · 주 배기팬 · 음압 조절 댐퍼"},
    ]
    drawings = [
        {"id": "UPW-501-RO", "sector": "upw_ro", "title": "초순수(UPW) RO · EDI 계통도", "rev": "Rev.4", "issued": "2026-09-12", "signer": "FE-502", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "FFU-502-CLN", "sector": "cleanroom_ffu", "title": "클린룸 FFU · MAU 양압 공조 계통도", "rev": "Rev.3", "issued": "2026-08-21", "signer": "FE-502", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "PCW-503-CHL", "sector": "pcw_chiller", "title": "공정냉각수(PCW) 공급 · 바이패스 계통도", "rev": "Rev.5", "issued": "2026-10-08", "signer": "FE-502", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "GAS-504-BKR", "sector": "specialty_gas", "title": "특수가스 캐비닛 · GMS 인터록 계통도", "rev": "Rev.3", "issued": "2026-07-19", "signer": "FE-518", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "EXH-505-SCB", "sector": "scrubber_exhaust", "title": "산성 배기 · 습식 스크러버 계통도", "rev": "Rev.2", "issued": "2026-08-14", "signer": "FE-518", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
    ]
    raw_eq = [
        ("SF1UPW10AP01", "UPW 고압 RO 펌프 P1", "upw_ro", "B1F", "UPW-501-RO", "pump"),
        ("SF1UPW20AP01", "UPW 예비 RO 펌프 P2", "upw_ro", "B1F", "UPW-501-RO", "pump"),
        ("SF1UPW10TK01", "초순수 18.2MΩ 저장조", "upw_ro", "1F", "UPW-501-RO", "tank"),
        ("SF1UPW20TK01", "RO 농축수 회수조", "upw_ro", "B1F", "UPW-501-RO", "tank"),
        ("SF1UPW10VV01", "UPW 공급 차단밸브", "upw_ro", "1F", "UPW-501-RO", "valve"),
        ("SF1UPW20VV01", "RO 막차압 드레인밸브", "upw_ro", "B1F", "UPW-501-RO", "valve"),

        ("SF1FFU10FN01", "클린룸 주 FFU 뱅크 #1", "cleanroom_ffu", "3F", "FFU-502-CLN", "fan"),
        ("SF1FFU20FN01", "MAU 외기조화팬 #2", "cleanroom_ffu", "RF", "FFU-502-CLN", "fan"),
        ("SF1FFU10DM01", "클린룸 양압 유지 댐퍼", "cleanroom_ffu", "3F", "FFU-502-CLN", "damper"),
        ("SF1FFU20DM01", "리턴에어 차압 댐퍼", "cleanroom_ffu", "2F", "FFU-502-CLN", "damper"),
        ("SF1FFU10CB01", "FFU 그룹 인버터 차단기", "cleanroom_ffu", "2F", "FFU-502-CLN", "breaker"),
        ("SF1FFU10PN01", "클린룸 차압 감시반", "cleanroom_ffu", "2F", "FFU-502-CLN", "panel"),

        ("SF1PCW10AP01", "PCW 주 순환펌프", "pcw_chiller", "B1F", "PCW-503-CHL", "pump"),
        ("SF1PCW20AA02", "PCW 유량 조절밸브", "pcw_chiller", "1F", "PCW-503-CHL", "valve"),
        ("SF1PCW20AA03", "PCW 우회 바이패스밸브", "pcw_chiller", "1F", "PCW-503-CHL", "valve"),
        ("SF1PCW10HX01", "노광기 판형 열교환기", "pcw_chiller", "1F", "PCW-503-CHL", "exchanger"),
        ("SF1PCW10MF01", "PCW 베이 공급 매니폴드", "pcw_chiller", "2F", "PCW-503-CHL", "manifold"),
        ("SF1PCW20VV01", "PCW 팽창탱크 차단밸브", "pcw_chiller", "B1F", "PCW-503-CHL", "valve"),

        ("SF1GAS10PN01", "GMS 특수가스 통합 감시반", "specialty_gas", "1F", "GAS-504-BKR", "alarm_panel"),
        ("SF1GAS10SN01", "SiH4 캐비닛 누출감지기 #1", "specialty_gas", "1F", "GAS-504-BKR", "sensor"),
        ("SF1GAS20SN01", "NF3 밸브박스 감지기 #2", "specialty_gas", "1F", "GAS-504-BKR", "sensor"),
        ("SF1GAS10VV01", "긴급 공압 차단밸브(ESV)", "specialty_gas", "1F", "GAS-504-BKR", "valve"),
        ("SF1GAS10CB01", "캐비닛 퍼지 전원반", "specialty_gas", "1F", "GAS-504-BKR", "breaker"),
        ("SF1GAS20PN01", "실린더 스케일 제어반", "specialty_gas", "OUT", "GAS-504-BKR", "panel"),

        ("SF1EXH10FN01", "산성 배기 주 송풍기 #1", "scrubber_exhaust", "RF", "EXH-505-SCB", "fan"),
        ("SF1EXH20FN01", "VOC 배기 예비 송풍기 #2", "scrubber_exhaust", "RF", "EXH-505-SCB", "fan"),
        ("SF1EXH10DM01", "산성 배기 닥트 댐퍼", "scrubber_exhaust", "3F", "EXH-505-SCB", "damper"),
        ("SF1EXH10TK01", "습식 스크러버 세정탑", "scrubber_exhaust", "OUT", "EXH-505-SCB", "tank"),
        ("SF1EXH10CB01", "스크러버 MCC 차단기", "scrubber_exhaust", "RF", "EXH-505-SCB", "breaker"),
        ("SF1EXH10PN01", "배기 음압 현장 조작함", "scrubber_exhaust", "2F", "EXH-505-SCB", "panel"),
    ]
    by_drw = {}
    equipment = []
    for kks, name, sec, flr, drw, kind in raw_eq:
        i = by_drw.get(drw, 0)
        by_drw[drw] = i + 1
        equipment.append({"kks": kks, "name": name, "sector": sec, "floor": flr, "drawing": drw, "kind": kind, "bbox": BOXES[i]})

    sensors = [
        {"tag": "SF1PCW10CP01", "kks": "SF1PCW10AP01", "label": "PCW 순환펌프 토출압", "unit": "bar", "normal": 4.8, "alarm_high": 5.8, "trip_high": 7.0, "deadband": 0.05, "max_slew": 1.8},
        {"tag": "SF1PCW20CG02", "kks": "SF1PCW20AA02", "label": "PCW 조절밸브 개도", "unit": "%", "normal": 78.0, "alarm_low": 45.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "SF1PCW20CF01", "kks": "SF1PCW20AA02", "label": "PCW 공정 공급 유량", "unit": "LPM", "normal": 1450.0, "alarm_low": 1050.0, "deadband": 18.0, "max_slew": 700.0},
        {"tag": "SF1PCW20CG03", "kks": "SF1PCW20AA03", "label": "PCW 우회밸브 개도", "unit": "%", "normal": 0.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "SF1PCW10CT01", "kks": "SF1PCW10HX01", "label": "노광기 냉각 공급온도", "unit": "°C", "normal": 21.5, "alarm_high": 25.0, "trip_high": 29.0, "deadband": 0.2, "max_slew": 4.0},
        {"tag": "SF1UPW10CP01", "kks": "SF1UPW10AP01", "label": "UPW 고압 RO 펌프 압력", "unit": "bar", "normal": 14.5, "alarm_low": 11.0, "trip_low": 8.5, "deadband": 0.1, "max_slew": 3.0},
        {"tag": "SF1UPW10CQ01", "kks": "SF1UPW10TK01", "label": "초순수 비저항", "unit": "MΩ·cm", "normal": 18.2, "alarm_low": 17.5, "deadband": 0.05, "max_slew": 1.0},
        {"tag": "SF1GAS10CQ01", "kks": "SF1GAS10SN01", "label": "SiH4 캐비닛 누출 농도", "unit": "ppm", "normal": 0.1, "alarm_high": 2.5, "trip_high": 5.0, "deadband": 0.05, "max_slew": 2.0},
        {"tag": "SF1FFU10CE01", "kks": "SF1FFU10FN01", "label": "FFU 뱅크 운전 전류", "unit": "A", "normal": 195.0, "alarm_low": 130.0, "deadband": 3.0, "max_slew": 80.0},
        {"tag": "SF1EXH10CP01", "kks": "SF1EXH10DM01", "label": "산성 배기 닥트 음압", "unit": "Pa", "normal": 42.0, "alarm_low": 28.0, "trip_low": 15.0, "deadband": 1.0, "max_slew": 25.0},
    ]
    edges = [
        {"from": "SF1FFU10CB01", "to": "SF1FFU10FN01", "medium": "power", "label": "FFU 380V 전원", "lag": [0.0, 0.2]},
        {"from": "SF1GAS10SN01", "to": "SF1GAS10PN01", "medium": "signal", "label": "GMS 누출 인터록", "lag": [0.0, 0.5]},
        {"from": "SF1GAS10PN01", "to": "SF1GAS10VV01", "medium": "signal", "label": "ESV 차단 신호", "lag": [0.2, 0.8]},
        {"from": "SF1UPW10AP01", "to": "SF1UPW10TK01", "medium": "feedwater", "label": "초순수 RO 공급관", "lag": [0.5, 2.0]},
        {"from": "SF1UPW10TK01", "to": "SF1PCW10AP01", "medium": "coolant", "label": "PCW 보충수 인입", "lag": [0.5, 2.0]},
        {"from": "SF1PCW10AP01", "to": "SF1PCW20AA02", "medium": "coolant", "label": "PCW 토출 본관", "lag": [0.3, 1.5]},
        {"from": "SF1PCW10AP01", "to": "SF1PCW20AA03", "medium": "coolant", "label": "PCW 바이패스관", "lag": [0.3, 1.5]},
        {"from": "SF1PCW20AA02", "to": "SF1PCW10HX01", "medium": "coolant", "label": "노광기 냉각 루프", "lag": [1.5, 8.0], "flow_tag": "SF1PCW20CF01"},
        {"from": "SF1PCW20AA03", "to": "SF1PCW10HX01", "medium": "coolant", "label": "우회 냉각수", "lag": [1.5, 8.0]},
        {"from": "SF1FFU10FN01", "to": "SF1EXH10DM01", "medium": "smoke", "label": "클린룸 차압 배기", "lag": [1.0, 6.0]},
        {"from": "SF1EXH10DM01", "to": "SF1EXH10FN01", "medium": "smoke", "label": "스크러버 덕트", "lag": [0.5, 2.0]},
    ]
    return {
        "version": 1,
        "as_of": "2026-11-04",
        "note": "합성 반도체 팹 · 클린룸 유틸리티 원장 시드 (산업 도면 순위 6위). 실제 팹 설비가 아닙니다.",
        "plant": {
            "name": "Fab-1 클린룸 · 초순수 유틸리티 (합성)",
            "kind": "6위 · 반도체 팹 · 클린룸 (SEMI UPW · PCW · GMS)",
            "units": [{"code": "SF1", "label": "Fab-1 유틸리티동", "capacity_mw": 85}],
            "domain": "semiconductor_fab",
            "code_scheme": "semi",
            "terms": {
                "code": "SEMI 설비코드",
                "procedure": "SOP",
                "procedure_long": "팹 유틸리티 표준운영절차서(SOP)",
                "change": "MOP",
                "telemetry": "FMCS",
                "control_room": "FMCS 중앙제어실",
                "drawing": "팹 P&ID",
                "site": "반도체 팹 클린룸",
                "field_worker": "FAB 엔지니어",
                "trip": "인터록 정지",
                "supervisor": "FAB파트장",
                "archive_prefix": "FMC",
                "permit": "PTW · LOTO",
                "bypass": "PCW 바이패스밸브",
                "console_title": "반도체 팹 · 클린룸 FMCS 자율 관제 콘솔",
                "kiosk_title": "UPW · PCW · 특수가스 현장 점검 단말",
            },
        },
        "sectors": sectors,
        "floors": FLOORS,
        "drawings": drawings,
        "equipment": equipment,
        "sensors": sensors,
        "edges": edges,
        "connectors": add_connectors(equipment, edges),
        "voting": [{"tag": "SF1UPW10CP01", "logic": "2oo3", "channels": ["A", "B", "C"], "tolerance": 0.4}],
        "moc": [
            {"moc_no": "MOP-2026-5104", "kks": "SF1PCW10AP01", "tag": "SF1PCW10CP01", "param": "alarm_high", "old": 5.8, "new": 6.4, "unit": "bar", "design_limit": 7.0, "approved_by": "FE-502", "approved_on": "2026-11-03", "status": "approved", "reason": "EUV 베이버 증설에 따른 PCW 순환펌프 토출 경보 상한 조정"}
        ],
        "personnel": [
            {"id": "FE-501", "name": "김클린", "role": "FAB파트장", "authorized_sectors": ["*"]},
            {"id": "FE-502", "name": "박반도", "role": "UPW·PCW 기술사", "authorized_sectors": ["upw_ro", "cleanroom_ffu", "pcw_chiller"]},
            {"id": "FE-518", "name": "이특수", "role": "특수가스·스크러버 책임자", "authorized_sectors": ["specialty_gas", "scrubber_exhaust"]},
            {"id": "FE-505", "name": "정엔지", "role": "FAB 엔지니어", "authorized_sectors": ["*"]},
        ],
        "aop": [
            {"id": "SOP-501-PCW", "title": "노광기 PCW 냉각온도 급등 · 조절밸브 고착", "sectors": ["pcw_chiller"], "triggers": ["SF1PCW10CT01", "SF1PCW20CG02"], "steps": ["PCW 바이패스밸브를 열어 노광기 냉각 유량을 복구한다", "고착된 조절밸브 액추에이터를 점검한다"], "risk_actions": ["PCW 바이패스 개방"], "high_risk": True},
            {"id": "SOP-502-UPW", "title": "UPW 고압 RO 펌프 압력 전송기 채널 편차", "sectors": ["upw_ro"], "triggers": ["SF1UPW10CP01"], "steps": ["채널 B/C와 현장 압력계 실측 비교 후 채널 A 격리"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-504-GAS", "title": "SiH4 특수가스 캐비닛 누출 경보 (고위험 인터록)", "sectors": ["specialty_gas"], "triggers": ["SF1GAS10CQ01"], "steps": ["즉시 FMCS 전구역 ESV 차단 및 질소 퍼지 개시"], "risk_actions": ["특수가스 ESV 강제 차단"], "high_risk": True},
            {"id": "SOP-505-EXH", "title": "FFU 운전 전류 저하 · 스크러버 배기 음압 하락", "sectors": ["cleanroom_ffu", "scrubber_exhaust"], "triggers": ["SF1FFU10CE01", "SF1EXH10CP01"], "steps": ["예비 배기 송풍기 기동 및 산성 배기 댐퍼 개도 확인"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-COM-FLT", "title": "FMCS 계측 포인트 값 고정", "sectors": ["*"], "triggers": [], "steps": ["PLC I/O 카드 점검 및 예비 채널 전환"], "risk_actions": [], "high_risk": False, "role": "flatline"},
            {"id": "SOP-COM-SPK", "title": "센서 루프 순간 스파이크 잡음", "sectors": ["*"], "triggers": [], "steps": ["전송기 실드 접지 확인"], "risk_actions": [], "high_risk": False, "role": "spike"},
        ],
        "a0_drawings": [],
        "interlocks": [
            {
                "aop_id": "SOP-501-PCW",
                "target": "SF1PCW20AA02",
                "fault": "VALVE_STUCK_LOW",
                "steps": [
                    {"no": 1, "req_depth": -1, "kks": "SF1PCW10AP01", "check": {"kind": "below", "tag": "SF1PCW10CP01", "value": 6.6}, "text": "PCW 펌프 토출압 6.6 bar 이하 확인"},
                    {"no": 2, "req_depth": 0, "kks": "SF1PCW20AA03", "check": {"kind": "at_least", "tag": "SF1PCW20CG03", "value": 50.0}, "text": "PCW 바이패스밸브 50% 이상 개방 확인"},
                    {"no": 3, "req_depth": 0, "kks": "SF1PCW20AA02", "check": {"kind": "loto"}, "text": "유틸리티 LOTO 점검표 서명 확인"},
                ],
            }
        ],
        "symbol_legend": SYMBOL_LEGEND,
        "history": [{"date": "2026-10-08", "drawing": "PCW-503-CHL", "kind": "revision", "rev": "Rev.5", "note": "노광기 베이버 PCW 루프 증설 개정"}],
        "physics": {
            "valve": "SF1PCW20AA02",
            "bypass": "SF1PCW20AA03",
            "tag_valve": "SF1PCW20CG02",
            "tag_bypass": "SF1PCW20CG03",
            "tag_flow": "SF1PCW20CF01",
            "tag_pump": "SF1PCW10CP01",
            "tag_hot": "SF1PCW10CT01",
            "qd": 1450.0,
            "u0": 0.78,
            "kb": 0.42,
            "p0": 4.8,
            "p_gain": 1.1,
            "t0": 21.5,
            "tin": 12.0,
            "m": 9500.0,
            "advection_ms": 4000,
            "shown": ["SF1PCW20CG02", "SF1PCW20CG03", "SF1PCW20CF01", "SF1PCW10CP01", "SF1PCW10CT01"],
            "drift_tag": "SF1UPW10CP01",
            "drift_bias": -4.2,
        },
    }


def build_water_plant():
    sectors = [
        {"key": "intake_raw", "code": "Sector01Int", "building": "취수 펌프장", "label": "원수 취수 · 착수정", "kks": "WT1Z01", "drawing": "WTP-601-INT", "blurb": "원수 취수펌프 · 착수정 · 유량계 · 유입 제수밸브"},
        {"key": "coag_sediment", "code": "Sector02Sed", "building": "응집 · 침전지", "label": "약품 혼화 · 침전지", "kks": "WT1Z02", "drawing": "WTP-602-SED", "blurb": "응집제 정량펌프 · 침전지 상등수 탁도계 · 슬러지 인발밸브"},
        {"key": "membrane_ro", "code": "Sector03Mem", "building": "막여과(UF/RO)동", "label": "막여과 · 가압여과", "kks": "WT1Z03", "drawing": "WTP-603-MEM", "blurb": "UF/RO 가압 피드펌프 · 막 모듈 차압 조절 · 역세 바이패스밸브"},
        {"key": "ozone_disinfect", "code": "Sector04Ozn", "building": "오존 · 소독동", "label": "고도정수(오존 · 염소)", "kks": "WT1Z04", "drawing": "WTP-604-OZN", "blurb": "오존 발생기 · 배오존 누출 감지기 · 활성탄 흡착지"},
        {"key": "treated_supply", "code": "Sector05Sup", "building": "정수지 · 송수동", "label": "정수지 · 광역 송수펌프", "kks": "WT1Z05", "drawing": "WTP-605-SUP", "blurb": "광역 송수펌프 · 배수지 수위계 · 송수 압력 제어반"},
    ]
    drawings = [
        {"id": "WTP-601-INT", "sector": "intake_raw", "title": "원수 취수펌프 · 착수정 계통도", "rev": "Rev.3", "issued": "2026-08-11", "signer": "FE-602", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WTP-602-SED", "sector": "coag_sediment", "title": "응집 · 침전 약품 주입 계통도", "rev": "Rev.2", "issued": "2026-07-24", "signer": "FE-602", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WTP-603-MEM", "sector": "membrane_ro", "title": "막여과(UF/RO) · 역세 순환 계통도", "rev": "Rev.4", "issued": "2026-09-30", "signer": "FE-602", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WTP-604-OZN", "sector": "ozone_disinfect", "title": "고도정수 오존 · 소독 감시 계통도", "rev": "Rev.3", "issued": "2026-08-29", "signer": "FE-618", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
        {"id": "WTP-605-SUP", "sector": "treated_supply", "title": "정수지 · 광역 송수 펌프 계통도", "rev": "Rev.3", "issued": "2026-09-05", "signer": "FE-618", "ignore_zones": [[0.035, 0.895, 0.66, 0.975]]},
    ]
    raw_eq = [
        ("WT1INT10AP01", "원수 주 취수펌프 P1", "intake_raw", "B1F", "WTP-601-INT", "pump"),
        ("WT1INT20AP01", "원수 예비 취수펌프 P2", "intake_raw", "B1F", "WTP-601-INT", "pump"),
        ("WT1INT10TK01", "원수 유입 착수정", "intake_raw", "OUT", "WTP-601-INT", "tank"),
        ("WT1INT10VV01", "유입 제수 전동밸브", "intake_raw", "1F", "WTP-601-INT", "valve"),
        ("WT1INT20VV01", "유출 조절 버터플라이밸브", "intake_raw", "1F", "WTP-601-INT", "valve"),
        ("WT1INT10PN01", "취수장 현장 감시반", "intake_raw", "1F", "WTP-601-INT", "panel"),

        ("WT1SED10TK01", "주 침전지 #1", "coag_sediment", "OUT", "WTP-602-SED", "tank"),
        ("WT1SED20TK01", "약품 혼화 반응조", "coag_sediment", "1F", "WTP-602-SED", "tank"),
        ("WT1SED10AP01", "응집제 PAC 정량펌프", "coag_sediment", "1F", "WTP-602-SED", "pump"),
        ("WT1SED10VV01", "슬러지 인발 밸브", "coag_sediment", "B1F", "WTP-602-SED", "valve"),
        ("WT1SED10MF01", "상등수 분배 헤더", "coag_sediment", "1F", "WTP-602-SED", "manifold"),
        ("WT1SED10PN01", "탁도·pH 분석 제어반", "coag_sediment", "1F", "WTP-602-SED", "panel"),

        ("WT1MEM10AP01", "UF 막여과 피드펌프", "membrane_ro", "1F", "WTP-603-MEM", "pump"),
        ("WT1MEM20AA02", "UF 유량 조절밸브", "membrane_ro", "1F", "WTP-603-MEM", "valve"),
        ("WT1MEM20AA03", "막역세 우회 순환밸브", "membrane_ro", "1F", "WTP-603-MEM", "valve"),
        ("WT1MEM10HX01", "막세정 가온 열교환기", "membrane_ro", "1F", "WTP-603-MEM", "exchanger"),
        ("WT1MEM10MF01", "UF 투과수 집합 헤더", "membrane_ro", "2F", "WTP-603-MEM", "manifold"),
        ("WT1MEM20VV01", "RO 농축수 방류밸브", "membrane_ro", "B1F", "WTP-603-MEM", "valve"),

        ("WT1OZN10GN01", "고도정수 오존 발생기", "ozone_disinfect", "1F", "WTP-604-OZN", "generator"),
        ("WT1OZN10SN01", "배오존 접촉조 누출감지기", "ozone_disinfect", "1F", "WTP-604-OZN", "sensor"),
        ("WT1OZN20SN01", "잔류염소 온라인 분석기", "ozone_disinfect", "1F", "WTP-604-OZN", "sensor"),
        ("WT1OZN10TK01", "입상활성탄(BAC) 흡착조", "ozone_disinfect", "OUT", "WTP-604-OZN", "tank"),
        ("WT1OZN10CB01", "오존 전원 인버터반", "ozone_disinfect", "1F", "WTP-604-OZN", "breaker"),
        ("WT1OZN10PN01", "소독 인터록 경보반", "ozone_disinfect", "1F", "WTP-604-OZN", "alarm_panel"),

        ("WT1SUP10AP01", "광역 송수 주펌프 P1", "treated_supply", "B1F", "WTP-605-SUP", "pump"),
        ("WT1SUP20AP01", "광역 송수 예비펌프 P2", "treated_supply", "B1F", "WTP-605-SUP", "pump"),
        ("WT1SUP10TK01", "배수지 정수 저장조", "treated_supply", "OUT", "WTP-605-SUP", "tank"),
        ("WT1SUP10VV01", "송수 본관 수격방지밸브", "treated_supply", "B1F", "WTP-605-SUP", "valve"),
        ("WT1SUP10CB01", "송수펌프 고압 차단기", "treated_supply", "1F", "WTP-605-SUP", "breaker"),
        ("WT1SUP10PN01", "배수지 유량 제어반", "treated_supply", "1F", "WTP-605-SUP", "panel"),
    ]
    by_drw = {}
    equipment = []
    for kks, name, sec, flr, drw, kind in raw_eq:
        i = by_drw.get(drw, 0)
        by_drw[drw] = i + 1
        equipment.append({"kks": kks, "name": name, "sector": sec, "floor": flr, "drawing": drw, "kind": kind, "bbox": BOXES[i]})

    sensors = [
        {"tag": "WT1MEM10CP01", "kks": "WT1MEM10AP01", "label": "UF 피드펌프 토출압", "unit": "bar", "normal": 5.4, "alarm_high": 6.6, "trip_high": 8.0, "deadband": 0.05, "max_slew": 2.0},
        {"tag": "WT1MEM20CG02", "kks": "WT1MEM20AA02", "label": "UF 조절밸브 개도", "unit": "%", "normal": 78.0, "alarm_low": 45.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "WT1MEM20CF01", "kks": "WT1MEM20AA02", "label": "UF 여과 투과 유량", "unit": "m³/h", "normal": 1320.0, "alarm_low": 950.0, "deadband": 18.0, "max_slew": 650.0},
        {"tag": "WT1MEM20CG03", "kks": "WT1MEM20AA03", "label": "역세 우회밸브 개도", "unit": "%", "normal": 0.0, "deadband": 0.5, "max_slew": 100.0},
        {"tag": "WT1MEM10CT01", "kks": "WT1MEM10HX01", "label": "막세정 가온 열교환 온도", "unit": "°C", "normal": 22.0, "alarm_high": 29.0, "trip_high": 35.0, "deadband": 0.25, "max_slew": 4.5},
        {"tag": "WT1INT10CP01", "kks": "WT1INT10AP01", "label": "원수 취수펌프 송수압", "unit": "bar", "normal": 4.1, "alarm_low": 2.9, "trip_low": 2.0, "deadband": 0.05, "max_slew": 1.5},
        {"tag": "WT1SED10CQ01", "kks": "WT1SED10TK01", "label": "침전지 상등수 탁도", "unit": "NTU", "normal": 0.45, "alarm_high": 2.0, "trip_high": 4.0, "deadband": 0.05, "max_slew": 1.5},
        {"tag": "WT1OZN10CQ01", "kks": "WT1OZN10SN01", "label": "배오존 접촉조 누출 농도", "unit": "ppm", "normal": 0.02, "alarm_high": 0.15, "trip_high": 0.40, "deadband": 0.01, "max_slew": 0.2},
        {"tag": "WT1SUP10CE01", "kks": "WT1SUP10AP01", "label": "광역 송수펌프 전류", "unit": "A", "normal": 260.0, "alarm_low": 180.0, "deadband": 4.0, "max_slew": 110.0},
        {"tag": "WT1SUP10CL01", "kks": "WT1SUP10TK01", "label": "배수지 정수 수위", "unit": "%", "normal": 84.0, "alarm_low": 60.0, "trip_low": 40.0, "deadband": 0.5, "max_slew": 8.0},
    ]
    edges = [
        {"from": "WT1SUP10CB01", "to": "WT1SUP10AP01", "medium": "power", "label": "송수펌프 6.6kV 전원", "lag": [0.0, 0.2]},
        {"from": "WT1OZN10SN01", "to": "WT1OZN10PN01", "medium": "signal", "label": "배오존 누출 경보", "lag": [0.0, 0.5]},
        {"from": "WT1OZN10PN01", "to": "WT1OZN10GN01", "medium": "signal", "label": "오존 발생 차단 인터록", "lag": [0.2, 0.8]},
        {"from": "WT1INT10AP01", "to": "WT1SED10TK01", "medium": "feedwater", "label": "원수 착수 도수관", "lag": [0.5, 2.5]},
        {"from": "WT1SED10TK01", "to": "WT1MEM10AP01", "medium": "feedwater", "label": "침전수 여과 인입관", "lag": [0.5, 2.5]},
        {"from": "WT1MEM10AP01", "to": "WT1MEM20AA02", "medium": "chilled_water", "label": "UF 피드 본관", "lag": [0.3, 1.5]},
        {"from": "WT1MEM10AP01", "to": "WT1MEM20AA03", "medium": "chilled_water", "label": "역세 우회관", "lag": [0.3, 1.5]},
        {"from": "WT1MEM20AA02", "to": "WT1MEM10HX01", "medium": "chilled_water", "label": "막세정·여과 루프", "lag": [1.5, 8.0], "flow_tag": "WT1MEM20CF01"},
        {"from": "WT1MEM20AA03", "to": "WT1MEM10HX01", "medium": "chilled_water", "label": "우회 세정수", "lag": [1.5, 8.0]},
        {"from": "WT1SUP10AP01", "to": "WT1SUP10TK01", "medium": "condenser_water", "label": "정수지 광역 송수관", "lag": [1.0, 6.0]},
    ]
    return {
        "version": 1,
        "as_of": "2026-11-04",
        "note": "합성 정수 · 폐수 수처리 플랜트 원장 시드 (산업 도면 순위 7위). 실제 정수장이 아닙니다.",
        "plant": {
            "name": "제1광역 고도정수 · 폐수처리장 (합성)",
            "kind": "7위 · 정수 · 폐수 수처리 (ISA · UF/RO · 오존)",
            "units": [{"code": "WT1", "label": "제1정수장", "capacity_mw": 30}],
            "domain": "water_plant",
            "code_scheme": "water",
            "terms": {
                "code": "수처리 ISA 코드",
                "procedure": "SOP",
                "procedure_long": "수처리 비상대응절차서(SOP)",
                "change": "MOP",
                "telemetry": "수운영 SCADA",
                "control_room": "수운영 중앙제어실",
                "drawing": "수처리 P&ID",
                "site": "광역 정수장",
                "field_worker": "수처리 운영원",
                "trip": "설비 정지",
                "supervisor": "수운영팀장",
                "archive_prefix": "WTP",
                "permit": "PTW · LOTO",
                "bypass": "역세 우회밸브",
                "console_title": "정수 · 폐수 수처리 SCADA 자율 관제 콘솔",
                "kiosk_title": "취수 · 막여과 · 오존 현장 점검 단말",
            },
        },
        "sectors": sectors,
        "floors": FLOORS,
        "drawings": drawings,
        "equipment": equipment,
        "sensors": sensors,
        "edges": edges,
        "connectors": add_connectors(equipment, edges),
        "voting": [{"tag": "WT1INT10CP01", "logic": "2oo3", "channels": ["A", "B", "C"], "tolerance": 0.4}],
        "moc": [
            {"moc_no": "MOP-2026-6104", "kks": "WT1MEM10AP01", "tag": "WT1MEM10CP01", "param": "alarm_high", "old": 6.6, "new": 7.2, "unit": "bar", "design_limit": 8.0, "approved_by": "FE-602", "approved_on": "2026-11-03", "status": "approved", "reason": "UF 막 모듈 증설에 따른 피드펌프 토출 경보 상한 조정"}
        ],
        "personnel": [
            {"id": "WT-601", "name": "강맑은", "role": "수운영팀장", "authorized_sectors": ["*"]},
            {"id": "FE-602", "name": "한정수", "role": "상하수도 기술사", "authorized_sectors": ["intake_raw", "coag_sediment", "membrane_ro"]},
            {"id": "FE-618", "name": "조오존", "role": "수질환경 기사", "authorized_sectors": ["ozone_disinfect", "treated_supply"]},
            {"id": "FE-605", "name": "송여과", "role": "수처리 운영원", "authorized_sectors": ["*"]},
        ],
        "aop": [
            {"id": "SOP-601-MEM", "title": "막세정 열교환 온도 상승 · UF 유량조절밸브 고착", "sectors": ["membrane_ro"], "triggers": ["WT1MEM10CT01", "WT1MEM20CG02"], "steps": ["역세 우회밸브를 열어 여과 유량을 복구한다", "고착된 조절밸브 개도 구동기 점검"], "risk_actions": ["역세 우회밸브 개방"], "high_risk": True},
            {"id": "SOP-602-INT", "title": "원수 취수펌프 송수압 전송기 채널 편차", "sectors": ["intake_raw"], "triggers": ["WT1INT10CP01"], "steps": ["현장 아날로그 압력계 대조 후 채널 A 격리"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-604-OZN", "title": "오존 접촉조 배오존 누출 경보 (고위험 차단)", "sectors": ["ozone_disinfect"], "triggers": ["WT1OZN10CQ01"], "steps": ["즉시 오존 발생기 전원 차단 및 배오존 파괴장치 가동"], "risk_actions": ["오존 발생기 강제 정지"], "high_risk": True},
            {"id": "SOP-605-SUP", "title": "광역 송수펌프 전류 저하 · 배수지 수위 하락", "sectors": ["treated_supply"], "triggers": ["WT1SUP10CE01", "WT1SUP10CL01"], "steps": ["예비 송수펌프 P2 병렬 기동 및 수격방지밸브 확인"], "risk_actions": [], "high_risk": False},
            {"id": "SOP-COM-FLT", "title": "SCADA 현장 포인트 값 고정", "sectors": ["*"], "triggers": [], "steps": ["RTU 계측 보드 점검 및 예비 채널 전환"], "risk_actions": [], "high_risk": False, "role": "flatline"},
            {"id": "SOP-COM-SPK", "title": "계측 루프 순간 스파이크 잡음", "sectors": ["*"], "triggers": [], "steps": ["전송기 절연 및 접지 확인"], "risk_actions": [], "high_risk": False, "role": "spike"},
        ],
        "a0_drawings": [],
        "interlocks": [
            {
                "aop_id": "SOP-601-MEM",
                "target": "WT1MEM20AA02",
                "fault": "VALVE_STUCK_LOW",
                "steps": [
                    {"no": 1, "req_depth": -1, "kks": "WT1MEM10AP01", "check": {"kind": "below", "tag": "WT1MEM10CP01", "value": 7.4}, "text": "UF 피드펌프 토출압 7.4 bar 이하 확인"},
                    {"no": 2, "req_depth": 0, "kks": "WT1MEM20AA03", "check": {"kind": "at_least", "tag": "WT1MEM20CG03", "value": 50.0}, "text": "역세 우회밸브 50% 이상 개방 확인"},
                    {"no": 3, "req_depth": 0, "kks": "WT1MEM20AA02", "check": {"kind": "loto"}, "text": "수처리 차단 LOTO 점검표 서명 확인"},
                ],
            }
        ],
        "symbol_legend": SYMBOL_LEGEND,
        "history": [{"date": "2026-09-30", "drawing": "WTP-603-MEM", "kind": "revision", "rev": "Rev.4", "note": "UF 막여과 · 역세 순환밸브 개정"}],
        "physics": {
            "valve": "WT1MEM20AA02",
            "bypass": "WT1MEM20AA03",
            "tag_valve": "WT1MEM20CG02",
            "tag_bypass": "WT1MEM20CG03",
            "tag_flow": "WT1MEM20CF01",
            "tag_pump": "WT1MEM10CP01",
            "tag_hot": "WT1MEM10CT01",
            "qd": 1320.0,
            "u0": 0.78,
            "kb": 0.42,
            "p0": 5.4,
            "p_gain": 1.1,
            "t0": 22.0,
            "tin": 12.0,
            "m": 9800.0,
            "advection_ms": 4000,
            "shown": ["WT1MEM20CG02", "WT1MEM20CG03", "WT1MEM20CF01", "WT1MEM10CP01", "WT1MEM10CT01"],
            "drift_tag": "WT1INT10CP01",
            "drift_bias": -2.4,
        },
    }


def main():
    targets = {
        "building_mep_db.json": build_building_mep(),
        "electrical_db.json": build_electrical(),
        "fire_safety_db.json": build_fire_safety(),
        "semiconductor_fab_db.json": build_semiconductor_fab(),
        "water_plant_db.json": build_water_plant(),
    }
    for fname, data in targets.items():
        eq_kinds = {e["kind"] for e in data["equipment"]}
        legend = []
        for row in data["symbol_legend"]:
            ks = [k for k in row["kinds"] if k in eq_kinds]
            if ks:
                legend.append({**row, "kinds": ks})
        data["symbol_legend"] = legend
        # Verify critical invariants right here
        assert len(data["sectors"]) == 5
        assert len(data["drawings"]) == 5
        assert len(data["equipment"]) >= 30
        eq_set = {e["kks"] for e in data["equipment"]}
        for s in data["sensors"]:
            assert s["tag"][:8] == s["kks"][:8], (s["tag"], s["kks"])
            assert s["kks"] in eq_set
        roles = {a.get("role") for a in data["aop"]}
        assert "flatline" in roles and "spike" in roles
        p = FIXTURES / fname
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {p} ({len(data['equipment'])} eq, {len(data['sensors'])} sensors, {len(data['connectors'])} connectors)")


if __name__ == "__main__":
    main()
