# KRX 기술 지표 DB (`research/db`)

> 목적: TradingView 차트의 기술지표 값을 Python 으로 **같은 수식**으로 재현해 DuckDB 표 `ind_daily`(일봉) · `ind_weekly`(주봉)에 쌓는다.
> 한 번 쌓아 두면 SQL 로 "이런 상태였던 종목·날짜"를 바로 찾고, 그 뒤 가격 경로로 신호를 검증할 수 있다.
> 스키마 버전 `1.0.0` (`meta.schema_version`). 연구용 데이터이며 투자 권유가 아니다.

## 구조

```
.data/db/raw/krx_daily/year=YYYY/{kospi,kosdaq}_YYYY-MM.parquet   KRX OpenAPI 일별 전 종목 시세(원주가) — gitignore
.data/db/raw/etf_daily/etf_{069500,229200}.parquet                 지수 대용 ETF(KODEX 200 · KODEX 코스닥150) — gitignore
.data/db/ref/{listing,admin}.csv                                   KIND 공개 자료 수집본(상장·폐지, 관리종목) — 추적
.data/krx/{stocks,sector_map}.csv                                  종목 마스터 · KIND업종 → 섹터 매핑 — 추적
research/strategy/krx_holidays.csv                                 휴장일 달력 — 추적
.data/db/krx_tech.duckdb                                           집계 DB — gitignore
research/db/
  config.py       경로 · 기간 · 문턱 · 파라미터 한 곳 (환경변수 KJH_DB_ROOT 로 DB 위치 변경)
  schema.py       열 사전 · 차트 행 라벨 (README 열 사전의 원본)
  fetch_krx.py    KRX OpenAPI 원천 수집(멱등, 월 파일 단위)
  fetch_etf.py    지수 대용 ETF 원천 수집
  etf_ref.py      ETF 거래량 기준표 로드 · 검증 · 적용 (기준표 파일은 이 리포에 동봉하지 않음, 아래 '한계')
  prep.py         수정주가 · 주봉 집계
  universe.py     종목 유형 · 월별 유니버스 · 시가총액 구분 · 섹터
  dbschema.py     DuckDB DDL · 적재 · meta
  ind_num.py      지표 수치 표 ind_daily · ind_weekly 열 사전 · DDL · 행 생성 (계산 = research/indicators/chart_num.py)
  rsi_div.py      RSI 다이버전스 계산
  build.py        전체 빌드(멱등)
  tests/          pytest
research/indicators/   지표 재현(chart_num.py 가 중심, auto_vwap.py · triple_stoch.py · common.py)
research/strategy/     봉 집계(bars.py) · 세션 달력(sessions.py) · 데이터 소스(sources.py)
pinescript/            TradingView 지표 원본(.pine) 6종 — 재현의 기준
```

## 재빌드 명령

처음 환경 구축과 KRX 인증키 준비는 [`docs/KRX_DB_LOAD_GUIDE.md`](../../docs/KRX_DB_LOAD_GUIDE.md)를 먼저 읽는다. 저장소 루트에서 실행한다.

```bash
.venv/bin/python research/db/fetch_krx.py          # 원천(월 파일 있으면 건너뜀, --force 재수집, --start/--end, --threads N --delay 초; KRX 403 이 계속되면 `--threads 1 --delay 1.0`)
.venv/bin/python research/db/fetch_etf.py          # 지수 대용 ETF
.venv/bin/python research/db/build.py              # DB 전체 재생성(멱등)
.venv/bin/python research/db/build.py --tickers 005930,035420 --out /tmp/x.duckdb   # 부분 빌드(테스트용)
.venv/bin/python research/db/schema.py --sync-readme    # 열 사전(DICT) 갱신
.venv/bin/python research/db/ind_num.py --sync-readme   # ind 열 사전(IND DICT) 갱신
.venv/bin/python -m pytest research/db/tests -q
```
증분: 기간을 늘리려면 `config.py` 의 `RAW_END` · `IND_END` 를 올리고 `fetch_krx.py` → `fetch_etf.py` → `build.py` 순서로 실행한다(원천은 월 파일 단위로 누적, DB 는 재생성).

> **재빌드 경고:** `build.py` 는 DB 파일을 지우고 새로 만든다. 다른 표를 직접 추가해 쓰고 있다면 재빌드 전에 DB 를 백업한다(`cp .data/db/krx_tech.duckdb .data/db/krx_tech.backup.duckdb`, gitignore 대상).

## 테이블

| 테이블 | 키 | 내용 |
| --- | --- | --- |
| `meta` | key | 스키마 버전 · 코드 버전 · 빌드 시각 · 파라미터 (JSON 문자열 값) |
| `symbols` | `티커` | 종목 메타 — 열 이름 · 표기는 `.data/krx/stocks.csv` 와 동일: `이름` `티커`(6자리 문자열) `코스피/코스닥` `섹터` `KIND업종` + `종목유형` · `상태` · `상장일` · `상장폐지일` · `섹터출처` |
| `universe_monthly` | (ym, ticker) | **월별 시점 테이블** — 월 m 의 플래그 = m−1 마지막 세션까지 정보. `시가총액 구분`(그 시점 시가총액 순위: 코스피 1~100 대형 · 101~300 중형 · 301~ 소형 / 코스닥 1~100 · 101~400 · 401~) · `mkt_rank` · `trdval_avg20` · `is_halted` · `is_admin` · `is_liquidation` · `type_ok` · `in_universe` |
| `status_daily` | (ticker, date) | 일 단위 `is_halted` · `is_admin` · `is_liquidation` |
| `bars_daily` | (ticker, date) | 일봉 수정주가 `o h l c v` · `trdval` · `c_raw`(원주가 종가) · `adj_f`(그 봉 이후 이벤트 누적 계수) · `mktcap` · `source`. 거래정지 봉(시가 0)은 없음 |
| `bars_weekly` | (ticker, date) | 마감 주봉(ISO 주, `date` = 그 주 마지막 세션). 미완성 주 없음 |
| `price_events` | (ticker, date) | 수정주가 이벤트(계수 · 원값 · 스냅 여부) 감사용 |
| `ind_daily` / `ind_weekly` | (ticker, date) | **지표 수치 표** — 차트 5종(Auto VWAP · Volume-Pressure-Tracker · Triple-Stochastic-Wave · RSI Divergence Lines · BBW)과 MACD 의 표 수치 + plot 값, 엔진 원값. 지수 대용 ETF 069500 · 229200 포함. 저장 구간 = `config.IND_START` ~ `IND_END` |

DB 는 읽기 전용으로 질의한다.

```python
import duckdb
con = duckdb.connect('.data/db/krx_tech.duckdb', read_only=True)
print(con.sql("SELECT ticker, date, atr14_pct, trend_l_dir FROM ind_daily WHERE ticker='005930' ORDER BY date DESC LIMIT 5").df())
```

### 열 사전 (구 `feat_*` 표 — 폐지된 표의 사전, 참고용 · `schema.py` 에서 생성, 수정 금지)
이 구간은 `schema.py` 가 생성하고 테스트가 일치 여부를 검사한다. 현행 열 사전은 아래 '지표 수치 표' 절의 IND DICT 이다.

<!-- BEGIN DICT -->
| 열 | 형 | 설명 |
| --- | --- | --- |
| `trend_s_raw` | VARCHAR | 차트 원문: 단기 추세 (VWMA20 vs 50) 상태어 (±%|N봉) |
| `trend_s_state` | VARCHAR | 상태어(강상승·상승·약상승·약하락·하락·강하락·골든 크로스·데드 크로스) |
| `trend_s_code` | TINYINT | 강상승 3·상승 2·약상승 1·약하락 -1·하락 -2·강하락 -3·골든크로스 9·데드크로스 -9 |
| `trend_s_dir` | TINYINT | 상승 계열 +1 / 하락 계열 -1 |
| `trend_s_pct` | DOUBLE | 이동 % |
| `trend_s_bars` | SMALLINT | 지속 봉 수 |
| `trend_m_raw` | VARCHAR | 차트 원문: 중기 추세 (VWMA50 vs 100) |
| `trend_m_state` | VARCHAR | 상태어(강상승·상승·약상승·약하락·하락·강하락·골든 크로스·데드 크로스) |
| `trend_m_code` | TINYINT | 강상승 3·상승 2·약상승 1·약하락 -1·하락 -2·강하락 -3·골든크로스 9·데드크로스 -9 |
| `trend_m_dir` | TINYINT | 상승 계열 +1 / 하락 계열 -1 |
| `trend_m_pct` | DOUBLE | 이동 % |
| `trend_m_bars` | SMALLINT | 지속 봉 수 |
| `trend_l_raw` | VARCHAR | 차트 원문: 장기 추세 (VWMA100 vs 200) |
| `trend_l_state` | VARCHAR | 상태어(강상승·상승·약상승·약하락·하락·강하락·골든 크로스·데드 크로스) |
| `trend_l_code` | TINYINT | 강상승 3·상승 2·약상승 1·약하락 -1·하락 -2·강하락 -3·골든크로스 9·데드크로스 -9 |
| `trend_l_dir` | TINYINT | 상승 계열 +1 / 하락 계열 -1 |
| `trend_l_pct` | DOUBLE | 이동 % |
| `trend_l_bars` | SMALLINT | 지속 봉 수 |
| `tema_x_raw` | VARCHAR | 차트 원문: 기울기 전환 TEMA(20): 골든/데드 전환가 % | 현재 기울기 지속 봉 |
| `tema_x_dir` | TINYINT | 골든 +1 / 데드 -1 |
| `tema_x_pct` | DOUBLE | 전환 가격의 종가 대비 % |
| `tema_x_bars` | SMALLINT | 지속 봉 수 |
| `tema_x_na` | TINYINT | "불가" 표기 1 |
| `dema_x_raw` | VARCHAR | 차트 원문: 기울기 전환 DEMA(20) |
| `dema_x_dir` | TINYINT | 골든 +1 / 데드 -1 |
| `dema_x_pct` | DOUBLE | 전환 가격의 종가 대비 % |
| `dema_x_bars` | SMALLINT | 지속 봉 수 |
| `dema_x_na` | TINYINT | "불가" 표기 1 |
| `ema_x_raw` | VARCHAR | 차트 원문: 기울기 전환 EMA(20) |
| `ema_x_dir` | TINYINT | 골든 +1 / 데드 -1 |
| `ema_x_pct` | DOUBLE | 전환 가격의 종가 대비 % |
| `ema_x_bars` | SMALLINT | 지속 봉 수 |
| `ema_x_na` | TINYINT | "불가" 표기 1 |
| `sonar_x_raw` | VARCHAR | 차트 원문: Sonar 모멘텀 교차 전환가 % | 현 상태 지속 봉 |
| `sonar_x_dir` | TINYINT | 골든 +1 / 데드 -1 |
| `sonar_x_pct` | DOUBLE | 전환 가격의 종가 대비 % |
| `sonar_x_bars` | SMALLINT | 지속 봉 수 |
| `sonar_x_na` | TINYINT | "불가" 표기 1 |
| `td_x_raw` | VARCHAR | 차트 원문: TEMA/DEMA 교차 전환가 % | 지속 봉 |
| `td_x_dir` | TINYINT | 골든 +1 / 데드 -1 |
| `td_x_pct` | DOUBLE | 전환 가격의 종가 대비 % |
| `td_x_bars` | SMALLINT | 지속 봉 수 |
| `td_x_na` | TINYINT | "불가" 표기 1 |
| `atr7_raw` | VARCHAR | 차트 원문: ATR(7)% (7봉 고점 대비 | 저점 대비 %) — 신설 행(변경 2026-11-29: ATR(7) 행 추가, ATR(14) 행 바로 위). 형식은 ATR(14) 구 형식 `x.x% (-a.a% | +b.b%)`와 같음 |
| `atr7_pct` | DOUBLE | ATR(7)/종가 % |
| `atr7_hi_pct` | DOUBLE | 7봉 고점 대비 % |
| `atr7_lo_pct` | DOUBLE | 7봉 저점 대비 % |
| `atr_raw` | VARCHAR | 차트 원문: ATR(14)% (14봉 고점 대비 | 저점 대비 %) — 현행 형식(변경 2026-11-29: ATR(14) 복귀, 같은 날 구 ATR(5|10|15) "a% | b% | c%"도 같은 열 그룹으로 파싱 · 이력 호환 유지) |
| `atr_pct` | DOUBLE | ATR(14)/종가 % (구 형식 행 ATR(14), 신 형식 행에서는 NULL) |
| `atr_hi_pct` | DOUBLE | 14봉 고점 대비 % (구 형식만) |
| `atr_lo_pct` | DOUBLE | 14봉 저점 대비 % (구 형식만) |
| `atr_5_pct` | DOUBLE | ATR(5)/종가 % (신 형식 행 ATR(5|10|15), 변경 2026-11-29) |
| `atr_10_pct` | DOUBLE | ATR(10)/종가 % (신 형식) |
| `atr_15_pct` | DOUBLE | ATR(15)/종가 % (신 형식) |
| `volq_raw` | VARCHAR | 차트 원문: 변동성 위치 Q% (최근 20봉 평균 Q%) |
| `volq_pct` | DOUBLE | 변동성 위치 Q % |
| `volq_avg` | DOUBLE | 최근 20봉 평균 Q % |
| `bw_raw` | VARCHAR | 차트 원문: 밴드워킹(20): 횡보 시 "워킹 ↑% | ↓%", 워킹 중 "횡보전환 : ±%" |
| `bw_kind` | TINYINT | 0 = 횡보(워킹 없음, "워킹 a | b" 표기) / 1 = 워킹 중("횡보전환 : x" 표기, 방향은 bw_state) |
| `bw_up_pct` | DOUBLE | 횡보 시 상승 워킹 진입 경계 % |
| `bw_dn_pct` | DOUBLE | 횡보 시 하락 워킹 진입 경계 % |
| `bw_flat_pct` | DOUBLE | 워킹 중 횡보 전환 경계 % |
| `disp_raw` | VARCHAR | 차트 원문: 이격도 20 | 50 (종가 / SMA × 100) |
| `disp_20` | DOUBLE | 이격도 20 |
| `disp_50` | DOUBLE | 이격도 50 |
| `ma50_raw` | VARCHAR | 차트 원문: VWMA50 선의 종가 대비 % | 선 위/아래 같은 쪽 연속 봉 |
| `ma50_pct` | DOUBLE | 선 값의 종가 대비 % |
| `ma50_bars` | SMALLINT | 같은 쪽 연속 봉 |
| `ma100_raw` | VARCHAR | 차트 원문: VWMA100 |
| `ma100_pct` | DOUBLE | 선 값의 종가 대비 % |
| `ma100_bars` | SMALLINT | 같은 쪽 연속 봉 |
| `ma200_raw` | VARCHAR | 차트 원문: VWMA200 |
| `ma200_pct` | DOUBLE | 선 값의 종가 대비 % |
| `ma200_bars` | SMALLINT | 같은 쪽 연속 봉 |
| `stoch_ema_raw` | VARCHAR | 차트 원문: 종가의 EMA(20) 이격 % |
| `stoch_ema_pct` | DOUBLE | % |
| `stoch_ob_raw` | VARCHAR | 차트 원문: 과매수(K ≥ 80) 선: "5선, 10선, 20선" |
| `stoch_ob_n` | TINYINT | 해당 선 개수 |
| `stoch_ob_s5` | TINYINT | 5선 해당 |
| `stoch_ob_s10` | TINYINT | 10선 해당 |
| `stoch_ob_s20` | TINYINT | 20선 해당 |
| `stoch_os_raw` | VARCHAR | 차트 원문: 과매도(K ≤ 20) 선 |
| `stoch_os_n` | TINYINT | 해당 선 개수 |
| `stoch_os_s5` | TINYINT | 5선 해당 |
| `stoch_os_s10` | TINYINT | 10선 해당 |
| `stoch_os_s20` | TINYINT | 20선 해당 |
| `obvadx_raw` | VARCHAR | 차트 원문: OBV-ADX-DISP(구: OBV-ADX, 2026-11-24 이름 변경) 라벨 (롱/숏 유리 · 강화/약화 · 중립(휩쏘)) |
| `obvadx_side` | TINYINT | 롱 유리 +1 / 숏 유리 -1 / 중립 0 |
| `obvadx_str` | TINYINT | 강화 +1 / 약화 -1 / 휩쏘 0 |
| `adx_raw` | VARCHAR | 차트 원문: ADX 값 · 충분/약함 · (과열) |
| `adx_val` | DOUBLE | ADX 값 |
| `adx_ok` | TINYINT | 충분 1 / 약함 0 |
| `adx_hot` | TINYINT | (과열) 표기 1 |
| `di_raw` | VARCHAR | 차트 원문: +DI / -DI 우위 |
| `di_dir` | TINYINT | +DI 우위 +1 / -DI 우위 -1 |
| `atr14` | DOUBLE | ATR(14) 가격(수정주가) |
| `bw_state` | TINYINT | 밴드워킹(20) 상태: +1 상승 워킹 / -1 하락 워킹 / 0 횡보 (엔진 값) |
| `bw_bars` | SMALLINT | 밴드워킹(20) 현 상태 연속 봉 |
| `v20_up2` | DOUBLE | VWAP(20) 밴드2 상단 가격 |
| `v20_lo2` | DOUBLE | VWAP(20) 밴드2 하단 가격 |
| `v50_up2` | DOUBLE | VWAP(50) 밴드2 상단 가격 |
| `v50_lo2` | DOUBLE | VWAP(50) 밴드2 하단 가격 |
| `v20_up2_pct` | DOUBLE | 밴드2 상단(20)의 종가 대비 % = (상단/종가-1)×100 |
| `v20_lo2_pct` | DOUBLE | 밴드2 하단(20)의 종가 대비 % |
| `v20_pos` | DOUBLE | 밴드 내 위치(20) = (종가-하단)/(상단-하단), 0 하단 · 1 상단 |
| `v50_up2_pct` | DOUBLE | 밴드2 상단(50)의 종가 대비 % |
| `v50_lo2_pct` | DOUBLE | 밴드2 하단(50)의 종가 대비 % |
| `v50_pos` | DOUBLE | 밴드 내 위치(50) |
| `vol` | DOUBLE | 거래량(수정) |
| `vol_sma` | DOUBLE | 거래량 SMA(기간 = meta.vol_sma_len, 기본 20) |
| `vol_ratio` | DOUBLE | 거래량 / 거래량 SMA |
| `trdval` | DOUBLE | 거래대금(원, KRX 원자료 합) |
| `trdval_avg20` | DOUBLE | 직전 20 세션 평균 거래대금(t 포함, 일봉 기준; 주봉 행은 마지막 일봉 값) |
| `stoch_k_fast` | DOUBLE | 삼중 스토캐스틱 K(5/3/3) |
| `stoch_k_mid` | DOUBLE | K(10/6/6) |
| `stoch_k_slow` | DOUBLE | K(20/9/9) |
| `stoch_order` | TINYINT | K선 위치: 정배열(fast>mid>slow) +1 / 역배열 -1 / 중립 0 |
| `stoch_wave` | TINYINT | wave 배경: 정배열 ∧ 종가>EMA20 = +1 / 역배열 ∧ 종가<EMA20 = -1 / 0 — 폐지 표 feat_* 의 구 정의(값 보존). 현행 ind_* `stoch_wave` = 종가 vs EMA20 · DEMA20(변경 2026-12-09, 지표 수치 표 열 사전) |
| `obv_hist` | DOUBLE | OBV-ADX-DISP 히스토그램 = +DI − (−DI) (DI Difference) |
| `obv_plus` | DOUBLE | +DI |
| `obv_minus` | DOUBLE | -DI |
| `obv_z` | DOUBLE | DI 차이 Z |
| `close_adj` | DOUBLE | 종가(수정주가, bars 테이블 close와 동일 — 조인 편의용) |
| `rsi14` | DOUBLE | RSI(14), 소스 hlc3=(고+저+종)/3, TradingView ta.rsi(RMA) 동일. 봉 수 < 15 인 앞부분 NULL (변경 2026-11-22: RSI 다이버전스 열) |
| `rsi_div_bull` | TINYINT | RSI 상승 다이버전스 신호 1/0 — 확정 봉 행(= 저점 피벗 봉 + 1봉, lbL 5 · lbR 1)에만 1, 피벗 봉 행이 아님(시점 누수 없음). 조건: 피벗 간 5~60봉 · RSI 상승 · 저가 하락 · 첫 피벗 RSI <= 30 (A안). 주봉은 다음 마감 주봉 라벨 행 |
| `rsi_div_bull_p1_rsi` | DOUBLE | 상승 다이버전스 신호 행의 첫(직전) 저점 피벗 RSI. 신호 없으면 NULL |
| `rsi_div_bull_gap` | SMALLINT | 상승 다이버전스 신호 행의 두 피벗 사이 봉 수(5~60). 신호 없으면 NULL |
| `rsi_div_bear` | TINYINT | RSI 하락 다이버전스 신호 1/0 — 확정 봉 행(고점 피벗 봉 + 1봉). 조건: 피벗 간 5~60봉 · RSI 하락 · 고가 상승 · 첫 피벗 RSI >= 70 (A안) |
| `rsi_div_bear_p1_rsi` | DOUBLE | 하락 다이버전스 신호 행의 첫(직전) 고점 피벗 RSI. 신호 없으면 NULL |
| `rsi_div_bear_gap` | SMALLINT | 하락 다이버전스 신호 행의 두 피벗 사이 봉 수(5~60). 신호 없으면 NULL |

`sig_daily` / `sig_weekly` 열:

| 열 | 형 | 설명 |
| --- | --- | --- |
| `wpr` | DOUBLE | 윌리엄스 %R(20) 값 (-100~0) |
| `wpr_bull` | TINYINT | %R 강세 반전 원(봉 색 원 — 양봉 #089981 · 음봉 #F23645, 매수; 구: 하늘색, 변경 2026-12-03) 1/0 |
| `wpr_bear` | TINYINT | %R 약세 반전 원(봉 색 원 — 양봉 #089981 · 음봉 #F23645, 매도; 구: 분홍, 변경 2026-12-03) 1/0 |
| `pierce_line` | VARCHAR | 선 관통 장대봉이 뚫은 최우선 선(200>100>50>ema, 없으면 NULL) |
| `pierce_dir` | TINYINT | 관통 방향 +1 위로 / -1 아래로 |
| `candle_color` | VARCHAR | 차트 캔들 오버라이드 색(Pine barcolor 기본 설정): 200선 보라 · 100선 파랑 · 50선 주황 · EMA 노랑 · 없음 NULL |
| `abn_candle` | TINYINT | 비정상 캔들 래치: 매도(파랑) +1 / 매수(붉은) -1 / 0 (Pine abnShowBg 기본 OFF라 기본 차트엔 미표시) |
<!-- END DICT -->


### 지표 수치 표 `ind_daily` / `ind_weekly`
- 대상 = TradingView 지표 5종 + MACD. 각 저장소 `.pine` 이 기준이고 입력은 Pine 기본값이다.
- 저장 = **표 수치 + plot 값**, 엔진 원값(반올림 전). 텍스트 · 배경색 열은 없다. 예외로 몇몇 상태 열(`*_x_dir` · `trend_*_dir` · `bbw_squeeze` · `bbw_color` 등)만 정수 코드로 저장한다(열 사전 참조).
- 계산 = `research/indicators/chart_num.py` 의 `compute` (텍스트 파싱을 거치지 않음). 계산은 `RAW_START` 부터 전 이력으로 하고 저장만 `IND_START` ~ `IND_END` 로 자른다.
- 열 사전 원본 = `ind_num.COLUMNS`(열 이름 · 형 · 설명 · Pine 출처 줄). 아래 표는 `ind_num.py --sync-readme` 로 생성(직접 수정 금지). 열 그룹별 쉬운 설명은 [`docs/INDICATORS_GUIDE.md`](../../docs/INDICATORS_GUIDE.md).

<!-- BEGIN IND DICT -->
| 열 | 형 | 설명 | Pine 출처 |
| --- | --- | --- | --- |
| `ticker` | VARCHAR | 종목 코드(6자리, 지수 ETF 069500 · 229200 포함) | - |
| `date` | DATE | 일봉 = 거래일 / 주봉 = D31 마감 주봉 라벨(그 주 마지막 세션) | - |
| `trend_s_pct` | DOUBLE | 단기추세(VWMA20 vs 50) 이동 % = 마지막 교차 봉 이후 VWMA20 변화율 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1990` (화면 표시 ≠ DB 레거시 값) |
| `trend_s_bars` | SMALLINT | 단기추세 봉 수(마지막 교차 봉 = 0, barssince) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1990` (화면 표시 ≠ DB 레거시 값) |
| `trend_m_pct` | DOUBLE | 중기추세(VWMA50 vs 100) 이동 % (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1991` (화면 표시 ≠ DB 레거시 값) |
| `trend_m_bars` | SMALLINT | 중기추세 봉 수 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1991` (화면 표시 ≠ DB 레거시 값) |
| `trend_l_pct` | DOUBLE | 장기추세(VWMA100 vs 200) 이동 % (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1992` (화면 표시 ≠ DB 레거시 값) |
| `trend_l_bars` | SMALLINT | 장기추세 봉 수 (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1992` (화면 표시 ≠ DB 레거시 값) |
| `trend_s_state` | TINYINT | 단기추세 상태 코드: +3 강상승 / +2 상승 / +1 약상승 / −1 약하락 / −2 하락 / −3 강하락 / NULL 준비 안 됨(VWMA 워밍업). 골든 · 데드 크로스 봉은 별도 코드 없이 부호 + trend_s_bars = 0 (크로스 봉 · 확립 전 = ±2) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1216` (화면 표시 ≠ DB 레거시 값) |
| `trend_m_state` | TINYINT | 중기추세 상태 코드(단기추세와 같은 코드표, trend_m_bars = 0 이 크로스 봉) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1251` (화면 표시 ≠ DB 레거시 값) |
| `trend_l_state` | TINYINT | 장기추세 상태 코드(단기추세와 같은 코드표, trend_l_bars = 0 이 크로스 봉) (레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정) | `pinescript/VWAP/auto-vwap.pine:1281` (화면 표시 ≠ DB 레거시 값) |
| `sonar_x_pct` | DOUBLE | Sonar 교차 전환가의 종가 대비 % (Sonar 상태 0 이면 NULL) | `pinescript/VWAP/auto-vwap.pine:2002` |
| `sonar_x_bars` | SMALLINT | Sonar 상태 유지 봉 수(바뀐 봉 = 1) | `pinescript/VWAP/auto-vwap.pine:2002` |
| `td_x_pct` | DOUBLE | T/D(TEMA↔DEMA) 교차 전환가의 종가 대비 % | `pinescript/VWAP/auto-vwap.pine:2003` |
| `td_x_bars` | SMALLINT | T/D 상태 유지 봉 수 | `pinescript/VWAP/auto-vwap.pine:2003` |
| `de_x_pct` | DOUBLE | D/E(DEMA↔EMA) 교차 전환가 C* = (e2 − β·e1)/α 의 종가 대비 % | `pinescript/VWAP/auto-vwap.pine:2004` |
| `de_x_bars` | SMALLINT | D/E 상태 유지 봉 수 | `pinescript/VWAP/auto-vwap.pine:2004` |
| `sonar_x_dir` | TINYINT | Sonar 교차 상태 코드: +2 골든 / +1 데드준비(골든 & 약화) / −1 골든준비(데드 & 약화) / −2 데드 / NULL 워밍업 · 상태 0. 약화 = f_crossWeak(전환가 틱 반올림 후 종가 대비 %: 골든 & >0, 데드 & <0). 틱 = 원주가 마지막 봉 KRX 호가(차트 mintick 상수와 같은 방식) | `pinescript/VWAP/auto-vwap.pine:1681` |
| `td_x_dir` | TINYINT | T/D(TEMA > DEMA 골든) 교차 상태 코드(Sonar 와 같은 코드표 · 약화 판정, 같음 · 워밍업 NULL) | `pinescript/VWAP/auto-vwap.pine:1681` |
| `de_x_dir` | TINYINT | D/E(DEMA > EMA 골든) 교차 상태 코드(Sonar 와 같은 코드표 · 약화 판정, 같음 · 워밍업 NULL) | `pinescript/VWAP/auto-vwap.pine:1681` |
| `atr14_pct` | DOUBLE | ATR(14, RMA) ÷ 종가 × 100 | `pinescript/VWAP/auto-vwap.pine:2014` |
| `hlrng_hi_pct` | DOUBLE | 고저 변동폭(5) 앞 = SMA5(/고가 − 전 고가/ ÷ 전 고가 × 100) | `pinescript/VWAP/auto-vwap.pine:2015` |
| `hlrng_lo_pct` | DOUBLE | 고저 변동폭(5) 뒤 = SMA5(/저가 − 전 저가/ ÷ 전 저가 × 100) | `pinescript/VWAP/auto-vwap.pine:2015` |
| `hlpos_hi_pct` | DOUBLE | 고저 위치(14) 앞 = (14봉 최고가 − 종가) ÷ 종가 × 100 (≥ 0, 고가 = 최고가면 0) — 2026-11-29 신 정의, 구 atr_hi_pct 와 다름 | `pinescript/VWAP/auto-vwap.pine:2016` |
| `hlpos_lo_pct` | DOUBLE | 고저 위치(14) 뒤 = (14봉 최저가 − 종가) ÷ 종가 × 100 (≤ 0, 저가 = 최저가면 0) | `pinescript/VWAP/auto-vwap.pine:2016` |
| `volq_pct` | DOUBLE | 변동성 위치(20) Q = σ20 의 직전 120봉 백분위 | `pinescript/VWAP/auto-vwap.pine:2018` |
| `volq_avg` | DOUBLE | 변동성 위치 괄호 = Q 의 최근 20봉 평균 | `pinescript/VWAP/auto-vwap.pine:2018` |
| `vpt_dir_l` | DOUBLE | 방향 행 왼쪽 수(매수 우세 R · 매도 우세 1.0 · 중립 R; R = 최근 5봉 큰 합 ÷ 작은 합, 작은 합 0 → inf, 데이터 없음 NULL) | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:111` |
| `vpt_dir_r` | DOUBLE | 방향 행 오른쪽 수(매도 우세 R · 그 외 1.0) | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:111` |
| `vpt_sma_l` | DOUBLE | SMA 행 왼쪽 수 = 최근 5봉 평균 거래량 ÷ 20봉 평균(오른쪽은 항상 1.0) | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:113` |
| `stoch_ema_pct` | DOUBLE | EMA(20) 이격률 = (종가 ÷ EMA20 − 1) × 100 | `pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine:406` |
| `rsi_gold_pct` | DOUBLE | 골드 = RSI > Signal 일 때 RSI 가 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [0.001c, c]). RSI ≤ Signal · 범위 안 해 없음 · 미준비 NULL. 2026-12-04 의미 교체(구: gold = RSI<Signal +%). 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값 | `pinescript/RSI-DIV/rsi-divergence-lines.pine:255` |
| `rsi_dead_pct` | DOUBLE | 데드 = RSI < Signal 일 때 닿는 종가 변화 % (≥ 0, 상승 탐색 [c, 100c] — 차트 표는 [c, 2c]). RSI ≥ Signal · 범위 안 해 없음 · 미준비 NULL. 2026-12-04 의미 교체(구: dead = RSI>Signal −%). 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값 | `pinescript/RSI-DIV/rsi-divergence-lines.pine:253` |
| `bbw` | DOUBLE | BBW 폭(%) = 4·stdev20 ÷ SMA20 × 100 (표 폭 · 막대 plot 같은 값) | `pinescript/BB-WIDTH/bollinger-band-width.pine:234` |
| `bbw_ma` | DOUBLE | BBW MA(SMA 20) (표 MA · 폭 이동평균 plot 같은 값) | `pinescript/BB-WIDTH/bollinger-band-width.pine:237` |
| `vwma50` | DOUBLE | VWMA 50 | `pinescript/VWAP/auto-vwap.pine:754` |
| `vwma100` | DOUBLE | VWMA 100 | `pinescript/VWAP/auto-vwap.pine:755` |
| `vwma200` | DOUBLE | VWMA 200 | `pinescript/VWAP/auto-vwap.pine:756` |
| `vwap` | DOUBLE | 브이왑(최근 20봉, hlc3) — VWAP 가격축 라벨(807) 과 같은 값 | `pinescript/VWAP/auto-vwap.pine:806` |
| `vwap_u1` | DOUBLE | Upper Band #1 (세트 A 20, 로그 σ × 1) | `pinescript/VWAP/auto-vwap.pine:809` |
| `vwap_l1` | DOUBLE | Lower Band #1 | `pinescript/VWAP/auto-vwap.pine:810` |
| `vwap_u2a` | DOUBLE | Upper Band #2 세트 A(20) — 세트 A 상단 가격축 라벨(830) 과 같은 값 | `pinescript/VWAP/auto-vwap.pine:823` |
| `vwap_l2a` | DOUBLE | Lower Band #2 세트 A(20) — 하단 라벨(831) 과 같은 값 | `pinescript/VWAP/auto-vwap.pine:824` |
| `vwap_u2b` | DOUBLE | Upper Band #2 세트 B(50) | `pinescript/VWAP/auto-vwap.pine:825` |
| `vwap_l2b` | DOUBLE | Lower Band #2 세트 B(50) | `pinescript/VWAP/auto-vwap.pine:826` |
| `rib_ema` | DOUBLE | 지수 리본 EMA(20) | `pinescript/VWAP/auto-vwap.pine:873` |
| `rib_dema` | DOUBLE | 지수 리본 DEMA(20) | `pinescript/VWAP/auto-vwap.pine:874` |
| `rib_tema` | DOUBLE | 지수 리본 TEMA(20) | `pinescript/VWAP/auto-vwap.pine:875` |
| `wpr_bull` | TINYINT | %R 강세 다이버전스 원 1/0 | `pinescript/VWAP/auto-vwap.pine:895` |
| `wpr_bear` | TINYINT | %R 약세 다이버전스 원 1/0 | `pinescript/VWAP/auto-vwap.pine:896` |
| `vwap_disp` | DOUBLE | VWAP 이격도 = 종가 ÷ VWAP × 100 | `pinescript/VWAP/auto-vwap.pine:902` |
| `obv_1e5` | DOUBLE | OBV ÷ 1e5 — 누적 시작 = 원천 첫 봉(차트와 절대값 다름, 봉간 차분만 같음) | `pinescript/VWAP/auto-vwap.pine:912` |
| `vpt_vol` | DOUBLE | 'Sell Volume' plot = 총 거래량(누적 막대 구조, bars v 와 같은 값) | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:54` |
| `vpt_buy` | DOUBLE | 'Buy Volume' plot = 거래량 × (종가 − 저가) ÷ (고가 − 저가), 고가 = 저가면 × 0.5 | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:55` |
| `vpt_vol_sma` | DOUBLE | 'Total Volume SMA' = 거래량 SMA 20 | `pinescript/VOLUME-PRESSURE/volume-pressure-tracker.pine:56` |
| `stoch_slow` | DOUBLE | Slow %K (20/9/9) | `pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine:103` |
| `stoch_mid` | DOUBLE | Mid %K (10/6/6) | `pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine:104` |
| `stoch_fast` | DOUBLE | Fast %K (5/3/3) | `pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine:105` |
| `rsi` | DOUBLE | RSI(hlc3, 14) | `pinescript/RSI-DIV/rsi-divergence-lines.pine:40` |
| `rsi_signal` | DOUBLE | Signal = WMA14(RSI) | `pinescript/RSI-DIV/rsi-divergence-lines.pine:47` |
| `bbw_squeeze` | TINYINT | BBW 스퀴즈: 1 = 스퀴즈(bbw ≤ 최근 120봉 최저 bbw × 1.05) / 0 = 아님 / NULL = 판정 불가(bbw 워밍업 · 120봉 창에 bbw 없음 · bar_index < 120, 원천 첫 봉 기준). Pine 은 판정 불가를 false(배경 없음)로 그림. ta.lowest 창 na 처리 = 미확인 가정(창에 na 있으면 na), 영향은 원천 bar_index 120~137 | `pinescript/BB-WIDTH/bollinger-band-width.pine:82` |
| `bbw_color` | TINYINT | BBW 막대 색 코드(vwBandColor, VWAP 최근 20봉 · hlc3 · 로그 σ 밴드 1 · 2): +2 선명 초록(상승 & 밴드워킹) / +1 둔탁 녹 #6E8F72(상승 · 평탄 하단지지) / 0 회색(평탄 공방) / −1 둔탁 빨강 #A57A7A(하락 · 평탄 상단저항) / −2 선명 빨강(하락 & 밴드워킹) / NULL VWAP 없음 | `pinescript/BB-WIDTH/bollinger-band-width.pine:220` |
| `macd` | DOUBLE | MACD = SMA12(hlc3) − SMA26(hlc3) (차트 설정 SMA · hlc3, Pine 기본값 EMA · close 아님) | `pinescript/MACD/cm-ult-macd-mtf.pine:84` |
| `macd_signal` | DOUBLE | MACD Signal = SMA9(macd) | `pinescript/MACD/cm-ult-macd-mtf.pine:85` |
| `macd_hist` | DOUBLE | MACD 히스토그램 = macd − macd_signal (0 도 그대로 저장, 차트 plot 은 hist = 0 을 그리지 않음) | `pinescript/MACD/cm-ult-macd-mtf.pine:86` |
| `macd_hist_color` | TINYINT | MACD 히스토그램 색 상태 코드: +2 0선 위 증가(histA_IsUp: hist > hist[1] and hist > 0) / +1 0선 위 감소(histA_IsDown: hist < hist[1] and hist > 0) / −1 0선 아래 감소 = 하락 확대(histB_IsDown: hist < hist[1] and hist <= 0) / −2 0선 아래 증가(histB_IsUp: hist > hist[1] and hist <= 0) / NULL 4상태 모두 false(silver, hist[1] na 직후 포함) · hist na. hist == hist[1] 이면 직전 상태 유지(래치) | `pinescript/MACD/cm-ult-macd-mtf.pine:102` |
| `macd_gold_pct` | DOUBLE | 골드 = MACD > Signal 일 때 MACD 가 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [0.001c, c], 가상 봉 high = max(high, c) · low = min(low, c) · close = c 의 hlc3). MACD ≤ Signal · 범위 안 해 없음 · 미준비 NULL. 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값 | `pinescript/MACD/cm-ult-macd-mtf.pine:297` |
| `macd_dead_pct` | DOUBLE | 데드 = MACD < Signal 일 때 닿는 종가 변화 % (≥ 0, 상승 탐색 [c, 100c] — 차트 표는 [c, 2c]). MACD ≥ Signal · 범위 안 해 없음 · 미준비 NULL. 차트 표시는 % 절대값 ≥ 99.9 를 경계 문구(+99.9% 이상 · -99.9% 이하)로 자름, DB 는 실제 값 | `pinescript/MACD/cm-ult-macd-mtf.pine:299` |
| `stoch_wave` | TINYINT | Triple-Stochastic-Wave 배경(엔진 triple_stoch wave_bg): +1 녹 = 종가 > EMA(20) ∧ 종가 > DEMA(20) / −1 적 = 종가 < EMA(20) ∧ 종가 < DEMA(20) / 0 = 그 외(한쪽만 · 같음) / NULL = 워밍업(EMA20 또는 DEMA20 na — 차트는 배경 없음, 변경 2026-12-09 권고 3; 구: 워밍업 0, NULL 아님). DEMA = 2 × EMA − EMA(EMA), 소스 close, 길이 20(ema_len), EMA SMA 시드 → DEMA 는 앞 38봉 NaN(NULL; 구: 0). 스토캐스틱 서열 · Wave Gap 은 쓰지 않음(변경 2026-12-09) | `pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine:93` |
| `vrvp50_pos` | DOUBLE | VRVP(50) 거래량 가중 위치 % = 봉 t 포함 과거 50봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 50(원천 첫 봉 기준) · 종가 na · 구간 거래량 0 | `pinescript/VWAP/auto-vwap.pine:2641` |
| `vrvp50_poc_pct` | DOUBLE | VRVP(50) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp50_pos 와 같음 | `pinescript/VWAP/auto-vwap.pine:2642` |
| `vrvp100_pos` | DOUBLE | VRVP(100) 거래량 가중 위치 % = 봉 t 포함 과거 100봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 100(원천 첫 봉 기준) · 종가 na · 구간 거래량 0 | `pinescript/VWAP/auto-vwap.pine:2641` |
| `vrvp100_poc_pct` | DOUBLE | VRVP(100) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp100_pos 와 같음 | `pinescript/VWAP/auto-vwap.pine:2642` |
| `vrvp200_pos` | DOUBLE | VRVP(200) 거래량 가중 위치 % = 봉 t 포함 과거 200봉 볼륨 프로파일(거래량 유효 봉의 최저 저가 ~ 최고 고가 80행 등간격, 고가 ~ 저가 겹침 비율 배분 · 고가 = 저가면 그 행 전량, 퇴화 구간은 최고 = 최저 + 1e-9)에서 종가 아래 누적 거래량(걸친 행 선형 보간) ÷ 총 거래량 × 100, 0 ~ 100(저점 0 · 고점 100). 반올림 전(차트 표는 정수). NULL = 봉 수 < 200(원천 첫 봉 기준) · 종가 na · 구간 거래량 0 | `pinescript/VWAP/auto-vwap.pine:2641` |
| `vrvp200_poc_pct` | DOUBLE | VRVP(200) POC 대비 거리 % = (종가 ÷ POC 가격 − 1) × 100. POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙. 반올림 전(차트 표는 소수 1자리). NULL 조건은 vrvp200_pos 와 같음 | `pinescript/VWAP/auto-vwap.pine:2642` |
| `vrvp50_touch` | TINYINT | VRVP(50) 값 칸 배경 = S&R Power Channel 세트 2(길이 50) 박스 터치: +1 초록 = 지지 박스 터치 / −1 빨강 = 저항 박스 터치 / 0 회색 = 미터치 · 두 박스 모두 터치 & 종가 거리 동률 / NULL = 계산 불가(차트는 회색: 봉 t < 2(e = min(50, bar_index) < 2, 원천 첫 봉 기준) · srpAtr na · 종가 · 고가 · 저가 na). 박스 창 = 봉 t 포함 최근 e봉(봉 수 부족 시 e = t 라 첫 봉 제외), 저항 박스 = [최고 고가 − srpAtr, 최고 고가 + srpAtr], 지지 박스 = [최저 저가 − srpAtr, 최저 저가 + srpAtr], srpAtr = ATR(200, RMA) × 0.5(워밍업 첫 199봉은 TR 누적 평균 × 0.5). 터치 = 저가 ≤ 박스 상단 ∧ 고가 ≥ 박스 하단(경계 포함). 두 박스 모두 터치면 /종가 − 최고 고가/ < /종가 − 최저 저가/ → −1, 반대 → +1, 같으면 0. VRVP 값(vrvp50_pos)과 독립 — 값이 NULL 이어도 코드가 있을 수 있음(Pine 표 표시와 같음) | `pinescript/VWAP/auto-vwap.pine:2665` |
| `vrvp100_touch` | TINYINT | VRVP(100) 값 칸 배경 = S&R Power Channel 세트 3(길이 100) 박스 터치. 코드 · NULL · 판정은 vrvp50_touch 와 같음(e = min(100, bar_index)). VRVP 값(vrvp100_pos)과 독립 | `pinescript/VWAP/auto-vwap.pine:2665` |
| `vrvp200_touch` | TINYINT | VRVP(200) 값 칸 배경 = S&R Power Channel 세트 4(길이 200) 박스 터치. 코드 · NULL · 판정은 vrvp50_touch 와 같음(e = min(200, bar_index)). VRVP 값(vrvp200_pos)과 독립 | `pinescript/VWAP/auto-vwap.pine:2665` |
| `trend_s_ret` | DOUBLE | 단기추세(20) R2 N봉 수익률 % = (종가 ÷ 20봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 20(원천 첫 봉 기준) · 종가 · 20봉 전 종가 na · 20봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0) | `pinescript/VWAP/auto-vwap.pine:2745` |
| `trend_s_z` | DOUBLE | 단기추세(20) R2 z = (종가 − 20봉 전 종가) ÷ (ATR(14, RMA) × √20). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_s_ret 와 같음 | `pinescript/VWAP/auto-vwap.pine:2746` |
| `trend_s_dir` | TINYINT | 단기추세(20) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_s_ret 와 같음, 차트는 '-' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음 | `pinescript/VWAP/auto-vwap.pine:2747` |
| `trend_m_ret` | DOUBLE | 중기추세(50) R2 N봉 수익률 % = (종가 ÷ 50봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 50(원천 첫 봉 기준) · 종가 · 50봉 전 종가 na · 50봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0) | `pinescript/VWAP/auto-vwap.pine:2745` |
| `trend_m_z` | DOUBLE | 중기추세(50) R2 z = (종가 − 50봉 전 종가) ÷ (ATR(14, RMA) × √50). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_m_ret 와 같음 | `pinescript/VWAP/auto-vwap.pine:2746` |
| `trend_m_dir` | TINYINT | 중기추세(50) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_m_ret 와 같음, 차트는 '-' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음 | `pinescript/VWAP/auto-vwap.pine:2747` |
| `trend_l_ret` | DOUBLE | 장기추세(100) R2 N봉 수익률 % = (종가 ÷ 100봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 100(원천 첫 봉 기준) · 종가 · 100봉 전 종가 na · 100봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0) | `pinescript/VWAP/auto-vwap.pine:2745` |
| `trend_l_z` | DOUBLE | 장기추세(100) R2 z = (종가 − 100봉 전 종가) ÷ (ATR(14, RMA) × √100). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_l_ret 와 같음 | `pinescript/VWAP/auto-vwap.pine:2746` |
| `trend_l_dir` | TINYINT | 장기추세(100) R2 방향 코드(차트 표 2026-12-09 이후 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_l_ret 와 같음, 차트는 '-' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음 | `pinescript/VWAP/auto-vwap.pine:2747` |
| `trend_xl_ret` | DOUBLE | 초장기추세(200) R2 N봉 수익률 % = (종가 ÷ 200봉 전 종가 − 1) × 100 (% 단위, 반올림 전 — 차트 표는 math.round(ret × 1000) / 10 소수 1자리). NULL = 미준비(봉 t < 200(원천 첫 봉 기준) · 종가 · 200봉 전 종가 na · 200봉 전 종가 ≤ 0 · ATR(14) na · ATR ≤ 0) | `pinescript/VWAP/auto-vwap.pine:2745` |
| `trend_xl_z` | DOUBLE | 초장기추세(200) R2 z = (종가 − 200봉 전 종가) ÷ (ATR(14, RMA) × √200). ATR = ltAtrTable = ta.atr(14)(644) = atr14_pct 의 ATR. NULL 조건은 trend_xl_ret 와 같음 | `pinescript/VWAP/auto-vwap.pine:2746` |
| `trend_xl_dir` | TINYINT | 초장기추세(200) R2 방향 코드(차트 표 2026-12-10 이후 4행 표시): +1 상승 = z ≥ +0.25 / −1 하락 = z ≤ −0.25 / 0 횡보 = 그 사이 (두 경계 포함, 0.25 = ltFlatTol 기본값) / NULL 미준비(trend_xl_ret 와 같음, 차트는 '-' 회색). 방향은 z, 부호는 ret 로 정하므로 0(횡보)이어도 ret 부호는 있음 | `pinescript/VWAP/auto-vwap.pine:2747` |
| `trend_s_run` | SMALLINT | 단기추세(20) R2 지속 봉 = 봉 t 의 방향 trend_s_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 '… / N봉'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_s_dir NULL(미준비 — Pine 카운터 0 · 차트 '-', 다음 준비 봉은 1부터). 레거시 trend_s_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 / N봉이 DB 값보다 작을 수 있음 | `pinescript/VWAP/auto-vwap.pine:2717` |
| `trend_m_run` | SMALLINT | 중기추세(50) R2 지속 봉 = 봉 t 의 방향 trend_m_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 '… / N봉'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_m_dir NULL(미준비 — Pine 카운터 0 · 차트 '-', 다음 준비 봉은 1부터). 레거시 trend_m_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 / N봉이 DB 값보다 작을 수 있음 | `pinescript/VWAP/auto-vwap.pine:2717` |
| `trend_l_run` | SMALLINT | 장기추세(100) R2 지속 봉 = 봉 t 의 방향 trend_l_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 '… / N봉'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_l_dir NULL(미준비 — Pine 카운터 0 · 차트 '-', 다음 준비 봉은 1부터). 레거시 trend_l_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 / N봉이 DB 값보다 작을 수 있음 | `pinescript/VWAP/auto-vwap.pine:2717` |
| `trend_xl_run` | SMALLINT | 초장기추세(200) R2 지속 봉 = 봉 t 의 방향 trend_xl_dir(+1 상승 / 0 횡보 / −1 하락)이 이어진 봉 수(봉 t 포함, 방향이 바뀐 봉 = 1). 차트 표 값 '… / N봉'의 N(2026-12-10 이후). Pine f_trR2Run(f_srRun 식): 직전 방향이 유효하고 같으면 +1, 아니면 1, 상한 없음. 계산은 원천 첫 봉부터(저장 구간 시작에서 끊지 않음). NULL = trend_xl_dir NULL(미준비 — Pine 카운터 0 · 차트 '-', 다음 준비 봉은 1부터). 레거시 trend_*_bars(VWMA 교차 이후 봉 수)와 별개. 차트는 로드된 첫 봉부터 세므로 같은 방향이 길게 이어진 종목은 차트 / N봉이 DB 값보다 작을 수 있음 | `pinescript/VWAP/auto-vwap.pine:2717` |
<!-- END IND DICT -->


## 유니버스 · 상태 · 메타 규칙 (시점 기준)

- **월별 플래그 `universe_monthly`**: 월 m 의 값 = m−1 마지막 세션(`asof`)까지 정보. `trdval_avg20` = asof 포함 직전 20거래일 평균 거래대금(원). `in_universe = type_ok(보통주) ∧ 정지 아님 ∧ 관리종목 아님(NULL 은 제외 안 함) ∧ 정리매매 아님 ∧ trdval_avg20 ≥ 1억(config.LIQ_FLOOR)`. ETF · ETN 은 원천(KRX 주식 시세)에 없고, SPAC · 우선주 · 리츠는 `type_ok = 0`. **지표 계산 대상 = 2024 중 한 번이라도 trdval_avg20 ≥ 1억인 종목 전부**(상폐 포함, 유형 무관 — `type` 열로 거름). 기본 문턱(일평균 10억)은 저장하지 않고 **조회 조건**(`--trdval-min 1e9`, feat 의 `trdval_avg20` 열은 t 시점 직전 20거래일 평균, t 포함).
- 종목 유형(`종목유형`): `.data/db/ref/listing.csv`(공공 수집, 사명 기반 추정) 우선, 없으면 KRX 소속부 `SPAC(소속부없음)`·사명 규칙, **우선주는 코드 끝자리(≠ `0`)로만 판정**(listing 의 '우선주'는 사명 끝 '우' 추정이라 코드 끝자리 0 이면 보통주로 되돌림 — 159910 에코글로우 · 294090 이오플로우 · 458650 성우 · 115960 연우 복구). 외국기업(소속부 `외국기업`)은 마스터와 같이 보통주에 포함.
- 시가총액 구분: KRX 일별 시세 `MKTCAP`(asof 종가 기준) 으로 시장별(`MKT_NM`) 순위 → 마스터와 같은 기준. 순위 대상은 마스터와 같은 범위(보통주 + 리츠, 스팩 · 우선주 · 기타 제외). `symbols.시가총액 구분_2026` 은 2026-11-09 마스터 값(참고).
- 섹터: 마스터에 있는 종목은 마스터 값 그대로 / 없으면 listing 의 KIND업종을 `sector_map.csv`(KIND업종 · 시장) 로 매핑(`섹터출처 = listing_kind+sector_map`) / 매핑 안 되면 **빈칸**(추정 채움 없음). 표기는 마스터와 동일(`농업·임업 및 어업`).
- **상태 폴백** (ref 의 `halts.csv` · `liquidation.csv` 는 헤더만, `admin.csv` 는 현재 스냅샷):
  1. `is_halted` = KRX 일별 시세에서 거래량 0 · 시가 0 · (종목 수명 안에서) 시세 없음.
  2. `is_admin`: 코스닥은 일별 시세 소속부 `관리종목(소속부없음)` 이면 1, 그 외 0. 코스피는 소속부 필드가 비어 있어 `admin.csv` 스냅샷(지정일 ≤ 날짜)만 1, **나머지 NULL(미확인, 0 으로 채우지 않음)**. 코스피 관리종목 2024 이력은 사실상 전부 미확인.
  3. `is_liquidation` = 상장폐지일 직전 7거래일 근사(태그 `LIQ-APPROX`, `config.LIQ_SESSIONS`) — 정리매매 실제 기간이 아니다.
  4. 폐지 종목의 KIND업종 · 상장일은 미확인(섹터 빈칸).


## 수정주가

KRX 기준가 방식(`prep.py`): 기준가 = 종가 − 전일대비. 이벤트가 없으면 기준가 = 직전 종가. 다르면 그날 이벤트로 보고 f = 기준가 / 직전 종가, 이전 봉 가격 × Π f, 거래량 ÷ Π f(거래대금 불변). Yahoo 가 필요 없어 상폐 종목도 같은 방식이다. 최신 가격(RAW_END = 2026-11-30; 변경 2026-12-01 확장, 구 RAW_END = 2026-11-20)이 기준.
- |f−1| ≥ 0.1 이면 p/q(p,q ≤ 10) 1% 이내로 스냅(예 5:1 분할 f = 0.2007 → 0.2). 그 외 이벤트는 KRX 기준가 조정분 그대로 반영.
- **이벤트 경계 정합**: 이벤트일 i 의 전일 종가는 `기준가_i × F_i`(당일 종가와 같은 곱, 연속 이벤트·같은 구간 동률 봉 포함)로 둔다. 이전 방식은 `c_{i-1}·f·F_i` 가 부동소수로 2e-13 어긋나 '전일 종가 = 당일 종가' 동률이 깨져 OBV · ADX 방향이 갈렸다(예: 446150 2024-10-10 이후). 효과: 이벤트일 수익률은 KRX 등락(c_i / 기준가_i − 1)과 일치하고, 스냅 오차(0.3% 안팎)는 이벤트 직전 봉 수익률로 옮겨간다(그 봉은 c ≠ c_raw × adj_f 이고 h · l 이 넓어질 수 있음). 이전 전체 이력 572,057개 동률 중 깨짐 492 → 0(2026 포함 592,526 → 0). 회귀 방지는 합성 단위 테스트 `tests/test_classify_ties.py`. TradingView 는 분할 정확 비율만 곱하므로 이벤트 전일 종가가 스냅 오차만큼(≈0.3%) 차트와 다를 수 있다.
- **분할 비율이 아닌 큰 이벤트**(|f−1| ≥ 0.1 이면서 p/q(p,q ≤ 10)도, 1% 스냅도 아님; `snapped=0` 단독 기준은 이미 정확한 비율 5.0 · 0.5 등을 포함하므로 틀림): 2023 31 · 2024 45 · 2025 40 · 2026 78건.
- **반영되는 것 / 안 되는 것**: KRX 기준가 방식이라 액면분할 · 병합 · 주식배당 · 무상증자 · 유상증자 권리락 · 감자 · 인적분할 등 **KRX 가 기준가를 바꾼 이벤트만** 반영된다. **현금배당은 대부분 반영되지 않는다**(KRX 는 통상 현금배당락에 기준가를 조정하지 않음). 단 기준가가 실제로 조정된 일부 배당락은 소규모 계수(|f−1| < 0.1)로 들어온다(2024: 소규모 이벤트 78건, 그중 24건이 배당락일 2024-12-27) — `price_events` 로 확인. 2024 큰 이벤트(|f−1| ≥ 0.1) 157건 중 **90건은 p/q(p,q ≤ 10) 1% 이내 분할 비율이 아니다**(예: 인적분할 계수 0.676, 권리락) — 검산은 44건(분류 기준 상이, 미확정). 이런 이벤트를 TradingView 가 어떻게 처리하는지(조정 여부 · 비율)는 **미확인**이다.
- 검증: 엔진 일봉 캐시(NAVER · Yahoo · KRX 합성 수정주가) 292종목과 종가 비율 상수성 평균 98.1% (분할 비율만 반영하는 방식은 94.4% 라 KRX 기준가 이벤트 전부 반영을 채택).
- 한계: ① TradingView 가 권리락 · 인적분할 등 분할 외 이벤트를 어떻게 조정하는지 미확인 → 그런 이벤트가 있던 종목은 차트 값과 가격 · % 가 다를 수 있음(현금배당은 양쪽 모두 미반영). ② KRX 거래량은 시간외 포함(원천 문서 `sources.py`)이라 NAVER 거래량(TV 일치)과 다를 수 있음 — VWAP · OBV-ADX-DISP 에 영향 가능(미정량). ③ 거래정지 중 기준가 변경은 재개일에 한 번에 반영. ④ 이벤트 목록 `price_events`.


### NULL 의미 (ind_* 공통)
- **워밍업 부족 NULL**: 장기 이동평균 · 추세 · 변동 분위(`vwma200` · `ma200_*` · `trend_l_*` · `trend_m_*` 등)는 해당 길이만큼 봉이 쌓이기 전에 NULL. 신규 상장 · 주봉(봉 수가 적음)에서 많다 — 일봉 최대 NULL 열은 `trend_l_pct` 6.1%, 주봉은 25.0%.
- (구 — 2026-12-04 의미 교체 전, 2026-11-30 적재 기준) **RSI 골드/데드 % NULL**(`rsi_gold_pct` · `rsi_dead_pct`): 이미 그 상태이거나 교차가 일어나는 근이 없다는 뜻(워밍업 부족이 아님). 구조적으로 약 50% 가 NULL(일봉 골드 47.2% · 데드 53.6%, 주봉 47.5% · 57.1%).
- **RSI 골드/데드 % NULL (2026-12-04 의미 교체 후)**: `rsi_gold_pct` NULL = RSI ≤ Signal(데드 행 쪽) · [0.001c, c] 안에 해 없음 · 미준비, `rsi_dead_pct` NULL = RSI ≥ Signal · [c, 100c] 안에 해 없음 · 미준비. 워밍업 부족이 아니라 상태 NULL 이 대부분이다. 본 DB 복사본 리허설(2026-12-04, 본 DB 미적용) 기준 일봉 골드 53.33% · 데드 47.14%, 주봉 56.19% · 46.26%. 해 없음은 일봉 골드 424 · 데드 99행, 주봉 720 · 148행.
- **MACD 6열 NULL (2026-12-04)**: `macd` 는 26봉, `macd_signal` · `macd_hist` 는 34봉 워밍업(신규 상장 · 주봉) — 리허설 기준 일봉 0.41% · 0.54%, 주봉 2.06% · 2.79%. `macd_hist_color` NULL = hist na 또는 4상태 모두 false(일봉 0.56% · 주봉 2.88%). `macd_gold_pct` NULL = MACD ≤ Signal · 해 없음 · 미준비(일봉 58.65% · 주봉 73.07%, 그중 MACD > Signal 인데 [0.001c, c] 안에 해가 없는 행 일봉 189,623 / 957,217 · 주봉 105,023 / 175,134 — 위 '해석 주의'), `macd_dead_pct` NULL = MACD ≥ Signal · 해 없음 · 미준비(일봉 52.11% · 주봉 56.11%, MACD < Signal 인데 해 없음 일봉 263 · 주봉 180). 값이 +99.9% 이상인 행(차트는 '+99.9% 이상'): `macd_dead_pct` 일봉 190,530 · 주봉 85,308, `rsi_dead_pct` 일봉 1,274 · 주봉 2,578.
- **`vpt_dir_l` · `vpt_dir_r` 의 inf**: 방향 행 비율 R 의 작은 합이 0 이면 inf(Pine 표시 `inf` 와 동일, 의도). 일봉 1,085 · 주봉 11개 값(169개 종목). NULL 은 데이터 없음.
- 중복 (ticker, date) 0, inf 는 위 두 열 외 0.

### 봉 수 · 누적값 기준
- 계산은 `RAW_START`(2010-01-04) 이후 `bars` 전체 이력으로 하고 저장만 `IND_START` ~ `IND_END` 로 자른다. 따라서 봉 수 카운터(`*_bars`) · 추세 %는 TradingView 차트에서 로드된 봉 수와 시작점이 다를 수 있다.
- **OBV 절대값**(`obv_1e5`)은 누적값이라 시작점이 TradingView 와 달라 값 자체를 비교할 수 없다(일별 증분만 비교).

### 차트 대조 허용 오차 (표시 자릿수 기준)
| 구분 | 허용 |
| --- | --- |
| 가격 전용 값 | 표시 자릿수 일치 · 봉 수 완전 일치 |
| 거래량을 쓰는 20봉 계열 | 상대오차 0.05%, 비율 · % 0.1 이내 |
| 거래량을 쓰는 50봉 이상 계열 | 상대오차 0.1%, % 0.1 이내(반올림 경계는 예외) |
| OBV | 일별 증분 비교(절대값 비교 불가) |
| 주봉 거래량 | **판정 보류** — TradingView 주봉 거래량 이상(KRX 일봉 합과 큰 차이, 005930 2026-11-23 주 −14.0%) 확인이 먼저 |

알려진 차이(변경 2026-11-30 잔여 항목 연장, 2026-12-02): 개별주 VWMA 추세(단 · 중 · 장기) % · 봉 수는 KRX 와 TradingView 의 수정주가 조정 계수 차이로 교차가 0.1% 안팎인 봉에서 1봉 밀릴 수 있다. 예: 003670 주봉 2026-11-23, 2025-06-16 이벤트 계수 0.96932 대 0.97439. KRX 수정주가 원칙에 따라 코드는 고치지 않는다.


## 한계 · 해석 주의 (읽고 쓸 것)

- **정리매매 근사**: 폐지일 직전 7거래일을 정리매매로 보는 것은 사후 정보다(그 시점에는 몰랐던 폐지 정보로 거름) → 하방 사례 일부가 `in_universe` 에서 빠진다.
- **종목 유형**은 각 종목의 마지막 시세 행 기준(사명 · 소속부 · 코드). 스팩이 합병한 종목은 오분류될 수 있다.
- **코스피 관리종목 이력은 NULL**(코스닥만 소속부로 일 단위 판정). `in_universe` 는 NULL 을 제외하지 않는다.
- **섹터 필터**를 걸면 폐지 종목 대부분이 빠진다(폐지 종목 KIND업종 미확인 → 섹터 빈칸).
- **mintick = 마지막 봉 값**: 엔진 `compute` 에 종목 · TF 의 마지막 봉 호가 단위 하나를 넘긴다(차트의 `syminfo.mintick` 도 종목당 상수 하나). 표시용 반올림 · 0 범위 가드에만 영향.
- **수정주가 이벤트 직전 봉**: 이벤트일 수익률은 KRX 등락과 일치하지만 스냅 오차(0.3% 안팎)는 이벤트 직전 봉 수익률로 옮겨간다.
- **기준일 데이터는 다음 영업일에 게시된다**(KRX OpenAPI). 당일 저녁에는 그날 봉이 비어 있을 수 있다 → `docs/KRX_DB_LOAD_GUIDE.md` 일일 갱신 절.
- **ETF 거래량 기준표 미동봉**: 지수 대용 ETF(069500 · 229200)의 거래량은 원래 TradingView 에서 채록한 기준표(`research/db/ref/etf_tv_volume.csv`)를 우선 쓰도록 만들어졌다. 이 파일은 제3자 데이터라 공개 리포에 넣지 않았다(`.gitignore` 제외). 파일이 없으면 `fetch_etf.py` · `build.py` 는 `etf_ref.load_ref_optional` 로 경고 1줄(프로세스당 1회)을 내고 기준표 덮어쓰기만 건너뛴다 — 일봉 거래량 = Daum(`DAUM_FROM` = 2026-09-14 이후) · Yahoo(그 이전 · Daum 결측일), `vol_source` = `daum` / `yahoo`, 주봉 거래량 = 일봉 집계 그대로(2020-10 이전 주의 TV 주봉 덮어쓰기 없음). 파일이 있으면 기존 동작 그대로(기준표 최우선, 형식 오류는 `SourceError`)이고, 같은 입력에서 원천 parquet · `ind_*` 결과가 바이트 · 값 단위로 같음을 확인했다. **대체 시 ETF 거래량은 TradingView 와 다를 수 있다** — 측정(2026-12-09, 기준표 대조): 최근 60거래일 평균 절대 차이 069500 0.10% · 229200 0.16%(최대 2.4% · 6.4%), 기준표가 고치던 2020-10 이후 일부 일자(069500 61일 · 229200 59일)는 평균 5.5% · 6.1%, 최대 68.7% · 80.4%. 영향 열 = 거래량을 쓰는 열(`vpt_*` · `volq_*` · `vwap*` · `vwma*` · `obv_1e5` · `vrvp*_pos/_poc_pct` · 레거시 `trend_*_pct/_bars/_state`; 주봉 레거시 상태 칸은 저장 구간 153주에서 069500 1칸 · 229200 11칸 변화). **R2 추세 9열(`trend_{s,m,l}_{ret,z,dir}`, 시장 국면 `trend_l_dir` 포함)은 종가 · ATR(고 · 저 · 종가)만 써서 영향이 없다**(같은 원천으로 기준표 유무 비교 시 일봉 · 주봉 모두 값 일치). 또 처음 수집하는 ETF 원천은 NAVER 3,000 거래일 한도로 069500 이 2014-09 부터 시작한다(`RAW_START` 보다 짧음 → 누적형 열 차이 가능). ETF 기준표를 추가하거나 제거하면 `fetch_etf.py` → `build.py` 를 순서대로 다시 실행해야 한다(일봉 덮어쓰기는 fetch 단계, 주봉 덮어쓰기는 build 단계에서 적용되어 한쪽만 돌리면 출처가 섞이다).
- **추세 지속 봉 `trend_{s,m,l,xl}_run`**: 방향이 이어진 봉 수를 원천 첫 봉부터 센다. TradingView 차트는 로드된 첫 봉부터 세므로, 같은 방향이 로드 구간보다 길게 이어진 종목은 차트의 `| N봉` 이 DB 값보다 작을 수 있다. 방향 NULL(미준비) 봉은 NULL 이다(0 이 아님).
- 알려진 차이: 개별주 VWMA 추세(단 · 중 · 장기) % · 봉 수는 KRX 와 TradingView 의 수정주가 조정 계수 차이로 교차가 0.1% 안팎인 봉에서 1봉 밀릴 수 있다.

## 테스트 · 검증

- `pytest research/db/tests -q`: 지표 재현 단위 테스트(스토캐스틱 · RSI/MACD · VRVP · R2 추세 · ATR 등, Pine 직역 참조와 비트 단위 대조) · Pine 출처 줄 검사(`.pine` 줄이 밀리면 실패 → 열 사전 갱신) · README 열 사전 일치 · 시점 누수(일봉 · 주봉 truncation) · 수정주가 · fetch 오류 처리(모의 API).
- 실제 ETF 기준표 파일의 내용을 확인하는 테스트 1개(`test_real_ref_file_loads`)만 파일이 없으면 skip 된다. 기준표 부재 시 대체 동작(경고 1줄 · `vol_source` · 기준표 유무 차이가 거래량 · 출처뿐 · R2 추세 불변)과 기준표가 있을 때의 우선순위는 합성 데이터 테스트(`test_etf_ref.py` · `test_fetch_etf.py`)가 검증한다.
- `.pine` 파일의 줄 수 · 줄 번호는 테스트가 검사하므로, Pine 을 고치면 줄이 밀리지 않게 하거나 열 사전의 출처 줄을 함께 갱신한다.

