"""원천 Parquet 로드 · 수정주가 · 주봉 집계.

수정주가 방법(기준가 방식, Yahoo 불필요 → 상폐 종목도 동일 적용):
  KRX 일별 시세의 기준가 base_t = 종가_t − 전일대비_t. 이벤트(액면분할·병합·무상/유상 권리락·감자·합병 등 기준가 조정)가 없으면
  base_t = 직전 거래 종가. base_t ≠ 직전 종가이면 그날 이벤트로 보고 계수 f_t = base_t / 직전 종가.
  t 이전 봉의 가격(o,h,l,c) × Π_{s>t} f_s, 거래량 ÷ Π_{s>t} f_s (거래대금 불변). 최신(미래) 가격이 기준 — 지표는 차트(수정주가)와 같은 스케일.
한계: ① 배당락(현금배당)은 KRX가 기준가를 조정하지 않으므로 미반영(TradingView 기본도 분할만 반영). ② 거래정지 중 기준가 변경이
  있는 경우 재개일에 한 번에 계수가 반영된다. ③ 호가 반올림으로 f 가 1에서 미세하게 벗어나는 이벤트 오탐은 |base − 직전 종가| < 0.5원이면 무시.
  ④ 배당락(KRX 기준가 조정분) · 권리락도 반영한다(엔진 일봉 캐시와 비교: 300종목 표본 종가 비율 상수성 평균 98.1%, 분할만 반영하면 94.4% → 전부 반영 채택).
  ⑤ |f−1| ≥ 0.1 이벤트는 p/q(p,q ≤ 10) 1% 이내이면 정확한 분할 비율로 스냅(예 카카오 5:1 f=0.2007 → 0.2).
"""
import glob
import os

import numpy as np
import pandas as pd

import config as C
import bars as E  # D31 주봉 집계(구 engine.aggregate → bars.aggregate 이동, 변경 2026-11-30: 엔진 지표화)
from sessions import SessionCal
from sources import krx_tick

RAW_COLS = ['date', 'ticker', 'name', 'mkt', 'sect_tp', 'o', 'h', 'l', 'c', 'cmp', 'vol', 'trdval', 'mktcap', 'shares', 'source']


def load_raw_krx(start=C.RAW_START, end=C.RAW_END):
    fps = sorted(glob.glob(os.path.join(C.KRX_RAW, 'year=*', '*.parquet')))
    df = pd.concat([pd.read_parquet(f) for f in fps], ignore_index=True)
    df = df[(df['date'] >= pd.Timestamp(start)) & (df['date'] <= pd.Timestamp(end))]
    df['ticker'] = df['ticker'].astype(str).str.zfill(6)
    return df.sort_values(['ticker', 'date']).reset_index(drop=True)


SNAP_TOL = 0.01      # 분할 비율 스냅 허용 오차(기준가 호가 반올림 오차 흡수)
SNAP_MIN_MOVE = 0.10  # |f − 1| 이 이 값 이상인 이벤트만 스냅(배당락 · 소규모 권리락은 그대로)


def snap_ratio(f):
    """f 가 p/q (p,q ≤ 10) 에 1% 이내면 그 비율로(액면분할 · 병합 · 무상증자의 정확한 비율, 예: 0.2007 → 0.2). 아니면 그대로."""
    if abs(f - 1) < SNAP_MIN_MOVE:
        return f
    best = None
    for q in range(1, 11):
        for p in range(1, 11):
            if p == q:
                continue
            r = p / q
            d = abs(f / r - 1)
            if d < SNAP_TOL and (best is None or d < best[0]):
                best = (d, r)
    return best[1] if best else f


def adjust(g):
    """g: 한 종목 원자료(date 오름차순, 거래정지 봉 o<=0 포함 가능). 반환 (bars DataFrame index=date, events DataFrame).
    bars 열: o h l c v (수정) · c_raw · adj_f(그 봉 이후 이벤트 누적 계수) · trdval · mktcap · source. 거래정지(o<=0) 봉은 제외."""
    b = g[(g['o'] > 0) & (g['c'] > 0) & g['h'].notna()].copy()
    if b.empty:
        return b.set_index('date'), pd.DataFrame(columns=['date', 'factor', 'factor_raw', 'snapped', 'base', 'prev_c'])
    c = b['c'].to_numpy(float)
    base = c - b['cmp'].to_numpy(float)
    prev = np.r_[np.nan, c[:-1]]
    ev = np.zeros(len(b), bool)
    ev[1:] = np.abs(base[1:] - prev[1:]) >= 0.5
    ev &= base > 0
    f_raw = np.where(ev, base / np.where(prev > 0, prev, np.nan), 1.0)
    f_raw = np.where(np.isnan(f_raw), 1.0, f_raw)
    f = np.array([snap_ratio(x) for x in f_raw])
    snapped = ~np.isclose(f, f_raw, rtol=0, atol=1e-12)
    # F_t = Π_{s>t} f_s
    F = np.r_[np.cumprod(f[::-1])[::-1][1:], 1.0]
    oo, hh, ll, cc = b['o'].to_numpy() * F, b['h'].to_numpy() * F, b['l'].to_numpy() * F, c * F
    # 이벤트 경계 정합(부동소수 동률 깨짐 수정): 이벤트일 i 의 전일 종가를 base_i × F_i(= 당일 종가와 같은 곱)로 둔다.
    # 이전 방식(c_{i-1}·f·F_i)은 base_i = c_{i-1}·f 가 부동소수로 2e-13 어긋나 '전일 종가 = 당일 종가' 동률이 깨져 OBV · ADX 방향이
    # 갈렸다. 이렇게 하면 이벤트일 수익률은 KRX 등락(c_i / base_i − 1)과 일치하고, 스냅 오차(0.3% 안팎)는 이벤트 직전 봉의 수익률로 옮겨간다
    # (그 봉은 c ≠ c_raw × adj_f 이고 h·l 이 넓어질 수 있음).
    ei = np.flatnonzero(ev)
    for i in ei[::-1]:
        val = cc[i] * (base[i] / c[i])                                    # = base_i × F_i (c_i = base_i 이면 당일 종가와 정확히 같은 값; 연속 이벤트면 이미 갱신된 cc[i] 기준)
        k = i - 1
        seg0 = int(ei[ei <= k].max()) if (ei <= k).any() else 0          # k 가 속한 구간(직전 이벤트일 ~ k)
        cc[k] = val
        while k > seg0 and c[k - 1] == c[k]:                              # 같은 구간에서 원종가가 같은 앞 봉도 같은 값(구간 안 동률 유지)
            k -= 1
            cc[k] = val
        hh[k:i] = np.maximum(hh[k:i], val); ll[k:i] = np.minimum(ll[k:i], val)
    out = pd.DataFrame(dict(o=oo, h=hh, l=ll, c=cc,
                            v=b['vol'].to_numpy(float) / F, c_raw=c, adj_f=F, trdval=b['trdval'].to_numpy(float),
                            mktcap=b['mktcap'].to_numpy(float), source=b['source'].to_numpy()), index=pd.DatetimeIndex(b['date']))
    out.index.name = 'date'
    events = pd.DataFrame(dict(date=b['date'].to_numpy()[ev], factor=f[ev], factor_raw=f_raw[ev], snapped=snapped[ev].astype(int),
                               base=base[ev], prev_c=prev[ev]))
    return out, events


def weekly(bars, daily_trdval=None):
    """일봉(수정) → D31 마감 주봉(bars.aggregate 재사용 — 구 engine.aggregate와 동일 본문). index = 그 주 마지막 세션. trdval = 주간 합."""
    cal = SessionCal(bars.index, C.HOLIDAYS_CSV)
    w = E.aggregate(bars[['o', 'h', 'l', 'c', 'v']], 'W', cal)
    if len(w):
        tv = bars['trdval'].to_numpy(float)
        w['trdval'] = [np.nansum(tv[a:b + 1]) for a, b in zip(w['first'], w['last'])]
        w['c_raw'] = bars['c_raw'].to_numpy()[w['last'].to_numpy()]
    return w


def tick_of(raw_close):
    return np.array([krx_tick(p) for p in raw_close], float)
