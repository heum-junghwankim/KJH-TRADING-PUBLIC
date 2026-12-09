# AI 에이전트 작업 지침

이 저장소는 TradingView 지표 6종을 Python 으로 재현해 KRX 한국 주식 일봉 · 주봉 지표 값을 DuckDB(`ind_daily` · `ind_weekly`)에 쌓는 **연구용** 환경입니다. 처음 오면 [`README.md`](README.md) 를 먼저 읽으세요. 이 저장소의 어떤 결과도 투자 권유가 아닙니다.

## 해야 할 일 — 순서대로

1. **환경 구축** — Python 3.10 가상환경과 패키지 설치.

   ```bash
   python3.10 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

2. **테스트** — 키 · 데이터 없이 통과해야 합니다. 실패하면 원인을 사용자에게 보고하고 멈춥니다(마음대로 테스트를 고치거나 끄지 않습니다).

   ```bash
   .venv/bin/python -m pytest research/db/tests -q     # 231 passed, 1 skipped 안팎 (구: 213 passed, 1 skipped)
   ```

   skip 1개는 실제 ETF 거래량 기준표 파일이 없어서이며 정상입니다(docs/KRX_DB_LOAD_GUIDE.md 끝 '한계 · 알려진 TODO' 절). 기준표가 없으면 ETF 거래량은 Daum · Yahoo 값으로 대체됩니다.

3. **키 확인 요청** — KRX OpenAPI 인증키가 설정돼 있는지 **사용자에게 물어봅니다**. 키 값을 직접 묻거나 받아 적지 말고, "환경변수 `KRX_OPENAPI_KEY` 를 export 했는지 / `.secret/krx_openapi_key` 가 있는지"만 확인합니다. 키가 없으면 [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md) 1~2절(가입 · 서비스 신청 · 저장)을 안내하고 사용자가 준비할 때까지 적재를 시작하지 않습니다.

4. **적재** — 사용자의 허락을 받고 [`docs/KRX_DB_LOAD_GUIDE.md`](docs/KRX_DB_LOAD_GUIDE.md) 5절 순서(`fetch_krx` → `fetch_etf` → `build`)와 7절 일일 갱신 절차를 따릅니다. 처음 전체 수집은 호출이 수천 회이고 몇 시간 걸릴 수 있으니 시작 전에 알립니다. `config.py` 의 `RAW_END` · `IND_END` 는 KRX 가 이미 게시한 마지막 거래일로만 올립니다(기준일 데이터는 다음 영업일에 게시).

5. **백테스트** — 사용자가 요청하면 [`docs/BACKTEST_REQUEST.md`](docs/BACKTEST_REQUEST.md) 의 계산 규칙과 결과 표 양식(연도 × R:R 표 + 시장 국면 × R:R 요약표)으로 답합니다. 표 양식은 `.claude/skills/bt-table/SKILL.md` 에도 있습니다. 표본 30건 미만은 '표본 부족', 탐색 결과는 채택 근거가 아님을 항상 함께 적습니다.

## 지켜야 할 규칙

### 비밀
- **인증키 값을 출력 · 로그 · 파일 · 커밋 · 이슈 · 채팅 어디에도 남기지 않습니다.** `echo $KRX_OPENAPI_KEY`, `cat .secret/krx_openapi_key`, `set -x`, `env` 전체 출력, 디버그 print 금지. 키가 필요한 명령은 사용자가 설정한 환경변수를 그대로 상속시켜 실행하고, 출력에 키가 섞이지 않았는지 확인합니다.
- `.secret/` · `.env*` · `*.key` 는 `git add` 하지 않습니다. 커밋 전에 `git status` 와 `git diff --staged` 로 비밀이 없는지 확인합니다.
- 실수로 키가 노출됐다면 즉시 사용자에게 알리고 KRX 포털에서 키를 재발급하도록 안내합니다.

### 데이터
- DB(`.data/db/krx_tech.duckdb`)는 **읽기 전용으로 질의**합니다: `duckdb.connect(path, read_only=True)`. DB 를 직접 수정(INSERT · UPDATE · DROP)하지 않습니다. DB 갱신은 `build.py` 를 통해서만 하며, 재빌드 전에 사용자에게 알리고 백업을 권합니다.
- 수집한 원천(`.data/db/raw/`)과 완성 DB 는 git 에 올리지 않습니다(이미 `.gitignore`). `research/db/ref/etf_tv_volume.csv`(제3자 데이터)도 올리지 않습니다.
- Yahoo · Daum · NAVER 비공식 엔드포인트는 개인 연구용 저빈도 호출만 합니다. 호출을 병렬로 크게 늘리지 않습니다.

### 코드
- `.pine` 파일은 **줄 수 · 줄 번호를 유지**합니다. 테스트가 열 사전의 Pine 출처 줄을 검사합니다. 줄이 밀리면 `test_pine_source_lines` 가 실패합니다.
- 지표 계산식(`research/indicators/`)을 바꾸면 같은 값이 나오는지 `pytest` 로 확인하고 `research/db/README.md` 열 사전을 `schema.py --sync-readme` · `ind_num.py --sync-readme` 로 갱신합니다.
- Pine 코드는 TradingView 에 직접 적용 · 컴파일하는 일을 에이전트가 하지 않습니다(사용자가 합니다).
- 제3자 코드 고지(`auto-vwap.pine` 의 ChartPrime MPL 2.0 블록, `cm-ult-macd-mtf.pine` 의 ChrisMoody 고지)는 지우지 않습니다.

### 말투 · 보고
- 결과는 사실(건수 · 비율 · 기간)과 한계(표본 · 편향 · 미검증)로 보고합니다. "사라 / 팔아라 / 수익이 난다" 같은 권유 · 단정은 쓰지 않습니다.
- 모르는 것은 "미확인"이라고 적고 추정으로 채우지 않습니다. 소요 시간 같은 수치도 측정하지 않았으면 추정임을 밝힙니다.
- 기본 언어는 한국어, 트레이딩 용어는 원어 유지.

## 폴더 한눈에

`pinescript/`(지표 원본) · `research/indicators/`(재현 코드) · `research/db/`(DB 빌드 · 테스트 · 열 사전) · `research/strategy/`(봉 집계 · 세션 달력 · 데이터 소스) · `.data/`(종목 마스터 · 수집본, 원천 · DB 는 git 제외) · `docs/`(안내 문서). 지표 설명은 [`docs/INDICATORS_GUIDE.md`](docs/INDICATORS_GUIDE.md).
