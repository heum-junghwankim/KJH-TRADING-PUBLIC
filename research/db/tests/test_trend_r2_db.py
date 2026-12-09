"""추세 확인 R2 9열 DB화 (변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장, 엔진도 동기화 후 DB 저장").

- Pine 직역 참조(auto-vwap.pine R2 블록 2741~2748(구 2709~2716, 2026-12-10 지속 봉 시리즈 추가로 +32줄), trendOff = 0, bar_index = t)를 봉 단위 스칼라 루프로 옮겨 엔진(chart_num.trend_r2, numpy)과 비트 단위 대조
  (여러 시드 × N 20 · 50 · 100, ATR = Pine ta.atr(14) 스칼라 RMA 직역).
- 경계 z = ±0.25 정확히(포함) · 횡보 · 미준비(t < N · 종가 na · N봉 전 종가 na · ATR na) · 0 가드(N봉 전 종가 ≤ 0 · ATR ≤ 0).
- test_trend_r2.r2_cell(Pine 표시 직역)과 방향 · 준비 · 표시 % 일관성.
- compute · frame · 열 사전 · Pine 줄 대조 · build.py --ind-updcols 로 9열 표 끝 추가(78 → 87열, 기존 78열 해시 불변 · 재실행 불변 · drift 중단).
"""
import json
import math
import os
import types

import numpy as np
import pandas as pd
import pytest

import chart_num as CN
import common as CM
import dbschema as DS
import ind_num as IN
import test_trend_r2 as TR

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
PINE = os.path.join(REPO, 'pinescript', 'VWAP', 'auto-vwap.pine')
R2_9 = ['trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir']
LEGACY9 = ['trend_s_pct', 'trend_s_bars', 'trend_m_pct', 'trend_m_bars', 'trend_l_pct', 'trend_l_bars', 'trend_s_state', 'trend_m_state', 'trend_l_state']
LENS = (('trend_s', 20), ('trend_m', 50), ('trend_l', 100))
NEW7 = ['trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']   # 변경 2026-12-10: 열 사전에서 R2 9열 뒤(tests/test_trend_run_db.py)


@pytest.fixture(autouse=True)
def _cols_as_of_r2(request, monkeypatch):
    """test_updcols_* 는 'R2 9열 표 끝 추가(78 → 87열)' 시나리오 → 열 사전을 그 시점(trend_l_dir 까지)으로 고정.
    (구: 고정 없음 — 변경 2026-12-10 지속 봉 · 초장기 7열이 열 사전 끝에 붙으며 '추가 열 = 열 사전 맨 끝' 조건이 깨져 고정 추가, test_vrvp_touch 선례.)
    7열 추가 경로는 test_trend_run_db.py."""
    if request.node.name.startswith('test_updcols'):
        i = IN.names().index('trend_l_dir') + 1
        monkeypatch.setattr(IN, 'COLUMNS', IN.COLUMNS[:i])
    yield


def _isna(x):
    return x != x


def _eq(a, b):
    """비트 단위 같음(NaN 위치 포함)."""
    a = np.asarray(a, float); b = np.asarray(b, float)
    return a.shape == b.shape and np.array_equal(np.isnan(a), np.isnan(b)) and np.array_equal(a[~np.isnan(a)], b[~np.isnan(b)])


def _synth(n=400, seed=7, base=10000.0):
    rng = np.random.default_rng(seed)
    c = base * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2020-01-01', periods=n))


# ---------------------------------------------------------------- Pine 직역 참조 (봉 단위 스칼라)
def _ref_atr14(H, L, C):
    """644 ltAtrTable = ta.atr(14) = ta.rma(ta.tr(true), 14): 첫 값 = 첫 14개 TR 단순평균(엔진 SMA 시드 관례 np.mean), 그 뒤 α = 1/14 재귀. NaN 없는 입력 전용."""
    out = np.full(len(C), np.nan)
    rma = float('nan'); buf = []
    for t in range(len(C)):
        tr = H[t] - L[t] if t == 0 else max(H[t] - L[t], abs(H[t] - C[t - 1]), abs(L[t] - C[t - 1]))
        if _isna(rma):
            buf.append(tr)
            if len(buf) == 14:
                rma = np.mean(buf)
        else:
            rma = (1.0 / 14) * tr + (1 - 1.0 / 14) * rma
        out[t] = rma
    return out


def _ref_r2(C, A, n, tol=0.25):
    """2709~2716 직역(trendOff = 0): 봉마다 (ret %, z, dir) — 미준비는 NaN 셋."""
    N = len(C)
    ret = np.full(N, np.nan); z = np.full(N, np.nan); d = np.full(N, np.nan)
    for t in range(N):
        c0 = C[t]
        cn = C[t - n] if t - n >= 0 else float('nan')     # Pine: 히스토리 밖 참조 = na
        a = A[t]
        if t >= n and not _isna(c0) and not _isna(cn) and cn > 0 and not _isna(a) and a > 0:   # 2712
            r = c0 / cn - 1                                                                      # 2713
            zz = (c0 - cn) / (a * math.sqrt(n))                                                  # 2714
            up = zz >= tol                                                                       # 2715
            dn = (not up) and zz <= -tol                                                         # 2716
            ret[t] = r * 100.0
            z[t] = zz
            d[t] = 1.0 if up else -1.0 if dn else 0.0
    return ret, z, d


@pytest.mark.parametrize('seed', [1, 2, 3, 11, 42])
def test_engine_matches_pine_reference_bitwise(seed):
    df = _synth(n=420, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A_eng = CM.atr(h, l, c, 14)
    A_ref = _ref_atr14(h, l, c)
    # (구) assert np.allclose(A_eng, A_ref, equal_nan=True, rtol=1e-12, atol=0)
    assert _eq(A_eng, A_ref)
    R = CN.compute(df)
    for nm, n in LENS:
        got = CN.trend_r2(c, A_eng, n)
        # (구) ref = _ref_r2(c, A_eng, n)
        ref = _ref_r2(c, A_ref, n)
        for g, r_ in zip(got, ref):
            assert _eq(g, r_), (seed, n)
        # compute 의 9열 = trend_r2(c, common.atr 14) — atr14_pct 와 같은 ATR 배열
        assert _eq(R[nm + '_ret'], got[0]) and _eq(R[nm + '_z'], got[1]) and _eq(R[nm + '_dir'], got[2])
        assert np.isnan(R[nm + '_ret'][:n]).all() and np.isfinite(R[nm + '_ret'][n:]).all()
        assert set(np.unique(R[nm + '_dir'][n:])) <= {-1.0, 0.0, 1.0}
    with np.errstate(invalid='ignore'):
        assert _eq(R['atr14_pct'], np.where(c > 0, A_eng / c * 100.0, np.nan))


def test_integer_prices_many_flat():
    """정수 호가 · 횡보 많은 경로(z 가 작음) — 엔진 = 직역."""
    rng = np.random.default_rng(9)
    n = 400
    c = np.round(1000 + np.cumsum(rng.integers(-3, 4, n))).astype(float)
    h = c + rng.integers(0, 5, n); l = c - rng.integers(0, 5, n)
    A = CM.atr(h, l, c, 14)
    for _, N in LENS:
        for g, r_ in zip(CN.trend_r2(c, A, N), _ref_r2(c, A, N)):
            assert _eq(g, r_)
        d = CN.trend_r2(c, A, N)[2]
        assert (d == 0).any()


# ---------------------------------------------------------------- 경계 · 미준비 · 0 가드
def test_boundary_inclusive():
    # N = 100 → √100 = 10 정확, ATR = 1, 차이 ±2.5 → z = ±0.25 정확히 → 상승 · 하락(경계 포함)
    t = 150
    C = np.full(t + 1, 100.0); A = np.ones(t + 1)
    C[t] = 102.5
    ret, z, d = CN.trend_r2(C, A, 100)
    assert z[t] == 0.25 and d[t] == 1.0 and ret[t] == (102.5 / 100.0 - 1) * 100.0
    C[t] = 97.5
    ret, z, d = CN.trend_r2(C, A, 100)
    assert z[t] == -0.25 and d[t] == -1.0
    for c0 in (102.4999999, 97.5000001, 100.0, 101.0):
        C[t] = c0
        assert CN.trend_r2(C, A, 100)[2][t] == 0.0, c0
    # 횡보여도 ret 부호는 있음(방향 = z, 부호 = ret)
    C[t] = 101.0
    ret, _, d = CN.trend_r2(C, A, 100)
    assert d[t] == 0.0 and ret[t] > 0
    # tol 인자
    C[t] = 102.0                                                         # z = 0.2
    assert CN.trend_r2(C, A, 100, tol=0.25)[2][t] == 0.0
    assert CN.trend_r2(C, A, 100, tol=0.2)[2][t] == 1.0


def test_not_ready_and_zero_guards():
    for _, n in LENS:
        C = np.full(n + 5, 100.0); A = np.ones(n + 5)
        ret, z, d = CN.trend_r2(C, A, n)
        assert np.isnan(ret[:n]).all() and np.isnan(z[:n]).all() and np.isnan(d[:n]).all()   # bar_index < N
        assert d[n] == 0.0                                                                    # bar_index = N → 준비(경계)
        # 짧은 시리즈(봉 수 ≤ N) → 전부 NULL
        assert all(np.isnan(x).all() for x in CN.trend_r2(C[:n], A[:n], n))
    t = 60
    C = np.full(t + 1, 100.0); A = np.ones(t + 1)
    cases = []
    A2 = A.copy(); A2[t] = np.nan; cases.append((C, A2))            # ATR na
    A3 = A.copy(); A3[t] = 0.0; cases.append((C, A3))               # ATR ≤ 0 (0 나눗셈 가드)
    A4 = A.copy(); A4[t] = -1.0; cases.append((C, A4))
    C2 = C.copy(); C2[t] = np.nan; cases.append((C2, A))            # 종가 na
    C3 = C.copy(); C3[t - 20] = np.nan; cases.append((C3, A))       # N봉 전 종가 na
    C4 = C.copy(); C4[t - 20] = 0.0; cases.append((C4, A))          # N봉 전 종가 ≤ 0 (0 나눗셈 가드)
    C5 = C.copy(); C5[t - 20] = -5.0; cases.append((C5, A))
    for Cx, Ax in cases:
        with np.errstate(all='raise'):
            ret, z, d = CN.trend_r2(Cx, Ax, 20)
        assert np.isnan(ret[t]) and np.isnan(z[t]) and np.isnan(d[t])
        assert not np.isinf(ret).any() and not np.isinf(z).any()
        for g, r_ in zip((ret, z, d), _ref_r2(Cx, Ax, 20)):
            assert _eq(g, r_)


# ---------------------------------------------------------------- test_trend_r2.r2_cell(Pine 표시 직역)과 일관성
@pytest.mark.parametrize('seed', [4, 5])
def test_consistent_with_r2_cell(seed):
    df = _synth(n=300, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A = CM.atr(h, l, c, 14)
    bgmap = {TR.UP: 1.0, TR.DN: -1.0}
    for _, n in LENS:
        ret, z, d = CN.trend_r2(c, A, n)
        for t in range(len(c)):
            txt, bg, _ = TR.r2_cell(c, A, t, 0, n)
            if txt == '-':
                assert np.isnan(d[t]) and np.isnan(ret[t]) and np.isnan(z[t])
                continue
            assert d[t] == bgmap.get(bg, 0.0), (n, t)
            word = {1.0: '상승', -1.0: '하락', 0.0: '횡보'}[d[t]]
            assert txt.startswith(word + ' ')
            shown = float(txt.split(' ')[1].rstrip('%'))
            # 표시 % = math.round(비율 × 1000) / 10 — DB ret(%) 와 반올림 한 칸(0.05) 안
            assert abs(shown - ret[t]) <= 0.05 + 1e-9, (n, t, shown, ret[t])
            assert ret[t] == (c[t] / c[t - n] - 1) * 100.0


# ---------------------------------------------------------------- 열 사전 · frame · Pine 줄
def test_column_dictionary():
    names = IN.names()
    # (구) assert names[-9:] == R2_9 · names[-10] == 'vrvp200_touch' — 변경 2026-12-10: R2 9열 뒤에 지속 봉 · 초장기 7열이 붙음
    i = names.index('trend_s_ret')
    assert names[i:i + 9] == R2_9 and names[i + 9:] == NEW7
    assert names[i - 1] == 'vrvp200_touch'
    col = {n: (t, d, s) for n, t, d, s in IN.COLUMNS}
    for k in R2_9:
        assert col[k][0] == ('TINYINT' if k.endswith('_dir') else 'DOUBLE')
    for nm, _ in LENS:
        assert col[nm + '_ret'][2] == ('VWAP/auto-vwap.pine', 2745, 'float trR2Ret = trR2C0 / trR2CN - 1')
        assert col[nm + '_z'][2] == ('VWAP/auto-vwap.pine', 2746, 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))')
        assert col[nm + '_dir'][2] == ('VWAP/auto-vwap.pine', 2747, 'bool trR2Up = trR2Z >= ltFlatTol')
    note = '(레거시, 2026-12-09 이후 차트 표에는 R2가 덮어씀 — 이 열은 auto-vwap 1185~1293 VWMA 교차 계산값. 2026-12-09 정확도 실측에서 부적합 판정)'
    for k in LEGACY9:
        assert note in col[k][1], k
        assert IN.SRC_NOTE[k] == '화면 표시 ≠ DB 레거시 값'
    md = IN.dict_markdown()
    assert '`pinescript/VWAP/auto-vwap.pine:1990` (화면 표시 ≠ DB 레거시 값)' in md
    assert '`pinescript/VWAP/auto-vwap.pine:1216` (화면 표시 ≠ DB 레거시 값)' in md
    import build as BD
    assert BD.UPDCOLS_20261209_TRENDR2 == tuple(R2_9)


def test_pine_lines():
    # (2026-12-10 변경: R2 블록 앞에 지속 봉 전역 시리즈 32줄 추가 → R2 줄 +32(2704 → 2736, 2709~2716 → 2741~2748), N 삼항식 4행(200) 추가.
    #  DB 9열은 N 20 · 50 · 100 그대로(엔진 TREND_R2_LENS 불변 — 200 · 지속 봉 DB화는 이후 단계))
    p = open(PINE, encoding='utf-8').read().split('\n')
    L = lambda n: p[n - 1].strip()
    # (구) assert L(2704) == 'int trR2N = trR2K == 0 ? 20 : trR2K == 1 ? 50 : 100'
    assert L(2736) == 'int trR2N = trR2K == 0 ? 20 : trR2K == 1 ? 50 : trR2K == 2 ? 100 : 200   // (구: trR2K == 0 ? 20 : trR2K == 1 ? 50 : 100)'
    # (구) assert tuple(n for _, n in CN.TREND_R2_LENS) == (20, 50, 100) — 변경 2026-12-10: 초장기추세(200) DB 동기화로 N = 200 추가(trend_xl)
    assert tuple(n for _, n in CN.TREND_R2_LENS) == (20, 50, 100, 200)
    assert tuple(nm for nm, _ in CN.TREND_R2_LENS) == ('trend_s', 'trend_m', 'trend_l', 'trend_xl')
    assert L(2741) == 'float trR2C0 = close[trendOff]' and L(2742) == 'float trR2CN = close[trendOff + trR2N]'
    assert L(2743) == 'float trR2Atr = ltAtrTable[trendOff]' and p[643] == 'ltAtrTable = ta.atr(14)'
    assert L(2744) == 'if bar_index >= trendOff + trR2N and not na(trR2C0) and not na(trR2CN) and trR2CN > 0 and not na(trR2Atr) and trR2Atr > 0'
    assert L(2745) == 'float trR2Ret = trR2C0 / trR2CN - 1'
    assert L(2746) == 'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))'
    assert L(2747) == 'bool trR2Up = trR2Z >= ltFlatTol' and L(2748) == 'bool trR2Dn = not trR2Up and trR2Z <= -ltFlatTol'
    assert p[107].startswith('ltFlatTol = input.float(0.25,') and CN.TREND_R2_TOL == 0.25


def test_frame_window_and_legacy_untouched():
    df = _synth(n=420, seed=8)
    fr = IN.frame(df, 1.0, start=df.index[300]).set_index('date')
    full = IN.frame(df, 1.0).set_index('date').loc[fr.index]
    for k in R2_9:
        assert _eq(fr[k].to_numpy(float), full[k].to_numpy(float)), k
    # 레거시 9열 = 엔진 auto_vwap 원값 그대로(R2 추가로 바뀌지 않음)
    import auto_vwap as AV
    X = AV.compute(df[['o', 'h', 'l', 'c', 'v']], 1.0)
    R = CN.compute(df)
    for k, nm in (('st', 'trend_s'), ('mt', 'trend_m'), ('lt', 'trend_l')):
        assert _eq(R[nm + '_pct'], X[k]['move']) and _eq(R[nm + '_bars'], X[k]['bars'])
        assert _eq(R[nm + '_state'], CN.trend_state_code(X[k]))


# ---------------------------------------------------------------- build.py --ind-updcols R2 9열 (표 끝 추가)
def _frames():
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    e = _synth(n=500, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::5], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _pre_db(path, fr, without=()):
    """현행 본 DB 흉내(78열 = 열 사전 − R2 9열)."""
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
    a = dict(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols=','.join(R2_9), ind_dropcols='')
    a.update(kw)
    return types.SimpleNamespace(**a)


def test_updcols_r2_adds_nine_columns(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr, without=R2_9)
    con = duckdb.connect(path, read_only=True)
    keep = BD._ind_cols(con, 'ind_daily')
    assert len(keep) == 78 and set(LEGACY9) <= set(keep)
    h0 = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    a = _args(path, tmp_path)
    assert BD._precheck_updcols(a) == ([], R2_9)
    BD._load_updcols(a, fr, ['x'], 0, 0)
    assert os.path.exists(a.backup)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        cols = BD._ind_cols(con, t)
        assert cols == ['ticker', 'date'] + IN.names() and len(cols) == 87
        assert BD._old_hash(con, t, keep) == h0[t]                        # 기존 78열(레거시 추세 9열 포함) 불변
        got = con.execute(f'SELECT ticker, date, {", ".join(R2_9)} FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        for k in R2_9:
            assert _eq(got[k].to_numpy(float), exp[k].to_numpy(float)), (t, k)
        ty = dict(con.execute(f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '{t}'").fetchall())
        assert all(ty[k] == ('TINYINT' if k.endswith('_dir') else 'DOUBLE') for k in R2_9)
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert json.loads(meta['ind_updcols_added']) == R2_9 and json.loads(meta['ind_updcols_dropped']) == []
    assert 'R2 9열' in meta['ind_updcols_source']
    assert meta['ind_columns'] == str(len(IN.COLUMNS))
    # 재실행: 이미 있는 열 → 값 교체 경로(같은 값)
    a2 = _args(path, tmp_path, backup=str(tmp_path / 'bk2.duckdb'))
    assert BD._precheck_updcols(a2) == (R2_9, [])
    con = duckdb.connect(path, read_only=True)
    h1 = {t: BD._old_hash(con, t, keep + R2_9) for t in IN.TABLES}
    con.close()
    BD._load_updcols(a2, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._old_hash(con, t, keep) == h0[t]
        assert BD._old_hash(con, t, keep + R2_9) == h1[t]
    con.close()


def test_updcols_r2_drift_aborts_without_change(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr, without=R2_9)
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'trend_s_pct'] += 1.0                       # 레거시 보호 열 drift
    a = _args(path, tmp_path)
    BD._precheck_updcols(a)
    with pytest.raises(SystemExit):
        BD._load_updcols(a, bad, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert not set(R2_9) & set(BD._ind_cols(con, 'ind_daily'))
    con.close()
    assert not os.path.exists(a.backup)
