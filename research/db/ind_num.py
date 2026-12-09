"""차트 5종 지표 수치 표 ind_daily / ind_weekly — 열 사전 · DDL · 종목 1개 행 생성 (변경 2026-11-30: 지표 수치 DB 동기화 · 엔진 지표화 2단계).

- 값 = 차트 테이블 수치(N) + plot(프라이스 스케일) 값. (구) 텍스트 상태 · 배경색 · 상태 코드 · 방향 열은 없다. 엔진 원값(반올림 전).
  예외(변경 2026-12-01: 상태 열 6개 추가): 교차 상태 3열 `*_x_dir` · 추세 상태 3열 `trend_*_state` 는 TINYINT 상태 코드로 저장한다(텍스트 · 색 · 그 외 상태 코드는 여전히 없음).
  예외 추가(변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가): `bbw_squeeze`(1/0/NULL) · `bbw_color`(+2 ~ −2 / NULL) 2열도 TINYINT 상태 코드로 저장한다.
  추가(변경 2026-12-04: RSI · MACD DB 동기화): MACD 6열(값 3 · 히스토그램 색 상태 코드 `macd_hist_color` TINYINT · 골드/데드 % 2)을 표 끝에 붙이고,
  RSI 골드/데드 2열의 의미를 차트 표 행 반전에 맞춰 교체한다(`rsi_gold_pct` = RSI > Signal 하락 % ≤ 0, `rsi_dead_pct` = RSI < Signal 상승 % ≥ 0).
  추가(변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환): vrvp50/100/200_pos · _poc_pct 6열(DOUBLE)을 표 끝에 붙이고, ma50/100/200_pct · _bars 6열은 폐지(열 사전에서 주석 보존,
  본 DB 는 build.py --ind-dropcols 로 DROP). frame 은 VRVP 를 저장 구간 봉만 계산한다(창 밖 상태 없음 → 값 동일).
  추가(변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화): vrvp50/100/200_touch 3열(TINYINT +1 초록 · −1 빨강 · 0 회색 · NULL)을 표 끝에 붙인다.
  추가(변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장"): 추세 확인 R2 9열 trend_{s,m,l}_ret(DOUBLE, %) · _z(DOUBLE) · _dir(TINYINT +1 / 0 / −1 / NULL)을
  표 끝에 붙인다(auto-vwap.pine R2 블록 2702~2721, trendOff = 0 — 2026-12-10 지속 봉 시리즈 추가로 2734~2755, 출처 줄 2713~2715 → 2745~2747). 레거시 trend_*_pct · _bars · _state 9열은 값 불변 · 설명에 '레거시' 표기.
  추가(변경 2026-12-10: 추세 확인 DB 동기화): 초장기추세(200) R2 3열 trend_xl_ret · _z · _dir 과 지속 봉 4열 trend_s_run · trend_m_run · trend_l_run · trend_xl_run
  (SMALLINT, f_trR2Run 2717, trendOff = 0, 방향 NULL 이면 NULL)을 표 끝에 붙인다(87 → 94열). 접두어 trend_xl = s · m · l 다음 'extra-long'('trend_x' 는 교차 열 *_x_dir 패턴과 겹쳐 쓰지 않음).
- 텍스트 파싱 경로가 아니라 엔진 배열(research/indicators/chart_num.compute)을 직접 읽는다.
- 키 (ticker, date). 일봉 = 거래일, 주봉 = D31 마감 주봉(bars.aggregate, date = 그 주 마지막 세션). 지수 ETF(069500 · 229200)도 같은 표.
- 열 사전 COLUMNS: (이름, DuckDB 형, 설명, (Pine 파일, 줄, 줄에 있어야 할 표지 문자열)). 테스트가 표지 문자열로 줄 번호를 확인한다.

CLI:
  .venv/bin/python research/db/ind_num.py --print-dict      # README 용 열 사전 마크다운 출력
  .venv/bin/python research/db/ind_num.py --sync-readme     # research/db/README.md 의 IND DICT 마커 사이를 갱신
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402  (sys.path 에 research/strategy · research/indicators 추가)
import chart_num as CN  # noqa: E402

AV = 'VWAP/auto-vwap.pine'
VP = 'VOLUME-PRESSURE/volume-pressure-tracker.pine'
TS = 'TRIPLE-STOCH/triple-stochastic-wave.pine'
RD = 'RSI-DIV/rsi-divergence-lines.pine'
BW = 'BB-WIDTH/bollinger-band-width.pine'
MC = 'MACD/cm-ult-macd-mtf.pine'   # 변경 2026-12-04: RSI · MACD DB 동기화

D, S, T = 'DOUBLE', 'SMALLINT', 'TINYINT'

# (변경 2026-12-01 정리: Pine 표 행 줄 번호 1975~2016 은 2026-12-01 Pine 갱신으로 +15 밀려 1990~2031 로 맞춤 — 열 사전 테스트 test_pine_source_lines 복구)
# (이름, 형, 설명, (파일, 줄, 표지))  — 표 수치(N) 먼저, plot 값 다음. 중복 plot(VWAP 가격축 라벨 · 세트 A 가격축 라벨 · BBW 선)은 1개만.
COLUMNS = [
    # ---- Auto VWAP 표: 추세 확인
    ('trend_s_pct', D, '단기추세(VWMA20 vs 50) 이동 % = 마지막 교차 봉 이후 VWMA20 변화율 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1990, '"단기추세"')),
    ('trend_s_bars', S, '단기추세 봉 수(마지막 교차 봉 = 0, barssince) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1990, '"단기추세"')),
    ('trend_m_pct', D, '중기추세(VWMA50 vs 100) 이동 % (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1991, '"중기추세"')),
    ('trend_m_bars', S, '중기추세 봉 수 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1991, '"중기추세"')),
    ('trend_l_pct', D, '장기추세(VWMA100 vs 200) 이동 % (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1992, '"장기추세"')),
    ('trend_l_bars', S, '장기추세 봉 수 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1992, '"장기추세"')),
    # ---- 추세 상태 코드(변경 2026-12-01: 상태 열 6개 추가) — Pine stStateBase · mtStateBase · ltStateBase 와 같은 판정, 확정봉 t. 크로스 봉 = 부호 + *_bars = 0 으로 식별
    ('trend_s_state', T, '단기추세 상태 코드: +3 강상승 / +2 상승 / +1 약상승 / −1 약하락 / −2 하락 / −3 강하락 / NULL 준비 안 됨(VWMA 워밍업). 골든 · 데드 크로스 봉은 별도 코드 없이 부호 + trend_s_bars = 0 (크로스 봉 · 확립 전 = ±2) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1216, 'stStateBase =')),
    ('trend_m_state', T, '중기추세 상태 코드(단기추세와 같은 코드표, trend_m_bars = 0 이 크로스 봉) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1251, 'mtStateBase =')),
    ('trend_l_state', T, '장기추세 상태 코드(단기추세와 같은 코드표, trend_l_bars = 0 이 크로스 봉) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)', (AV, 1281, 'ltStateBase =')),
    # ---- 교차 전환가 (다음 봉 종가가 이 값이면 교차가 바뀐다, 종가 대비 %, 틱 반올림 전). 상태 없음(워밍업 · Sonar 0)이면 NULL
    ('sonar_x_pct', D, 'Sonar 교차 전환가의 종가 대비 % (Sonar 상태 0 이면 NULL)', (AV, 2002, '"Sonar 교차"')),
    ('sonar_x_bars', S, 'Sonar 상태 유지 봉 수(바뀐 봉 = 1)', (AV, 2002, '"Sonar 교차"')),
    ('td_x_pct', D, 'T/D(TEMA↔DEMA) 교차 전환가의 종가 대비 %', (AV, 2003, '"T/D 교차"')),
    ('td_x_bars', S, 'T/D 상태 유지 봉 수', (AV, 2003, '"T/D 교차"')),
    ('de_x_pct', D, 'D/E(DEMA↔EMA) 교차 전환가 C* = (e2 − β·e1)/α 의 종가 대비 %', (AV, 2004, '"D/E 교차"')),
    ('de_x_bars', S, 'D/E 상태 유지 봉 수', (AV, 2004, '"D/E 교차"')),
    # ---- 교차 상태 코드(변경 2026-12-01: 상태 열 6개 추가) — +2 골든 / +1 데드준비(골든 상태인데 약화) / −1 골든준비(데드 상태인데 약화) / −2 데드 / NULL
    ('sonar_x_dir', T, 'Sonar 교차 상태 코드: +2 골든 / +1 데드준비(골든 & 약화) / −1 골든준비(데드 & 약화) / −2 데드 / NULL 워밍업 · 상태 0. 약화 = f_crossWeak(전환가 틱 반올림 후 종가 대비 %: 골든 & >0, 데드 & <0). 틱 = 원주가 마지막 봉 KRX 호가(차트 mintick 상수와 같은 방식)', (AV, 1681, 'f_crossWeak(float st')),
    ('td_x_dir', T, 'T/D(TEMA > DEMA 골든) 교차 상태 코드(Sonar 와 같은 코드표 · 약화 판정, 같음 · 워밍업 NULL)', (AV, 1681, 'f_crossWeak(float st')),
    ('de_x_dir', T, 'D/E(DEMA > EMA 골든) 교차 상태 코드(Sonar 와 같은 코드표 · 약화 판정, 같음 · 워밍업 NULL)', (AV, 1681, 'f_crossWeak(float st')),
    # ---- 변동성 임계가
    ('atr14_pct', D, 'ATR(14, RMA) ÷ 종가 × 100', (AV, 2014, '"ATR(14)"')),
    ('hlrng_hi_pct', D, '고저 변동폭(5) 앞 = SMA5(|고가 − 전 고가| ÷ 전 고가 × 100)', (AV, 2015, '"고저 변동폭("')),
    ('hlrng_lo_pct', D, '고저 변동폭(5) 뒤 = SMA5(|저가 − 전 저가| ÷ 전 저가 × 100)', (AV, 2015, '"고저 변동폭("')),
    ('hlpos_hi_pct', D, '고저 위치(14) 앞 = (14봉 최고가 − 종가) ÷ 종가 × 100 (≥ 0, 고가 = 최고가면 0) — 2026-11-29 신 정의, 구 atr_hi_pct 와 다름', (AV, 2016, '"고저 위치(14)"')),
    ('hlpos_lo_pct', D, '고저 위치(14) 뒤 = (14봉 최저가 − 종가) ÷ 종가 × 100 (≤ 0, 저가 = 최저가면 0)', (AV, 2016, '"고저 위치(14)"')),
    ('volq_pct', D, '변동성 위치(20) Q = σ20 의 직전 120봉 백분위', (AV, 2018, '"변동성 위치(20)"')),
    ('volq_avg', D, '변동성 위치 괄호 = Q 의 최근 20봉 평균', (AV, 2018, '"변동성 위치(20)"')),
    # ---- 지지 · 저항 — (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ma 6열. 대체 = 열 사전 끝 vrvp*_pos · vrvp*_poc_pct 6열.
    #      본 DB 에서는 build.py --ind-dropcols 로 DROP. 원문(정의 · 출처)은 아래 주석과 README '폐지' 블록에 보존.
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma50_pct', D, '50선 = (VWMA50 − 종가) ÷ 종가 × 100', (AV, 1360, 'vwma50[srOff]')),   # (구: auto-vwap.pine:2029 표 행 '"50선"', 2026-12-09 표 출력 VRVP 기준 전환)
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma50_bars', S, '50선 위/아래 같은 쪽 연속 봉', (AV, 1420, 'vwSrRunAt')),   # (구: auto-vwap.pine:2029 표 행, 2026-12-09 표 출력 VRVP 기준 전환)
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma100_pct', D, '100선 = (VWMA100 − 종가) ÷ 종가 × 100', (AV, 1381, 'ltMa1[srOff]')),   # (구: auto-vwap.pine:2030 표 행 '"100선"', 2026-12-09 표 출력 VRVP 기준 전환)
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma100_bars', S, '100선 같은 쪽 연속 봉', (AV, 1421, 'ltM1RunAt')),   # (구: auto-vwap.pine:2030 표 행, 2026-12-09 표 출력 VRVP 기준 전환)
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma200_pct', D, '200선 = (VWMA200 − 종가) ÷ 종가 × 100', (AV, 1402, 'ltMa2[srOff]')),   # (구: auto-vwap.pine:2031 표 행 '"200선"', 2026-12-09 표 출력 VRVP 기준 전환)
    # (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ('ma200_bars', S, '200선 같은 쪽 연속 봉', (AV, 1422, 'ltM2RunAt')),   # (구: auto-vwap.pine:2031 표 행, 2026-12-09 표 출력 VRVP 기준 전환)
    # ---- Volume-Pressure-Tracker 표
    ('vpt_dir_l', D, '방향 행 왼쪽 수(매수 우세 R · 매도 우세 1.0 · 중립 R; R = 최근 5봉 큰 합 ÷ 작은 합, 작은 합 0 → inf, 데이터 없음 NULL)', (VP, 111, 'pressureText')),
    ('vpt_dir_r', D, '방향 행 오른쪽 수(매도 우세 R · 그 외 1.0)', (VP, 111, 'pressureText')),
    ('vpt_sma_l', D, 'SMA 행 왼쪽 수 = 최근 5봉 평균 거래량 ÷ 20봉 평균(오른쪽은 항상 1.0)', (VP, 113, 'avgText')),
    # ---- Triple-Stochastic-Wave 표
    ('stoch_ema_pct', D, 'EMA(20) 이격률 = (종가 ÷ EMA20 − 1) × 100', (TS, 406, 'devTxt')),   # (구: 400 — 변경 2026-12-09 배경 변경으로 Pine +6줄)
    # ---- RSI Div Lines 표
    # (구, 2026-12-04 이전) ('rsi_gold_pct', D, '골드 = RSI < Signal 일 때 RSI 가 Signal 에 닿는 종가 변화 % (≥ 0). 이미 골드 · 해 없음 NULL', (RD, 253, 'goldTxt')),
    # (구, 2026-12-04 이전) ('rsi_dead_pct', D, '데드 = RSI > Signal 일 때 닿는 종가 변화 % (≤ 0). 이미 데드 · 해 없음 NULL', (RD, 255, 'deadTxt')),
    # 변경 2026-12-04(RSI · MACD DB 동기화): 차트 표 행 반전(골드 행 = RSI > Signal, 값 deadTxt 255행 / 데드 행 = RSI < Signal, 값 goldTxt 253행)에 맞춰 의미 교체
    ('rsi_gold_pct', D, '골드 = RSI > Signal 일 때 RSI 가 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [0.001c, c]). RSI ≤ Signal · 범위 안 해 없음 · 미준비 NULL. 2026-12-04 의미 교체(구: gold = RSI<Signal +%). 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값', (RD, 255, 'deadTxt')),
    ('rsi_dead_pct', D, '데드 = RSI < Signal 일 때 닿는 종가 변화 % (≥ 0, 상승 탐색 [c, 100c] — 차트 표는 [c, 2c]). RSI ≥ Signal · 범위 안 해 없음 · 미준비 NULL. 2026-12-04 의미 교체(구: dead = RSI>Signal −%). 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값', (RD, 253, 'goldTxt')),
    # ---- BBW 표 = plot 같은 값
    ('bbw', D, 'BBW 폭(%) = 4·stdev20 ÷ SMA20 × 100 (표 폭 · 막대 plot 같은 값)', (BW, 234, '밴드 폭(BBW) 막대')),
    ('bbw_ma', D, 'BBW MA(SMA 20) (표 MA · 폭 이동평균 plot 같은 값)', (BW, 237, '폭 이동평균')),
    # ---- plot: Auto VWAP
    ('vwma50', D, 'VWMA 50', (AV, 754, 'VWMA 50')),
    ('vwma100', D, 'VWMA 100', (AV, 755, 'VWMA 100')),
    ('vwma200', D, 'VWMA 200', (AV, 756, 'VWMA 200')),
    ('vwap', D, '브이왑(최근 20봉, hlc3) — VWAP 가격축 라벨(807) 과 같은 값', (AV, 806, '"브이왑"')),
    ('vwap_u1', D, 'Upper Band #1 (세트 A 20, 로그 σ × 1)', (AV, 809, 'Upper Band #1')),
    ('vwap_l1', D, 'Lower Band #1', (AV, 810, 'Lower Band #1')),
    ('vwap_u2a', D, 'Upper Band #2 세트 A(20) — 세트 A 상단 가격축 라벨(830) 과 같은 값', (AV, 823, 'Upper Band #2 (세트 A')),
    ('vwap_l2a', D, 'Lower Band #2 세트 A(20) — 하단 라벨(831) 과 같은 값', (AV, 824, 'Lower Band #2 (세트 A')),
    ('vwap_u2b', D, 'Upper Band #2 세트 B(50)', (AV, 825, 'Upper Band #2 (세트 B')),
    ('vwap_l2b', D, 'Lower Band #2 세트 B(50)', (AV, 826, 'Lower Band #2 (세트 B')),
    ('rib_ema', D, '지수 리본 EMA(20)', (AV, 873, '지수 리본 EMA')),
    ('rib_dema', D, '지수 리본 DEMA(20)', (AV, 874, '지수 리본 DEMA')),
    ('rib_tema', D, '지수 리본 TEMA(20)', (AV, 875, '지수 리본 TEMA')),
    ('wpr_bull', T, '%R 강세 다이버전스 원 1/0', (AV, 895, '%R 강세 다이버전스')),
    ('wpr_bear', T, '%R 약세 다이버전스 원 1/0', (AV, 896, '%R 약세 다이버전스')),
    ('vwap_disp', D, 'VWAP 이격도 = 종가 ÷ VWAP × 100', (AV, 902, 'VWAP 이격도')),
    ('obv_1e5', D, 'OBV ÷ 1e5 — 누적 시작 = 원천 첫 봉(차트와 절대값 다름, 봉간 차분만 같음)', (AV, 912, 'OBV (10만)')),
    # ---- plot: Volume-Pressure-Tracker
    ('vpt_vol', D, "'Sell Volume' plot = 총 거래량(누적 막대 구조, bars v 와 같은 값)", (VP, 54, 'Sell Volume')),
    ('vpt_buy', D, "'Buy Volume' plot = 거래량 × (종가 − 저가) ÷ (고가 − 저가), 고가 = 저가면 × 0.5", (VP, 55, 'Buy Volume')),
    ('vpt_vol_sma', D, "'Total Volume SMA' = 거래량 SMA 20", (VP, 56, 'Total Volume SMA')),
    # ---- plot: Triple-Stochastic-Wave (Basis K선)
    ('stoch_slow', D, 'Slow %K (20/9/9)', (TS, 103, 'title="Slow"')),   # (구: 97, 2026-12-09 +6줄)
    ('stoch_mid', D, 'Mid %K (10/6/6)', (TS, 104, 'title="Mid"')),   # (구: 98)
    ('stoch_fast', D, 'Fast %K (5/3/3)', (TS, 105, 'title="Fast"')),   # (구: 99)
    # ---- plot: RSI Div Lines (OB/OS fill 용 이름 없는 plot 4개는 RSI 에서 파생 — 저장 안 함)
    ('rsi', D, 'RSI(hlc3, 14)', (RD, 40, 'title="RSI"')),
    ('rsi_signal', D, 'Signal = WMA14(RSI)', (RD, 47, 'title="Signal"')),
    # ---- BBW 상태 열 2개(변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가). 본 DB 에는 ALTER TABLE ADD COLUMN(build.py --ind-addcols)으로 표 끝에 붙으므로
    #      새로 만드는 표와 열 순서가 같도록 열 사전 맨 끝에 둔다.
    ('bbw_squeeze', T, 'BBW 스퀴즈: 1 = 스퀴즈(bbw ≤ 최근 120봉 최저 bbw × 1.05) / 0 = 아님 / NULL = 판정 불가(bbw 워밍업 · 120봉 창에 bbw 없음 · bar_index < 120, 원천 첫 봉 기준). Pine 은 판정 불가를 false(배경 없음)로 그림. ta.lowest 창 na 처리 = 미확인 가정(창에 na 있으면 na), 영향은 원천 bar_index 120~137', (BW, 82, 'squeezeActive =')),
    ('bbw_color', T, 'BBW 막대 색 코드(vwBandColor, VWAP 최근 20봉 · hlc3 · 로그 σ 밴드 1 · 2): +2 선명 초록(상승 & 밴드워킹) / +1 둔탁 녹 #6E8F72(상승 · 평탄 하단지지) / 0 회색(평탄 공방) / −1 둔탁 빨강 #A57A7A(하락 · 평탄 상단저항) / −2 선명 빨강(하락 & 밴드워킹) / NULL VWAP 없음', (BW, 220, 'vwBandColor =')),
    # ---- MACD 6열(변경 2026-12-04: RSI · MACD DB 동기화). 원본 cm-ult-macd-mtf.pine(v5), 설정 = 차트 설정 Fast 12 · Slow 26 · Signal 9 ·
    #      Oscillator MA SMA · Signal MA SMA · Source hlc3 · 차트 주기(Pine 입력 기본값 close · EMA 와 다름 — chart_num.MACD_* 상수).
    #      본 DB 에는 build.py --ind-updcols 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다.
    ('macd', D, 'MACD = SMA12(hlc3) − SMA26(hlc3) (차트 설정 SMA · hlc3, Pine 기본값 EMA · close 아님)', (MC, 84, 'macd = fast_ma - slow_ma')),
    ('macd_signal', D, 'MACD Signal = SMA9(macd)', (MC, 85, 'signal = request.security')),
    ('macd_hist', D, 'MACD 히스토그램 = macd − macd_signal (0 도 그대로 저장, 차트 plot 은 hist = 0 을 그리지 않음)', (MC, 86, 'hist = macd - signal')),
    ('macd_hist_color', T, 'MACD 히스토그램 색 상태 코드: +2 0선 위 증가(histA_IsUp: hist > hist[1] and hist > 0) / +1 0선 위 감소(histA_IsDown: hist < hist[1] and hist > 0) / −1 0선 아래 감소 = 하락 확대(histB_IsDown: hist < hist[1] and hist <= 0) / −2 0선 아래 증가(histB_IsUp: hist > hist[1] and hist <= 0) / NULL 4상태 모두 false(silver, hist[1] na 직후 포함) · hist na. hist == hist[1] 이면 직전 상태 유지(래치)', (MC, 102, 'histA_IsUp   := hist == hist[1]')),
    ('macd_gold_pct', D, '골드 = MACD > Signal 일 때 MACD 가 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [0.001c, c], 가상 봉 high = max(high, c) · low = min(low, c) · close = c 의 hlc3). MACD ≤ Signal · 범위 안 해 없음 · 미준비 NULL. 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값', (MC, 297, 'gdGoldTxt')),
    ('macd_dead_pct', D, '데드 = MACD < Signal 일 때 닿는 종가 변화 % (≥ 0, 상승 탐색 [c, 100c] — 차트 표는 [c, 2c]). MACD ≥ Signal · 범위 안 해 없음 · 미준비 NULL. 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값', (MC, 299, 'gdDeadTxt')),
    # ---- Triple-Stochastic-Wave 배경 상태(변경 2026-12-09: 배경 = 종가 vs EMA20 · DEMA20). 본 DB 에는 build.py --ind-updcols stoch_wave 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다.
    #      (구 feat_* 의 stoch_wave = 서열 ∧ 종가 vs EMA20 — 폐지 표 · 다른 정의, 이 열과 값이 다름)
    ('stoch_wave', T, 'Triple-Stochastic-Wave 배경(엔진 triple_stoch wave_bg): +1 녹 = 종가 > EMA(20) ∧ 종가 > DEMA(20) / −1 적 = 종가 < EMA(20) ∧ 종가 < DEMA(20) / 0 = 그 외(한쪽만 · 같음) / NULL = 워밍업(EMA20 또는 DEMA20 na — 차트는 배경 없음, 변경 2026-12-09 권고 3; 구: 워밍업 0, NULL 아님). DEMA = 2 × EMA − EMA(EMA), 소스 close, 길이 20(ema_len), EMA SMA 시드 → DEMA 는 앞 38봉 NaN(NULL; 구: 0). 스토캐스틱 서열 · Wave Gap 은 쓰지 않음(변경 2026-12-09)', (TS, 93, 'title="Bull Wave Background"')),
    # ---- 지지·저항 임계가 = VRVP 기준 6열(변경 2026-12-09: 이평선 기준 → VRVP 기준 전환). auto-vwap.pine 파일 끝 블록(2591~2644)을 srOff = 0(확정봉 t)으로.
    #      본 DB 에는 build.py --ind-updcols 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다. 계산 = chart_num.vrvp_sr.
    ('vrvp50_pos', D, 'VRVP(50) 거래량 가중 위치 % = 봉 t 포함 과거 50봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 50(원천 첫 봉 기준) · 종가 na · 구간 거래량 0', (AV, 2641, 'int srVpPos =')),
    ('vrvp50_poc_pct', D, 'VRVP(50) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp50_pos 와 같음', (AV, 2642, 'float srVpDist =')),
    ('vrvp100_pos', D, 'VRVP(100) 거래량 가중 위치 % = 봉 t 포함 과거 100봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 100(원천 첫 봉 기준) · 종가 na · 구간 거래량 0', (AV, 2641, 'int srVpPos =')),
    ('vrvp100_poc_pct', D, 'VRVP(100) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp100_pos 와 같음', (AV, 2642, 'float srVpDist =')),
    ('vrvp200_pos', D, 'VRVP(200) 거래량 가중 위치 % = 봉 t 포함 과거 200봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 200(원천 첫 봉 기준) · 종가 na · 구간 거래량 0', (AV, 2641, 'int srVpPos =')),
    ('vrvp200_poc_pct', D, 'VRVP(200) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp200_pos 와 같음', (AV, 2642, 'float srVpDist =')),
    # ---- VRVP 값 칸 배경 = S&R Power Channel 박스 터치 3열(변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화). auto-vwap.pine 2645~2674(커밋 bf2c389 기준)를 srOff = 0(확정봉 t)으로.
    #      본 DB 에는 build.py --ind-updcols 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다. 계산 = chart_num.vrvp_touch · srp_atr. stoch_wave 와 같은 부호 관례(+1 초록 · −1 빨강).
    ('vrvp50_touch', T, 'VRVP(50) 값 칸 배경 = S&R Power Channel 세트 2(길이 50) 박스 터치: +1 초록 = 지지 박스 터치 / −1 빨강 = 저항 박스 터치 / 0 회색 = 미터치 · 두 박스 모두 터치 & 종가 거리 동률 / NULL = 계산 불가(차트는 회색: 봉 t < 2(e = min(50, bar_index) < 2, 원천 첫 봉 기준) · srpAtr na · 종가 · 고가 · 저가 na). 박스 창 = 봉 t 포함 최근 e봉(봉 수 부족 시 e = t 라 첫 봉 제외), 저항 박스 = [최고 고가 − srpAtr, 최고 고가 + srpAtr], 지지 박스 = [최저 저가 − srpAtr, 최저 저가 + srpAtr], srpAtr = ATR(200, RMA) × 0.5(워밍업 첫 199봉은 TR 누적 평균 × 0.5). 터치 = 저가 ≤ 박스 상단 ∧ 고가 ≥ 박스 하단(경계 포함). 두 박스 모두 터치면 |종가 − 최고 고가| < |종가 − 최저 저가| → −1, 반대 → +1, 같으면 0. VRVP 값(vrvp50_pos)과 독립 — 값이 NULL 이어도 코드가 있을 수 있음(Pine 표 표시와 같음)', (AV, 2665, 'bool srVpInRes = not na(srVpMx) and srVpL <=')),
    ('vrvp100_touch', T, 'VRVP(100) 값 칸 배경 = S&R Power Channel 세트 3(길이 100) 박스 터치. 코드 · NULL · 판정은 vrvp50_touch 와 같음(e = min(100, bar_index)). VRVP 값(vrvp100_pos)과 독립', (AV, 2665, 'bool srVpInRes = not na(srVpMx) and srVpL <=')),
    ('vrvp200_touch', T, 'VRVP(200) 값 칸 배경 = S&R Power Channel 세트 4(길이 200) 박스 터치. 코드 · NULL · 판정은 vrvp50_touch 와 같음(e = min(200, bar_index)). VRVP 값(vrvp200_pos)과 독립', (AV, 2665, 'bool srVpInRes = not na(srVpMx) and srVpL <=')),
    # ---- 추세 확인 R2 9열(변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장, 엔진도 동기화 후 DB 저장"). auto-vwap.pine 파일 끝 R2 블록(2702~2721, 커밋 f2dfd21)을
    #      trendOff = 0(확정봉 t, bar_index = t, 원천 첫 봉 기준)으로. 본 DB 에는 build.py --ind-updcols 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다. 계산 = chart_num.trend_r2.
    #      2026-12-09 정확도 실측 근거(현행 BA 0.61~0.63 < N봉 수익률 부호 0.71) · 2010~2023 OOS 미검증. 레거시 trend_*_pct · _bars · _state 와 별개.
    ('trend_s_ret', D, '단기추세(20) R2 N봉 수익률 % = (종가 ÷ 20봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 20(원천 첫 봉 기준) · 종가 · 20봉 전 종가 na · 20봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0)', (AV, 2745, 'float trR2Ret = trR2C0 / trR2CN - 1')),
    ('trend_s_z', D, '단기추세(20) R2 z = (종가 − 20봉 전 종가) ÷ (ATR(14, RMA) × √20). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_s_ret 와 같음', (AV, 2746, 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))')),
    ('trend_s_dir', T, '단기추세(20) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_s_ret 와 같음, 차트는 \'-\' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음', (AV, 2747, 'bool trR2Up = trR2Z >= ltFlatTol')),
    ('trend_m_ret', D, '중기추세(50) R2 N봉 수익률 % = (종가 ÷ 50봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 50(원천 첫 봉 기준) · 종가 · 50봉 전 종가 na · 50봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0)', (AV, 2745, 'float trR2Ret = trR2C0 / trR2CN - 1')),
    ('trend_m_z', D, '중기추세(50) R2 z = (종가 − 50봉 전 종가) ÷ (ATR(14, RMA) × √50). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_m_ret 와 같음', (AV, 2746, 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))')),
    ('trend_m_dir', T, '중기추세(50) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_m_ret 와 같음, 차트는 \'-\' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음', (AV, 2747, 'bool trR2Up = trR2Z >= ltFlatTol')),
    ('trend_l_ret', D, '장기추세(100) R2 N봉 수익률 % = (종가 ÷ 100봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 100(원천 첫 봉 기준) · 종가 · 100봉 전 종가 na · 100봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0)', (AV, 2745, 'float trR2Ret = trR2C0 / trR2CN - 1')),
    ('trend_l_z', D, '장기추세(100) R2 z = (종가 − 100봉 전 종가) ÷ (ATR(14, RMA) × √100). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_l_ret 와 같음', (AV, 2746, 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))')),
    ('trend_l_dir', T, '장기추세(100) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_l_ret 와 같음, 차트는 \'-\' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음', (AV, 2747, 'bool trR2Up = trR2Z >= ltFlatTol')),
    # ---- 초장기추세(200) R2 3열 + 지속 봉 4열(변경 2026-12-10: '초장기추세(200)' 행 · 값 'N% | N봉' DB 동기화). trendOff = 0(확정봉 t), 계산 = chart_num.trend_r2 · trend_run.
    #      본 DB 에는 build.py --ind-updcols 로 표 끝에 붙으므로 열 사전 맨 끝에 둔다(UPDCOLS_20261210_TRENDRUN). 접두어 trend_xl: 'trend_x' 는 교차 열(sonar_x_dir · td_x_dir · de_x_dir · *_x_pct · *_x_bars) 패턴과 겹쳐 쓰지 않음.
    #      지속 봉 NULL 규칙: Pine 카운터는 미준비 봉 0(표시 '-')이지만 DB 는 방향 NULL 이면 NULL(0 을 저장하면 '0봉 지속'처럼 읽힘 — 다른 R2 열의 미준비 NULL 과 같은 관례). 값 있는 행은 ≥ 1.
    ('trend_xl_ret', D, '초장기추세(200) R2 N봉 수익률 % = (종가 ÷ 200봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 200(원천 첫 봉 기준) · 종가 · 200봉 전 종가 na · 200봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0)', (AV, 2745, 'float trR2Ret = trR2C0 / trR2CN - 1')),
    ('trend_xl_z', D, '초장기추세(200) R2 z = (종가 − 200봉 전 종가) ÷ (ATR(14, RMA) × √200). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_xl_ret 와 같음', (AV, 2746, 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))')),
    ('trend_xl_dir', T, '초장기추세(200) R2 방향 코드(차트 표 2026-12-10 이후 4행 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_xl_ret 와 같음, 차트는 \'-\' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음', (AV, 2747, 'bool trR2Up = trR2Z >= ltFlatTol')),
    ('trend_s_run', S, '단기추세(20) R2 지속 봉 = 봉 t 의 방향 trend_s_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 \'… | N봉\'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_s_dir NULL(미준비 — Pine 카운터 0 · 차트 \'-\', 다음 준비 봉은 1부터). 레거시 trend_s_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 | N봉이 DB 값보다 작을 수 있음', (AV, 2717, 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0')),
    ('trend_m_run', S, '중기추세(50) R2 지속 봉 = 봉 t 의 방향 trend_m_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 \'… | N봉\'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_m_dir NULL(미준비 — Pine 카운터 0 · 차트 \'-\', 다음 준비 봉은 1부터). 레거시 trend_m_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 | N봉이 DB 값보다 작을 수 있음', (AV, 2717, 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0')),
    ('trend_l_run', S, '장기추세(100) R2 지속 봉 = 봉 t 의 방향 trend_l_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 \'… | N봉\'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_l_dir NULL(미준비 — Pine 카운터 0 · 차트 \'-\', 다음 준비 봉은 1부터). 레거시 trend_l_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 | N봉이 DB 값보다 작을 수 있음', (AV, 2717, 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0')),
    ('trend_xl_run', S, '초장기추세(200) R2 지속 봉 = 봉 t 의 방향 trend_xl_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 \'… | N봉\'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_xl_dir NULL(미준비 — Pine 카운터 0 · 차트 \'-\', 다음 준비 봉은 1부터). 레거시 trend_*_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 | N봉이 DB 값보다 작을 수 있음', (AV, 2717, 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0')),
]

KEY = [('ticker', 'VARCHAR'), ('date', 'DATE')]
TABLES = ('ind_daily', 'ind_weekly')
ORDER = 'ticker,date'


def names():
    return [n for n, _, _, _ in COLUMNS]


def spec():
    """{표: [(열, 형)]} — dbschema.spec() 에 합쳐진다."""
    cols = KEY + [(n, t) for n, t, _, _ in COLUMNS]
    return {t: cols for t in TABLES}


def ddl(table):
    return f"CREATE TABLE {table} ({', '.join(chr(34) + n + chr(34) + ' ' + t for n, t in spec()[table])})"


def frame(df, mt=1.0, start=None, end=None):
    """df: o h l c v (수정주가, index = 날짜, 오름차순) → 열 사전 순서의 DataFrame(date + 열). start/end 로 저장 구간을 자른다(계산은 전 구간)."""
    m = np.ones(len(df), bool)
    if start is not None:
        m &= df.index >= pd.Timestamp(start)
    if end is not None:
        m &= df.index <= pd.Timestamp(end)
    # VRVP 6열(변경 2026-12-09)은 저장 구간 봉만 계산(창 밖 상태 없음 → 값 동일, 시간 절약). 그 밖 열은 전 구간 계산 그대로.
    R = CN.compute(df, mt, vrvp_at=m)
    out = pd.DataFrame({'date': df.index})
    for n in names():
        out[n] = R[n]
    out = out[m].reset_index(drop=True)
    # SMALLINT / TINYINT 열: NaN → NULL 은 적재 단계(TRY_CAST)에서. inf 는 DOUBLE 그대로(DuckDB 지원).
    return out


# 출처 칸 덧붙임(코드 리뷰 사소 3, 2026-12-09): 레거시 추세 9열의 Pine 줄은 지금 화면 표시(R2 덮어쓰기)와 DB 값이 다르다 — 열 사전 표 출처 칸에 표기.
SRC_NOTE = {n: '화면 표시 ≠ DB 레거시 값' for n in ('trend_s_pct', 'trend_s_bars', 'trend_m_pct', 'trend_m_bars', 'trend_l_pct', 'trend_l_bars',
                                                 'trend_s_state', 'trend_m_state', 'trend_l_state')}


def dict_markdown():
    lines = ['| 열 | 형 | 설명 | Pine 출처 |', '| --- | --- | --- | --- |']
    lines.append('| `ticker` | VARCHAR | 종목 코드(6자리, 지수 ETF 069500 · 229200 포함) | - |')
    lines.append('| `date` | DATE | 일봉 = 거래일 / 주봉 = D31 마감 주봉 라벨(그 주 마지막 세션) | - |')
    for n, t, desc, (f, ln, _) in COLUMNS:
        note = f' ({SRC_NOTE[n]})' if n in SRC_NOTE else ''   # (구) 출처 칸 = `pinescript/{f}:{ln}` 만
        lines.append(f'| `{n}` | {t} | {desc.replace("|", "/")} | `pinescript/{f}:{ln}`{note} |')
    return '\n'.join(lines)


BEGIN, END = '<!-- BEGIN IND DICT -->', '<!-- END IND DICT -->'


def sync_readme(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'README.md')):
    s = open(path, encoding='utf-8').read()
    if BEGIN not in s or END not in s:
        raise SystemExit(f'README 에 {BEGIN} / {END} 마커가 없습니다')
    a, b = s.index(BEGIN) + len(BEGIN), s.index(END)
    s = s[:a] + '\n' + dict_markdown() + '\n' + s[b:]
    open(path, 'w', encoding='utf-8').write(s)


if __name__ == '__main__':
    if '--print-dict' in sys.argv:
        print(dict_markdown())
    elif '--sync-readme' in sys.argv:
        sync_readme(); print('README IND DICT 갱신')
    else:
        print(__doc__)
