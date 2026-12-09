"""봉 집계 (D31 주봉 · 월봉) — 데이터 모듈 (변경 2026-11-30: 엔진 지표화).

구 엔진의 `_period_key` · `aggregate`를 동작 그대로(본문 바이트 동일) 옮긴 것이다.
세션 달력은 sessions.SessionCal을 인자로 받는다.
  사용: from bars import aggregate;  w = aggregate(df[['o','h','l','c','v']], 'W', SessionCal(df.index))
사용처: research/db/prep.py weekly().
"""
import numpy as np, pandas as pd


# ================================================================ 주봉 판정 WK
def _period_key(d, rule):
    d = pd.Timestamp(d)
    if rule == 'W':
        y, w, _ = d.isocalendar()
        return int(y) * 100 + int(w)
    return d.year * 100 + d.month


def aggregate(df, rule, cal):
    """D31(I-21): 일봉 → 주봉 'W'(ISO 주 월~일) · 월봉 'M'(달력 월). 마감 봉만.
    o = 첫 세션 시가 · h = max · l = min · c = 마지막 세션 종가 · v = Σv(NaN = 0). 빈 주(월)는 봉 없음.
    마감: 마지막 묶음은 기준봉 t(= 마지막 일봉)의 다음 세션이 다른 주(월)일 때만 마감. 다음 세션 = cal.next_sessions(t, 1)[0]
    (마지막 봉 이후 = 평일 − 휴장일. 휴장일 미등재 연도는 평일로 세므로 '금요일이면 마감, 아니면 직전 주'와 같다 —
    attrs['cal_verified'] = False → 태그 WK-CAL-UNVERIFIED). 앞 묶음들은 다음 봉이 다른 주(월)라 항상 마감.
    반환 DataFrame[o, h, l, c, v, start, first, last, n] — index = 라벨(그 주 · 월 마지막 세션 날짜 = week_end),
    start = ISO 월요일(W) · 그 달 1일(M), first · last = 일봉 위치, n = 세션 수. 수정주가는 일봉 캐시 그대로 묶는다."""
    if rule not in ('W', 'M'):
        raise ValueError(f"rule must be 'W' or 'M': {rule!r}")
    idx = pd.DatetimeIndex(df.index)
    n = len(idx)
    cols = ['o', 'h', 'l', 'c', 'v', 'start', 'first', 'last', 'n']
    if n == 0:
        out = pd.DataFrame(columns=cols)
        out.attrs.update(cal_verified=True, open_dropped=False)
        return out
    if rule == 'W':
        iso = idx.isocalendar()
        key = iso['year'].to_numpy(int) * 100 + iso['week'].to_numpy(int)
    else:
        key = idx.year.to_numpy(int) * 100 + idx.month.to_numpy(int)
    brk = np.flatnonzero(np.diff(key) != 0)
    st = np.r_[0, brk + 1]; en = np.r_[brk, n - 1]
    nxt = cal.next_sessions(n - 1, 1)[0]
    verified = bool(cal.covered(nxt))
    dropped = _period_key(nxt, rule) == key[-1]                  # 마지막 묶음 미마감 → 제외
    if dropped:
        st, en = st[:-1], en[:-1]
    o, h, l, c = (df[k].to_numpy(float) for k in 'ohlc')
    v = np.nan_to_num(df['v'].to_numpy(float), nan=0.0)
    if len(st):
        hh = np.maximum.reduceat(h, st); ll = np.minimum.reduceat(l, st); vv = np.add.reduceat(v, st)
        hh, ll, vv = hh[:len(st)], ll[:len(st)], vv[:len(st)]
        if dropped:                                              # reduceat의 마지막 구간은 배열 끝까지 → 미마감 묶음 제외분 재계산
            j0, j1 = st[-1], en[-1] + 1
            hh[-1] = h[j0:j1].max(); ll[-1] = l[j0:j1].min(); vv[-1] = v[j0:j1].sum()
    else:
        hh = ll = vv = np.array([], float)
    lab = idx[en]
    start = [(d - pd.Timedelta(days=d.weekday())) if rule == 'W' else d.replace(day=1) for d in idx[st].normalize()]
    out = pd.DataFrame(dict(o=o[st], h=hh, l=ll, c=c[en], v=vv, start=start, first=st, last=en, n=en - st + 1), index=lab)
    out.attrs.update(cal_verified=verified, open_dropped=bool(dropped))
    return out
