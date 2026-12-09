# KRX DB 적재 가이드 (사람용)

KRX OpenAPI 로 일별 시세를 받아 `ind_daily` · `ind_weekly` DuckDB 표까지 만드는 전 과정입니다. 명령은 **저장소 루트**에서 복사해 실행하면 됩니다. (Windows 는 `.venv/bin/python` 을 `.venv\Scripts\python` 으로 바꾸세요.)

> 연구용 안내이며 투자 권유가 아닙니다. 인증키는 개인 비밀입니다 — 화면 · 로그 · 커밋 · 채팅에 값이 나오지 않게 하세요.

## 0. 먼저 환경 만들기

```bash
python3.10 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest research/db/tests -q      # 213 passed, 1 skipped 안팎이면 정상
```

## 1. KRX OpenAPI 가입 · 인증키 · 서비스 신청

KRX Open API 포털(https://openapi.krx.co.kr)에서 합니다. 메뉴 이름 · 화면 구성은 바뀔 수 있으니 이름이 조금 달라도 같은 항목을 찾으세요.

1. **회원가입 · 로그인** — 포털에서 회원가입 후 로그인합니다(KRX 통합 회원 로그인).
2. **인증키 신청** — 포털의 "API 인증키 신청"(마이페이지) 메뉴에서 신청합니다. 승인된 인증키가 발급됩니다. 승인에 시간이 걸릴 수 있습니다(즉시 ~ 영업일 기준 며칠).
3. **서비스 이용 신청(가장 많이 빠뜨리는 단계)** — 인증키만으로는 데이터가 열리지 않습니다. "서비스 이용" 목록에서 아래 두 개를 **각각 신청**합니다.
   - 주식 > **유가증권 일별매매정보** (엔드포인트 `sto/stk_bydd_trd`, 코스피)
   - 주식 > **코스닥 일별매매정보** (엔드포인트 `sto/ksq_bydd_trd`, 코스닥)
   신청 후 **승인 완료**가 떠야 호출이 됩니다. 승인 전에는 HTTP 401 · 403 이 나옵니다.
4. 호출 한도가 있습니다(키 · 서비스별 일일 호출 수). 현재 한도는 포털 안내를 확인하세요. 처음 전체 적재는 호출 수가 많으므로(아래 5절) 여러 날에 나눠 받아도 됩니다. 중단해도 월 파일 단위로 이어받습니다.

## 2. 인증키 저장 (둘 중 하나, 절대 커밋 금지)

코드는 `KRX_OPENAPI_KEY` 환경변수를 먼저 보고, 없으면 `.secret/krx_openapi_key` 파일을 읽습니다.

**방법 A — 환경변수(터미널 세션 동안만)**

```bash
export KRX_OPENAPI_KEY="여기에_발급받은_키"
```

**방법 B — 파일(권한 600)**

```bash
mkdir -p .secret
printf '%s' "여기에_발급받은_키" > .secret/krx_openapi_key
chmod 600 .secret/krx_openapi_key
```

- `.secret/` · `.env*` · `*.key` 는 `.gitignore` 에 이미 들어 있습니다. 그래도 `git status` 로 `.secret` 이 올라가지 않는지 확인하세요.
- 키가 `echo` · `set -x` · 로그 · 이슈 · 채팅에 노출됐다면 포털에서 **키를 재발급**하세요.
- 키 입력 후 쉘 히스토리에 남는 게 걱정되면 `read -s KRX_OPENAPI_KEY; export KRX_OPENAPI_KEY` 로 입력하세요.

## 3. 종목 마스터 · 휴장일 파일

### 종목 마스터(`.data/krx/stocks.csv`, `.data/krx/sector_map.csv`, `.data/db/ref/*.csv`)

저장소에 **KIND(한국거래소 기업공시채널) 공개 자료 수집본**이 이미 들어 있습니다(2026-11 기준). 처음 적재에는 그대로 쓰면 됩니다. 신규 상장 종목까지 반영하려면 직접 갱신합니다.

1. https://kind.krx.co.kr 의 "상장법인 목록"(시장별 코스피 · 코스닥 다운로드)과 "상장폐지 기업", "관리종목" 화면에서 엑셀/CSV 를 받습니다.
2. 열 형식을 기존 파일과 똑같이 맞춥니다(열 이름 · 순서 그대로).
   - `.data/krx/stocks.csv`: `이름,티커,코스피/코스닥,섹터,시가총액 구분,기타,시가총액_억원,기준일,KIND업종` (티커는 6자리 문자열)
   - `.data/db/ref/listing.csv`: `티커,이름,시장,상장일,상장폐지일,폐지사유,종목유형,유형판별근거,KIND업종,상태,출처,확인시각`
   - `.data/db/ref/admin.csv`: `티커,종목명,시장,지정일,해제일,사유,구분,출처,확인시각`
   - `.data/krx/sector_map.csv`: `KIND업종,시장,KRX지수업종,근거` (KIND업종 → 섹터 이름 매핑)
3. `stocks.csv` 에 없는 종목은 `listing.csv` 의 KIND업종을 `sector_map.csv` 로 매핑해 섹터를 채웁니다. 매핑이 없으면 섹터는 빈칸으로 남습니다(추정으로 채우지 않음).

> 현재 이 저장소에는 KIND 수집을 자동화하는 스크립트가 들어 있지 않습니다. 수동 갱신입니다. (TODO: 수집 스크립트 공개 여부는 별도 결정)

### 휴장일 달력(`research/strategy/krx_holidays.csv`)

주봉 마감 · 세션 계산에 씁니다. 열은 `date,reason,source,checked_at`. 현재 2025 ~ 2027 년이 들어 있고 2027 년은 공식 공지 전 공휴일 규정 기준입니다. 해마다 KRX 휴장일 공지(연말 휴장일 포함)가 나오면 행을 추가 · 정정합니다. 데이터에 실제로 거래가 없는 평일은 수집 시 `_nodata.csv` 에 자동 기록되지만, **미래 날짜**의 휴장 판단은 이 파일이 합니다.

## 4. 기간 설정 — `research/db/config.py`

```python
RAW_START = '2010-01-04'   # 원천 수집 시작일(KRX OpenAPI 최초일). 보통 그대로 둔다
RAW_END   = '2026-12-08'   # 수집할 마지막 거래일  ← 갱신할 때 수정
IND_START = '2024-01-01'   # ind_* 저장 시작(계산은 RAW_START 부터 하고 저장만 자름)
IND_END   = '2026-12-08'   # ind_* 저장 마지막 날  ← 갱신할 때 수정 (보통 RAW_END 와 같게)
```

- `RAW_END` / `IND_END` 는 **KRX 가 이미 게시한 마지막 거래일**로 맞춥니다(아래 "다음 영업일 게시 주의").
- `IND_START` 를 더 이르게 하면 저장 구간이 늘어납니다. 지표 계산은 항상 `RAW_START` 부터 한 이력 전체로 하므로 값은 달라지지 않습니다.

## 5. 실행 순서: `fetch_krx` → `fetch_etf` → `build`

```bash
# (키는 2절에서 설정)
.venv/bin/python research/db/fetch_krx.py --threads 2 --delay 0.5    # 1) 코스피 · 코스닥 전 종목 일별 시세 → .data/db/raw/krx_daily/
.venv/bin/python research/db/fetch_etf.py                            # 2) 지수 대용 ETF(069500 · 229200) → .data/db/raw/etf_daily/
.venv/bin/python research/db/build.py                                # 3) 수정주가 · 유니버스 · 지표 계산 → .data/db/krx_tech.duckdb
```

- `fetch_krx.py` 는 멱등입니다. 이미 받은 월 파일은 건너뛰고, 오류가 난 달만 다음 실행에서 다시 받습니다. 옵션: `--start YYYY-MM-DD` · `--end YYYY-MM-DD` · `--force`(재수집) · `--threads N` · `--delay 초`. 접속 차단(HTTP 403)이 계속되면 `--threads 1 --delay 1.0` 이상으로 천천히.
- 키가 없거나 서비스 신청이 승인되기 전이면 `krx key 없음` 또는 HTTP 401/403 오류가 납니다(2절 · 1절 3번).
- **ETF 단계(2번)**: 지수 대용 ETF 의 거래량은 원래 TradingView 채록 기준표(`research/db/ref/etf_tv_volume.csv`)를 우선 쓰는데 이 저장소에는 파일이 없습니다. 파일이 없으면 2 · 3번은 경고 1줄(`[경고] ETF TV 거래량 기준표 없음 ...`)을 내고 **Daum 거래량(2026-09-14 이후) · Yahoo 거래량(그 이전 · Daum 결측일)** 으로 대체해 그대로 진행합니다(`fetch_etf.py` 단계는 KRX 인증키가 필요 없고 측정 소요 약 3초입니다. `fetch_krx.py` 는 인증키가 필요합니다). 원천 파일 `vol_source` 열에 `daum` / `yahoo` 가 기록되고, 끝 줄의 `tv_ref 거래량 봉 0` 이 대체 경로라는 표시입니다. ETF 의 거래량 계열 열은 TradingView 와 다를 수 있고(측정치 · 영향 열은 이 문서 끝 [한계 · 알려진 TODO](#한계--알려진-todo) 절), 시장 국면용 R2 추세(`trend_l_dir` 등, 종가 · ATR 만 사용)는 영향이 없습니다. 기준표 파일이 **있는데 형식이 틀리면** 대체하지 않고 `SourceError` 로 멈춥니다.
- ETF 원천은 NAVER 최근 3,000 거래일 한도 때문에 처음 수집하면 069500 은 2014-09, 229200 은 2015-10(상장) 부터 들어갑니다(이전 날짜는 기존 원천 파일이 있을 때만 유지). `RAW_START`(2010-01-04) 보다 짧으므로 누적형 열(OBV · 앵커 VWAP 등)은 TradingView 와 다를 수 있습니다.
- 부분 빌드(시험용): `.venv/bin/python research/db/build.py --tickers 005930,035420 --out /tmp/x.duckdb` — 단, 원천이 `RAW_START` 부터 충분히 쌓여 있어야 합니다.

### 소요 시간

- 측정한 것: `fetch_krx.py` 4거래일(코스피 + 코스닥 8회 호출, `--threads 2 --delay 0.5`) = 약 14초 → **호출 1회당 약 1.8초**(네트워크 상태에 따라 다름).
- **추정(미측정)**: 2010-01-04 ~ 2026-12 전체는 평일 약 4,300일 × 2시장 ≈ 8,600회 호출 → 같은 속도로 **약 4시간 안팎**. 스레드를 늘리면 줄지만 접속 차단 위험이 올라갑니다. 일일 호출 한도에 걸리면 다음 날 이어서 받으세요.
- `build.py` 전체 빌드 소요 시간: **미측정**(종목 약 3천 개 × 이력 전체 계산, CPU 코어 수에 비례해 병렬).

## 6. 다음 영업일 게시 주의

KRX OpenAPI 는 **기준일 데이터를 다음 영업일에 게시**합니다(예: 12-08 데이터는 12-09 에 공개). 따라서:

- 당일 저녁에 오늘 날짜를 받으면 빈 응답이 옵니다(휴장일과 구분 안 됨 → `_nodata.csv` 에 휴장일로 잘못 기록되지 않게 주의).
- `RAW_END` 는 **데이터가 실제로 내려오는 마지막 날**까지만 잡습니다. 확인 방법:

```bash
.venv/bin/python research/db/fetch_krx.py --start 2026-12-09 --end 2026-12-09 --force   # 빈 응답이면 아직 미공시
```

빈 응답이었다면 `.data/db/raw/krx_daily/_nodata.csv` 에 그날이 "휴장"으로 남았을 수 있으니 다음에 받을 때 `--force` 로 다시 받으세요.

## 7. 일일 갱신 절차

매 영업일(다음 영업일 오전 ~ 낮 이후) 한 번:

1. `research/db/config.py` 의 `RAW_END` · `IND_END` 를 **직전 확정 거래일**로 올립니다.
2. 그 달 원천을 **월 전체 범위로 `--force` 재수집**합니다(월 파일은 부분 갱신이 안 되고, 월 파일이 이미 있으면 건너뛰기 때문입니다). 예: 새 날짜가 2026-12-09 면

   ```bash
   .venv/bin/python research/db/fetch_krx.py --force --start 2026-12-01 --end 2026-12-09 --threads 2 --delay 0.5
   ```

   (`--start` 는 그 달 1일, `--end` 는 새 마지막 날. 달이 바뀌었으면 새 달 1일부터.)
3. `.venv/bin/python research/db/fetch_etf.py`
4. (선택) 안전을 위해 DB 백업: `cp .data/db/krx_tech.duckdb .data/db/krx_tech.backup.duckdb`
5. `.venv/bin/python research/db/build.py` — DB 를 새로 만듭니다(멱등).
6. 확인: `.venv/bin/python -m pytest research/db/tests -q`, 그리고 마지막 날짜 · 행 수:

   ```bash
   .venv/bin/python - <<'PY'
   import duckdb
   con = duckdb.connect('.data/db/krx_tech.duckdb', read_only=True)
   print(con.sql("SELECT max(date) AS last_day, count(*) AS rows FROM ind_daily").fetchall())
   print(con.sql("SELECT max(date) AS last_week FROM ind_weekly").fetchall())
   PY
   ```

- 주봉(`ind_weekly`)은 **마감된 주**만 들어갑니다. 주 중에는 직전 주까지가 마지막 행입니다.
- 마지막 봉의 호가 단위가 바뀐 종목은 일부 열(`stoch_fast` · `stoch_mid` · `*_x_dir`)의 과거 값이 재빌드 때 미세하게 바뀔 수 있습니다(알려진 한계, [`research/db/README.md`](../research/db/README.md) 한계 절).

## 8. 문제 해결

| 증상 | 원인 · 해결 |
| --- | --- |
| `SourceError: krx key 없음` | `KRX_OPENAPI_KEY` 환경변수가 없고 `.secret/krx_openapi_key` 도 없음. 2절 참고. 같은 터미널에서 export 했는지 확인 |
| HTTP 401 | 인증키 오류, 또는 **서비스 이용 신청 미승인**(1절 3번) |
| HTTP 403 / `Access Denied` | 호출이 너무 잦아 접속 차단. 몇 분 쉬고 `--threads 1 --delay 1.0` 으로 재시도. 키가 문제면 재발급 |
| HTTP 429 | 호출 한도 초과. 시간을 두거나 다음 날 이어서 |
| 월 파일이 일부 날짜만 있음 | 월 파일을 일부 기간으로 만든 경우. 그 달 전체 범위로 `--force` 재수집(7절 2번) |
| 최신일이 비어 있음 | 6절. 다음 영업일에 게시됨 |
| `[경고] ETF TV 거래량 기준표 없음` | 정상(이 저장소 기본). ETF 거래량을 Daum · Yahoo 값으로 대체하고 계속 진행합니다(5절) |
| `SourceError: ETF TV 기준표 ...` (열 · 값 · 날짜 이상) | 기준표 파일을 직접 두었는데 형식이 틀림. 열 `ticker,tf,date,volume,source,captured` · `source=tradingview` 확인, 또는 파일을 치우면 대체 경로로 진행 |
| ETF 기준표를 추가하거나 제거한 뒤 일봉 · 주봉 출처가 섞임 | 일봉 덮어쓰기는 `fetch_etf.py`, 주봉은 `build.py` 단계에서 적용됨. `fetch_etf.py` → `build.py` 를 순서대로 다시 실행 |
| `build.py` 가 `IndexError` (universe) | 원천이 `RAW_START` 부터 충분히 쌓이지 않음. 전체 기간 수집을 끝낸 뒤 실행 |
| `pytest` 에서 Pine 출처 줄 오류 | `.pine` 파일을 고쳐 줄이 밀림. 줄 수를 유지하거나 열 사전 출처 줄 갱신([`research/db/README.md`](../research/db/README.md)) |
| `pytest` 에서 README 열 사전 불일치 | `.venv/bin/python research/db/schema.py --sync-readme` 와 `.venv/bin/python research/db/ind_num.py --sync-readme` |
| `ModuleNotFoundError` | 가상환경 밖의 python 으로 실행했거나 `pip install -r requirements.txt` 누락 |
| DB 파일이 잠김 | 다른 프로세스(노트북 등)가 열어 둠. 읽기 전용(`read_only=True`)으로 열거나 닫고 재실행 |

## 9. 지켜야 할 것

- 인증키 · `.secret/` · `.env` 를 커밋하지 않습니다. 커밋 전 `git status` · `git diff --staged` 로 확인.
- 수집한 KRX 원천(`.data/db/raw/`)과 완성 DB(`.data/db/*.duckdb`)는 공개 저장소에 올리지 않습니다(이미 `.gitignore`). KRX 데이터 이용 약관을 따르세요.
- Yahoo · Daum · NAVER 비공식 엔드포인트는 개인 연구용 저빈도 호출만 하세요.

## 한계 · 알려진 TODO

- **ETF 거래량 기준표 미동봉**: 지수 대용 ETF(069500 · 229200) 거래량은 TradingView 에서 채록한 기준표(`research/db/ref/etf_tv_volume.csv`)를 우선 쓰도록 만들어져 있습니다. 제3자 데이터라 이 저장소에 포함하지 않습니다. 파일이 없으면 `fetch_etf.py` · `build.py` 는 멈추지 않고 경고 1줄(`[경고] ETF TV 거래량 기준표 없음 ...`)을 낸 뒤 이미 받는 **Daum 거래량(2026-09-14 이후) · Yahoo 거래량(그 이전 · Daum 결측일)** 으로 대체합니다. 원천 파일의 `vol_source` 열에 `daum` / `yahoo` 로 남습니다(기준표를 쓴 날은 `tv_ref`). 가격(OHLC)은 기준표와 무관하게 같습니다. 그래서 ETF 의 **거래량과 거래량을 쓰는 열(VWAP · VWMA · OBV · VPT · VRVP · 레거시 `trend_*_pct/_bars/_state` 등)은 TradingView 차트와 다를 수 있습니다**. 측정(2026-12-09): 최근 60거래일 거래량 평균 절대 차이 069500 0.10% · 229200 0.16%(최대 2.4% · 6.4%), 그러나 기준표가 고쳐 쓰던 2020-10 이후 일부 일자(약 60일)는 평균 5~6%, 최대 69~80% 차이가 나고 2020-10 이전 주봉 거래량도 덮어쓰지 않습니다. 시장 국면에 쓰는 R2 추세(`trend_{s,m,l}_{ret,z,dir}`, `trend_l_dir` 포함)는 종가 · ATR 만 쓰므로 영향이 없습니다. 기준표를 직접 마련해 같은 위치에 두면 기존 동작(기준표 최우선)으로 돌아갑니다.
- 원천 수집 시작일이 2010-01-04 라서 처음 전체 적재는 시간이 오래 걸립니다(호출 수천 회, [적재 가이드](KRX_DB_LOAD_GUIDE.md)의 소요 시간 절).
- 휴장일 파일(`krx_holidays.csv`)은 2027 년까지만 들어 있습니다. 이후는 직접 추가해야 합니다.
- ETF 기준표를 추가하거나 제거하면 `fetch_etf.py` → `build.py` 를 순서대로 다시 실행해야 합니다(일봉 덮어쓰기는 fetch 단계, 주봉 덮어쓰기는 build 단계에서 적용되어 한쪽만 돌리면 출처가 섞입니다).
