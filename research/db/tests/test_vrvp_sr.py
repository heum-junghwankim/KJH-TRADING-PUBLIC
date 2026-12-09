"""지지·저항 임계가 = VRVP 기준 6열 (변경 2026-12-09: 이평선 기준 → VRVP 기준 전환) · ma 6열 삭제 · build.py --ind-dropcols 경로.

- Pine 직역 참조(auto-vwap.pine 2591~2644, srOff = 0)를 봉 단위 파이썬 루프로 옮겨 엔진(chart_num.vrvp_sr, numpy 벡터)과 비트 단위 대조.
- 손 검산(4행 예시) · 경계(고점 100 · 저점 0 · 퇴화 · 거래량 0 봉 · N 부족 NULL) · 일부 봉 계산(at) = 전 봉 계산.
- 열 사전 꼬리 · ma 6열 폐지 · dropcols(백업 · 보호 열 해시 · 열 순서 · 실패 시 원상) · updcols + dropcols 한 번 실행.
"""
import json
import math
import os
import types

import numpy as np
import pandas as pd
import pytest

import chart_num as CN
import dbschema as DS
import ind_num as IN

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
VRVP6 = ['vrvp50_pos', 'vrvp50_poc_pct', 'vrvp100_pos', 'vrvp100_poc_pct', 'vrvp200_pos', 'vrvp200_poc_pct']
MA6 = ['ma50_pct', 'ma50_bars', 'ma100_pct', 'ma100_bars', 'ma200_pct', 'ma200_bars']
TOUCH3 = ['vrvp50_touch', 'vrvp100_touch', 'vrvp200_touch']   # 변경 2026-12-09: VRVP 값 칸 배경 3열(열 사전에서 VRVP 6열 뒤) — tests/test_vrvp_touch.py


@pytest.fixture(autouse=True)
def _cols_as_of_vrvp6(request, monkeypatch):
    """test_updcols_* 는 'stoch_wave + VRVP 6열 추가 · ma 6열 삭제' 시나리오 → 열 사전을 그 시점(vrvp200_poc_pct 까지)으로 고정.
    (구: 고정 없음 — 변경 2026-12-09 VRVP 값 칸 배경 3열이 열 사전 끝에 붙으며 '추가 열 = 열 사전 맨 끝' 조건이 깨져 고정 추가.) 배경 3열 추가 경로는 test_vrvp_touch.py."""
    if request.node.name.startswith('test_updcols'):
        i = IN.names().index('vrvp200_poc_pct') + 1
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
def _ref_at(H, L, C, V, t, N, rows=80):
    """auto-vwap.pine 2591~2644 를 srOff = 0, bar_index = t 로 그대로 옮김. 반환 (pos 원값, poc % 원값) 또는 (nan, nan)."""
    nan = float('nan')
    isna = lambda x: x != x
    px = C[t]
    if not (t + 1 >= N and not isna(px)):                       # bar_index - srOff + 1 >= srVpN and not na(srVpPx)
        return nan, nan
    lo = hi = nan
    for i in range(0, N):                                       # for i = srOff to srOff + srVpN - 1 (오프셋 → 봉 t - i)
        v = V[t - i]
        if not isna(v) and v > 0 and not isna(H[t - i]) and not isna(L[t - i]):
            lo = L[t - i] if isna(lo) else min(lo, L[t - i])
            hi = H[t - i] if isna(hi) else max(hi, H[t - i])
    if isna(lo):
        return nan, nan
    if hi == lo:
        hi = lo + 1e-9
    step = (hi - lo) / rows
    tot = [0.0] * rows
    for i in range(N - 1, -1, -1):                              # for i = srOff + srVpN - 1 to srOff (오래된 봉부터)
        v, h, l = V[t - i], H[t - i], L[t - i]
        if not isna(v) and v > 0 and not isna(h) and not isna(l):
            if h == l:
                r = min(int((l - lo) / step), rows - 1)
                tot[r] = tot[r] + v
            else:
                r0 = min(rows - 1, max(0, int((l - lo) / step)))
                r1 = max(r0, min(rows - 1, int((h - lo) / step)))
                for r in range(r0, r1 + 1):
                    eLo = lo + r * step
                    eHi = lo + (r + 1) * step
                    ov = max(0.0, min(eHi, h) - max(eLo, l))
                    if ov > 0:
                        tot[r] = tot[r] + v * ov / (h - l)
    s = 0.0
    for x in tot:                                               # srVpTot.sum() — 행 순서 누적
        s = s + x
    if not s > 0:
        return nan, nan
    mx = max(tot)
    poc = tot.index(mx)                                         # indexof(max()) — 첫 칸(동률 = 낮은 행)
    poc_px = lo + (poc + 0.5) * step
    below = 0.0
    for r in range(rows):
        eLo = lo + r * step
        eHi = lo + (r + 1) * step
        if px >= eHi:
            below += tot[r]
        elif px > eLo:
            below += tot[r] * (px - eLo) / step
    return min(1.0, max(0.0, below / s)) * 100, (px / poc_px - 1) * 100


def _ref(H, L, C, V, N, ts):
    out = np.full((len(C), 2), np.nan)
    for t in ts:
        out[t] = _ref_at(H, L, C, V, t, N)
    return out[:, 0], out[:, 1]


def _eq(a, b):
    """NaN 위치 같고 나머지 비트 단위 같음."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    return np.array_equal(np.isnan(a), np.isnan(b)) and np.array_equal(a[~np.isnan(a)], b[~np.isnan(b)])


@pytest.mark.parametrize('seed', [1, 2, 3, 17])
def test_engine_matches_pine_literal_reference_random(seed):
    df = _synth(n=330, seed=seed)
    h, l, c, v = [df[k].to_numpy(float) for k in 'hlcv']
    rng = np.random.default_rng(seed + 100)
    v[rng.choice(330, 12, replace=False)] = 0.0                  # 거래량 0 봉(제외)
    v[rng.choice(330, 3, replace=False)] = np.nan                # 거래량 na 봉(제외)
    k = rng.choice(330, 8, replace=False)
    h[k] = l[k]                                                   # 고가 = 저가 봉(그 행 전량)
    c[k] = l[k]
    ts = sorted(set(range(0, 330, 7)) | {48, 49, 50, 98, 99, 199, 200, 329})
    for N in (50, 100, 200):
        pos, poc = CN.vrvp_sr(h, l, c, v, N)
        rp, rq = _ref(h, l, c, v, N, ts)
        assert _eq(pos[ts], rp[ts]) and _eq(poc[ts], rq[ts]), (seed, N)
        assert np.isnan(pos[:N - 1]).all() and np.isnan(poc[:N - 1]).all()          # 봉 수 < N → NULL
        assert np.isfinite(pos[N - 1:]).all()
        assert ((pos[N - 1:] >= 0) & (pos[N - 1:] <= 100)).all()


def test_engine_matches_reference_coarse_prices_poc_ties():
    """정수 호가 · 좁은 가격대(동률 POC가 자주 생기는 표본)에서도 비트 단위 같음 — 누적 순서 · 첫 칸 규칙 확인."""
    rng = np.random.default_rng(5)
    n = 260
    c = np.round(100 + np.cumsum(rng.integers(-1, 2, n))).astype(float)
    h = c + rng.integers(0, 2, n); l = c - rng.integers(0, 2, n)
    v = rng.choice([100.0, 200.0, 300.0], n)
    ts = list(range(49, n, 3))
    for N in (50, 100, 200):
        pos, poc = CN.vrvp_sr(h, l, c, v, N)
        rp, rq = _ref(h, l, c, v, N, ts)
        assert _eq(pos[ts], rp[ts]) and _eq(poc[ts], rq[ts]), N


def test_at_mask_equals_full_compute():
    df = _synth(n=420, seed=9)
    h, l, c, v = [df[k].to_numpy(float) for k in 'hlcv']
    at = np.zeros(420, bool); at[300:] = True; at[10] = True; at[120] = True
    for N in (50, 100, 200):
        fp, fq = CN.vrvp_sr(h, l, c, v, N)
        pp, pq = CN.vrvp_sr(h, l, c, v, N, at=at)
        assert _eq(pp[at], fp[at]) and _eq(pq[at], fq[at])
        assert np.isnan(pp[~at]).all()
    # 묶음 경계(VRVP_CHUNK) 를 넘는 길이도 같음
    big = _synth(n=1300, seed=4)
    h, l, c, v = [big[k].to_numpy(float) for k in 'hlcv']
    ts = [199, 1023 + 199, 1024 + 199, 1299]
    pos, poc = CN.vrvp_sr(h, l, c, v, 200)
    rp, rq = _ref(h, l, c, v, 200, ts)
    assert _eq(pos[ts], rp[ts]) and _eq(poc[ts], rq[ts])


# ---------------------------------------------------------------- 손 검산 · 경계
def test_hand_example_four_rows():
    """rows = 4, N = 3: 봉 (저 0 · 고 4 · 거래량 400) · (저 0 · 고 1 · 100) · (2 · 2 · 50, 고가 = 저가) — 구간 0~4, 행 높이 1.
    행 거래량: 행0 = 100 + 100 = 200 · 행1 = 100 · 행2 = 100 + 50 = 150 · 행3 = 100 → 총 550, POC = 행0(중앙 0.5).
    종가 2.5: 아래 = 200 + 100 + 150 × 0.5 = 375 → 375 / 550 × 100 = 68.18…%, POC 거리 = (2.5 / 0.5 − 1) × 100 = 400%."""
    h = np.array([4.0, 1.0, 2.0]); l = np.array([0.0, 0.0, 2.0]); v = np.array([400.0, 100.0, 50.0]); c = np.array([3.0, 1.0, 2.5])
    pos, poc = CN.vrvp_sr(h, l, c, v, 3, rows=4)
    assert np.isnan(pos[:2]).all()
    assert pos[2] == pytest.approx(375 / 550 * 100) and poc[2] == pytest.approx(400.0)
    rp, rq = _ref_at(h, l, c, v, 2, 3, rows=4)
    assert pos[2] == rp and poc[2] == rq


def test_boundaries_top_bottom_and_degenerate():
    n = 60
    h = np.full(n, 110.0); l = np.full(n, 90.0); v = np.full(n, 1000.0)
    c = np.full(n, 100.0); c[-1] = 110.0                         # 종가 = 최고 고가 → 100
    pos, _ = CN.vrvp_sr(h, l, c, v, 50)
    assert pos[-1] == 100.0
    c2 = c.copy(); c2[-1] = 90.0                                  # 종가 = 최저 저가 → 0
    assert CN.vrvp_sr(h, l, c2, v, 50)[0][-1] == 0.0
    c3 = c.copy(); c3[-1] = 100.0                                 # 균등 분포 · 중앙 → 50
    p3, q3 = CN.vrvp_sr(h, l, c3, v, 50)
    assert p3[-1] == pytest.approx(50.0)
    assert q3[-1] == _ref_at(h, l, c3, v, n - 1, 50)[1]          # 균등 분포 POC(부동소수 동률 처리 포함) = Pine 직역
    # 퇴화: 구간 전 봉 고가 = 저가 = 같은 가격 → 최고 = 최저 + 1e-9, 종가 = 그 가격이어도 0%
    hd = np.full(n, 50.0); ld = np.full(n, 50.0); cd = np.full(n, 50.0)
    pd_, qd = CN.vrvp_sr(hd, ld, cd, v, 50)
    assert pd_[-1] == 0.0 and np.isfinite(qd[-1])
    assert pd_[-1] == _ref_at(hd, ld, cd, v, n - 1, 50)[0] and qd[-1] == _ref_at(hd, ld, cd, v, n - 1, 50)[1]


def test_null_cases():
    n = 60
    h = np.full(n, 110.0); l = np.full(n, 90.0); c = np.full(n, 100.0)
    v0 = np.zeros(n)                                              # 구간 거래량 0 → NULL
    assert np.isnan(CN.vrvp_sr(h, l, c, v0, 50)[0]).all()
    v = np.full(n, 10.0); cn = c.copy(); cn[-1] = np.nan          # 종가 na → NULL
    p, q = CN.vrvp_sr(h, l, cn, v, 50)
    assert np.isnan(p[-1]) and np.isnan(q[-1]) and np.isfinite(p[-2])
    vz = v.copy(); vz[:] = 0.0; vz[-1] = 5.0                       # 구간에 유효 봉 1개 → 계산됨(그 봉만으로 프로파일)
    p, _ = CN.vrvp_sr(h, l, c, vz, 50)
    assert np.isfinite(p[-1]) and np.isnan(p[-2])
    assert np.isnan(CN.vrvp_sr(h[:40], l[:40], c[:40], v[:40], 50)[0]).all()   # 봉 수 < N


def test_compute_and_frame_have_vrvp_and_no_ma():
    df = _synth(n=420, seed=3)
    R = CN.compute(df)
    for k in VRVP6:
        assert k in R and len(R[k]) == 420
    assert not any(k in R for k in MA6)
    h, l, c, v = [df[k].to_numpy(float) for k in 'hlcv']
    for N in (50, 100, 200):
        p, q = CN.vrvp_sr(h, l, c, v, N)
        assert _eq(R[f'vrvp{N}_pos'], p) and _eq(R[f'vrvp{N}_poc_pct'], q)
    # frame(start) 은 저장 구간만 VRVP 계산 → 전 구간 계산 값과 같음
    fr = IN.frame(df, 1.0, start=df.index[300]).set_index('date')
    full = IN.frame(df, 1.0).set_index('date').loc[fr.index]
    for k in IN.names():
        assert _eq(fr[k].to_numpy(float), full[k].to_numpy(float)), k


# ---------------------------------------------------------------- 열 사전
def test_column_dictionary_tail_and_ma_removed():
    names = IN.names()
    # (구) assert names[-6:] == VRVP6 · names[-7] == 'stoch_wave' — 변경 2026-12-09: VRVP 6열 뒤에 배경 3열(_touch)이 붙음
    # (구) assert names[-9:] == VRVP6 + TOUCH3 · names[-10] == 'stoch_wave' — 변경 2026-12-09: 배경 3열 뒤에 추세 확인 R2 9열이 붙음
    i = names.index('vrvp50_pos')
    assert names[i:i + 9] == VRVP6 + TOUCH3
    assert names[i - 1] == 'stoch_wave'
    # (구) assert names[i + 9:] == [R2 9열] — 변경 2026-12-10: R2 9열 뒤에 지속 봉 · 초장기 7열이 붙음
    assert names[i + 9:] == ['trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir'] + ['trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']
    assert not set(MA6) & set(names)
    col = {n: (t, d, s) for n, t, d, s in IN.COLUMNS}
    for k in VRVP6:
        assert col[k][0] == 'DOUBLE'
    assert col['vrvp50_pos'][2] == ('VWAP/auto-vwap.pine', 2641, 'int srVpPos =')
    assert col['vrvp200_poc_pct'][2] == ('VWAP/auto-vwap.pine', 2642, 'float srVpDist =')
    # 폐지 원문 보존: ind_num.py 주석 · README 폐지 블록
    src = open(os.path.join(REPO, 'research', 'db', 'ind_num.py'), encoding='utf-8').read()
    readme = open(os.path.join(REPO, 'research', 'db', 'README.md'), encoding='utf-8').read()
    for k in MA6:
        assert f"('{k}'," in src and f'`{k}`' in readme


def test_pine_vrvp_block_constants():
    """엔진 상수 = Pine 기본값(vrvpRows 80 · 행 50/100/200 · 퇴화 1e-9 · 오래된 봉부터 누적)."""
    p = open(os.path.join(REPO, 'pinescript', 'VWAP', 'auto-vwap.pine'), encoding='utf-8').read().split('\n')
    assert 'input.int(80, "행 수 (Rows)"' in p[2316] and CN.VRVP_ROWS == 80
    assert 'srVpK == 0 ? 50 : srVpK == 1 ? 100 : 200' in p[2592] and CN.VRVP_LENS == (50, 100, 200)
    assert 'srVpHi := srVpLo + 1e-9' in p[2606] and CN.VRVP_FLAT_EPS == 1e-9
    assert 'for i = srOff + srVpN - 1 to srOff' in p[2610]
    assert 'srVpTot.indexof(srVpTot.max())' in p[2630]


# ---------------------------------------------------------------- build.py --ind-dropcols (단독) · --ind-updcols + --ind-dropcols (한 번)
def _frames():
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    e = _synth(n=500, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::5], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _pre_db(path, fr, without=(), with_ma=True):
    """2026-12-09 직전 본 DB 흉내: ma 6열이 원래 자리(volq_avg 뒤)에 있고, without 열은 없음."""
    import duckdb
    import build as BD
    con = duckdb.connect(path)
    con.execute('CREATE TABLE meta (key VARCHAR, value VARCHAR)')
    sp = DS.spec()
    rng = np.random.default_rng(0)
    for t in IN.TABLES:
        cols = []
        for n, ty in sp[t]:
            if n in without:
                continue
            cols.append((n, ty))
            if with_ma and n == 'volq_avg':
                cols += [(m, BD.DROPCOLS_20261209_TYPES[m]) for m in MA6]
        df = fr[t].copy()
        for m in MA6:
            df[m] = rng.normal(size=len(df)) if m.endswith('_pct') else rng.integers(0, 50, len(df)).astype(float)
        con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in cols)})")
        df = DS._conv(df, cols)
        sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                        (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in cols)
        con.register('_s', df)
        con.execute(f'INSERT INTO {t} SELECT {sel} FROM _s')
        con.unregister('_s')
    con.close()


def _cols_hash(path, cols=None):
    import duckdb
    import build as BD
    con = duckdb.connect(path, read_only=True)
    try:
        out = {}
        for t in IN.TABLES:
            cs = BD._ind_cols(con, t)
            k = [c for c in cs if c not in MA6] if cols is None else cols
            out[t] = (cs, BD._old_hash(con, t, k))
        return out, con.execute('SELECT * FROM meta ORDER BY key').fetchall()
    finally:
        con.close()


def _args(path, tmp_path, **kw):
    a = dict(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols='', ind_dropcols=','.join(MA6))
    a.update(kw)
    return types.SimpleNamespace(**a)


def test_dropcols_only_keeps_other_columns(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr)                                             # 이미 최신 열 전부 + ma 6열
    before, _ = _cols_hash(path)
    a = _args(path, tmp_path)
    assert BD._precheck_dropcols(a) == MA6
    BD._run_dropcols(a, 0, 0)
    after, meta = _cols_hash(path)
    for t in IN.TABLES:
        assert after[t][0] == ['ticker', 'date'] + IN.names()                # 최종 열 순서 = 열 사전
        assert after[t][1] == before[t][1]                                   # 남은 열 해시 불변
    m = dict(meta)
    assert json.loads(m['ind_dropcols']) == MA6 and m['ind_dropcols_backup'] == a.backup
    assert m['ind_columns'] == str(len(IN.COLUMNS))
    # 백업 = 작업 전 상태(ma 6열 포함)
    bk, _ = _cols_hash(a.backup)
    assert all(set(MA6) <= set(bk[t][0]) for t in IN.TABLES)
    # 재실행 차단(열 없음)
    with pytest.raises(SystemExit):
        BD._precheck_dropcols(_args(path, tmp_path, backup=str(tmp_path / 'bk2.duckdb')))


def test_dropcols_rejections(tmp_path):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr)
    with pytest.raises(SystemExit, match='--backup'):
        BD._precheck_dropcols(_args(path, tmp_path, backup=''))
    with pytest.raises(SystemExit, match='열 사전에 있는 열'):
        BD._precheck_dropcols(_args(path, tmp_path, ind_dropcols='bbw'))      # 살아 있는 열은 삭제 금지
    with pytest.raises(SystemExit, match='DB 에 없는 열'):
        BD._precheck_dropcols(_args(path, tmp_path, ind_dropcols='ma50_pct,nope'))
    # 삭제 후 열 순서가 열 사전과 다름(ma 일부만) → 중단
    with pytest.raises(SystemExit, match='열 사전과 다름'):
        BD._precheck_dropcols(_args(path, tmp_path, ind_dropcols='ma50_pct'))
    open(str(tmp_path / 'bk.duckdb'), 'w').close()
    with pytest.raises(SystemExit, match='이미 있는 파일'):
        BD._precheck_dropcols(_args(path, tmp_path))


def test_dropcols_exception_rolls_back(tmp_path, monkeypatch):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr)
    before = _cols_hash(path, cols=['ticker', 'date'])

    def boom():
        raise RuntimeError('트랜잭션 중 실패 모의')
    monkeypatch.setattr(BD, 'git_rev', boom)
    with pytest.raises(RuntimeError):
        BD._run_dropcols(_args(path, tmp_path), 0, 0)
    after = _cols_hash(path, cols=['ticker', 'date'])
    assert after == before and all(set(MA6) <= set(after[0][t][0]) for t in IN.TABLES)


def test_updcols_and_dropcols_in_one_run(tmp_path):
    """본 DB 적재 시나리오: stoch_wave · vrvp 6열 없음 + ma 6열 있음 → 한 번 실행(백업 1회 · 한 트랜잭션)으로 추가 7열 · 삭제 6열."""
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    add = ['stoch_wave'] + VRVP6
    _pre_db(path, fr, without=add)
    con = duckdb.connect(path, read_only=True)
    keep = [c for c in BD._ind_cols(con, 'ind_daily') if c not in MA6]
    h0 = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    a = _args(path, tmp_path, ind_updcols=','.join(add))
    assert BD._precheck_updcols(a) == ([], add)
    BD._load_updcols(a, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._ind_cols(con, t) == ['ticker', 'date'] + IN.names()
        assert BD._old_hash(con, t, keep) == h0[t]                        # 보호 열 불변
        got = con.execute(f'SELECT ticker, date, {", ".join(add)} FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        for k in add:
            assert _eq(got[k].to_numpy(float), exp[k].to_numpy(float)), (t, k)
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert json.loads(meta['ind_updcols_dropped']) == MA6 and json.loads(meta['ind_updcols_added']) == add
    assert json.loads(meta['ind_updcols_history'])[-1]['dropped'] == MA6
    bk, _ = _cols_hash(a.backup)
    assert all(set(MA6) <= set(bk[t][0]) and not set(add) & set(bk[t][0]) for t in IN.TABLES)   # 백업 = 작업 전


def test_updcols_with_dropcols_drift_aborts_without_change(tmp_path):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    add = ['stoch_wave'] + VRVP6
    _pre_db(path, fr, without=add)
    before = _cols_hash(path, cols=['ticker', 'date'])
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'bbw'] += 1.0
    a = _args(path, tmp_path, ind_updcols=','.join(add))
    BD._precheck_updcols(a)
    with pytest.raises(SystemExit):
        BD._load_updcols(a, bad, ['x'], 0, 0)
    assert _cols_hash(path, cols=['ticker', 'date']) == before and not os.path.exists(a.backup)


def test_cli_dropcols_requires_backup_and_exclusive(monkeypatch, tmp_path):
    import sys
    import build as BD
    monkeypatch.setattr(sys, 'argv', ['build.py', '--ind-dropcols', ','.join(MA6), '--ind-addcols', '--out', str(tmp_path / 'x.duckdb')])
    with pytest.raises(SystemExit, match='함께 쓸 수 없'):
        BD.main()
