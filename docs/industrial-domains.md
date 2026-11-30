# 산업 도면 도메인 사용량 순위 및 다중 관제 확장 (`blueprint-sandbox`)

실제 산업·건설·플랜트 현장의 CAD/엔지니어링 도면 발행·관리 비중과 `blueprint-sandbox` 5-Gate · Δt 역추적 · SDS 델타 판독 아키텍처의 지원 현황입니다.

## 산업별 도면 사용 빈도 순위

| 순위 | 도메인 키 | 도메인 이름 | 추정 도면 비중 | 도면 / 코드 표준 | 대표 계통 · 시나리오 접두사 |
| --- | --- | --- | --- | --- | --- |
| **1위** | `building_mep` | 🏗️ 건축 · 구조 · 공조 설비 | **35%** | BIM · MEP (`BM1...`, `ARC`/`HVC`/`PLB`) | 공조기 AHU · 냉온수 · 배관 · BMS 전력 (`B1~B7, B3F`) |
| **2위** | `electrical` | ⚡ 전기 배선 · 수변전 | **22%** | IEC · KEC 단선결선도 (`EL1...`, `SLD`/`WIR`) | 22.9kV 수변전 · 주배전반 · MCC 동력 · 전등분전반 (`E1~E7, E3F`) |
| **3위** | `fire_safety` | 🧯 소방 · 방재 설비 | **15%** | NFPA · NFSC (`FP1...`, `FPD`/`FAD`/`FSD`) | 소화펌프 · 스프링클러 · 옥내소화전 · R형 감지기 · 제연 (`F1~F7, F3F`) |
| **4위** | `power_plant` *(기본)* | 🏭 1.2GW 화력발전소 (공정 P&ID) | **13%** | KKS (`10...`, `PID-101~105`) | 보일러 · 터빈 · 급수 · 발전전기 · 통풍/환경 (`P1~P7, P3F`) |
| **5위** | `aidc` | 🖥️ 100MW AI 데이터센터 | **10%** | DCIM · MEP (`DC1...`, `MEP`/`NET`/`SLD`) | DLC GPU 랙 · 패브릭 · CDU · UPS · 칠러/냉각탑 (`D1~D7, D3F`) |
| *(통합)* | *(제어 · 계장 루프)* | 계장 · 제어(I&C) · 통신 루프 | **5%** | ISA-5.1 / IEC 62443 | 각 도메인의 센서/통신 간선(`signal` · `network`)으로 통합 |

## 아키텍처 통합 방식
- 코어 엔진(5-Gate · SDS · Δt 역추적 · `PlantSim` · `GravityOCR-KO` 크롭/심볼/델타)은 **5개 도메인 모두 동일**합니다.
- 도메인 전환 시 [`core/src/domain.rs`](../core/src/domain.rs)가 해당 원장(`core/fixtures/*_db.json`)과 시나리오(`core/fixtures/*_scenarios.json`), 마스터 도면 5장(`core/fixtures/drawings/*.png`)을 즉시 교체합니다.
- 모든 12글자 설비·센서 코드는 [`CodeScheme`](../core/src/plant.rs) (`Kks`, `Dcim`, `Bim`, `Iec`, `Nfpa`)가 자리별 숫자/영문 마스크로 OCR 혼동(1↔I, 0↔O)을 자동 복원합니다.
