"""추세 확인 지속 봉 4열 · 초장기추세(200) R2 3열 DB화 (변경 2026-12-10: 추세 확인 블록 DB · 엔진 동기화).

- 지속 봉: Pine 직역 참조(auto-vwap.pine 2710~2729 — f_trR2Dir(n) 전역 시리즈 + var 카운터 trR2Run{N} := f_trR2Run(d, run, d[1]))를
  봉 단위 스칼라 루프로 옮겨 엔진(chart_num.trend_run · compute 의 trend_{s,m,l,xl}_run)과 비트 단위 대조(여러 시드 × N 20 · 50 · 100 · 200).
  DB 관례: Pine 카운터 0(미준비, 차트 '-') 봉 = NULL, 그 밖 = Pine 카운터 값(≥ 1).
- 초장기(200): trend_xl_ret · _z · _dir = test_trend_r2_db._ref_r2(N = 200, ATR = Pine ta.atr(14) 스칼라 RMA 직역) 비트 일치.
- 기존 열 불변: TREND_R2_LENS 를 2026-12-09 값(N 20 · 50 · 100)으로 되돌린 compute 와 기존 87열(ticker · date 제외 85열) 전부 비트 일치.
- test_trend_r2.r2_run · r2_cell(Pine 표시 직역 '… | N봉')과 일관성(trendOff = 0).
- 열 사전 · Pine 줄 · build.py --ind-updcols 로 7열 표 끝 추가(87 → 94열, 기존 87열 해시 불변 · 재실행 불변 · drift 중단).
한계: TradingView 차트 실측 대조가 아니다(Pine 컴파일 · 차트 적용 전, 차트 적용 후 대조 필요). 차트는 로드된 봉 수에서 카운터가 시작하므로
     장기간 같은 방향이 이어진 종목은 차트 값이 DB(원천 2010~ 계산)보다 작을 수 있다.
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
import ind_num as IN
import test_trend_r2 as TR
import test_trend_r2_db as TD

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
PINE = os.path.join(REPO, 'pinescript', 'VWAP', 'auto-vwap.pine')
LENS4 = (('trend_s', 20), ('trend_m', 50), ('trend_l', 100), ('trend_xl', 200))
XL3 = ['trend_xl_ret', 'trend_xl_z', 'trend_xl_dir']
RUN4 = ['trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']
NEW7 = XL3 + RUN4
R2_9 = TD.R2_9

_eq = TD._eq


def _isna(x):
    return x != x


# ---------------------------------------------------------------- Pine 직역 참조 (봉 단위 스칼라, 한 번 순회)
def _ref_pine_run(C, A, n, tol=0.25):
    """2710~2729 직역: 매 봉 d = f_trR2Dir(n)(2710~2716), trR2Run := f_trR2Run(d, trR2Run, d[1])(2717 · 2726~2729, var 초기 0).
    반환 (d, run) — d: +1 / 0 / −1 / nan, run: Pine 카운터 정수(미준비 0)."""
    N = len(C)
    d = np.full(N, np.nan); run = np.zeros(N, int)
    r = 0                                                                   # var int trR2Run{N} = 0
    for t in range(N):                                                      # bar_index = t
        cN = C[t - n] if t - n >= 0 else float('nan')                       # close[n] (히스토리 밖 na)
        a = A[t]
        dt = float('nan')
        if t >= n and not _isna(C[t]) and not _isna(cN) and cN > 0 and not _isna(a) and a > 0:   # 2713
            z = (C[t] - cN) / (a * math.sqrt(n))                            # 2714
            dt = 1.0 if z >= tol else -1.0 if z <= -tol else 0.0            # 2715
        prevD = d[t - 1] if t >= 1 else float('nan')                        # d[1]
        r = 0 if _isna(dt) else (r + 1 if (not _isna(prevD) and dt == prevD and r > 0) else 1)   # 2717
        d[t] = dt; run[t] = r
    return d, run


def _synth_trend(n=700, seed=7, base=10000.0):
    """추세 · 횡보가 섞인 경로(지속 봉이 길게 이어지는 구간 포함)."""
    rng = np.random.default_rng(seed)
    drift = np.repeat(rng.normal(0, 0.004, n // 50 + 1), 50)[:n]
    c = base * np.exp(np.cumsum(drift + rng.normal(0, 0.015, n)))
    o = c * (1 + rng.normal(0, 0.004, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2018-01-01', periods=n))


@pytest.mark.parametrize('seed', [1, 2, 3, 11, 42])
def test_run_matches_pine_counter_bitwise(seed):
    df = _synth_trend(n=700, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A_ref = TD._ref_atr14(h, l, c)
    assert _eq(CM.atr(h, l, c, 14), A_ref)
    R = CN.compute(df)
    for nm, n in LENS4:
        d_ref, run_ref = _ref_pine_run(c, A_ref, n)
        assert _eq(R[nm + '_dir'], d_ref), (seed, n)                         # f_trR2Dir = 표 방향(trend_*_dir) 비트 일치
        exp = np.where(run_ref == 0, np.nan, run_ref.astype(float))          # Pine 0 ↔ DB NULL
        assert _eq(R[nm + '_run'], exp), (seed, n)
        assert _eq(CN.trend_run(d_ref), exp)
        assert np.array_equal(np.isnan(R[nm + '_run']), np.isnan(R[nm + '_dir']))   # run NULL ⇔ dir NULL
        assert (run_ref[np.isnan(d_ref)] == 0).all() and (run_ref[~np.isnan(d_ref)] >= 1).all()
        v = R[nm + '_run'][~np.isnan(R[nm + '_run'])]
        assert (v == np.round(v)).all() and v.max() < 32767                  # SMALLINT 범위
    assert max(np.nanmax(R[k]) for k in RUN4) > 30                           # 긴 지속 구간이 실제로 검증됨


def test_xl_r2_matches_reference_bitwise():
    for seed in (4, 5, 6):
        df = _synth_trend(n=650, seed=seed)
        h, l, c = [df[k].to_numpy(float) for k in 'hlc']
        A_ref = TD._ref_atr14(h, l, c)
        R = CN.compute(df)
        ref = TD._ref_r2(c, A_ref, 200)
        for k, r_ in zip(XL3, ref):
            assert _eq(R[k], r_), (seed, k)
        assert np.isnan(R['trend_xl_ret'][:200]).all() and np.isfinite(R['trend_xl_ret'][200:]).all()
        assert set(np.unique(R['trend_xl_dir'][200:])) <= {-1.0, 0.0, 1.0}


def test_run_hand_cases():
    # 방향: na na +1 +1 0 0 0 −1 na +1 +1
    d = np.array([np.nan, np.nan, 1, 1, 0, 0, 0, -1, np.nan, 1, 1], float)
    exp = np.array([np.nan, np.nan, 1, 2, 1, 2, 3, 1, np.nan, 1, 2], float)
    assert _eq(CN.trend_run(d), exp)
    assert _eq(CN.trend_run(np.array([], float)), np.array([], float))
    assert _eq(CN.trend_run(np.full(5, np.nan)), np.full(5, np.nan))
    # test_trend_r2 의 손 계산 시나리오(r2_run)와 같음 — 평탄 · 상승 · na 끊김
    n = 20
    C = TR._flat(81); A = np.ones(81)
    C[40:46] = 200.0
    A2 = A.copy(); A2[50] = np.nan
    for Ax in (A, A2):
        d_ref, run_ref = _ref_pine_run(C, Ax, n)
        eng = CN.trend_run(CN.trend_r2(C, Ax, n)[2])
        for t in range(len(C)):
            r_ = TR.r2_run(C, Ax, t, 0, n)
            assert run_ref[t] == r_
            assert (np.isnan(eng[t]) and r_ == 0) or eng[t] == r_, t


@pytest.mark.parametrize('seed', [8, 9])
def test_consistent_with_r2_cell_run_text(seed):
    """차트 표 값 '… | N봉'(trendOff = 0)의 N = DB run, '-' = run NULL."""
    df = _synth_trend(n=460, seed=seed)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    A = CM.atr(h, l, c, 14)
    R = CN.compute(df)
    for nm, n in LENS4:
        for t in list(range(0, len(c), 7)) + [len(c) - 1]:
            txt, _, title = TR.r2_cell(c, A, t, 0, n)
            if txt == '-':
                assert np.isnan(R[nm + '_run'][t])
                continue
            assert txt.endswith(f' | {int(R[nm + "_run"][t])}봉'), (nm, t, txt)
        assert title.endswith(f'({n})')


# ---------------------------------------------------------------- 기존 열 불변
def test_existing_87_columns_unchanged(monkeypatch):
    df = _synth_trend(n=600, seed=12)
    new = CN.compute(df)
    old_cols = [k for k in IN.names() if k not in NEW7]
    assert len(old_cols) == 85                                                # 87열 − ticker · date
    monkeypatch.setattr(CN, 'TREND_R2_LENS', (('trend_s', 20), ('trend_m', 50), ('trend_l', 100)))   # 2026-12-09 값
    old = CN.compute(df)
    for k in old_cols:
        assert _eq(new[k], old[k]), k


# ---------------------------------------------------------------- 열 사전 · Pine 줄
def test_column_dictionary():
    names = IN.names()
    assert names[-7:] == NEW7 and names[-16:-7] == R2_9
    assert len(names) + 2 == 94
    col = {n: (t, d, s) for n, t, d, s in IN.COLUMNS}
    assert col['trend_xl_ret'][0] == 'DOUBLE' and col['trend_xl_z'][0] == 'DOUBLE' and col['trend_xl_dir'][0] == 'TINYINT'
    for k in RUN4:
        assert col[k][0] == 'SMALLINT'
        assert col[k][2] == ('VWAP/auto-vwap.pine', 2717, 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0')
        assert 'NULL' in col[k][1] and '별개' in col[k][1]
    assert col['trend_xl_ret'][2] == col['trend_l_ret'][2] and col['trend_xl_z'][2] == col['trend_l_z'][2] and col['trend_xl_dir'][2] == col['trend_l_dir'][2]
    assert not any(k.startswith('trend_x_') for k in names)                  # 교차 열 패턴(*_x_dir)과 겹치는 접두어 미사용
    import build as BD
    assert BD.UPDCOLS_20261210_TRENDRUN == tuple(NEW7)


def test_pine_run_lines():
    p = open(PINE, encoding='utf-8').read().split('\n')
    L = lambda n: p[n - 1].strip()
    assert L(2710) == 'f_trR2Dir(int n) =>'
    assert L(2713) == 'if bar_index >= n and not na(close) and not na(cN) and cN > 0 and not na(ltAtrTable) and ltAtrTable > 0'
    assert L(2714) == 'float z = (close - cN) / (ltAtrTable * math.sqrt(n))'
    assert L(2715) == 'd := z >= ltFlatTol ? 1.0 : z <= -ltFlatTol ? -1.0 : 0.0'
    assert L(2717) == 'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0 : (not na(prevD) and d == prevD and prevRun > 0 ? prevRun + 1 : 1)'
    for i, n in zip(range(2718, 2722), (20, 50, 100, 200)):
        assert L(i) == f'trR2D{n} = f_trR2Dir({n})'
    for i, n in zip(range(2722, 2726), (20, 50, 100, 200)):
        assert L(i) == f'var int trR2Run{n} = 0'
    for i, n in zip(range(2726, 2730), (20, 50, 100, 200)):
        assert L(i) == f'trR2Run{n} := f_trR2Run(trR2D{n}, trR2Run{n}, trR2D{n}[1])'
    assert L(2736).startswith('int trR2N = trR2K == 0 ? 20 : trR2K == 1 ? 50 : trR2K == 2 ? 100 : 200')


def test_frame_window_run_not_reset():
    """저장 구간을 잘라도 run 은 원천 첫 봉부터 센 값(구간 시작에서 1 로 끊기지 않음)."""
    df = _synth_trend(n=650, seed=13)
    fr = IN.frame(df, 1.0, start=df.index[400]).set_index('date')
    full = IN.frame(df, 1.0).set_index('date').loc[fr.index]
    for k in NEW7:
        assert _eq(fr[k].to_numpy(float), full[k].to_numpy(float)), k


# ---------------------------------------------------------------- build.py --ind-updcols 7열 (표 끝 추가)
def _frames():
    d = _synth_trend(n=600, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::3], 10.0).assign(ticker='000001')}
    e = _synth_trend(n=600, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::3], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _args(path, tmp_path, **kw):
    a = dict(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols=','.join(NEW7), ind_dropcols='')
    a.update(kw)
    return types.SimpleNamespace(**a)


def test_updcols_adds_seven_columns(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    TD._pre_db(path, fr, without=NEW7)
    con = duckdb.connect(path, read_only=True)
    keep = BD._ind_cols(con, 'ind_daily')
    assert len(keep) == 87 and set(R2_9) <= set(keep)
    h0 = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    a = _args(path, tmp_path)
    assert BD._precheck_updcols(a) == ([], NEW7)
    BD._load_updcols(a, fr, ['x'], 0, 0)
    assert os.path.exists(a.backup)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        cols = BD._ind_cols(con, t)
        assert cols == ['ticker', 'date'] + IN.names() and len(cols) == 94
        assert BD._old_hash(con, t, keep) == h0[t]                           # 기존 87열(R2 9열 포함) 불변
        got = con.execute(f'SELECT ticker, date, {", ".join(NEW7)} FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        for k in NEW7:
            assert _eq(got[k].to_numpy(float), exp[k].to_numpy(float)), (t, k)
        ty = dict(con.execute(f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '{t}'").fetchall())
        assert all(ty[k] == 'SMALLINT' for k in RUN4) and ty['trend_xl_dir'] == 'TINYINT' and ty['trend_xl_ret'] == 'DOUBLE'
        # run NULL ⇔ dir NULL (적재 후에도)
        for nm, _ in LENS4:
            bad = con.execute(f'SELECT COUNT(*) FROM {t} WHERE ({nm}_run IS NULL) <> ({nm}_dir IS NULL) OR {nm}_run < 1').fetchone()[0]
            assert bad == 0, (t, nm)
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert json.loads(meta['ind_updcols_added']) == NEW7 and json.loads(meta['ind_updcols_dropped']) == []
    assert '지속 봉' in meta['ind_updcols_source']
    assert meta['ind_columns'] == str(len(IN.COLUMNS))
    # 재실행: 이미 있는 열 → 값 교체 경로(같은 값)
    a2 = _args(path, tmp_path, backup=str(tmp_path / 'bk2.duckdb'))
    assert BD._precheck_updcols(a2) == (NEW7, [])
    con = duckdb.connect(path, read_only=True)
    h1 = {t: BD._old_hash(con, t, keep + NEW7) for t in IN.TABLES}
    con.close()
    BD._load_updcols(a2, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._old_hash(con, t, keep) == h0[t]
        assert BD._old_hash(con, t, keep + NEW7) == h1[t]
    con.close()


def test_updcols_drift_aborts_without_change(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    TD._pre_db(path, fr, without=NEW7)
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[450, 'trend_l_z'] += 1.0                             # 기존 R2 보호 열 drift
    a = _args(path, tmp_path)
    BD._precheck_updcols(a)
    with pytest.raises(SystemExit):
        BD._load_updcols(a, bad, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert not set(NEW7) & set(BD._ind_cols(con, 'ind_daily'))
    con.close()
    assert not os.path.exists(a.backup)
