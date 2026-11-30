"""합성 발전소 · AI 데이터센터 사건 시나리오 생성기. 시드 대장의 센서마다 1초 간격 시계열을 만들고 이상 징후를 얹습니다.

    python scripts/gen_plant_cases.py [출력 JSON] [시드]
    python scripts/gen_plant_cases.py --domain aidc [출력 JSON] [시드]

기본 출력은 core/fixtures/plant_scenarios.json (AI 데이터센터는 core/fixtures/aidc_scenarios.json) 입니다.
값은 모두 합성이며 실제 발전소 · 데이터센터 계측이 아닙니다.

시계열은 t = -60 ~ +90 초 (151 개 표본)이고, t = 0 은 사건의 기준 시각(`t0`)입니다.
이상 징후는 (시각, 값) 꼭짓점을 잇는 꺾은선으로 만들고, 꼭짓점 사이 기준값 구간에는 데드밴드보다 훨씬 작은 잡음을 얹습니다.
값 고정(동결)은 잡음까지 없앤 상수 구간입니다.

시나리오 (docs/powerplant-control-plan.md 7절 · Part 8-3)
  P1   터빈 주증기 압력 채널 A 드리프트 (2oo3 보팅 · 현장 게이지 26.0 MPa)
  P2   보일러 과열 · 2홉 상류 103동 급수조절밸브 18% 고착 (도면 점프)
  P3   주급수펌프 Red-line MOC (승인 원장 31.0 MPa 와 일치)
  P3F  같은 Red-line 의 위조 수치 35.0 MPa
  P4   고압터빈 베어링 진동 고 (상류 이상 없음, 고위험)
  P5   과열기 온도 순간 잡음 (슬루율 위반 스파이크)
  P6   윤활유 온도 계측값 고정 (40 초째 분산 0)
  P7   노내 압력 기울기 선행 경보 · 유인통풍기 실속

AI 데이터센터 시나리오 (docs/aidc-control-plan.md 2절, 발전소 시나리오와 1:1)
  D1   101동 Pod A 인랙 매니폴드 공급 압력 채널 A 드리프트 (2oo3 보팅 · 현장 압력계 2.4 bar)      ← P1
  D2   GPU Pod A 과열 · 2홉 상류 103동 CDU 2차측 유량조절밸브 18% 고착 (도면 점프 OPC-103-101) ← P2
  D3   CDU 2차 순환펌프 A Red-line MOP (승인 원장 3.5 bar 와 일치)                                ← P3
  D3F  같은 Red-line 의 위조 수치 4.5 bar (콜드플레이트 내압 한계 4.0 bar 초과)                     ← P3F
  D4   104동 UPS 배터리 셀 온도 · 오프가스 상승 (열폭주 전조, 상류 이상 없음, 고위험)              ← P4
  D5   GPU 정션 온도 EMI 순간 잡음 (145 °C 스파이크)                                              ← P5
  D6   랙 냉각수 출구 온도 BMC 텔레메트리 고정 (40 초째 42.000 °C)                                ← P6
  D7   105동 냉각탑 팬 인버터 전류 급락 → 냉수 공급 온도 기울기 선행 경보                          ← P7
"""

import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, "core", "fixtures", "synthetic_db.json")
AIDC_SEED = os.path.join(ROOT, "core", "fixtures", "aidc_db.json")
BME_SEED = os.path.join(ROOT, "core", "fixtures", "building_mep_db.json")
ELC_SEED = os.path.join(ROOT, "core", "fixtures", "electrical_db.json")
FPD_SEED = os.path.join(ROOT, "core", "fixtures", "fire_safety_db.json")
SEM_SEED = os.path.join(ROOT, "core", "fixtures", "semiconductor_fab_db.json")
WTP_SEED = os.path.join(ROOT, "core", "fixtures", "water_plant_db.json")
FROM_S = -60
LENGTH = 151  # -60 .. +90
# 처음 시나리오를 만든 뒤에 원장에 더한 센서. 같은 난수 흐름에서 뽑으면 뒤따르는 기존 센서 값이 모두 바뀌므로
# 센서마다 따로 시드를 잡은 난수로 뽑습니다 (기존 시나리오 값은 그대로).
LATE_TAGS = ["10LAB20CG103"]


def ramp(points, t):
    """꼭짓점 (시각, 값) 을 잇는 꺾은선의 t 에서의 값. 첫 꼭짓점 앞과 마지막 뒤는 끝값을 유지합니다."""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


class Builder:
    def __init__(self, db, rng, late_seed=0):
        self.db = db
        self.rng = rng
        self.late_seed = late_seed
        self.sensors = {s["tag"]: s for s in db["sensors"]}

    def baseline(self, tag, value=None, rng=None):
        s = self.sensors[tag]
        v = s["normal"] if value is None else value
        sigma = s["deadband"] * 0.12
        rng = rng or self.rng
        return [round(v + rng.gauss(0.0, sigma), 3) for _ in range(LENGTH)]

    def all_normal(self):
        series = {tag: self.baseline(tag) for tag in self.sensors if tag not in LATE_TAGS}
        for tag in LATE_TAGS:
            if tag in self.sensors:
                series[tag] = self.baseline(tag, rng=random.Random(f"{self.late_seed}/{tag}"))
        return series

    def shape(self, tag, points, noise=True):
        """꼭짓점 꺾은선 + 작은 잡음. 꺾은선이 움직이는 구간에는 잡음을 줄입니다."""
        s = self.sensors[tag]
        sigma = s["deadband"] * 0.12 if noise else 0.0
        out = []
        for i in range(LENGTH):
            t = FROM_S + i
            out.append(round(ramp(points, t) + self.rng.gauss(0.0, sigma), 3))
        return out


def idx(t):
    return t - FROM_S


def scenario_p1(b):
    series = b.all_normal()
    tag = "10MAA10CP001"
    a = b.shape(tag, [(-2.0, 26.0), (4.0, 14.2), (90.0, 14.2)])
    ch_b = b.baseline(tag)
    ch_c = b.baseline(tag)
    # DCS 대표값은 2oo3 보팅의 가운데 값입니다.
    series[tag] = [round(sorted(x)[1], 3) for x in zip(a, ch_b, ch_c)]
    return {
        "id": "P1",
        "title": "터빈 주증기 압력 급락 (전송기 A 드리프트)",
        "story": "102동 고압터빈 주증기 압력 채널 A 만 14.2 MPa 로 떨어지고 B · C 와 현장 게이지는 26.0 MPa 입니다.",
        "t0": "2026-11-04T14:20:00+09:00",
        "now_s": 1,
        "alarm": {"tag": tag, "channel": "A", "at_s": 0.0, "value": 21.9, "kind": "low", "message": "주증기 압력 저 경보 (채널 A)"},
        "series": series,
        "channels": {tag: {"A": a, "B": ch_b, "C": ch_c}},
        "scans": [
            {"kind": "gauge_card", "at_s": 65, "sector": "turbine", "kks": "10MAA10ST001", "tag": tag, "value": 26.0, "unit": "MPa",
             "worker": "E205", "signed": True, "loto": False, "image": "P1_gauge.png"}
        ],
        "expect": {"verdict": "G2_SENSOR_DRIFT_ISOLATED", "drift_channel": "A", "awaits_field": True, "aop": "AOP-102-IC01"},
    }


def scenario_p2(b):
    series = b.all_normal()
    series["10LAB20CG102"] = b.shape("10LAB20CG102", [(0.0, 78.0), (1.0, 18.0), (90.0, 18.0)])
    series["10LAB20CF001"] = b.shape("10LAB20CF001", [(0.4, 1850.0), (3.0, 1180.0), (6.0, 1120.0), (90.0, 1118.0)])
    series["10LAB10CP001"] = b.shape("10LAB10CP001", [(1.6, 28.5), (2.6, 29.15), (5.0, 29.4), (90.0, 29.42)])
    series["10HAH10CT001"] = b.shape("10HAH10CT001", [(4.2, 610.0), (10.0, 631.0), (20.0, 637.5), (40.0, 638.0), (90.0, 638.2)])
    return {
        "id": "P2",
        "title": "보일러 과열 · 상류 급수조절밸브 고착",
        "story": "103동 2층 급수조절밸브가 18% 에서 고착되어 급수 유량이 줄고, 4초쯤 뒤 101동 과열기 출구 온도가 오릅니다.",
        "t0": "2026-11-04T14:20:00+09:00",
        "now_s": 9,
        "alarm": {"tag": "10HAH10CT001", "channel": None, "at_s": 8.3, "value": 625.4, "kind": "high", "message": "과열기 출구 증기 온도 고 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "root_cause": "10LAB20AA102", "hops": 2, "connector": "OPC-103-101", "aop": "AOP-103-FW02"},
    }


def scenario_p3(b, forged):
    series = b.all_normal()
    # 임펠러 상향 교체 뒤 토출 압력이 29.4 MPa 로 올라 옛 경보 한계 29.0 을 넘은 상태입니다.
    series["10LAB10CP001"] = b.baseline("10LAB10CP001", 29.4)
    value = 35.0 if forged else 31.0
    return {
        "id": "P3F" if forged else "P3",
        "title": "주급수펌프 Red-line 변경 (위조 수치)" if forged else "주급수펌프 Red-line 변경 (MOC 승인)",
        "story": ("Red-line 에 적힌 새 경보 한계 35.0 MPa 가 승인 원장의 31.0 MPa 와 다릅니다." if forged
                  else "현장에서 수기로 고친 도면의 새 경보 한계 31.0 MPa 가 승인 원장과 같습니다."),
        "t0": "2026-11-04T14:30:00+09:00",
        "now_s": 0,
        "alarm": None,
        "series": series,
        "channels": {},
        "scans": [
            {"kind": "redline", "at_s": 0, "sector": "feedwater", "drawing": "PID-103-LAB", "rev": "Rev.3", "kks": "10LAB10AP001", "tag": "10LAB10CP001",
             "moc_no": "MOC-2026-1104", "old": 29.0, "new": value, "unit": "MPa", "worker": "E102", "signed": True, "loto": True,
             "image": "P3F_redline.png" if forged else "P3_redline.png"}
        ],
        "expect": ({"verdict": "G2_REJECT_CONTRADICTION_LOCK"} if forged else {"verdict": "G2_MOC_VERIFIED", "overlay": {"tag": "10LAB10CP001", "alarm_high": 31.0}}),
    }


def scenario_p4(b):
    series = b.all_normal()
    series["10MAD10CY001"] = b.shape("10MAD10CY001", [(0.0, 45.0), (3.0, 95.0), (6.0, 150.0), (9.0, 205.0), (14.0, 212.0), (90.0, 213.0)])
    return {
        "id": "P4",
        "title": "고압터빈 베어링 진동 고 (고위험)",
        "story": "102동 고압터빈 1번 베어링 진동이 212 µm 까지 오르고, 윤활유 · 주증기 등 상류에는 이상이 없습니다.",
        "t0": "2026-11-04T14:25:00+09:00",
        "now_s": 10,
        "alarm": {"tag": "10MAD10CY001", "channel": None, "at_s": 8.7, "value": 201.0, "kind": "high", "message": "터빈 베어링 진동 고 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_VIOLATION_HIGH_RISK", "root_cause": None, "aop": "AOP-102-TB01", "high_risk": True},
    }


def scenario_p5(b):
    series = b.all_normal()
    spiked = list(series["10HAH10CT001"])
    spiked[idx(0)] = 810.0
    series["10HAH10CT001"] = spiked
    return {
        "id": "P5",
        "title": "과열기 온도 순간 잡음 (스파이크)",
        "story": "과열기 출구 온도가 1초 동안만 810 °C 로 튀었다가 돌아옵니다. 열역학적으로 불가능한 변화라 잡음으로 거릅니다.",
        "t0": "2026-11-04T14:40:00+09:00",
        "now_s": 2,
        "alarm": {"tag": "10HAH10CT001", "channel": None, "at_s": 0.0, "value": 810.0, "kind": "high", "message": "과열기 출구 증기 온도 고 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ELIGIBLE_NORMAL", "gate1": "G1_SPIKE_FILTERED", "aop": "AOP-COM-EMI01"},
    }


def scenario_p6(b):
    series = b.all_normal()
    frozen = list(series["10MAV10CT001"])
    for i in range(idx(-40), LENGTH):
        frozen[i] = 56.0
    series["10MAV10CT001"] = frozen
    return {
        "id": "P6",
        "title": "윤활유 온도 계측값 고정 (동결)",
        "story": "윤활유 출구 온도가 56.0 °C 에서 40초째 잡음조차 없이 멈춰 있고, 베어링 진동 등 하류는 정상입니다.",
        "t0": "2026-11-04T14:45:00+09:00",
        "now_s": 0,
        "alarm": {"tag": "10MAV10CT001", "channel": None, "at_s": -40.0, "value": 56.0, "kind": "high", "message": "윤활유 출구 온도 고 경보 (지속)"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G1_SENSOR_FLATLINE", "aop": "AOP-COM-IC02"},
    }


def scenario_p7(b):
    series = b.all_normal()
    series["10HLB10CE001"] = b.shape("10HLB10CE001", [(0.0, 360.0), (2.0, 300.0), (4.0, 285.0), (90.0, 282.0)])
    series["10HAD10CP101"] = b.shape("10HAD10CP101", [(2.0, -0.1), (10.0, 0.38), (30.0, 0.95), (60.0, 1.1), (90.0, 1.12)], noise=False)
    return {
        "id": "P7",
        "title": "노내 압력 선행 경보 · 유인통풍기 실속",
        "story": "105동 유인통풍기 전류가 떨어진 2초쯤 뒤 노내 압력이 빠르게 오릅니다. 경보 한계 전이지만 트립까지 30초 안이라 먼저 알립니다.",
        "t0": "2026-11-04T14:50:00+09:00",
        "now_s": 6,
        "alarm": {"tag": "10HAD10CP101", "channel": None, "at_s": 5.0, "value": 0.08, "kind": "pre_alarm", "message": "노내 압력 상승 기울기 선행 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "trigger": "HIGH_SLOPE_PRE_ALARM", "root_cause": "10HLB10AN001", "aop": "AOP-105-DR01"},
    }


# ───────────────────────── AI 데이터센터 (D1 ~ D7, D3F) ─────────────────────────
# 발전소 시나리오와 같은 판정 경로를 밟도록 모양을 맞췄습니다. 값은 데이터센터 단위(bar · LPM · °C · A)입니다.


def scenario_d1(b):
    series = b.all_normal()
    tag = "DC1MNF10CP01"
    a = b.shape(tag, [(-3.0, 2.4), (3.0, 0.8), (90.0, 0.8)])
    ch_b = b.baseline(tag)
    ch_c = b.baseline(tag)
    # BMC 대표값은 2oo3 보팅의 가운데 값입니다.
    series[tag] = [round(sorted(x)[1], 3) for x in zip(a, ch_b, ch_c)]
    return {
        "id": "D1",
        "title": "랙 매니폴드 공급 압력 급락 (전송기 A 드리프트)",
        "story": "101동 Pod A 인랙 매니폴드 공급 압력 채널 A 만 0.8 bar 로 떨어지고(누수 의심 경보) B · C 와 현장 압력계는 2.4 bar 입니다.",
        "t0": "2026-11-04T15:20:00+09:00",
        "now_s": 1,
        "alarm": {"tag": tag, "channel": "A", "at_s": 0.0, "value": 1.58, "kind": "low", "message": "매니폴드 공급 압력 저 경보 (채널 A · 누수 의심)"},
        "series": series,
        "channels": {tag: {"A": a, "B": ch_b, "C": ch_c}},
        "scans": [
            {"kind": "gauge_card", "at_s": 65, "sector": "compute", "kks": "DC1MNF10MV01", "tag": tag, "value": 2.4, "unit": "bar",
             "worker": "FE-205", "signed": True, "loto": False, "image": "D1_gauge.png"}
        ],
        "expect": {"verdict": "G2_SENSOR_DRIFT_ISOLATED", "drift_channel": "A", "awaits_field": True, "aop": "EOP-101-IC01"},
    }


def scenario_d2(b):
    series = b.all_normal()
    series["DC1CDU20CG02"] = b.shape("DC1CDU20CG02", [(0.0, 78.0), (1.0, 18.0), (90.0, 18.0)])
    series["DC1CDU20CF01"] = b.shape("DC1CDU20CF01", [(0.4, 1200.0), (3.0, 765.0), (6.0, 727.0), (90.0, 725.0)])
    # 막힌 냉각수 때문에 펌프 토출압이 1초 남짓 늦게 오릅니다 (역류 여파), 매니폴드 공급 압력은 내려갑니다.
    series["DC1CDU10CP01"] = b.shape("DC1CDU10CP01", [(1.6, 2.8), (2.6, 3.23), (5.0, 3.4), (90.0, 3.41)])
    series["DC1MNF10CP01"] = b.shape("DC1MNF10CP01", [(1.4, 2.4), (3.5, 2.12), (6.0, 2.05), (90.0, 2.05)])
    series["DC1GPU10CT01"] = b.shape("DC1GPU10CT01", [(4.2, 68.0), (8.0, 80.0), (12.0, 87.0), (16.0, 88.6), (30.0, 89.2), (90.0, 89.4)])
    return {
        "id": "D2",
        "title": "GPU Pod 과열 · 상류 CDU 유량조절밸브 고착",
        "story": "103동 2층 CDU 2차측 유량조절밸브가 18% 에서 고착되어 냉각수 유량이 1,200 → 725 LPM 으로 줄고, 4초쯤 뒤 101동 GPU Pod A 정션 온도가 오릅니다.",
        "t0": "2026-11-04T15:25:00+09:00",
        "now_s": 15,
        "alarm": {"tag": "DC1GPU10CT01", "channel": None, "at_s": 14.5, "value": 88.1, "kind": "high", "message": "GPU 정션 온도 고 경보 (스로틀링 진입)"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "root_cause": "DC1CDU20AA02", "hops": 2, "connector": "OPC-103-101", "aop": "EOP-103-CDU02"},
    }


def scenario_d3(b, forged):
    series = b.all_normal()
    # B200 2단계 증설 뒤 토출 압력이 3.2 bar 로 올라 옛 경보 한계 3.0 을 넘은 상태입니다.
    series["DC1CDU10CP01"] = b.baseline("DC1CDU10CP01", 3.2)
    value = 4.5 if forged else 3.5
    return {
        "id": "D3F" if forged else "D3",
        "title": "CDU 순환펌프 Red-line 변경 (위조 수치)" if forged else "CDU 순환펌프 Red-line 변경 (MOP 승인)",
        "story": ("Red-line 에 적힌 새 경보 한계 4.5 bar 가 승인 원장의 3.5 bar 와 다르고 콜드플레이트 내압 한계 4.0 bar 도 넘습니다." if forged
                  else "현장에서 수기로 고친 MEP 도면의 새 경보 한계 3.5 bar 가 승인 원장(MOP-2026-1104)과 같습니다."),
        "t0": "2026-11-04T15:30:00+09:00",
        "now_s": 0,
        "alarm": None,
        "series": series,
        "channels": {},
        "scans": [
            {"kind": "redline", "at_s": 0, "sector": "cooling", "drawing": "MEP-103-CDU", "rev": "Rev.3", "kks": "DC1CDU10AP01", "tag": "DC1CDU10CP01",
             "moc_no": "MOP-2026-1104", "old": 3.0, "new": value, "unit": "bar", "worker": "FE-102", "signed": True, "loto": True,
             "image": "D3F_redline.png" if forged else "D3_redline.png"}
        ],
        "expect": ({"verdict": "G2_REJECT_CONTRADICTION_LOCK"} if forged else {"verdict": "G2_MOC_VERIFIED", "overlay": {"tag": "DC1CDU10CP01", "alarm_high": 3.5}}),
    }


def scenario_d4(b):
    series = b.all_normal()
    series["DC1BES10CT01"] = b.shape("DC1BES10CT01", [(0.0, 31.0), (3.0, 45.0), (6.0, 58.0), (9.0, 71.0), (14.0, 77.0), (90.0, 78.0)])
    # 셀 온도가 먼저 오르고 오프가스(H2)가 뒤따릅니다 (경보 한계 아래).
    series["DC1BES10CQ01"] = b.shape("DC1BES10CQ01", [(5.0, 2.0), (12.0, 16.0), (90.0, 19.0)])
    return {
        "id": "D4",
        "title": "UPS 배터리 셀 온도 급등 (열폭주 전조 · 고위험)",
        "story": "104동 지하 리튬이온 배터리 랙의 셀 최고 온도가 78 °C 까지 오르고 오프가스가 뒤따릅니다. 배터리실 공조 등 상류에는 이상이 없습니다.",
        "t0": "2026-11-04T15:35:00+09:00",
        "now_s": 10,
        "alarm": {"tag": "DC1BES10CT01", "channel": None, "at_s": 6.5, "value": 60.2, "kind": "high", "message": "배터리 셀 온도 고 경보 (열폭주 전조)"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_VIOLATION_HIGH_RISK", "root_cause": None, "aop": "EOP-104-BAT01", "high_risk": True},
    }


def scenario_d5(b):
    series = b.all_normal()
    spiked = list(series["DC1GPU10CT01"])
    spiked[idx(0)] = 145.0
    series["DC1GPU10CT01"] = spiked
    return {
        "id": "D5",
        "title": "GPU 정션 온도 순간 잡음 (EMI 스파이크)",
        "story": "GPU 정션 온도가 1초 동안만 145 °C 로 튀었다가 68 °C 로 돌아옵니다. 열용량상 불가능한 변화라 잡음으로 거릅니다.",
        "t0": "2026-11-04T15:40:00+09:00",
        "now_s": 2,
        "alarm": {"tag": "DC1GPU10CT01", "channel": None, "at_s": 0.0, "value": 145.0, "kind": "high", "message": "GPU 정션 온도 고 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ELIGIBLE_NORMAL", "gate1": "G1_SPIKE_FILTERED", "aop": "EOP-COM-EMI01"},
    }


def scenario_d6(b):
    series = b.all_normal()
    frozen = list(series["DC1GPU10CT02"])
    for i in range(idx(-40), LENGTH):
        frozen[i] = 42.0
    series["DC1GPU10CT02"] = frozen
    return {
        "id": "D6",
        "title": "랙 냉각수 출구 온도 값 고정 (BMC 데몬 행)",
        "story": "Pod A 랙 냉각수 출구 온도가 42.000 °C 에서 40초째 잡음조차 없이 멈춰 있고, 환수 매니폴드 등 하류는 정상입니다.",
        "t0": "2026-11-04T15:45:00+09:00",
        "now_s": 0,
        "alarm": {"tag": "DC1GPU10CT02", "channel": None, "at_s": -40.0, "value": 42.0, "kind": "high", "message": "랙 냉각수 출구 온도 고 경보 (지속)"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G1_SENSOR_FLATLINE", "aop": "EOP-COM-BMC02"},
    }


def scenario_d7(b):
    series = b.all_normal()
    series["DC1CTW10CE01"] = b.shape("DC1CTW10CE01", [(0.0, 360.0), (2.0, 300.0), (4.0, 285.0), (90.0, 282.0)])
    series["DC1CHL10CT01"] = b.shape("DC1CHL10CT01", [(2.0, 18.0), (10.0, 20.4), (30.0, 23.25), (60.0, 24.0), (90.0, 24.1)], noise=False)
    return {
        "id": "D7",
        "title": "냉수 공급 온도 선행 경보 · 냉각탑 팬 인버터 이상",
        "story": "105동 냉각탑 팬 인버터 전류가 떨어진 2초쯤 뒤 칠러 냉수 공급 온도가 빠르게 오릅니다. 경보 한계 전이지만 셧다운까지 30초 안이라 먼저 알립니다.",
        "t0": "2026-11-04T15:50:00+09:00",
        "now_s": 6,
        "alarm": {"tag": "DC1CHL10CT01", "channel": None, "at_s": 5.0, "value": 18.9, "kind": "pre_alarm", "message": "냉수 공급 온도 상승 기울기 선행 경보"},
        "series": series,
        "channels": {},
        "scans": [],
        "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "trigger": "HIGH_SLOPE_PRE_ALARM", "root_cause": "DC1CTW10AN01", "aop": "EOP-105-CTW01"},
    }


def make_ranked_scenarios(prefix, cfg):
    """산업 도메인(building_mep, electrical, fire_safety)용 표준 8시나리오(*1..*7, *3F) 생성."""

    def s1(b):
        series = b.all_normal()
        tag = cfg["s1_tag"]
        v0 = b.sensors[tag]["normal"]
        drift_v = cfg["s1_drift"]
        a = b.shape(tag, [(-3.0, v0), (3.0, drift_v), (90.0, drift_v)])
        ch_b = b.baseline(tag)
        ch_c = b.baseline(tag)
        series[tag] = [round(sorted(x)[1], 3) for x in zip(a, ch_b, ch_c)]
        return {
            "id": f"{prefix}1",
            "title": cfg["s1_title"],
            "story": cfg["s1_story"],
            "t0": cfg["t0"],
            "now_s": 1,
            "alarm": {"tag": tag, "channel": "A", "at_s": 0.0, "value": cfg["s1_alarm_val"], "kind": "low", "message": cfg["s1_msg"]},
            "series": series,
            "channels": {tag: {"A": a, "B": ch_b, "C": ch_c}},
            "scans": [{
                "kind": "gauge_card", "at_s": 65, "sector": cfg["s1_sector"], "kks": cfg["s1_kks"], "tag": tag,
                "value": v0, "unit": cfg["s1_unit"], "worker": cfg["worker"], "signed": True, "loto": False, "image": f"{prefix}1_gauge.png"
            }],
            "expect": {"verdict": "G2_SENSOR_DRIFT_ISOLATED", "drift_channel": "A", "awaits_field": True, "aop": cfg["s1_aop"]},
        }

    def s2(b):
        series = b.all_normal()
        tv, tf, tp, th = cfg["s2_tags"]
        series[tv] = b.shape(tv, [(0.0, 78.0), (1.0, 18.0), (90.0, 18.0)])
        q0 = b.sensors[tf]["normal"]
        series[tf] = b.shape(tf, [(0.4, q0), (3.0, q0 * 0.64), (6.0, q0 * 0.60), (90.0, q0 * 0.60)])
        p0 = b.sensors[tp]["normal"]
        series[tp] = b.shape(tp, [(1.6, p0), (2.6, p0 + cfg["s2_dp"] * 0.7), (5.0, p0 + cfg["s2_dp"]), (90.0, p0 + cfg["s2_dp"])])
        t0 = b.sensors[th]["normal"]
        ta = cfg["s2_hot_alarm"]
        series[th] = b.shape(th, [(4.2, t0), (8.0, (t0 + ta) * 0.55), (12.0, ta * 0.98), (16.0, ta + 1.5), (40.0, ta + 2.5), (90.0, ta + 2.7)])
        return {
            "id": f"{prefix}2",
            "title": cfg["s2_title"],
            "story": cfg["s2_story"],
            "t0": cfg["t0"],
            "now_s": 15,
            "alarm": {"tag": th, "channel": None, "at_s": 14.5, "value": ta + 0.2, "kind": "high", "message": cfg["s2_msg"]},
            "series": series,
            "channels": {},
            "scans": [],
            "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "root_cause": cfg["s2_valve_kks"], "aop": cfg["s2_aop"]},
        }

    def s3(b, forged):
        series = b.all_normal()
        tag = cfg["s3_tag"]
        series[tag] = b.baseline(tag, cfg["s3_cur"])
        val = cfg["s3_forged"] if forged else cfg["s3_ok"]
        return {
            "id": f"{prefix}3F" if forged else f"{prefix}3",
            "title": cfg["s3_title_f"] if forged else cfg["s3_title_ok"],
            "story": cfg["s3_story_f"] if forged else cfg["s3_story_ok"],
            "t0": cfg["t0"],
            "now_s": 0,
            "alarm": None,
            "series": series,
            "channels": {},
            "scans": [{
                "kind": "redline", "at_s": 0, "sector": cfg["s3_sector"], "drawing": cfg["s3_drw"], "rev": cfg["s3_rev"],
                "kks": cfg["s3_kks"], "tag": tag, "moc_no": cfg["s3_moc"], "old": cfg["s3_old"], "new": val,
                "unit": cfg["s3_unit"], "worker": cfg["worker"], "signed": True, "loto": True,
                "image": f"{prefix}3F_redline.png" if forged else f"{prefix}3_redline.png"
            }],
            "expect": ({"verdict": "G2_REJECT_CONTRADICTION_LOCK"} if forged else {"verdict": "G2_MOC_VERIFIED", "overlay": {"tag": tag, "alarm_high": cfg["s3_ok"]}}),
        }

    def s4(b):
        series = b.all_normal()
        tag = cfg["s4_tag"]
        v0, va, vh = cfg["s4_vals"]
        series[tag] = b.shape(tag, [(0.0, v0), (3.0, (v0 + va) * 0.5), (7.0, va + (vh - va) * 0.4), (14.0, vh), (90.0, vh * 1.02)])
        return {
            "id": f"{prefix}4",
            "title": cfg["s4_title"],
            "story": cfg["s4_story"],
            "t0": cfg["t0"],
            "now_s": 10,
            "alarm": {"tag": tag, "channel": None, "at_s": 6.8, "value": va + 0.1, "kind": "high", "message": cfg["s4_msg"]},
            "series": series,
            "channels": {},
            "scans": [],
            "expect": {"verdict": "G3_VIOLATION_HIGH_RISK", "root_cause": None, "aop": cfg["s4_aop"], "high_risk": True},
        }

    def s5(b):
        series = b.all_normal()
        tag = cfg["s5_tag"]
        sp = list(series[tag])
        sp[idx(0)] = cfg["s5_spike"]
        series[tag] = sp
        return {
            "id": f"{prefix}5",
            "title": cfg["s5_title"],
            "story": cfg["s5_story"],
            "t0": cfg["t0"],
            "now_s": 2,
            "alarm": {"tag": tag, "channel": None, "at_s": 0.0, "value": cfg["s5_spike"], "kind": "high", "message": cfg["s5_msg"]},
            "series": series,
            "channels": {},
            "scans": [],
            "expect": {"verdict": "G3_ELIGIBLE_NORMAL", "gate1": "G1_SPIKE_FILTERED", "aop": cfg["s5_aop"]},
        }

    def s6(b):
        series = b.all_normal()
        tag = cfg["s6_tag"]
        fr = list(series[tag])
        for i in range(idx(-40), LENGTH):
            fr[i] = cfg["s6_val"]
        series[tag] = fr
        return {
            "id": f"{prefix}6",
            "title": cfg["s6_title"],
            "story": cfg["s6_story"],
            "t0": cfg["t0"],
            "now_s": 0,
            "alarm": {"tag": tag, "channel": None, "at_s": -40.0, "value": cfg["s6_val"], "kind": "high", "message": cfg["s6_msg"]},
            "series": series,
            "channels": {},
            "scans": [],
            "expect": {"verdict": "G1_SENSOR_FLATLINE", "aop": cfg["s6_aop"]},
        }

    def s7(b):
        series = b.all_normal()
        tu, td = cfg["s7_tags"]
        u0, u1 = cfg["s7_u"]
        d0, d1, d2 = cfg["s7_d"]
        series[tu] = b.shape(tu, [(0.0, u0), (2.0, (u0 + u1) * 0.5), (4.0, u1), (90.0, u1)])
        series[td] = b.shape(td, [(2.0, d0), (10.0, d1), (30.0, d2), (90.0, d2)], noise=False)
        return {
            "id": f"{prefix}7",
            "title": cfg["s7_title"],
            "story": cfg["s7_story"],
            "t0": cfg["t0"],
            "now_s": 6,
            "alarm": {"tag": td, "channel": None, "at_s": 5.0, "value": (d0 + d1) * 0.5, "kind": "pre_alarm", "message": cfg["s7_msg"]},
            "series": series,
            "channels": {},
            "scans": [],
            "expect": {"verdict": "G3_ADVERSE_UPSTREAM_CAUSE", "trigger": "HIGH_SLOPE_PRE_ALARM", "root_cause": cfg["s7_kks"], "aop": cfg["s7_aop"]},
        }

    return [s1, s2, lambda b: s3(b, False), lambda b: s3(b, True), s4, s5, s6, s7]


BME_CFG = {
    "t0": "2026-11-04T16:10:00+09:00", "worker": "FE-405",
    "s1_tag": "BM1AHU10CP01", "s1_drift": 90.0, "s1_alarm_val": 158.0, "s1_sector": "hvac_ahu", "s1_kks": "BM1AHU10AN01",
    "s1_unit": "Pa", "s1_aop": "SOP-402-DUC", "s1_title": "공조기 덕트 정압 급락 (전송기 A 드리프트)",
    "s1_story": "공조기실 메인 AHU 덕트 정압 채널 A 만 90 Pa 로 떨어지고 B·C 와 현장 차압계는 240 Pa 입니다.", "s1_msg": "덕트 정압 저 경보 (채널 A)",
    "s2_tags": ("BM1CHW20CG02", "BM1CHW20CF01", "BM1CHW10CP01", "BM1AHU10CT01"), "s2_dp": 0.5, "s2_hot_alarm": 23.0,
    "s2_valve_kks": "BM1CHW20AA02", "s2_aop": "SOP-402-AHU", "s2_title": "공조기 급기 과온 · 냉온수 조절밸브 고착",
    "s2_story": "냉온수 조절밸브가 18% 에서 고착되어 코일 유량이 줄고 4초 뒤 AHU 급기 온도가 상승합니다.", "s2_msg": "AHU 급기 온도 고 경보",
    "s3_tag": "BM1CHW10CP01", "s3_cur": 3.6, "s3_old": 3.8, "s3_ok": 4.2, "s3_forged": 5.2, "s3_sector": "chilled_plumb",
    "s3_drw": "PLB-403-CHW", "s3_rev": "Rev.4", "s3_kks": "BM1CHW10AP01", "s3_moc": "MOP-2026-4104", "s3_unit": "bar",
    "s3_title_ok": "냉온수 펌프 Red-line 변경 (MOP 승인)", "s3_title_f": "냉온수 펌프 Red-line 변경 (위조 수치)",
    "s3_story_ok": "현장 수정 도면의 새 경보 한계 4.2 bar 가 MOP-2026-4104 원장과 일치합니다.",
    "s3_story_f": "Red-line 새 경보 한계 5.2 bar 가 원장 4.2 bar 및 내압 한계 4.8 bar 를 초과합니다.",
    "s4_tag": "BM1PWR20CE01", "s4_vals": (320.0, 420.0, 470.0), "s4_aop": "SOP-401-COR",
    "s4_title": "기계실 동력 MCC 과전류 급등 (고위험)", "s4_story": "상류 변화 없이 MCC 동력반 전류가 470 A 로 급등합니다.", "s4_msg": "MCC 동력반 과전류 고 경보",
    "s5_tag": "BM1AHU10CT01", "s5_spike": 65.0, "s5_aop": "SOP-COM-SPK",
    "s5_title": "AHU 급기 온도 순간 잡음 (스파이크)", "s5_story": "급기 온도가 1초간 65 °C 로 튀었다가 즉시 복귀합니다.", "s5_msg": "AHU 급기 온도 고 경보",
    "s6_tag": "BM1COR10CT01", "s6_val": 12.5, "s6_aop": "SOP-COM-FLT",
    "s6_title": "냉동기 출구 냉수 온도 값 고정 (BMS 동결)", "s6_story": "냉동기 출구 온도가 40초째 12.500 °C 로 고정되어 있습니다.", "s6_msg": "냉수 온도 고 경보 (지속)",
    "s7_tags": ("BM1ENV10CE01", "BM1ENV10CQ01"), "s7_u": (180.0, 130.0), "s7_d": (8.0, 17.0, 32.0), "s7_kks": "BM1ENV10FN01",
    "s7_aop": "SOP-405-ENV", "s7_title": "주차장 CO 농도 선행 경보 · 배기팬 전류 저하", "s7_story": "배기팬 전류 하락 후 주차장 CO 농도가 빠르게 오릅니다.", "s7_msg": "주차장 CO 상승 기울기 선행 경보",
}

ELC_CFG = {
    "t0": "2026-11-04T16:20:00+09:00", "worker": "FE-205",
    "s1_tag": "EL1SWG10CE01", "s1_drift": 780.0, "s1_alarm_val": 1100.0, "s1_sector": "main_switchgear", "s1_kks": "EL1SWG10CB01",
    "s1_unit": "A", "s1_aop": "EOP-202-CT01", "s1_title": "저압 주모선 전류 급락 (CT 채널 A 드리프트)",
    "s1_story": "주모선 ACB 전류 채널 A 만 780 A 로 떨어지고 B·C 와 현장 계측기는 1450 A 입니다.", "s1_msg": "주모선 CT 전류 편차 경보 (채널 A)",
    "s2_tags": ("EL1MCC20CG02", "EL1MCC20CF01", "EL1MCC10CP01", "EL1HVS10CT01"), "s2_dp": 0.55, "s2_hot_alarm": 88.0,
    "s2_valve_kks": "EL1MCC20AA02", "s2_aop": "EOP-201-TR01", "s2_title": "주변압기 권선 과열 · 냉각유 조절밸브 고착",
    "s2_story": "냉각유 제어밸브 18% 고착으로 유량이 줄고 4초 뒤 주변압기 권선 온도가 상승합니다.", "s2_msg": "주변압기 권선 온도 고 경보",
    "s3_tag": "EL1MCC10CP01", "s3_cur": 3.4, "s3_old": 3.5, "s3_ok": 3.9, "s3_forged": 4.9, "s3_sector": "mcc_motor",
    "s3_drw": "WIR-203-MCC", "s3_rev": "Rev.4", "s3_kks": "EL1MCC10AP01", "s3_moc": "MOP-2026-2104", "s3_unit": "bar",
    "s3_title_ok": "오일 순환펌프 Red-line 변경 (MOP 승인)", "s3_title_f": "오일 순환펌프 Red-line 변경 (위조 수치)",
    "s3_story_ok": "현장 수정 배선도의 새 경보 한계 3.9 bar 가 MOP-2026-2104 원장과 같습니다.",
    "s3_story_f": "Red-line 새 경보 한계 4.9 bar 가 승인 원장 3.9 bar 및 내압 한계 4.5 bar 를 초과합니다.",
    "s4_tag": "EL1MCC10CY01", "s4_vals": (1.8, 6.5, 9.8), "s4_aop": "EOP-203-MT01",
    "s4_title": "인버터 모터 진동 급등 (고위험)", "s4_story": "상류 이상 없이 인버터 모터 진동이 9.8 mm/s 까지 오릅니다.", "s4_msg": "인버터 모터 진동 고 경보",
    "s5_tag": "EL1HVS10CT01", "s5_spike": 148.0, "s5_aop": "EOP-COM-SPK",
    "s5_title": "변압기 권선 온도 순간 잡음 (서지 스파이크)", "s5_story": "권선 온도가 1초간 148 °C 로 튀었다가 즉시 복귀합니다.", "s5_msg": "변압기 권선 온도 고 경보",
    "s6_tag": "EL1PNL10CT01", "s6_val": 66.0, "s6_aop": "EOP-COM-FLT",
    "s6_title": "분전반 부스바 온도 값 고정 (SCADA 동결)", "s6_story": "분전반 부스바 온도가 40초째 66.000 °C 로 고정되어 있습니다.", "s6_msg": "부스바 온도 고 경보 (지속)",
    "s7_tags": ("EL1EMG10CE01", "EL1EMG10CP01"), "s7_u": (140.0, 95.0), "s7_d": (120.0, 75.0, 28.0), "s7_kks": "EL1EMG10FN01",
    "s7_aop": "EOP-205-FAN", "s7_title": "발전기실 차압 하락 선행 경보 · 급기팬 전류 저하", "s7_story": "급기팬 전류 하락 후 발전기실 차압이 빠르게 내려갑니다.", "s7_msg": "발전기실 차압 하락 선행 경보",
}

FPD_CFG = {
    "t0": "2026-11-04T16:30:00+09:00", "worker": "FE-305",
    "s1_tag": "FP1SPR10CP01", "s1_drift": 4.1, "s1_alarm_val": 5.3, "s1_sector": "sprinkler_riser", "s1_kks": "FP1SPR10VV01",
    "s1_unit": "bar", "s1_aop": "FOP-302-PRT", "s1_title": "스프링클러 2차 압력 급락 (압력스위치 A 드리프트)",
    "s1_story": "2층 알람밸브 2차 압력 채널 A 만 4.1 bar 로 떨어지고 B·C 와 현장 압력계는 7.2 bar 입니다.", "s1_msg": "스프링클러 2차 압력 저 경보 (채널 A)",
    "s2_tags": ("FP1PMP20CG02", "FP1PMP20CF01", "FP1PMP10CP01", "FP1SPR10CT01"), "s2_dp": 1.1, "s2_hot_alarm": 45.0,
    "s2_valve_kks": "FP1PMP20AA02", "s2_aop": "FOP-301-SPR", "s2_title": "냉각살수 구역 온도 상승 · 시험밸브 고착",
    "s2_story": "성능시험 밸브 18% 고착으로 소화수 방수 유량이 줄고 4초 뒤 구역 온도가 상승합니다.", "s2_msg": "화재구역 헤드 주위 온도 고 경보",
    "s3_tag": "FP1PMP10CP01", "s3_cur": 9.3, "s3_old": 9.8, "s3_ok": 10.6, "s3_forged": 13.0, "s3_sector": "fire_pump",
    "s3_drw": "FPD-301-PMP", "s3_rev": "Rev.3", "s3_kks": "FP1PMP10AP01", "s3_moc": "MOP-2026-3104", "s3_unit": "bar",
    "s3_title_ok": "소화펌프 Red-line 변경 (MOP 승인)", "s3_title_f": "소화펌프 Red-line 변경 (위조 수치)",
    "s3_story_ok": "현장 수정 소방도면의 새 경보 한계 10.6 bar 가 MOP-2026-3104 원장과 같습니다.",
    "s3_story_f": "Red-line 새 경보 한계 13.0 bar 가 승인 원장 10.6 bar 및 내압 한계 12.0 bar 를 넘습니다.",
    "s4_tag": "FP1ALM10CQ01", "s4_vals": (0.4, 3.6, 6.9), "s4_aop": "FOP-304-ALM",
    "s4_title": "연기감지기 광전농도 급등 (화재 전조 · 고위험)", "s4_story": "상류 설비 변화 없이 연기감지기 광전농도가 6.9 %/m 로 상승합니다.", "s4_msg": "연기감지기 광전농도 고 경보",
    "s5_tag": "FP1SPR10CT01", "s5_spike": 95.0, "s5_aop": "FOP-COM-SPK",
    "s5_title": "헤드 주위 온도 순간 잡음 (스파이크)", "s5_story": "헤드 주위 온도가 1초간 95 °C 로 튀었다가 즉시 24 °C 로 복귀합니다.", "s5_msg": "헤드 주위 온도 고 경보",
    "s6_tag": "FP1PMP10CL01", "s6_val": 72.0, "s6_aop": "FOP-COM-FLT",
    "s6_title": "저수조 수위 값 고정 (R형 수신기 동결)", "s6_story": "소화 저수조 수위가 40초째 72.000 % 로 고정되어 있습니다.", "s6_msg": "저수조 수위 저 경보 (지속)",
    "s7_tags": ("FP1SMK10CE01", "FP1SMK10CP01"), "s7_u": (210.0, 145.0), "s7_d": (52.0, 41.0, 27.0), "s7_kks": "FP1SMK10FN01",
    "s7_aop": "FOP-305-SMK", "s7_title": "전실 제연 차압 하락 선행 경보 · 제연팬 전류 저하", "s7_story": "제연팬 운전 전류 저하 후 부속실 제연 차압이 빠르게 내려갑니다.", "s7_msg": "부속실 제연 차압 하락 선행 경보",
}

SEM_CFG = {
    "t0": "2026-11-04T16:40:00+09:00", "worker": "FE-505",
    "s1_tag": "SF1UPW10CP01", "s1_drift": 7.8, "s1_alarm_val": 10.6, "s1_sector": "upw_ro", "s1_kks": "SF1UPW10AP01",
    "s1_unit": "bar", "s1_aop": "SOP-502-UPW", "s1_title": "UPW RO 펌프 토출압 급락 (전송기 A 드리프트)",
    "s1_story": "초순수 RO 고압펌프 압력 채널 A 만 7.8 bar 로 떨어지고 B·C 와 현장 압력계는 14.5 bar 입니다.", "s1_msg": "UPW RO 펌프 압력 저 경보 (채널 A)",
    "s2_tags": ("SF1PCW20CG02", "SF1PCW20CF01", "SF1PCW10CP01", "SF1PCW10CT01"), "s2_dp": 0.9, "s2_hot_alarm": 25.0,
    "s2_valve_kks": "SF1PCW20AA02", "s2_aop": "SOP-501-PCW", "s2_title": "노광기 PCW 냉각온도 상승 · 조절밸브 고착",
    "s2_story": "PCW 유량 조절밸브가 18% 에서 고착되어 노광기 냉각수 유량이 줄고 4초 뒤 공급온도가 상승합니다.", "s2_msg": "노광기 PCW 공급 온도 고 경보",
    "s3_tag": "SF1PCW10CP01", "s3_cur": 5.5, "s3_old": 5.8, "s3_ok": 6.4, "s3_forged": 7.6, "s3_sector": "pcw_chiller",
    "s3_drw": "PCW-503-CHL", "s3_rev": "Rev.5", "s3_kks": "SF1PCW10AP01", "s3_moc": "MOP-2026-5104", "s3_unit": "bar",
    "s3_title_ok": "PCW 순환펌프 Red-line 변경 (MOP 승인)", "s3_title_f": "PCW 순환펌프 Red-line 변경 (위조 수치)",
    "s3_story_ok": "현장 수정 팹 도면의 새 경보 한계 6.4 bar 가 MOP-2026-5104 원장과 일치합니다.",
    "s3_story_f": "Red-line 새 경보 한계 7.6 bar 가 승인 원장 6.4 bar 및 내압 한계 7.0 bar 를 넘습니다.",
    "s4_tag": "SF1GAS10CQ01", "s4_vals": (0.1, 2.6, 4.8), "s4_aop": "SOP-504-GAS",
    "s4_title": "SiH4 특수가스 캐비닛 누출 급등 (고위험 인터록)", "s4_story": "상류 설비 변화 없이 실란 가스 캐비닛 농도가 4.8 ppm 으로 급등합니다.", "s4_msg": "SiH4 가스 누출 고 경보",
    "s5_tag": "SF1PCW10CT01", "s5_spike": 62.0, "s5_aop": "SOP-COM-SPK",
    "s5_title": "노광기 PCW 온도 순간 잡음 (스파이크)", "s5_story": "노광기 PCW 공급 온도가 1초간 62 °C 로 튀었다가 즉시 21.5 °C 로 복귀합니다.", "s5_msg": "노광기 PCW 온도 고 경보",
    "s6_tag": "SF1UPW10CQ01", "s6_val": 17.2, "s6_aop": "SOP-COM-FLT",
    "s6_title": "초순수 비저항 값 고정 (FMCS 동결)", "s6_story": "초순수 비저항 계측값이 40초째 17.200 MΩ·cm 로 고정되어 있습니다.", "s6_msg": "초순수 비저항 저 경보 (지속)",
    "s7_tags": ("SF1FFU10CE01", "SF1EXH10CP01"), "s7_u": (195.0, 132.0), "s7_d": (42.0, 31.0, 18.0), "s7_kks": "SF1FFU10FN01",
    "s7_aop": "SOP-505-EXH", "s7_title": "산성 배기 음압 하락 선행 경보 · FFU 전류 저하", "s7_story": "클린룸 FFU 뱅크 전류 저하 후 산성 배기 닥트 음압이 빠르게 내려갑니다.", "s7_msg": "산성 배기 닥트 음압 하락 선행 경보",
}

WTP_CFG = {
    "t0": "2026-11-04T16:50:00+09:00", "worker": "FE-605",
    "s1_tag": "WT1INT10CP01", "s1_drift": 2.1, "s1_alarm_val": 2.8, "s1_sector": "intake_raw", "s1_kks": "WT1INT10AP01",
    "s1_unit": "bar", "s1_aop": "SOP-602-INT", "s1_title": "원수 취수펌프 송수압 급락 (전송기 A 드리프트)",
    "s1_story": "취수펌프 송수압 채널 A 만 2.1 bar 로 떨어지고 B·C 와 현장 압력계는 4.1 bar 입니다.", "s1_msg": "원수 취수펌프 송수압 저 경보 (채널 A)",
    "s2_tags": ("WT1MEM20CG02", "WT1MEM20CF01", "WT1MEM10CP01", "WT1MEM10CT01"), "s2_dp": 0.9, "s2_hot_alarm": 29.0,
    "s2_valve_kks": "WT1MEM20AA02", "s2_aop": "SOP-601-MEM", "s2_title": "막세정 열교환 온도 상승 · UF 유량조절밸브 고착",
    "s2_story": "UF 유량조절밸브가 18% 에서 고착되어 투과 유량이 줄고 4초 뒤 세정 열교환 온도가 상승합니다.", "s2_msg": "막세정 가온 열교환 온도 고 경보",
    "s3_tag": "WT1MEM10CP01", "s3_cur": 6.3, "s3_old": 6.6, "s3_ok": 7.2, "s3_forged": 8.6, "s3_sector": "membrane_ro",
    "s3_drw": "WTP-603-MEM", "s3_rev": "Rev.4", "s3_kks": "WT1MEM10AP01", "s3_moc": "MOP-2026-6104", "s3_unit": "bar",
    "s3_title_ok": "UF 피드펌프 Red-line 변경 (MOP 승인)", "s3_title_f": "UF 피드펌프 Red-line 변경 (위조 수치)",
    "s3_story_ok": "현장 수정 수처리 도면의 새 경보 한계 7.2 bar 가 MOP-2026-6104 원장과 일치합니다.",
    "s3_story_f": "Red-line 새 경보 한계 8.6 bar 가 승인 원장 7.2 bar 및 내압 한계 8.0 bar 를 넘습니다.",
    "s4_tag": "WT1OZN10CQ01", "s4_vals": (0.02, 0.16, 0.38), "s4_aop": "SOP-604-OZN",
    "s4_title": "오존 접촉조 배오존 누출 급등 (고위험 차단)", "s4_story": "상류 설비 변화 없이 배오존 누출 농도가 0.38 ppm 으로 급등합니다.", "s4_msg": "배오존 누출 농도 고 경보",
    "s5_tag": "WT1MEM10CT01", "s5_spike": 64.0, "s5_aop": "SOP-COM-SPK",
    "s5_title": "막세정 열교환 온도 순간 잡음 (스파이크)", "s5_story": "막세정 열교환 온도가 1초간 64 °C 로 튀었다가 즉시 22.0 °C 로 복귀합니다.", "s5_msg": "막세정 열교환 온도 고 경보",
    "s6_tag": "WT1SUP10CL01", "s6_val": 55.0, "s6_aop": "SOP-COM-FLT",
    "s6_title": "배수지 정수 수위 값 고정 (SCADA 동결)", "s6_story": "배수지 정수 수위가 40초째 55.000 % 로 고정되어 있습니다.", "s6_msg": "배수지 정수 수위 저 경보 (지속)",
    "s7_tags": ("WT1SUP10CE01", "WT1SUP10CL01"), "s7_u": (260.0, 175.0), "s7_d": (84.0, 68.0, 48.0), "s7_kks": "WT1SUP10AP01",
    "s7_aop": "SOP-605-SUP", "s7_title": "배수지 정수 수위 하락 선행 경보 · 송수펌프 전류 저하", "s7_story": "광역 송수펌프 전류 저하 후 배수지 정수 수위가 빠르게 내려갑니다.", "s7_msg": "배수지 정수 수위 하락 선행 경보",
}


DOMAINS = {
    "plant": (SEED, "plant_scenarios.json", [scenario_p1, scenario_p2, lambda b: scenario_p3(b, False), lambda b: scenario_p3(b, True), scenario_p4, scenario_p5, scenario_p6, scenario_p7]),
    "aidc": (AIDC_SEED, "aidc_scenarios.json", [scenario_d1, scenario_d2, lambda b: scenario_d3(b, False), lambda b: scenario_d3(b, True), scenario_d4, scenario_d5, scenario_d6, scenario_d7]),
    "building_mep": (BME_SEED, "building_mep_scenarios.json", make_ranked_scenarios("B", BME_CFG)),
    "electrical": (ELC_SEED, "electrical_scenarios.json", make_ranked_scenarios("E", ELC_CFG)),
    "fire_safety": (FPD_SEED, "fire_safety_scenarios.json", make_ranked_scenarios("F", FPD_CFG)),
    "semiconductor_fab": (SEM_SEED, "semiconductor_fab_scenarios.json", make_ranked_scenarios("S", SEM_CFG)),
    "water_plant": (WTP_SEED, "water_plant_scenarios.json", make_ranked_scenarios("W", WTP_CFG)),
}


def main():
    args = sys.argv[1:]
    domain = "plant"
    if len(args) >= 2 and args[0] == "--domain":
        domain = args[1]
        args = args[2:]
    seed_path, default_out, makers = DOMAINS[domain]
    out = args[0] if len(args) > 0 else os.path.join(ROOT, "core", "fixtures", default_out)
    seed = int(args[1]) if len(args) > 1 else 20261104
    db = json.load(open(seed_path, encoding="utf-8"))
    global LATE_TAGS
    if domain != "plant":
        LATE_TAGS = []
    scenarios = []
    for i, make in enumerate(makers):
        # 시나리오마다 따로 시드를 줘서 하나를 고쳐도 다른 시나리오 값이 바뀌지 않게 합니다.
        scenarios.append(make(Builder(db, random.Random(seed + i), late_seed=seed + i)))
    doc = {
        "version": 1,
        "note": f"합성 사건 시나리오입니다. scripts/gen_plant_cases.py{' --domain ' + domain if domain != 'plant' else ''} 가 만들었습니다. 실제 계측이 아닙니다.",
        "from_s": FROM_S,
        "period_s": 1,
        "length": LENGTH,
        "scenarios": scenarios,
    }
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"{out}: 시나리오 {len(scenarios)}개, 센서 {len(db['sensors'])}개 x 표본 {LENGTH}개")


if __name__ == "__main__":
    main()
