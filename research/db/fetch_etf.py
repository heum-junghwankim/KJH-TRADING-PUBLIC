"""지수 대용 ETF(KODEX 200 · 코스닥150) 일봉 → raw/etf_daily/etf_<code>.parquet. 현재 출처 = Yahoo OHLC 원값 + 거래량 DAUM_FROM 이후 Daum / 그 이전 · 결측일 Yahoo
(열 vol_source · source · fb, 아래 2026-12-02 개정). (구) 출처 = NAVER(거래일) + Yahoo(OHLCV 원값) 합성 — 아래 2026-12-01 · 12-02 개정으로 대체됨.
(KRX OpenAPI ETF 미승인). 분할 반영 수정주가(Yahoo 기준). 멱등(덮어쓰기).
[개정 2026-12-01, 변경: DB 남은 문제 — 069500 추세 % · 봉 수 차이] NAVER fchart 는 ETF 과거 가격 · 거래량을 분배금 수정값으로 주므로
(069500 2014 년 가격이 Yahoo 원값의 0.79 배, 거래량 2.06 배) TradingView 차트 값과 달라 VWMA 교차 시점이 어긋났다. OHLCV 는 Yahoo 원값을 쓰고,
Yahoo 가 비어 있는 거래일(NAVER · 기존 행에는 있음)은 같은 날 NAVER 값에 직전 공통일 Yahoo/NAVER 비율을 곱해 채운다(source = naver_scaled).
(구) 출처 = NAVER(거래일 · 거래량) + Yahoo(OHLC) 합성(sources.merge) — 위 사유로 폐지, 기본 동작 아님.
[개정 2026-12-02, 변경: ETF 거래량 TradingView 정합] Yahoo · NAVER 거래량은 KRX+NXT 합산으로 보여(2026-09-14 이후 TradingView 보다 큼) 거래량 `v` 만
VOL_PRIORITY 순서로 교체한다: krx(KRX OpenAPI ETF — 키 미승인 401, 미구현 뼈대) → daum(비공식 API, adjusted=false, DAUM_FROM 이후) → yahoo.
OHLC 는 Yahoo 원값 그대로. 거래량 원천은 vol_source 열(daum / yahoo)에 기록. Daum 응답 실패 · 형식 이상은 SourceError(조용히 Yahoo 로 넘어가지 않음).
(구) v = Yahoo 원값(결측일 NAVER 비율 채움) — 위 사유로 DAUM_FROM 이후 폐지.
[개정 2026-12-02, 변경: 완전 해결 — TV 기준표 덮어쓰기] Yahoo 과거 거래량 결함(2020-10 이후 일부 일자 -10 ~ -80%, 2020-10 이전 주 대부분 과소)이 확인돼
research/db/ref/etf_tv_volume.csv(TradingView 거래량 채록, etf_ref.py)의 일봉 행을 최우선(vol_source = tv_ref)으로 쓴다. 주봉 행은 build.py ETF 경로(etf_ref.apply_weekly).
TV 값을 원천으로 쓰는 예외 — KRX OpenAPI ETF 승인 후 krx 값으로 교체 예정. (구) '소폭 차이로 추정' 문구는 README 에서 정정.
[개정 2026-12-09: 기준표 미동봉 대체] 기준표 파일이 없으면(공개 배포본 기본) 덮어쓰기를 건너뛰고 Daum(DAUM_FROM 이후) · Yahoo 거래량을 그대로 쓴다
(vol_source = daum / yahoo, 경고 1줄). 파일이 있으면 위 동작 그대로이고 형식 오류는 여전히 SourceError. OHLC 는 어느 경우든 같다."""
import os
import sys
import time

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import sources as S  # noqa: E402
import etf_ref as ER  # noqa: E402


def _scaled_fill(yv, ref):
    """yv(Yahoo 원값, NaN 가능)가 비는 날을 ref(NAVER · 기존 행, o h l c v)에 직전(없으면 직후) 공통일 비율을 곱해 채운다. 반환 (df, 채운 날 마스크)."""
    out = yv.copy(); miss = out[['o', 'h', 'l', 'c', 'v']].isna().any(axis=1)
    both = ~miss & ref[['c', 'v']].notna().all(axis=1)
    rc = (yv['c'] / ref['c']).where(both).ffill().bfill()
    rv = (yv['v'] / ref['v']).where(both).ffill().bfill()
    for k in 'ohlc':
        out.loc[miss, k] = (ref[k] * rc)[miss]
    out.loc[miss, 'v'] = (ref['v'] * rv)[miss]
    return out, miss


# (구) VOL_PRIORITY = ('daum', 'yahoo')
VOL_PRIORITY = ('tv_ref', 'daum', 'yahoo')   # 거래량 원천 우선순위(변경 2026-12-02: TV 기준표 최우선). KRX OpenAPI ETF 승인 후 ('krx', 'tv_ref', 'daum', 'yahoo') 로 바꾸면 된다(krx 를 맨 앞)
DAUM_FROM = '2026-09-14'           # Daum 거래량 적용 시작일(변경 2026-12-02: 최소 2026-09-14 이후). 이전은 Yahoo 유지.
                                   # 근거: TradingView 대조(229200 일봉 장기 · 주봉 3종, 069500 주봉 중기 · 장기)가 이 시작일에서 가장 잘 맞고(2025-04-14 · 2024-06-25 로
                                   # 앞당기면 오히려 어긋남: 229200 일봉 장기 -29.4%), 2026-09-14 이전 Yahoo 거래량은 TradingView 와 일치한다.
DAUM_LIMIT = 400                   # Daum 요청 봉 수(최근 거래일부터 거슬러) — DAUM_FROM 을 덮고 남는 값(제공 이력은 최근 400거래일 이상 확인)
DAUM_URL = 'https://finance.daum.net/api/charts/A{code}/days'


def krx_volume(code, start, end):
    """KRX OpenAPI ETF 일별 매매정보(etp/etf_bydd_trd)의 KRX 단독 거래량 Series(index = 날짜).
    TODO(KRX OpenAPI ETF 서비스 승인 후 구현): 현재 키로는 HTTP 401. 구현 시 basDd 일별 호출 · 월 단위 캐시 · ISU_CD == code 행의 ACC_TRDVOL 사용,
    VOL_PRIORITY 맨 앞에 'krx' 를 넣는다. 지금은 호출하지 않는다."""
    raise NotImplementedError('KRX OpenAPI ETF 미승인(HTTP 401)')


def daum_volume(code, tries=4, timeout=30):
    """Daum 금융 비수정(adjusted=false) 일봉 거래량 Series(index = 날짜, name='v'). 비공식 API.
    네트워크 · HTTP 오류는 재시도 후 SourceError, 응답 형식 이상(data 없음 · 열 누락 · 빈 목록 · 음수 · 날짜 중복)도 SourceError."""
    last = None
    r = None
    for k in range(tries):
        try:
            r = requests.get(DAUM_URL.format(code=code), params=dict(limit=DAUM_LIMIT, adjusted='false'), timeout=timeout,
                             headers={'User-Agent': 'Mozilla/5.0', 'Referer': f'https://finance.daum.net/quotes/A{code}'})
            if r.status_code == 200:
                break
            last = f'HTTP {r.status_code}'
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except requests.RequestException as e:
            last = type(e).__name__
            r = None
        time.sleep(1.5 * (2 ** k))
    if r is None or r.status_code != 200:     # 재시도 대상이 아닌 4xx 는 루프를 break 로 빠져나와 r 이 남으므로 여기서 막는다(본문이 정상 형식이어도 통과 금지)
        raise S.SourceError(f'daum {code} {last or "HTTP 오류"}')
    try:
        rows = r.json()['data']
        d = pd.DataFrame(rows)[['date', 'candleAccTradeVolume']]
        idx = pd.to_datetime(d['date'], format='%Y-%m-%d')
        v = pd.to_numeric(d['candleAccTradeVolume'], errors='raise').astype(float)
    except (ValueError, KeyError, TypeError) as e:
        raise S.SourceError(f'daum {code} 형식 이상 {type(e).__name__}') from e
    if len(d) == 0 or idx.duplicated().any() or (v < 0).any() or v.isna().any():
        raise S.SourceError(f'daum {code} 형식 이상(빈 목록 · 날짜 중복 · 음수 · NaN)')
    return pd.Series(v.to_numpy(), index=pd.DatetimeIndex(idx), name='v').sort_index()


DAUM_MISS_MAX = 0.05   # DAUM_FROM 이후 날짜 중 Daum 결측 비율 상한 — 초과 시 SourceError(부분 응답 · 이력 부족을 조용히 Yahoo 로 메우지 않음)
# TODO(장중 미확정 거래량): Daum 최신 행은 장중에는 미확정 누적 거래량이다. RAW_END 를 오늘로 늘릴 때는 KST 15:30 마감 확정 이후 수집 기준을 적용할 것
#   (현재 RAW_END 는 과거 확정일 2026-11-30 이라 해당 없음).


def apply_volume(d, dv, start=None, miss_max=DAUM_MISS_MAX):
    """d(index = 날짜, v = Yahoo/채움 거래량)에서 start 이후 날짜의 v 를 dv(Daum)로 교체. Daum 값이 없는 날은 d 값 유지. 반환 (df, vol_source Series).
    start 이후 날짜가 있을 때 커버리지 점검: dv 가 start 보다 늦게 시작 · d 의 마지막 날보다 일찍 끝남 · 결측 비율 > miss_max 이면 SourceError."""
    start = DAUM_FROM if start is None else start
    tail = d.index[d.index >= pd.Timestamp(start)]
    if len(tail):
        if not len(dv) or dv.index.min() > pd.Timestamp(start) or dv.index.max() < d.index.max():
            raise S.SourceError(f'daum 커버리지 부족: Daum {dv.index.min()} ~ {dv.index.max()} 가 {start} ~ {d.index.max().date()} 를 덮지 못함')
        miss = float((~tail.isin(dv.index)).sum()) / len(tail)
        if miss > miss_max:
            raise S.SourceError(f'daum 결측 비율 {miss:.1%} > {miss_max:.0%} ({start} 이후)')
    out = d.copy()
    src = pd.Series('yahoo', index=out.index)
    use = (out.index >= pd.Timestamp(start)) & out.index.isin(dv.index)
    out.loc[use, 'v'] = dv.reindex(out.index)[use]
    src[use] = 'daum'
    return out, src


FILL_MAX = 0.05   # naver_scaled 채움 비율 상한 — Yahoo 가 짧은 이력을 오류 없이 돌려주는 경우 차단


def fetch(start=C.RAW_START, end=C.RAW_END):
    os.makedirs(C.ETF_RAW, exist_ok=True)
    results = {}                              # 두 종목 계산을 모두 마친 뒤 일괄 기록(한 종목 실패 시 둘 다 기록 안 함)
    for code, (nm, mk) in C.INDEX_ETFS.items():
        fp = os.path.join(C.ETF_RAW, f'etf_{code}.parquet')
        nv = S.naver(code, 4800)
        yh, ls = S.yahoo(code, '코스피', start)
        ref = nv[['o', 'h', 'l', 'c', 'v']]
        if os.path.exists(fp):                 # NAVER 는 최근 3,000 행 한도 → 그 이전 날짜는 기존 파일 행으로 유지(날짜 · 대조용 값)
            old = pd.read_parquet(fp).set_index('date')[['o', 'h', 'l', 'c', 'v']]
            ref = pd.concat([old[~old.index.isin(nv.index)], ref]).sort_index()
        idx = ref.index[(ref.index >= pd.Timestamp(start)) & (ref.index <= pd.Timestamp(end))]
        yv = yh.reindex(idx)[['o', 'h', 'l', 'c', 'v']]
        d, miss = _scaled_fill(yv, ref.reindex(idx))
        d = d.dropna(subset=['o', 'h', 'l', 'c', 'v']).copy()
        ratio = float(miss.sum()) / max(len(idx), 1)
        if ratio > FILL_MAX:
            raise S.SourceError(f'{code} naver_scaled 채움 비율 {ratio:.1%} > {FILL_MAX:.0%} (Yahoo 이력 부족 의심)')
        d.index.name = 'date'
        if 'daum' in VOL_PRIORITY:
            d, vs = apply_volume(d, daum_volume(code))
        else:
            vs = pd.Series('yahoo', index=d.index)
        # (구) if 'tv_ref' in VOL_PRIORITY:               # TV 기준표 일봉 행이 최우선(없거나 형식 오류면 SourceError)
        # (구)     d, vs = ER.apply_daily(d, vs, ER.daily(ER.load_ref(), code))
        if 'tv_ref' in VOL_PRIORITY:               # TV 기준표 일봉 행이 최우선(형식 오류면 SourceError). 파일이 없으면 덮어쓰기 생략(Daum · Yahoo 유지, 경고 1줄)
            tv = ER.load_ref_optional()
            if tv is not None:
                d, vs = ER.apply_daily(d, vs, ER.daily(tv, code))
        d['vol_source'] = vs
        d = d.reset_index()
        d['ticker'] = code; d['fb'] = miss.reindex(d['date'].values).astype(int).to_numpy()
        d['source'] = d['fb'].map({0: 'yahoo', 1: 'naver_scaled'})
        results[code] = (nm, fp, d)
    for code, (nm, fp, d) in results.items():
        d.to_parquet(fp, index=False)
        print(code, nm, len(d), d['date'].min().date(), d['date'].max().date(), 'naver_scaled 봉', int(d['fb'].sum()), 'daum 거래량 봉', int((d['vol_source'] == 'daum').sum()),
              'tv_ref 거래량 봉', int((d['vol_source'] == 'tv_ref').sum()))


if __name__ == '__main__':
    fetch()
