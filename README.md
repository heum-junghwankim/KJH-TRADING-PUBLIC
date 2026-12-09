# KJH-TRADING-PUBLIC — AI 퀀트 분석 환경 구축 매뉴얼

TradingView 지표 6종을 **Python 으로 똑같이 재현**하고, 한국 주식(코스피 · 코스닥) 일봉 · 주봉 지표 값을 **DuckDB** 표(`ind_daily` · `ind_weekly`)에 쌓아서, AI(또는 사람)가 SQL 로 질의하고 백테스트할 수 있게 만든 연구용 저장소입니다.

> **이 저장소는 연구 · 학습용입니다. 투자 권유가 아니며, 여기의 어떤 값 · 표 · 백테스트 결과도 수익을 보장하지 않습니다.** 투자 판단과 책임은 본인에게 있습니다.

## 이 저장소가 하는 일

```
TradingView 차트의 지표 6종         Python 재현 (같은 수식)              DuckDB
 pinescript/**/*.pine      ──►   research/indicators/*.py     ──►   .data/db/krx_tech.duckdb
 (Pine Script v6 원본)           research/db/ind_num.py             ├ ind_daily  (일봉 지표 값)
                                                                    └ ind_weekly (주봉 지표 값)
                                  ▲
                                  │ 가격 데이터: KRX OpenAPI (일별 매매정보)
```

- **지표 6종**: Auto VWAP · Volume-Pressure-Tracker · Triple-Stochastic-Wave · RSI Divergence Lines · BBW(볼린저밴드 폭) · MACD. 각 지표가 무엇을 보여주는지는 [`docs/INDICATORS_GUIDE.md`](docs/INDICATORS_GUIDE.md).
- **재현의 의미**: 차트에서 눈으로 보던 값(표 · 선 · 색)을 코드로 계산해 표에 저장합니다. Pine 코드와 Python 코드가 같은 값을 내는지 `pytest` 가 검사합니다(열마다 Pine 출처 줄 번호가 있습니다).
- **DB 가 있으면**: "VRVP 위치가 낮고 MACD 가 골든인 종목 찾기", "그런 신호에서 ATR 기준 손절/익절을 걸면 어땠나" 같은 질문을 SQL 과 백테스트로 확인할 수 있습니다([`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md)).

## 폴더 지도

| 위치 | 내용 |
| --- | --- |
| `pinescript/` | TradingView 지표 Pine Script v6 원본 6종 (`VWAP` · `VOLUME-PRESSURE` · `TRIPLE-STOCH` · `RSI-DIV` · `BB-WIDTH` · `MACD`) |
| `research/indicators/` | 지표 Python 재현. `chart_num.py` 가 중심(표 값 계산), `auto_vwap.py` · `triple_stoch.py` · `common.py` 보조 |
| `research/db/` | DB 빌드 코드(수집 · 수정주가 · 유니버스 · 지표 표) + `tests/` + 열 사전 [`research/db/README.md`](research/db/README.md) |
| `research/strategy/` | 봉 집계(`bars.py`) · 세션 달력(`sessions.py`) · 데이터 소스(`sources.py`) · 휴장일(`krx_holidays.csv`) |
| `.data/krx/` | 종목 마스터(`stocks.csv`) · KIND업종 → 섹터 매핑(`sector_map.csv`) |
| `.data/db/ref/` | KIND 공개 자료 수집본(상장 · 폐지 `listing.csv`, 관리종목 `admin.csv`) |
| `.data/db/raw/` · `.data/db/*.duckdb` | 수집한 원천 · 완성 DB (**git 에 올리지 않음**, 직접 만들어야 함) |
| `docs/` | 사람 · AI 용 안내 문서 |
| `.claude/skills/bt-table/` | AI 에이전트용 백테스트 결과 표 양식 |
| `CLAUDE.md` | AI 에이전트(Claude Code 등)가 이 저장소에서 할 일 순서 |

## 빠른 시작

필요한 것: Python 3.10, git. (macOS · Linux 기준 명령입니다. Windows 는 `.venv\Scripts\python` 으로 바꿔 쓰세요.)

```bash
# 1) 받기
git clone https://github.com/heum-junghwankim/KJH-TRADING-PUBLIC.git
cd KJH-TRADING-PUBLIC

# 2) 가상환경 + 패키지 설치
python3.10 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3) 테스트 (인증키 · 데이터 없이도 돌아갑니다)
.venv/bin/python -m pytest research/db/tests -q
```

기대 결과: `213 passed, 1 skipped` 안팎. skip 1개는 실제 ETF 거래량 기준표 파일(공개 저장소에 포함하지 않음)의 내용을 확인하는 테스트입니다. 기준표가 없을 때의 대체 동작은 합성 데이터 테스트로 검증합니다([한계](#한계--알려진-todo) 참고).

그다음 **데이터 적재**는 KRX OpenAPI 인증키가 필요합니다. 처음부터 끝까지 [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md) 를 따라 하세요. 요약:

```bash
export KRX_OPENAPI_KEY="발급받은_인증키"                 # 값은 화면 · 로그 · git 에 남기지 않기
.venv/bin/python research/db/fetch_krx.py                  # 1) 일별 전 종목 시세 수집
.venv/bin/python research/db/fetch_etf.py                  # 2) 지수 대용 ETF 수집
.venv/bin/python research/db/build.py                      # 3) 지표 계산 + DB 생성
```

## 문서

| 문서 | 대상 | 내용 |
| --- | --- | --- |
| [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md) | 사람 | KRX OpenAPI 가입 · 인증키 · 종목 마스터 · DB 적재 · 일일 갱신 · 문제 해결 |
| [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md) | 사람 · AI | AI 에게 백테스트를 요청하는 법, 계산 규칙, 결과 표 양식 |
| [`docs/INDICATORS_GUIDE.md`](docs/INDICATORS_GUIDE.md) | 초보자 | 지표 6종과 DB 열 그룹 쉬운 설명 |
| [`research/db/README.md`](research/db/README.md) | 기여자 | 테이블 · 열 사전 · 유니버스 규칙 · 수정주가 · NULL 의미 · 허용 오차 |
| [`CLAUDE.md`](CLAUDE.md) | AI 에이전트 | 작업 순서와 지켜야 할 규칙 |

## 데이터 · 약관 고지

- **KRX OpenAPI**(한국거래소 Open API): 일별 매매정보(유가증권 · 코스닥)를 본인 인증키로 받습니다. 데이터의 권리는 한국거래소에 있으며, 이용 약관 · 호출 한도 · 재배포 제한은 KRX 의 안내를 따르세요. **받은 원천 데이터와 DB 파일은 이 저장소에 올리지 않습니다**(`.gitignore`).
- **Yahoo · Daum · NAVER 의 비공식 엔드포인트**: 지수 대용 ETF 시세와 일부 보조 수집에 쓰입니다. 공식 API 가 아니라서 예고 없이 바뀌거나 막힐 수 있고, 각 사이트의 이용 약관이 적용됩니다. **개인 연구 목적의 소량 · 저빈도 호출만** 하세요.
- **KIND**(한국거래소 기업공시채널)에서 공개 자료를 받아 정리한 `.data/db/ref/*.csv` · `.data/krx/*.csv` 가 들어 있습니다(출처 URL · 확인 시각 열 포함). 갱신은 KIND 공개 화면에서 직접 받아 하세요.
- 인증키는 **개인 비밀**입니다. 환경변수 `KRX_OPENAPI_KEY` 또는 `.secret/krx_openapi_key` 파일(권한 600)에만 두고, 커밋 · 출력 · 채팅 붙여넣기를 하지 않습니다.

## 제3자 코드 고지

- **Auto VWAP**(`pinescript/VWAP/auto-vwap.pine`)의 *S&R Power Channel* 이식 블록은 ChartPrime 의 *Support and Resistance Power Channel [ChartPrime]* (Mozilla Public License 2.0, https://mozilla.org/MPL/2.0/)을 Pine v5 에서 v6 로 옮기고 수정한 것입니다. 원본 저작권(© ChartPrime) · 라이선스 고지는 파일 안에 그대로 있으며, 지우지 마세요.
- **MACD**(`pinescript/MACD/cm-ult-macd-mtf.pine`)는 TradingView 커뮤니티의 **ChrisMoody** 가 만든 *CM_Ult_MacD_MTF* 를 기반으로 하며, v2 업데이트에는 **@SKTennis** · **@creid58** 의 기여가 있습니다. 이 파일은 원작을 수정한 파생본이고 원 저작권은 원작자에게 있습니다. 파일 첫 줄에 출처 고지가 있습니다.
- 나머지 지표(Volume-Pressure-Tracker · Triple-Stochastic-Wave · RSI Divergence Lines · BBW) 파일에는 별도 원작 고지가 없습니다. 일반적으로 알려진 지표 정의(거래량 분할 · 스토캐스틱 · RSI 피벗 다이버전스 · 볼린저 폭)를 구현한 것이며, BBW 는 TradingView 의 기존 *Bollinger Bands %b* 소스를 참고해 폭 지표로 재구성했습니다. 특정 원작 코드와 겹치는 부분을 발견하면 이슈로 알려 주세요(고지를 보강합니다).
- 파이썬 의존 패키지(numpy · pandas · requests · duckdb · pyarrow · pytest)는 각자의 라이선스를 따릅니다.

## 라이선스

이 저장소는 **Mozilla Public License 2.0** 입니다([`LICENSE`](LICENSE)). 위 제3자 코드는 각 원 라이선스 · 고지가 우선합니다.

## 한계 · 알려진 TODO

- **ETF 거래량 기준표 미동봉**: 지수 대용 ETF(069500 · 229200) 거래량은 TradingView 에서 채록한 기준표(`research/db/ref/etf_tv_volume.csv`)를 우선 쓰도록 만들어져 있습니다. 제3자 데이터라 이 저장소에 포함하지 않습니다. 파일이 없으면 `fetch_etf.py` · `build.py` 는 멈추지 않고 경고 1줄(`[경고] ETF TV 거래량 기준표 없음 ...`)을 낸 뒤 이미 받는 **Daum 거래량(2026-09-14 이후) · Yahoo 거래량(그 이전 · Daum 결측일)** 으로 대체합니다. 원천 파일의 `vol_source` 열에 `daum` / `yahoo` 로 남습니다(기준표를 쓴 날은 `tv_ref`). 가격(OHLC)은 기준표와 무관하게 같습니다. 그래서 ETF 의 **거래량과 거래량을 쓰는 열(VWAP · VWMA · OBV · VPT · VRVP · 레거시 `trend_*_pct/_bars/_state` 등)은 TradingView 차트와 다를 수 있습니다**. 측정(2026-12-09): 최근 60거래일 거래량 평균 절대 차이 069500 0.10% · 229200 0.16%(최대 2.4% · 6.4%), 그러나 기준표가 고쳐 쓰던 2020-10 이후 일부 일자(약 60일)는 평균 5~6%, 최대 69~80% 차이가 나고 2020-10 이전 주봉 거래량도 덮어쓰지 않습니다. 시장 국면에 쓰는 R2 추세(`trend_{s,m,l}_{ret,z,dir}`, `trend_l_dir` 포함)는 종가 · ATR 만 쓰므로 영향이 없습니다. 기준표를 직접 마련해 같은 위치에 두면 기존 동작(기준표 최우선)으로 돌아갑니다.
- 원천 수집 시작일이 2010-01-04 라서 처음 전체 적재는 시간이 오래 걸립니다(호출 수천 회, [적재 가이드](docs/KRX_DB_LOAD_GUIDE.md)의 소요 시간 절).
- 휴장일 파일(`krx_holidays.csv`)은 2027 년까지만 들어 있습니다. 이후는 직접 추가해야 합니다.
- ETF 기준표를 추가하거나 제거하면 `fetch_etf.py` → `build.py` 를 순서대로 다시 실행해야 합니다(일봉 덮어쓰기는 fetch 단계, 주봉 덮어쓰기는 build 단계에서 적용되어 한쪽만 돌리면 출처가 섞입니다).
