"""VRVP 값 칸 배경 = S&R Power Channel 박스 터치 3열 (변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화).

- Pine 직역 참조(auto-vwap.pine 2645~2674 + srpAtr 2159~2161, srOff = 0, bar_index = t)를 봉 단위 스칼라 루프로 옮겨 엔진(chart_num.vrvp_touch · srp_atr, numpy)과 비트 단위 대조.
- 경계(박스 경계 = 고가 · 저가 정확히 같음) · 두 박스 동시 터치(가까운 쪽 · 동률 0) · na(종가 · 고가 · 저가 · 과거 봉) · 봉 수 부족(e = bar_index, 첫 봉 제외) · t < 2 NULL.
- VRVP 값(vrvp*_pos)과 독립 · 열 사전 꼬리 · Pine 줄 대조 · build.py --ind-updcols 로 3열 표 끝 추가(보호 열 해시 불변 · drift 중단).
"""
import json
import os
import types

import numpy as np
import pandas as pd
import pytest

import chart_num as CN
import dbschema as DS
import ind_num as IN

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
PINE = os.path.join(REPO, 'pinescript', 'VWAP', 'auto-vwap.pine')
TOUCH3 = ['vrvp50_touch', 'vrvp100_touch', 'vrvp200_touch']
R2_9 = ['trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir']   # 변경 2026-12-09: 추세 확인 R2 9열(열 사전에서 배경 3열 뒤) — tests/test_trend_r2_db.py


@pytest.fixture(autouse=True)
def _cols_as_of_touch(request, monkeypatch):
    """test_updcols_* 는 '배경 3열 표 끝 추가(75 → 78열)' 시나리오 → 열 사전을 그 시점(vrvp200_touch 까지)으로 고정.
    (구: 고정 없음 — 변경 2026-12-09 추세 확인 R2 9열이 열 사전 끝에 붙으며 '추가 열 = 열 사전 맨 끝' 조건이 깨져 고정 추가.) R2 9열 추가 경로는 test_trend_r2_db.py."""
    if request.node.name.startswith('test_updcols'):
        i = IN.names().index('vrvp200_touch') + 1
        monkeypatch.setattr(IN, 'COLUMNS', IN.COLUMNS[:i])
    yield


def _synth(n=400, seed=7, base=10000.0):
    rng = np.random.default_rng(seed)
    c = base * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2020-01-01', periods=n))


# ---------------------------------------------------------------- Pine 직역 참조 (봉 단위 스칼라 루프)
def _isna(x):
    return x != x


def _ref_atr(H, L, C):
    """2159~2161: srpAtrRaw = ta.atr(200) (= ta.rma(ta.tr(true), 200), 첫 값 = 첫 200개 TR 단순평균(엔진 SMA 시드 관례 np.mean), 그 뒤 α = 1/200 재귀),
    srpTrCum = ta.cum(ta.tr(true)), srpAtr = (na(srpAtrRaw) ? srpTrCum / (bar_index + 1) : srpAtrRaw) * 0.5. NaN 없는 입력 전용.
    시드는 엔진과 같은 np.mean 관례 — Pine ta.sma 합산 순서는 미확인, 엔진 관례 대조."""
    n = len(C)
    out = [float('nan')] * n
    cum = 0.0
    rma = float('nan')
    buf = []
    for t in range(n):
        tr = H[t] - L[t] if t == 0 or _isna(C[t - 1]) else max(H[t] - L[t], abs(H[t] - C[t - 1]), abs(L[t] - C[t - 1]))
        cum = cum + tr
        if _isna(rma):
            buf.append(tr)
            if len(buf) == 200:
                rma = np.mean(buf)
        else:
            rma = (1.0 / 200) * tr + (1 - 1.0 / 200) * rma
        raw = rma
        out[t] = (cum / (t + 1) if _isna(raw) else raw) * 0.5
    return np.array(out)


def _ref_at(H, L, C, A, t, set_len):
    """2646~2674 를 srOff = 0, bar_index = t 로 그대로. 반환 +1(green) / −1(red) / 0(gray, 블록 안) / nan(블록 밖 = 계산 불가, 차트 회색)."""
    e = min(set_len, t)                                                   # 2647 srVpE = math.min(len, bar_index)
    px, hi, lo, atr = C[t], H[t], L[t], A[t]                              # srVpPx = close[srOff] · srVpH = high[srOff] · srVpL = low[srOff]
    if not (e >= 2 and not _isna(atr) and not _isna(px) and not _isna(hi) and not _isna(lo)):   # 2652
        return float('nan')
    mx, mn = H[t], L[t]                                                   # 2654~2655 float srVpMx = high · srVpMn = low
    for i in range(1, e):                                                 # 2656 for i = 1 to srVpE - 1
        hh, ll = H[t - i], L[t - i]
        if hh > mx:                                                       # NaN 비교 = False (Pine na 비교 false)
            mx = hh
        if ll < mn:
            mn = ll
    in_res = (not _isna(mx)) and lo <= mx + atr and hi >= mx - atr       # 2665
    in_sup = (not _isna(mn)) and lo <= mn + atr and hi >= mn - atr       # 2666
    if in_res and in_sup:                                                 # 2667~2670
        dr, ds = abs(px - mx), abs(px - mn)
        return -1.0 if dr < ds else (1.0 if ds < dr else 0.0)
    if in_res:
        return -1.0
    if in_sup:
        return 1.0
    return 0.0


def _ref(H, L, C, A, set_len):
    return np.array([_ref_at(H, L, C, A, t, set_len) for t in range(len(C))])


def _eq(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return np.array_equal(np.isnan(a), np.isnan(b)) and np.array_equal(a[~np.isnan(a)], b[~np.isnan(b)])


# ---------------------------------------------------------------- 엔진 = Pine 직역
@pytest.mark.parametrize('seed', [1, 2, 3, 17, 42])
def test_srp_atr_matches_reference(seed):
    df = _synth(n=520, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    a = CN.srp_atr(h, l, c)
    assert _eq(a, _ref_atr(h, l, c))                                      # 워밍업(첫 199봉) · RMA 구간 모두 비트 단위
    assert np.isfinite(a).all()


@pytest.mark.parametrize('seed', [1, 2, 3, 17, 42])
def test_engine_matches_pine_literal_reference_random(seed):
    df = _synth(n=520, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A = _ref_atr(h, l, c)
    for L_ in (50, 100, 200):
        got = CN.vrvp_touch(h, l, c, L_)                                  # 엔진 자체 srpAtr
        ref = _ref(h, l, c, A, L_)
        assert _eq(got, ref), (seed, L_)
        assert np.isnan(got[:2]).all() and np.isfinite(got[2:]).all()      # t < 2 → NULL(e < 2)
        assert set(np.unique(got[2:])) <= {-1.0, 0.0, 1.0}
    # 세 코드가 모두 나오는 표본(검사 의미 확인)
    allv = np.concatenate([CN.vrvp_touch(h, l, c, L_)[2:] for L_ in (50, 100, 200)])
    assert {-1.0, 0.0, 1.0} <= set(np.unique(allv))


def test_engine_matches_reference_coarse_prices_ties_and_wide_atr():
    """정수 호가 · 좁은 가격대 + 넓은 ATR → 두 박스 동시 터치와 거리 동률(0)이 자주 생기는 표본."""
    rng = np.random.default_rng(5)
    n = 330
    c = np.round(100 + np.cumsum(rng.integers(-1, 2, n))).astype(float)
    h = c + rng.integers(0, 3, n); l = c - rng.integers(0, 3, n)
    for mult in (0.5, 3.0, 20.0):
        A = _ref_atr(h, l, c) / 0.5 * mult
        cnt = {}
        for L_ in (50, 100, 200):
            got = CN.vrvp_touch(h, l, c, L_, atr_half=A)
            assert _eq(got, _ref(h, l, c, A, L_)), (mult, L_)
            for k in (-1.0, 0.0, 1.0):
                cnt[k] = cnt.get(k, 0) + int((got == k).sum())
        if mult == 20.0:
            assert cnt[0.0] > 0                                           # 박스가 넓어 둘 다 터치 → 동률 0 표본 존재


def test_nan_inputs_match_reference():
    df = _synth(n=420, seed=9)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A = CN.srp_atr(h, l, c)                                               # NaN 넣기 전 ATR 고정(엔진 ATR 의 NaN 전파는 아래 별도)
    h2, l2, c2 = h.copy(), l.copy(), c.copy()
    h2[[30, 250, 300]] = np.nan; l2[[31, 251, 300]] = np.nan; c2[[60, 301]] = np.nan
    for L_ in (50, 100, 200):
        got = CN.vrvp_touch(h2, l2, c2, L_, atr_half=A)
        ref = _ref(h2, l2, c2, A, L_)
        assert _eq(got, ref), L_
        for t in (30, 31, 60, 250, 251, 300, 301):                        # 기준봉 종가 · 고가 · 저가 na → NULL
            assert np.isnan(got[t])
        assert np.isfinite(got[252]) and np.isfinite(got[302])           # 과거 봉 na 는 건너뜀(엄격 부등호) → 계산됨
    A2 = A.copy(); A2[100] = np.nan                                       # srpAtr na → NULL
    assert np.isnan(CN.vrvp_touch(h, l, c, 50, atr_half=A2)[100])


# ---------------------------------------------------------------- 손 검산 · 경계
def _flat_bars(n, hi, lo, cl):
    return np.full(n, float(hi)), np.full(n, float(lo)), np.full(n, float(cl))


def test_boundary_inclusive_and_codes():
    """창 최고 고가 110 · 최저 저가 90, srpAtr = 2 고정. 저항 박스 [108, 112] · 지지 박스 [88, 92]."""
    n = 60
    h, l, c = _flat_bars(n, 110, 90, 100)
    A = np.full(n, 2.0)
    t = n - 1

    def at(hi, lo, cl):
        h2, l2, c2 = h.copy(), l.copy(), c.copy()
        h2[t], l2[t], c2[t] = hi, lo, cl
        got = CN.vrvp_touch(h2, l2, c2, 50, atr_half=A)[t]
        assert got == _ref_at(h2, l2, c2, A, t, 50)
        return got
    # 기준봉이 창 안 다른 봉보다 낮게 머묾(창 최고 110 · 최저 90 유지): 고가 107.9 / 저가 92.1 → 두 박스 모두 미터치 → 0
    assert at(107.9, 92.1, 100) == 0.0
    assert at(108.0, 95.0, 100) == -1.0                                   # 고가 = 저항 박스 하단(경계 포함) → 빨강
    assert at(105.0, 92.0, 100) == 1.0                                    # 저가 = 지지 박스 상단(경계 포함) → 초록
    assert at(108.0, 92.0, 101) == -1.0                                   # 둘 다: |101 − 110| = 9 < |101 − 90| = 11 → 빨강
    assert at(108.0, 92.0, 99) == 1.0                                     # 둘 다: 지지 중심이 더 가까움 → 초록
    assert at(108.0, 92.0, 100) == 0.0                                    # 둘 다 · 거리 동률 → 회색 0
    # 기준봉이 창 최고 고가를 새로 만들면 저항 박스 중심 = 그 고가 → 저항 터치(박스가 현재 봉 포함)
    assert at(130.0, 125.0, 128) == -1.0
    assert at(95.0, 70.0, 75) == 1.0


def test_short_history_window_excludes_first_bar_and_t_lt_2_null():
    """봉 수 부족(t < 세트 길이): e = bar_index → 창 = 봉 1 .. t(첫 봉 제외). 첫 봉 고가 1000 은 박스에 안 들어간다."""
    n = 10
    h, l, c = _flat_bars(n, 110, 90, 100)
    h[0] = 1000.0
    A = np.full(n, 2.0)
    got = CN.vrvp_touch(h, l, c, 50, atr_half=A)
    assert np.isnan(got[0]) and np.isnan(got[1])                          # e = 0 · 1 < 2 → 계산 불가
    assert (got[2:] == _ref(h, l, c, A, 50)[2:]).all()
    # 첫 봉 제외 → 창 최고 110 · 기준봉 고가 110 → 저항 터치 & 지지 터치? 저가 90 = 최저 → 둘 다, 종가 100 동률 → 0
    assert (got[2:] == 0.0).all()                                         # 첫 봉(고가 1000)을 창에 넣는 구현이면 저항 미터치 → +1 이 나옴


def test_window_length_exact_at_set_len():
    """t = 세트 길이부터 창 = 최근 세트 길이 봉(t − L + 1 .. t). 창에서 막 빠진 봉의 고가는 박스에 안 들어간다."""
    n = 120
    h, l, c = _flat_bars(n, 110, 90, 100)
    h[49] = 200.0                                                         # t = 98 의 50봉 창(49..98)에는 있고, t = 99 의 창(50..99)에는 없음
    A = np.full(n, 2.0)
    got = CN.vrvp_touch(h, l, c, 50, atr_half=A)
    assert _eq(got, _ref(h, l, c, A, 50))
    assert got[98] == 1.0 and got[99] == 0.0                              # 98: 최고 200 → 저항 미터치 · 지지만 → +1 / 99: 최고 110 → 둘 다 동률 → 0


def test_independent_of_vrvp_value_null():
    """VRVP 값은 봉 수 < N 이면 NULL 이지만 박스 판정은 e = min(len, bar_index) ≥ 2 면 코드가 붙는다(Pine 표 표시와 같음 — 미결 R2 와 연결)."""
    df = _synth(n=420, seed=3)
    R = CN.compute(df)
    for N in (50, 100, 200):
        k = f'vrvp{N}_touch'
        assert k in R and len(R[k]) == 420
        assert np.isnan(R[f'vrvp{N}_pos'][N - 2]) and np.isfinite(R[k][N - 2])
        assert np.isnan(R[k][:2]).all() and np.isfinite(R[k][2:]).all()
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    for N in (50, 100, 200):
        assert _eq(R[f'vrvp{N}_touch'], CN.vrvp_touch(h, l, c, N))
    # frame(start) 저장 구간 값 = 전 구간 계산 값
    fr = IN.frame(df, 1.0, start=df.index[300]).set_index('date')
    full = IN.frame(df, 1.0).set_index('date').loc[fr.index]
    for k in TOUCH3:
        assert _eq(fr[k].to_numpy(float), full[k].to_numpy(float)), k


# ---------------------------------------------------------------- Pine 원문 · 열 사전
def test_pine_source_lines():
    """엔진이 직역한 Pine 줄(커밋 bf2c389 기준)이 그대로인지 — 바뀌면 엔진 재검토."""
    p = open(PINE, encoding='utf-8').read().split('\n')
    L = lambda n: p[n - 1]
    assert 'srpLen50 = input.int(50,' in L(2139) and 'srpLen100 = input.int(100,' in L(2141) and 'srpLen200 = input.int(200,' in L(2143)
    assert CN.SRP_TOUCH_LENS == {50: 50, 100: 100, 200: 200}
    assert L(2159) == 'srpAtrRaw = ta.atr(200)' and CN.SRP_ATR_LEN == 200
    assert L(2160) == 'srpTrCum = ta.cum(ta.tr(true))'
    assert L(2161) == 'srpAtr = (na(srpAtrRaw) ? srpTrCum / (bar_index + 1) : srpAtrRaw) * 0.5' and CN.SRP_ATR_MULT == 0.5
    assert 'int srVpE = math.min(srVpK == 0 ? srpLen50 : srVpK == 1 ? srpLen100 : srpLen200, bar_index)' in L(2647)
    assert 'float srVpH = high[srOff]' in L(2649) and 'float srVpL = low[srOff]' in L(2650)
    assert 'if srVpE >= 2 and not na(srpAtr) and not na(srVpPx) and not na(srVpH) and not na(srVpL)' in L(2652)
    assert 'float srVpMx = high' in L(2654) and 'float srVpMn = low' in L(2655) and 'for i = 1 to srVpE - 1' in L(2656)
    assert 'if hh > srVpMx' in L(2659) and 'if ll < srVpMn' in L(2661)
    assert 'bool srVpInRes = not na(srVpMx) and srVpL <= srVpMx + srpAtr and srVpH >= srVpMx - srpAtr' in L(2665)
    assert 'bool srVpInSup = not na(srVpMn) and srVpL <= srVpMn + srpAtr and srVpH >= srVpMn - srpAtr' in L(2666)
    assert 'srVpBg := srVpDR < srVpDS ? color.new(color.red, 0) : srVpDS < srVpDR ? color.new(color.green, 0) : color.new(color.gray, 40)' in L(2670)
    assert 'srVpBg := color.new(color.red, 0)' in L(2672) and 'srVpBg := color.new(color.green, 0)' in L(2674)
    assert 'float srVpPx = close[srOff]' in L(2595)


def test_column_dictionary_tail():
    names = IN.names()
    # (구) assert names[-3:] == TOUCH3 · names[-4] == 'vrvp200_poc_pct' — 변경 2026-12-09: 배경 3열 뒤에 추세 확인 R2 9열이 붙음
    # (구) assert names[-12:] == TOUCH3 + R2_9 · names[-13] == 'vrvp200_poc_pct' — 변경 2026-12-10: R2 9열 뒤에 지속 봉 · 초장기 7열이 붙음
    assert names[-19:] == TOUCH3 + R2_9 + ['trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']
    assert names[-20] == 'vrvp200_poc_pct'
    col = {n: (t, d, s) for n, t, d, s in IN.COLUMNS}
    for k in TOUCH3:
        assert col[k][0] == 'TINYINT'
        assert col[k][2] == ('VWAP/auto-vwap.pine', 2665, 'bool srVpInRes = not na(srVpMx) and srVpL <=')
    import build as BD
    assert BD.UPDCOLS_20261209_TOUCH == tuple(TOUCH3)


# ---------------------------------------------------------------- build.py --ind-updcols vrvp*_touch (표 끝 추가)
def _frames():
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    e = _synth(n=500, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::5], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _pre_db(path, fr, without=()):
    """현행 본 DB 흉내(75열 = 열 사전 − 배경 3열)."""
    import duckdb
    con = duckdb.connect(path)
    con.execute('CREATE TABLE meta (key VARCHAR, value VARCHAR)')
    sp = DS.spec()
    for t in IN.TABLES:
        cols = [(n, ty) for n, ty in sp[t] if n not in without]
        con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in cols)})")
        df = DS._conv(fr[t].copy(), cols)
        sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                        (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in cols)
        con.register('_s', df)
        con.execute(f'INSERT INTO {t} SELECT {sel} FROM _s')
        con.unregister('_s')
    con.close()


def _args(path, tmp_path, **kw):
    a = dict(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols=','.join(TOUCH3), ind_dropcols='')
    a.update(kw)
    return types.SimpleNamespace(**a)


def test_updcols_touch_adds_three_columns(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr, without=TOUCH3)
    con = duckdb.connect(path, read_only=True)
    keep = BD._ind_cols(con, 'ind_daily')
    assert len(keep) == 75
    h0 = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    a = _args(path, tmp_path)
    assert BD._precheck_updcols(a) == ([], TOUCH3)
    BD._load_updcols(a, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        cols = BD._ind_cols(con, t)
        assert cols == ['ticker', 'date'] + IN.names() and len(cols) == 78
        assert BD._old_hash(con, t, keep) == h0[t]                        # 기존 75열 불변
        got = con.execute(f'SELECT ticker, date, {", ".join(TOUCH3)} FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        for k in TOUCH3:
            assert _eq(got[k].to_numpy(float), exp[k].to_numpy(float)), (t, k)
        ty = dict(con.execute(f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '{t}'").fetchall())
        assert all(ty[k] == 'TINYINT' for k in TOUCH3)
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert json.loads(meta['ind_updcols_added']) == TOUCH3 and json.loads(meta['ind_updcols_dropped']) == []
    assert '배경색 DB화' in meta['ind_updcols_source']
    assert meta['ind_columns'] == str(len(IN.COLUMNS))
    # 재실행: 이미 있는 열 → 값 교체 경로(같은 값, 변경 0)
    a2 = _args(path, tmp_path, backup=str(tmp_path / 'bk2.duckdb'))
    assert BD._precheck_updcols(a2) == (TOUCH3, [])
    con = duckdb.connect(path, read_only=True)
    h1 = {t: BD._old_hash(con, t, keep + TOUCH3) for t in IN.TABLES}
    con.close()
    BD._load_updcols(a2, fr, ['x'], 0, 0)                                  # 실제 재실행(값 교체 경로)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._ind_cols(con, t) == ['ticker', 'date'] + IN.names()
        assert BD._old_hash(con, t, keep) == h0[t]                        # 기존 75열 불변
        assert BD._old_hash(con, t, keep + TOUCH3) == h1[t]               # 새 3열 포함 불변
    meta2 = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert json.loads(meta2['ind_updcols_added']) == [] and json.loads(meta2['ind_updcols_dropped']) == []
    assert meta2['ind_columns'] == str(len(IN.COLUMNS))


def test_updcols_touch_drift_aborts_without_change(tmp_path):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr, without=TOUCH3)
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'vrvp50_pos'] += 1.0                         # 보호 열 drift
    a = _args(path, tmp_path)
    BD._precheck_updcols(a)
    import duckdb
    with pytest.raises(SystemExit):
        BD._load_updcols(a, bad, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert not set(TOUCH3) & set(BD._ind_cols(con, 'ind_daily'))
    con.close()
    assert not os.path.exists(a.backup)
