# KJH-TRADING-PUBLIC — AI 퀀트 분석 환경 구축 매뉴얼

TradingView 지표 6종을 **Python 으로 똑같이 재현**하고, 한국 주식(코스피 · 코스닥) 일봉 · 주봉 지표 값을 **DuckDB** 표(`ind_daily` · `ind_weekly`)에 쌓아, 사람이 문장으로 묻고 AI 가 그 문장을 SQL(DB 열 조건)로 바꿔 질의 · 백테스트할 수 있게 만든 연구용 저장소입니다(사람이 SQL 을 직접 써도 됩니다).

> **연구 · 학습용입니다. 투자 권유가 아니며, 여기의 어떤 값 · 표 · 백테스트 결과도 수익을 보장하지 않습니다.** 투자 판단과 책임은 본인에게 있습니다.

## 목차

- [이 저장소가 하는 일](#이-저장소가-하는-일)
- [폴더 지도](#폴더-지도)
- [빠른 시작](#빠른-시작)
- [백테스트 질의 프로세스](#백테스트-질의-프로세스)
- [실제 질의 예시](#실제-질의-예시)
- [백테스트 결과표 읽는 법](#백테스트-결과표-읽는-법)
- [참고 자료](#참고-자료)
- [문서](#문서)
- [데이터 · 약관 고지](#데이터--약관-고지)
- [제3자 코드 고지](#제3자-코드-고지)
- [라이선스](#라이선스)

## 이 저장소가 하는 일

![데이터 흐름: 원천 시세에서 결과표까지](docs/images/overview.svg)

- **지표 6종**: Auto VWAP · Volume-Pressure-Tracker · Triple-Stochastic-Wave · RSI Divergence Lines · BBW · MACD. 뜻은 [`docs/INDICATORS_GUIDE.md`](docs/INDICATORS_GUIDE.md).
- **재현**: 차트에서 눈으로 보던 값을 코드로 계산해 표에 저장하고, Pine 과 Python 이 같은 값을 내는지 `pytest` 가 검사합니다.
- **활용**: "VRVP 위치가 낮고 MACD 가 골든인 종목" 같은 질문을 문장으로 던지면 AI 가 SQL 로 바꿔 백테스트로 확인합니다([`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md)).

## 폴더 지도

![폴더 구조 카드](docs/images/folders.svg)

- 지표 원본은 `pinescript/`, 재현 코드는 `research/indicators/`, DB 빌드 · 테스트 · 열 사전은 `research/db/` 입니다.
- 종목 마스터 · 수집본은 `.data/` 에 있고, 원천 데이터와 완성 DB 는 **git 에 올리지 않습니다**(직접 만들어야 함).
- AI 에이전트 작업 순서는 [`CLAUDE.md`](CLAUDE.md), 백테스트 결과표 양식은 `.claude/skills/bt-table/` 입니다.

<details>
<summary>폴더별 자세한 설명 (펼치기)</summary>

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

</details>

## 빠른 시작

![빠른 시작 4단계](docs/images/quickstart.svg)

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

기대 결과: `213 passed, 1 skipped` 안팎. skip 1개는 실제 ETF 거래량 기준표 파일(공개 저장소에 포함하지 않음)을 확인하는 테스트이며 정상입니다([한계](docs/KRX_DB_LOAD_GUIDE.md#한계--알려진-todo) 참고).

그다음 **데이터 적재**는 KRX OpenAPI 인증키가 필요합니다. 처음부터 끝까지 [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md) 를 따라 하세요. 요약:

```bash
export KRX_OPENAPI_KEY="발급받은_인증키"                 # 값은 화면 · 로그 · git 에 남기지 않기
.venv/bin/python research/db/fetch_krx.py                  # 1) 일별 전 종목 시세 수집
.venv/bin/python research/db/fetch_etf.py                  # 2) 지수 대용 ETF 수집
.venv/bin/python research/db/build.py                      # 3) 지표 계산 + DB 생성
```

## 백테스트 질의 프로세스

![질의 흐름](docs/images/query-flow.svg)

질의는 아래 순서로 처리됩니다. 사용하는 표 · 열은 [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md) 2~3절 기준입니다.

1. **문장**: 사람이 SQL 이 아니라 문장으로 묻습니다.
2. **DB 열 조건**: AI 가 문장을 `ind_daily` 의 열 조건으로 바꿉니다(예: MACD 골든 = `macd > macd_signal`, VRVP 위치 = `vrvp50_pos` · `vrvp100_pos` · `vrvp200_pos`). 대상 시장은 `symbols."코스피/코스닥"` 으로 거릅니다.
3. **신호**: 조건을 만족하는 (종목, 날짜)를 찾습니다.
4. **진입가**: 요청에서 정한 가격입니다. 기본 예는 신호일 종가(`bars_daily.c`, 수정주가)입니다. 같은 종목을 보유 중(청산 전)일 때 나온 신호는 무시하며, 이 규칙은 R:R 별로 따로 적용합니다. 다음 진입은 청산일 이후의 첫 신호입니다.
5. **ATR 손절/익절 청산**: 1R = ATR(14) = `ind_daily.atr14_pct` × 종가 ÷ 100. 손절 = 진입가 − 1R, 익절 = 진입가 + k × 1R(k = 1 · 2 · 3). 진입 다음 날부터 `bars_daily` 의 고가 · 저가로 먼저 닿는 선을 찾습니다. 같은 날 손절 · 익절선에 모두 닿으면 손절로 봅니다(보수적). 시가가 선을 넘어 열리면 시가에 체결합니다. DB 최신일까지 어느 선에도 닿지 않으면 미청산이며, 승률 계산에서는 제외하고 건수는 따로 표시합니다.
6. **결과표**: 연도 x R:R 표와, 신호일 시장 지수 대용 ETF 의 `ind_daily.trend_l_dir` 로 나눈 시장 국면 x R:R 표를 만듭니다.

- 말할 수 있는 항목은 11그룹입니다: 가격 · 기본, 추세(R2), Auto VWAP, Volume-Pressure, Triple-Stochastic, RSI, BBW, MACD, VRVP, 시장 국면, 유니버스 · 종목.
- 그룹별 열 이름 · 값의 뜻 · 문장 조각과 실제 예시 6개, 좋은 질문 팁은 [`docs/BACKTEST_QUERY_GUIDE.md`](docs/BACKTEST_QUERY_GUIDE.md) 입니다.
- 계산 규칙은 [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md) 가 기준입니다.

## 실제 질의 예시

"VRVP 위치가 낮고 MACD 가 골든인 날 종가에 사서 ATR 1:1 · 1:2 · 1:3 으로 백테스트해줘" 처럼 **SQL 이 아니라 문장으로** 묻습니다. AI 가 문장을 DB 열 조건으로 바꿔 신호(조건 충족 종목 · 날짜)를 찾고, 요청에서 정한 진입가(기본 예: 신호일 종가) · ATR 손절/익절로 결과표를 만듭니다.

![질의 개념](docs/images/query-concept.svg)

아래 그림은 위 예문이 아니라 다른 예문("코스피에서 VRVP 50 · 100 · 200 위치가 모두 1~5 인 날 종가에 사서 ATR 1:1 · 1:2 · 1:3 으로 백테스트해줘. 시장 국면별로도 보여줘")을 조각별로 푼 것입니다.

![질의 문장 풀이](docs/images/query-example.svg)

**위 문장의 열 조건** ([`BACKTEST_QUERY_GUIDE.md`](docs/BACKTEST_QUERY_GUIDE.md) 2-8 · 2-9 정의):

| 문장 조각 | 열 · 값 |
| --- | --- |
| VRVP 위치가 낮다 | `vrvp50_pos` · `vrvp100_pos` · `vrvp200_pos` 가 모두 1~5 (0 = 저점, 100 = 고점) |
| MACD 가 골든 | `macd > macd_signal` |
| 종가에 사서 | 진입 = 신호일 `bars_daily.c` |

**가상 신호 1건** (종목 A, 2024-03-05): 종가 10,000원, ATR(14) 300원(`atr14_pct` = 3.0 → 3.0 x 10,000 ÷ 100 = 300) 이므로 1R = 300원, 손절 9,700원.

| R:R | 익절가 | 익절 시 수익률 | 비용 포함(왕복 0.25%p 차감) |
| --- | --- | --- | --- |
| 1:1 | 10,300원 | +3.0% | +2.75% |
| 1:2 | 10,600원 | +6.0% | +5.75% |
| 1:3 | 10,900원 | +9.0% | +8.75% |
| 손절(공통) | 9,700원 | -3.0% | -3.25% |

> 예시 숫자는 설명용 가상 값이며 실제 성과 · 투자 권유가 아닙니다. 종목 A 는 실제 종목이 아닙니다.

**가상 가격 흐름** (같은 종목 A, 진입 2024-03-05 종가 10,000원 · 1R 300원 · 손절 9,700원 · 익절 10,300 / 10,600 / 10,900원). 진입 다음 날을 1일째로 셉니다.

| 거래일 | 날짜 | 시가 | 고가 | 저가 | 종가 | 일어난 일 |
| --- | --- | --- | --- | --- | --- | --- |
| 1일째 | 2024-03-06 (수) | 10,050 | 10,150 | 9,980 | 10,100 | 어느 선에도 닿지 않음 |
| 2일째 | 2024-03-07 (목) | 10,100 | 10,200 | 10,020 | 10,050 | 어느 선에도 닿지 않음 |
| 3일째 | 2024-03-08 (금) | 10,080 | 10,350 | 10,040 | 10,320 | 고가 10,350 ≥ 10,300 → **1:1 익절** |
| 4일째 | 2024-03-11 (월) | 10,300 | 10,420 | 10,200 | 10,380 | 1:2 · 1:3 보유 중 |
| 5일째 | 2024-03-12 (화) | 10,380 | 10,500 | 10,300 | 10,450 | 1:2 · 1:3 보유 중 |
| 6일째 | 2024-03-13 (수) | 10,450 | 10,650 | 10,400 | 10,600 | 고가 10,650 ≥ 10,600 → **1:2 익절** |
| 7일째 | 2024-03-14 (목) | 10,200 | 10,250 | 9,680 | 9,750 | 저가 9,680 ≤ 9,700 → **1:3 손절** |

결과: 1:1 은 3일째 익절(+3.0%, 비용 포함 +2.75%), 1:2 는 6일째 익절(+6.0%, +5.75%), 1:3 은 7일째 손절(-3.0%, -3.25%) 입니다. 같은 신호 하나여도 **R:R 마다 결과가 따로 갈립니다.** 익절일 · 손절일은 진입 다음 날부터 청산일까지의 거래일 수이므로 각각 3일 · 6일 · 7일입니다. 이 가격 흐름도 설명용 가상 값입니다.

## 백테스트 결과표 읽는 법

결과는 연도 x R:R 표와 시장 국면 x R:R 표로 나옵니다. 요청법 · 계산 규칙은 [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md), 예시 표 · 열 설명 전체는 [`docs/BACKTEST_RESULT_GUIDE.md`](docs/BACKTEST_RESULT_GUIDE.md) 입니다.

### R:R 이란

![R:R 그림](docs/images/rr.svg)

- 손절 1R 아래, 익절 1R · 2R · 3R 위. 1R 은 ATR(14) 만큼의 가격 폭입니다(종가 진입이면 진입일, 다음 날 시가 진입이면 신호일 ATR).
- 본전이 되는 승률은 1:1 은 50%, 1:2 는 약 33.3%, 1:3 은 25% 입니다.

### 시장 국면이란

![시장 국면 4가지](docs/images/regime.svg)

- 신호일에 그 시장의 지수 대용 ETF(코스피 069500, 코스닥 229200) 장기추세로 상승 · 횡보 · 하락을 나눕니다.
- 100 봉이 안 쌓였거나 값이 없으면 미준비입니다.

### 결과표 읽기 (시장 국면별 예시)

![결과표 읽기 (시장 국면별 예시)](docs/images/result-table.svg)

- **승률만 보지 말고** 평균 R 과 비용포함 평균수익(왕복 0.25%p 차감)을 함께 봅니다.
- 진입 30건 미만 칸은 '표본 부족'이라 결론을 내리지 않습니다. 조건을 많이 돌려 좋은 것만 고르면 우연에 속습니다.
- 예시 숫자는 지어낸 값이며, 슬리피지 · 상하한가 · 체결 가능성은 반영하지 않았습니다. 투자 권유가 아닙니다.

## 참고 자료

외부 자료이며 내용은 각 사이트의 책임입니다. 링크 확인일 2026-12-09. 이 저장소의 주장이나 투자 권유가 아닙니다.

**R:R · 기댓값**

- [손익비 기준 매매 전략: 승률보다 중요한 기대값 계산법](https://altiusfin.com/risk-reward/) (altiusfin.com, 한국어 블로그): 기대값 = 승률 × 평균이익 − 패배율 × 평균손실, 비용 미포함 본전 승률 = 1 ÷ (1 + 손익비)이며 2:1 이면 33.3% 라고 설명합니다. 연결: [R:R 이란](#rr-이란)
- [Tharp Think Trading Concepts](https://vantharpinstitute.com/tharp-think-trading-concepts/) (Van Tharp Institute, 영어 교육 자료): R 은 초기 위험 단위이고, 손익을 R 배수로 나타내며, 기대값은 거래당 평균 R 이라고 설명합니다. 연결: [R:R 이란](#rr-이란) · [결과표 읽기](#결과표-읽기-시장-국면별-예시)(평균 R)
- [The Marble Game: How Van Tharp Teaches Position Sizing and Expectancy](https://quantstrategy.io/blog/the-marble-game-how-van-tharp-teaches-position-sizing-and/) (QuantStrategy.io, 영어 블로그): 기대값은 드로다운이나 파산 여부를 알려주지 않으며, 포지션 사이징으로 파산을 막는다고 설명합니다. 연결: [결과표 읽기](#결과표-읽기-시장-국면별-예시)

**ATR · 사이징**

- [Position Sizing with Volatility: ATR Formula and Practical Rules](https://volatilitybox.com/research/position-sizing-with-volatility/) (Volatility Box, 영어 리서치 글): 수량 = (계좌 × 위험%) ÷ (ATR × 배수)이고, ATR 이 커지면 수량을 줄여 금액 위험을 고정한다고 설명합니다. 연결: [R:R 이란](#rr-이란)(ATR 1R)

**시장 국면 · 비용**

- [Indicators and the 200-day average](https://www.northstarcapital.ch/knowledge/indicators-and-the-200-day-average) (Northstar Capital, 영어 리서치): 미국 1927~2026 일봉에서 200일선 위 보유 전략의 우위는 1990년 이전에 집중되어 있고, 1일 체결 지연과 편도 10bp 비용을 두면 우위가 사라진다고 보고합니다. 연결: [시장 국면이란](#시장-국면이란) · [결과표 읽기](#결과표-읽기-시장-국면별-예시)(비용 포함)
- [Testing an AI-Assisted Research Workflow for Multi-Asset Pullback Strategy Discovery](https://quantpedia.com/testing-an-ai-assisted-research-workflow-for-multi-asset-pullback-strategy-discovery/) (Quantpedia, 영어): ETF 6종(2006~2025 일봉)에서 200일 이동평균 위 종가일에만 진입하는 추세 필터 눌림목 전략을 실험한 글입니다. 연결: [시장 국면이란](#시장-국면이란)

## 문서

- [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md): KRX OpenAPI 가입 · 인증키 · DB 적재 · 일일 갱신 · 문제 해결 · 한계
- [`docs/BACKTEST_QUERY_GUIDE.md`](docs/BACKTEST_QUERY_GUIDE.md): 백테스트 질의 — 질의 항목 그룹별 정의 · 문장형 예시 6개 · 좋은 질문 팁
- [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md): AI 에게 백테스트 요청하는 법, 계산 규칙, 표 양식
- [`docs/BACKTEST_RESULT_GUIDE.md`](docs/BACKTEST_RESULT_GUIDE.md): 예시 결과표 · 열마다 쉬운 설명 · 읽는 순서와 주의
- [`docs/INDICATORS_GUIDE.md`](docs/INDICATORS_GUIDE.md): 지표 6종과 DB 열 그룹 쉬운 설명(초보자용)
- [`research/db/README.md`](research/db/README.md): 열 사전 · 유니버스 규칙 · 수정주가 · NULL 의미 · 허용 오차(기여자용)
- [`docs/NOTICES.md`](docs/NOTICES.md): 데이터 · 약관 고지 전문, 제3자 코드 고지 전문

## 데이터 · 약관 고지

- **KRX OpenAPI** 데이터의 권리는 한국거래소에 있습니다. 이용 약관 · 호출 한도 · 재배포 제한을 따르고, **받은 원천 데이터와 DB 파일은 저장소에 올리지 않습니다.**
- Yahoo · Daum · NAVER 의 비공식 엔드포인트는 각 사이트 약관이 적용되며 예고 없이 막힐 수 있습니다. 개인 연구용 소량 · 저빈도 호출만 하세요.
- 인증키는 개인 비밀입니다. 환경변수 `KRX_OPENAPI_KEY` 또는 `.secret/krx_openapi_key`(권한 600)에만 두고 커밋 · 출력 · 채팅에 붙여넣지 않습니다.
- 전문: [`docs/NOTICES.md`](docs/NOTICES.md)

## 제3자 코드 고지

- **Auto VWAP** 의 S&R Power Channel 블록은 ChartPrime 의 *Support and Resistance Power Channel* (MPL 2.0)을 v5 에서 v6 로 옮겨 수정한 것입니다. 파일 안의 원본 저작권 · 라이선스 고지를 지우지 마세요.
- **MACD** 는 ChrisMoody 의 *CM_Ult_MacD_MTF* 파생본이며 v2 에 @SKTennis · @creid58 의 기여가 있습니다. 원 저작권은 원작자에게 있습니다.
- 나머지 지표는 일반적으로 알려진 정의의 구현입니다. 겹치는 원작을 발견하면 이슈로 알려 주세요. 전문: [`docs/NOTICES.md`](docs/NOTICES.md)

## 라이선스

**Mozilla Public License 2.0** 입니다([`LICENSE`](LICENSE)). 제3자 코드는 각 원 라이선스 · 고지가 우선합니다.
