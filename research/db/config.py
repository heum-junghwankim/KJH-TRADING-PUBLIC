"""research/db 설정 한 곳 (경로 · 기간 · 문턱 · 파라미터). 하드코딩 금지 — 다른 모듈은 여기서만 읽는다.

환경변수 KJH_DB_ROOT 로 `.data/db` 위치를 바꿀 수 있다(서비스화 · 테스트용).
시크릿(KRX 키)은 여기 두지 않는다: research/strategy/sources.py 가 `.secret/krx_openapi_key` 를 직접 읽고 값은 어디에도 기록하지 않는다.
"""
import os
import sys

SCHEMA_VERSION = '1.0.0'

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
DB_ROOT = os.environ.get('KJH_DB_ROOT', os.path.join(REPO, '.data', 'db'))
RAW_DIR = os.path.join(DB_ROOT, 'raw')            # gitignore
REF_DIR = os.path.join(DB_ROOT, 'ref')            # 추적 가능 (공공 수집 상태 이력)
DB_PATH = os.path.join(DB_ROOT, 'krx_tech.duckdb')  # gitignore
ETF_TV_REF = os.path.join(REPO, 'research', 'db', 'ref', 'etf_tv_volume.csv')   # ETF TradingView 거래량 기준표(추적, 변경 2026-12-02)
KRX_RAW = os.path.join(RAW_DIR, 'krx_daily')      # 월별 Parquet, 연도 파티션
ETF_RAW = os.path.join(RAW_DIR, 'etf_daily')
STOCK_MASTER = os.path.join(REPO, '.data', 'krx', 'stocks.csv')
SECTOR_MAP = os.path.join(REPO, '.data', 'krx', 'sector_map.csv')
HOLIDAYS_CSV = os.path.join(REPO, 'research', 'strategy', 'krx_holidays.csv')

# ---- 기간 (지표 저장 기간 = FEAT_START~FEAT_END, 원천 = RAW_START~RAW_END)
# RAW_START 근거: 주봉 VWMA200 이 2024-01 에 유효하려면 200주(≈ 4년) 선행 봉 필요 → 2020-02 가 하한,
# 여기에 변동성 위치 Q(σ20 백분위 직전 120주) · '봉 지속' 카운터 수렴 여유 1년을 더해 지표 시작 연도 − 5년 = FEAT_START 연도 −5 의 1월 초로 한다
# (2024 시작 → 2019-01-02, 2023 확장 → 2018-01-02).
RAW_START = '2010-01-04'   # KRX OpenAPI 최초일(변경 2026-11-22 A안): 2023·2024 장기 지표 이력 수렴용
# (구) RAW_END = '2026-11-20'     # 2026 확장(변경 2026-11-22): 2026-10 말 신호의 결과 확인용 3주 여유
# (구) RAW_END = '2026-11-30'
# (구) RAW_END = '2026-12-07'     # 변경 2026-12-09: 일일 적재 — 직전 확정 거래일(12-08 은 KRX 미공시). 구 값 2026-11-30
RAW_END = '2026-12-08'     # 변경 2026-12-09: 일일 적재 2차 — 12-08 KRX 공시 확인(16시경), 12-09 는 응답 빈 값이라 제외. 구 값 2026-12-07 | 그 전 2026-11-30 | 변경 2026-12-01: 2026-11 월말까지 원천 확장(ind_* 11월 적재용). 구 값 2026-11-20
FEAT_START = '2023-01-02'   # 2023 확장(변경 2026-11-22: 연도별 순차 확장). 2024 는 그대로 유지
FEAT_END = '2026-10-30'          # 2026 확장: 10월까지(11월분은 결과 경로용 bars 만)
DAILY_BARS_END = RAW_END         # bars_daily 는 RAW_END 까지(결과 경로용)
# 지표 수치 표 ind_daily · ind_weekly 저장 구간(변경 2026-11-30: 지표 수치 DB 동기화 — 2024-01 ~ 2026-10). 계산은 RAW_START 부터(봉 수 카운터 · 추세 % 안정)
IND_START = '2024-01-01'
# (구) IND_END = FEAT_END   # = 2026-10-30
# (구) IND_END = '2026-11-30'
# (구) IND_END = '2026-12-07'   # 변경 2026-12-09: 일일 적재. 구 값 2026-11-30
IND_END = '2026-12-08'   # 변경 2026-12-09: 일일 적재 2차. 구 값 2026-12-07 | 그 전 2026-11-30 | 변경 2026-12-01: ind_* 저장 구간을 2026-11-30 까지(FEAT_END 와 분리 — FEAT_* 폐지 경로 의미는 불변, 구 값 2026-10-30)

# ---- 유니버스 / 문턱
LIQ_WINDOW = 20                  # 직전 20거래일 평균 거래대금
LIQ_FLOOR = 1e8                  # 지표 계산 대상 하한 1억원
LIQ_DEFAULT = 1e9            # 기본 문턱(10억) — 저장하지 않고 조회 조건으로 쓴다(trdval_avg20 열)

# ---- 지표 파라미터
MT_STOCK = 1.0                   # 원화 mintick (표시용 틱 반올림만 사용; 수정주가는 소수 → 반올림 표기 오차 가능)
OBV_DI_LEN = 20
OBV_ADX_LEN = 20
VOL_SMA_LEN = 20                 # Pine 원본(auto-vwap)에 거래량 SMA 없음 → 기본 20 (변경)
INDEX_ETFS = {'069500': ('KODEX 200', '코스피'), '229200': ('KODEX 코스닥150', '코스닥')}

# ---- 시가총액 구분 (.data/krx/README.md 와 동일)
CAP_BREAKS = {'코스피': (100, 300), '코스닥': (100, 400)}

# ---- 병렬
WORKERS = max(1, (os.cpu_count() or 4) - 2)
FETCH_THREADS = 6

for _p in (os.path.join(REPO, 'research', 'strategy'), os.path.join(REPO, 'research', 'indicators')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MIN_BARS = 30                    # 종목 이력이 이 봉 수 미만이면 그 봉의 지표 행을 만들지 않음(엔진 table_at 은 t−8 · t−19 인덱스를 씀)
SIG_PREROLL_START = '2022-11-15' # sig_* 테이블 시작(LAG 5봉 · 주봉 포함 여유)

LIQ_SESSIONS = 7                 # 정리매매 근사: 상장폐지일 직전 7거래일 (태그 LIQ-APPROX)
