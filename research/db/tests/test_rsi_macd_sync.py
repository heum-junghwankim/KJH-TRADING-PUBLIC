"""RSI 골드/데드 의미 교체 · MACD 6열 추가 (변경 2026-12-04: RSI · MACD DB 동기화) — 손계산 픽스처 · 경계 실제값 · NULL ·
MACD 값 · 히스토그램 색 래치 · 골드/데드 · Pine 줄 참조 · build.py --ind-updcols 경로."""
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
MACD6 = ['macd', 'macd_signal', 'macd_hist', 'macd_hist_color', 'macd_gold_pct', 'macd_dead_pct']
# (구) LATER = ['stoch_wave']
LATER = ['stoch_wave',   # 2026-12-04 이후 열 사전 끝에 붙은 열(변경 2026-12-09: TS 배경 stoch_wave) — 2026-12-04 updcols 시나리오 당시에는 없던 열
         'vrvp50_pos', 'vrvp50_poc_pct', 'vrvp100_pos', 'vrvp100_poc_pct', 'vrvp200_pos', 'vrvp200_poc_pct',   # 변경 2026-12-09: 지지·저항 임계가 VRVP 6열
         'vrvp50_touch', 'vrvp100_touch', 'vrvp200_touch',   # 변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화(VRVP 값 칸 배경 3열)
         # (구) 위 줄 끝 ']' — 변경 2026-12-09: 레거시 · 뉴 추세 모두 저장(추세 확인 R2 9열, tests/test_trend_r2_db.py)
         # (구) 위 줄 끝 ']' — 변경 2026-12-10: 추세 확인 지속 봉 · 초장기추세(200) 7열(tests/test_trend_run_db.py)
         'trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir',
         'trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']


@pytest.fixture(autouse=True)
def _cols_as_of_20261204(request, monkeypatch):
    """test_updcols_* 는 2026-12-04 본 DB 시나리오(MACD 6열 추가)를 흉내 낸다 → 열 사전을 그 시점(macd_dead_pct 까지)으로 고정.
    (구: 고정 없음 — 2026-12-09 stoch_wave 가 열 사전 끝에 붙으며 '추가 열 = 열 사전 맨 끝' 조건이 깨져 고정 추가.) stoch_wave 추가 경로는 test_stoch_wave.py."""
    if request.node.name.startswith('test_updcols'):
        i = IN.names().index('macd_dead_pct') + 1
        monkeypatch.setattr(IN, 'COLUMNS', IN.COLUMNS[:i])
    yield


def _flat(c):
    """고가 = 저가 = 종가 = 시가 봉(가상 봉 hlc3 = (c + 2c')/3 로 단순해진다)."""
    c = np.asarray(c, float)
    return c.copy(), c.copy(), c.copy(), c.copy()


def _synth(n=400, seed=7):
    rng = np.random.default_rng(seed)
    c = 10000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2020-01-01', periods=n))


def _rsi_root_check(o, h, l, c, pct, **kw):
    """해 c' 로 마지막 봉을 (o, max(h,c'), min(l,c'), c') 로 바꿔 전체 재계산하면 RSI = Signal."""
    t = len(c) - 1
    cp = c[t] * (1 + pct / 100)
    h2, l2, c2 = h.copy(), l.copy(), c.copy()
    h2[t] = max(h[t], cp); l2[t] = min(l[t], cp); c2[t] = cp
    r2, s2, _, _ = CN.rsi_gold_dead(o, h2, l2, c2, **kw)
    return abs(r2[t] - s2[t])


# ---------------------------------------------------------------- RSI 새 의미 · 경계 실제값 · NULL
def test_rsi_new_semantics_gold_is_down_when_rsi_above_signal():
    """오래 오른 뒤 급락 3봉 → RSI < Signal(데드 행) → dead_pct ≥ 0, gold_pct NULL. 반대로 하락 뒤 급등 → RSI > Signal → gold_pct ≤ 0."""
    o, h, l, c = _flat(list(100 * 1.02 ** np.arange(60)) + [100 * 1.02 ** 59 * 0.6 ** k for k in (1, 2, 3)])
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert r[-1] < s[-1] and np.isnan(g[-1]) and d[-1] >= 0
    base = 1000 * 0.98 ** 59
    o, h, l, c = _flat(list(1000 * 0.98 ** np.arange(60)) + [base * 1.6 ** k for k in range(1, 9)])
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert r[-1] > s[-1] and np.isnan(d[-1]) and g[-1] <= 0


def test_rsi_up_actual_value_beyond_chart_bound():
    """상승 해가 +100% 를 넘는 경우: 차트는 '+99.9% 이상'(구 DB 는 [c, 2c] 밖이라 NULL) — DB 는 실제 값(여기 +1,589.9%) 저장."""
    o, h, l, c = _flat(list(100 * 1.02 ** np.arange(60)) + [100 * 1.02 ** 59 * 0.6 ** k for k in (1, 2, 3)])
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert d[-1] > 99.9 and d[-1] == pytest.approx(1589.9033, abs=1e-3)
    assert _rsi_root_check(o, h, l, c, d[-1]) < 1e-8
    _, _, _, d_old = CN.rsi_gold_dead(o, h, l, c, iters=40, dn_lo=0.5, up_hi=2.0)   # (구) 범위 → 해 없음
    assert np.isnan(d_old[-1])


def test_rsi_down_actual_value_beyond_old_range():
    """하락 해가 −50% 아래(구 범위 [0.5c, c] 밖)인 경우: DB 는 [0.001c, c] 에서 찾은 실제 값(−87.7%) 저장."""
    base = 1000 * 0.98 ** 59
    o, h, l, c = _flat(list(1000 * 0.98 ** np.arange(60)) + [base * 1.6 ** k for k in range(1, 9)])
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert -99.9 <= g[-1] < -50 and g[-1] == pytest.approx(-87.698, abs=1e-3)
    assert _rsi_root_check(o, h, l, c, g[-1]) < 1e-8
    g_old = CN.rsi_gold_dead(o, h, l, c, iters=40, dn_lo=0.5, up_hi=2.0)[2]
    assert np.isnan(g_old[-1])


def test_rsi_null_cases():
    """NULL: ① [0.001c, c] 안에 해 없음(급등 직후 RSI 가 0.1% 가격에서도 Signal 위) ② Signal 길이 1(B = 1) ③ RSI == Signal ④ 미준비."""
    base = 1000 * 0.98 ** 59
    o, h, l, c = _flat(list(1000 * 0.98 ** np.arange(60)) + [base * 1.6 ** k for k in range(1, 3)])
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert r[-1] > s[-1] and np.isnan(g[-1]) and np.isnan(d[-1])          # ① 해 없음
    df = _synth(seed=3)
    o, h, l, c = [df[k].to_numpy(float) for k in 'ohlc']
    r1, s1, g1, d1 = CN.rsi_gold_dead(o, h, l, c, sig_len=1)
    assert np.isnan(g1).all() and np.isnan(d1).all()                         # ② B = 1
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    assert np.isnan(g[:15]).all() and np.isnan(d[:15]).all()                 # ④ RSI · Signal 워밍업
    both = np.isfinite(g) & np.isfinite(d)
    assert not both.any()                                                    # 한 행만 활성
    eq = np.isfinite(r) & np.isfinite(s) & (r == s)
    assert np.isnan(g[eq]).all() and np.isnan(d[eq]).all()                   # ③(표본에 있으면 — 아래 고정 픽스처가 반드시 검증)
    # ③ 고정 픽스처(코드 리뷰 참고 2026-12-04): 가격 불변 → 상승 · 하락 RMA 0 → RSI = 100, Signal = WMA(100) = 100 정확히 같음
    fo, fh, fl, fc = _flat([100.0] * 60)
    fr_, fs_, fg_, fd_ = CN.rsi_gold_dead(fo, fh, fl, fc)
    feq = np.isfinite(fr_) & np.isfinite(fs_) & (fr_ == fs_)
    assert feq.sum() > 0 and feq[-1]                                         # 비어 있지 않음
    assert np.isnan(fg_[feq]).all() and np.isnan(fd_[feq]).all()
    # 하락 탐색 하한을 높이면(해가 범위 밖) NULL
    t = np.where(np.isfinite(g) & (g < -2))[0][0]
    g_narrow = CN.rsi_gold_dead(o[:t + 1], h[:t + 1], l[:t + 1], c[:t + 1], dn_lo=0.99)[2]
    assert np.isnan(g_narrow[-1])


@pytest.mark.parametrize('seed', [1, 2, 5, 11, 17])
def test_rsi_root_random(seed):
    df = _synth(seed=seed)
    o, h, l, c = [df[k].to_numpy(float) for k in 'ohlc']
    r, s, g, d = CN.rsi_gold_dead(o, h, l, c)
    for t in range(300, 400, 7):
        pct = g[t] if np.isfinite(g[t]) else d[t]
        if not np.isfinite(pct):
            continue
        assert (r[t] > s[t]) == np.isfinite(g[t])
        sl = slice(0, t + 1)
        assert _rsi_root_check(o[sl], h[sl], l[sl], c[sl], pct) < 1e-7


# ---------------------------------------------------------------- MACD 값 (손계산)
def test_macd_lines_hand():
    """fast 2 · slow 3 · signal 2, 고가 = 저가 = 종가(hlc3 = 종가). c = 1, 2, 4, 7, 11."""
    o, h, l, c = _flat([1, 2, 4, 7, 11])
    m, s, hi = CN.macd_lines(h, l, c, fast=2, slow=3, sig_len=2)
    assert np.isnan(m[:2]).all() and np.isnan(s[:3]).all()
    np.testing.assert_allclose(m[2:], [3 - 7 / 3, 5.5 - 13 / 3, 9 - 22 / 3], rtol=1e-12)
    np.testing.assert_allclose(s[3:], [(2 / 3 + 7 / 6) / 2, (7 / 6 + 5 / 3) / 2], rtol=1e-12)
    np.testing.assert_allclose(hi[3:], [0.25, 0.25], rtol=1e-12)


def test_macd_lines_use_hlc3_and_sma():
    df = _synth(n=120, seed=8)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    m, s, hi = CN.macd_lines(h, l, c)
    src = (h + l + c) / 3
    t = 100
    exp_m = src[t - 11:t + 1].mean() - src[t - 25:t + 1].mean()
    assert m[t] == pytest.approx(exp_m, rel=1e-12)
    exp_s = np.mean([src[k - 11:k + 1].mean() - src[k - 25:k + 1].mean() for k in range(t - 8, t + 1)])
    assert s[t] == pytest.approx(exp_s, rel=1e-10)
    assert np.isnan(m[:25]).all() and np.isfinite(m[25:]).all()
    assert np.isnan(s[:33]).all() and np.isfinite(s[33:]).all()


def test_macd_config_is_chart_setting_not_pine_default():
    """DB 설정(SMA · SMA · hlc3)은 Pine 입력 기본값(close · EMA · EMA)과 다르다 — 상수로 명시돼 있어야 한다."""
    assert (CN.MACD_FAST, CN.MACD_SLOW, CN.MACD_SIG) == (12, 26, 9)
    assert (CN.MACD_OSC_MA, CN.MACD_SIG_MA, CN.MACD_SRC) == ('SMA', 'SMA', 'hlc3')
    pine = open(os.path.join(REPO, 'pinescript', 'MACD', 'cm-ult-macd-mtf.pine'), encoding='utf-8').read().split('\n')
    assert 'defval=close' in pine[41] and 'defval="EMA"' in pine[43] and 'defval="EMA"' in pine[44]


# ---------------------------------------------------------------- MACD 히스토그램 색 래치
def test_macd_hist_color_latch_hand():
    """Pine 102~105: 같으면 직전 유지, 아니면 위/아래(0 포함 아래) × 증가/감소. hist[1] na · hist na → 4상태 false → NULL."""
    n = np.nan
    hist = np.array([n, 1.0, 2.0, 2.0, 1.0, 0.0, -1.0, -1.0, -0.5, 0.0, 0.0, n, 3.0, 3.0, 4.0])
    exp = [n, n, 2, 2, 1, -1, -1, -1, -2, -2, -2, n, n, n, 2]
    got = CN.macd_hist_color(hist)
    np.testing.assert_array_equal(np.isnan(got), np.isnan(exp))
    np.testing.assert_array_equal(got[~np.isnan(got)], np.array(exp, float)[~np.isnan(exp)])
    # 0 → 0 (같음) 은 직전 상태 유지 · 0 에서 위로 증가(0 → 0.5)는 hist > 0 이므로 +2
    got2 = CN.macd_hist_color(np.array([-1.0, 0.0, 0.0, 0.5, 0.5, 0.2]))
    assert np.isnan(got2[0]) and got2[1:].tolist() == [-2.0, -2.0, 2.0, 2.0, 1.0]


def test_macd_hist_color_matches_pine_literal():
    """Pine 98~107 을 var bool 4개로 직역한 참조 구현과 대조(난수 + 같은 값 반복 + na 구간)."""
    rng = np.random.default_rng(4)
    x = np.round(rng.normal(0, 1, 400), 1)
    x[50:55] = x[49]; x[100:103] = np.nan; x[200:204] = 0.0

    def ref(hist):
        aU = aD = bD = bU = False
        out = []
        for i, v in enumerate(hist):
            p = hist[i - 1] if i > 0 else np.nan
            eq = (not np.isnan(v)) and (not np.isnan(p)) and v == p        # na 비교 = false
            gt = (not np.isnan(v)) and (not np.isnan(p)) and v > p
            lt = (not np.isnan(v)) and (not np.isnan(p)) and v < p
            pos = (not np.isnan(v)) and v > 0
            nonpos = (not np.isnan(v)) and v <= 0
            if not eq:
                aU, aD, bD, bU = gt and pos, lt and pos, lt and nonpos, gt and nonpos
            code = 2 if aU else 1 if aD else -1 if bD else -2 if bU else np.nan
            out.append(np.nan if np.isnan(v) else code)
        return np.array(out, float)
    np.testing.assert_array_equal(CN.macd_hist_color(x), ref(x))


# ---------------------------------------------------------------- MACD 골드/데드
def _macd_root_gap(o, h, l, c, pct, **kw):
    t = len(c) - 1
    cp = c[t] * (1 + pct / 100)
    h2, l2, c2 = h.copy(), l.copy(), c.copy()
    h2[t] = max(h[t], cp); l2[t] = min(l[t], cp); c2[t] = cp
    m, s, _ = CN.macd_lines(h2, l2, c2, **{k: v for k, v in kw.items() if k in ('fast', 'slow', 'sig_len')})
    return abs(m[t] - s[t])


def test_macd_gold_dead_flat_hand():
    """고가 = 저가 = 종가 봉: x(c') = (c + 2c')/3. D = (1 − gB)(m0 + mb·x) − gA = 0 → x* = (gA/(1 − gB) − m0)/mb → c' = (3x* − c)/2.
    fast 2 · slow 3 · signal 2, c = 1, 2, 4, 7, 11, 16 (t = 5): macd 는 상승 중 → MACD > Signal → 골드(하락 %)."""
    o, h, l, c = _flat([1, 2, 4, 7, 11, 16])
    kw = dict(fast=2, slow=3, sig_len=2)
    m, s, _ = CN.macd_lines(h, l, c, **kw)
    g, d = CN.macd_gold_dead(o, h, l, c, **kw)
    t = 5
    assert m[t] > s[t] and np.isnan(d[t])
    fA = c[t - 1] / 2                              # 직전 fast−1 = 1개 합 / 2
    sA = (c[t - 2] + c[t - 1]) / 3                 # 직전 2개 합 / 3
    gA = m[t - 1] / 2                              # 직전 macd 1개 / 2
    m0, mb, gB = fA - sA, 1 / 2 - 1 / 3, 1 / 2
    xs = (gA / (1 - gB) - m0) / mb
    cp = (3 * xs - c[t]) / 2
    assert g[t] == pytest.approx((cp - c[t]) / c[t] * 100, abs=1e-9)
    assert g[t] <= 0
    assert _macd_root_gap(o, h, l, c, g[t], **kw) < 1e-9
    assert np.isnan(g[:4]).all() and np.isnan(d[:4]).all()   # t = 3: signal 첫 값이지만 gA(macd[t−2]) 미준비 → '계산 대기' NULL


@pytest.mark.parametrize('seed', [1, 3, 6, 9])
def test_macd_gold_dead_root_random(seed):
    df = _synth(n=200, seed=seed)
    o, h, l, c = [df[k].to_numpy(float) for k in 'ohlc']
    m, s, _ = CN.macd_lines(h, l, c)
    g, d = CN.macd_gold_dead(o, h, l, c)
    assert not (np.isfinite(g) & np.isfinite(d)).any()
    assert np.isnan(g[:34]).all() and np.isnan(d[:34]).all()          # signal 첫 봉 33 은 gA 미준비 → 34 부터
    assert np.isfinite(g[34:]).sum() + np.isfinite(d[34:]).sum() > 0
    assert (g[np.isfinite(g)] <= 0).all() and (d[np.isfinite(d)] >= 0).all()
    ok = np.isfinite(g) | np.isfinite(d)
    assert np.array_equal(np.isfinite(g), ok & (m > s)) and np.array_equal(np.isfinite(d), ok & (m < s))
    for t in range(60, 200, 13):
        pct = g[t] if np.isfinite(g[t]) else d[t]
        if np.isfinite(pct):
            sl = slice(0, t + 1)
            gap = _macd_root_gap(o[sl], h[sl], l[sl], c[sl], pct)
            assert gap < 1e-9 * max(1.0, abs(m[t])), (t, gap)


def test_macd_gold_dead_boundary_and_null():
    """상승 해가 +100% 를 넘으면 실제 값 저장(차트 '+99.9% 이상'). 범위 밖 · gB = 1 은 NULL."""
    o, h, l, c = _flat(list(100 * 1.01 ** np.arange(80)) + [100 * 1.01 ** 79 * 0.5 ** k for k in (1, 2, 3, 4)])
    m, s, _ = CN.macd_lines(h, l, c)
    g, d = CN.macd_gold_dead(o, h, l, c)
    assert m[-1] < s[-1] and np.isnan(g[-1]) and d[-1] > 99.9
    assert _macd_root_gap(o, h, l, c, d[-1]) < 1e-9 * max(1.0, abs(m[-1]))
    d2 = CN.macd_gold_dead(o, h, l, c, up_hi=1.5)[1]
    assert np.isnan(d2[-1])                                               # 범위 [c, 1.5c] 안에 해 없음 → NULL
    g1, d1 = CN.macd_gold_dead(o, h, l, c, sig_len=1)
    assert np.isnan(g1).all() and np.isnan(d1).all()                      # gB = 1


def test_compute_has_macd_and_rsi_columns():
    df = _synth(n=300, seed=2)
    R = CN.compute(df, 10.0)
    h, l, c = [df[k].to_numpy(float) for k in 'hlc']
    m, s, hi = CN.macd_lines(h, l, c)
    np.testing.assert_array_equal(R['macd'], m)
    np.testing.assert_array_equal(R['macd_hist_color'], CN.macd_hist_color(hi))
    v = R['macd_hist_color'][np.isfinite(R['macd_hist_color'])]
    assert set(np.unique(v)) <= {-2.0, -1.0, 1.0, 2.0}
    assert (R['rsi_gold_pct'][np.isfinite(R['rsi_gold_pct'])] <= 0).all()
    assert (R['rsi_dead_pct'][np.isfinite(R['rsi_dead_pct'])] >= 0).all()


# ---------------------------------------------------------------- 열 사전 · Pine 줄 참조
def test_column_dictionary_rsi_refs_and_macd_tail():
    col = {n: (t, d, src) for n, t, d, src in IN.COLUMNS}
    assert col['rsi_gold_pct'][2] == ('RSI-DIV/rsi-divergence-lines.pine', 255, 'deadTxt')
    assert col['rsi_dead_pct'][2] == ('RSI-DIV/rsi-divergence-lines.pine', 253, 'goldTxt')
    assert '2026-12-04 의미 교체(구: gold = RSI<Signal +%)' in col['rsi_gold_pct'][1]
    assert 'DB 는 실제 값' in col['rsi_gold_pct'][1] and 'DB 는 실제 값' in col['rsi_dead_pct'][1]
    # (구) assert IN.names()[-6:] == MACD6 — 2026-12-09 stoch_wave 가 뒤에 붙음
    assert IN.names()[-6 - len(LATER):] == MACD6 + LATER                 # 본 DB 에 표 끝 추가 → 열 사전 맨 끝(그 뒤는 이후 추가 열만)
    assert col['macd_hist_color'][0] == 'TINYINT' and all(col[c][0] == 'DOUBLE' for c in MACD6 if c != 'macd_hist_color')
    for k in ('hist > hist[1] and hist > 0', 'hist < hist[1] and hist > 0', 'hist < hist[1] and hist <= 0', 'hist > hist[1] and hist <= 0'):
        assert k in col['macd_hist_color'][1]
    pine = open(os.path.join(REPO, 'pinescript', 'MACD', 'cm-ult-macd-mtf.pine'), encoding='utf-8').read().split('\n')
    for k in ('hist > hist[1] and hist > 0', 'hist < hist[1] and hist > 0', 'hist < hist[1] and hist <= 0', 'hist > hist[1] and hist <= 0'):
        assert any(k in ln for ln in pine[101:105]), k                    # Pine 원문 조건 확인(102~105행)
    rd = open(os.path.join(REPO, 'pinescript', 'RSI-DIV', 'rsi-divergence-lines.pine'), encoding='utf-8').read().split('\n')
    assert 'table.cell(gdTable, 1, 1, goldTxt' in rd[252] and '데드 행 값' in rd[252]
    assert 'table.cell(gdTable, 1, 0, deadTxt' in rd[254] and '골드 행 값' in rd[254]


# ---------------------------------------------------------------- build.py --ind-updcols
def _frames():
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    # ETF 1종(보호 열 해시 ETF 제외 검사 경로)
    e = _synth(n=500, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::5], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _pre_db(path, fr):
    """2026-12-03 본 DB 상태 흉내: MACD 6열 없음 · RSI 2열 = 구 의미 값(새 값과 다르게)."""
    import duckdb
    con = duckdb.connect(path)
    con.execute('CREATE TABLE meta (key VARCHAR, value VARCHAR)')
    sp = DS.spec()
    for t in IN.TABLES:
        cols = [(n, ty) for n, ty in sp[t] if n not in MACD6]
        old = fr[t].copy()
        old['rsi_gold_pct'], old['rsi_dead_pct'] = -fr[t]['rsi_dead_pct'] + 0.123, -fr[t]['rsi_gold_pct'] - 0.456
        con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in cols)})")
        df = DS._conv(old, cols)
        sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                        (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in cols)
        con.register('_s', df)
        con.execute(f'INSERT INTO {t} SELECT {sel} FROM _s')
        con.unregister('_s')
    con.close()


def _state(path):
    import duckdb
    import build as BD
    con = duckdb.connect(path, read_only=True)
    try:
        return {t: (BD._ind_cols(con, t), BD._old_hash(con, t, BD._ind_cols(con, t))) for t in IN.TABLES}, \
            con.execute('SELECT * FROM meta ORDER BY key').fetchall()
    finally:
        con.close()


def _args(path, tmp_path, **kw):
    a = dict(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols=','.join(__import__('build').UPDCOLS_20261204))
    a.update(kw)
    return types.SimpleNamespace(**a)


def test_updcols_replaces_rsi_adds_macd_and_keeps_others(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr)
    a = _args(path, tmp_path)
    upd, add = BD._precheck_updcols(a)
    assert upd == ['rsi_gold_pct', 'rsi_dead_pct'] and add == MACD6
    con = duckdb.connect(path, read_only=True)
    keep = [c for c in BD._ind_cols(con, 'ind_daily') if c not in upd]
    h_keep = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    BD._load_updcols(a, fr, ['x'], 0, 0)
    assert os.path.exists(a.backup) and _state(a.backup)[0]['ind_daily'][0] == ['ticker', 'date'] + [n for n in IN.names() if n not in MACD6]
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._ind_cols(con, t) == ['ticker', 'date'] + IN.names()
        assert BD._old_hash(con, t, keep) == h_keep[t]                     # 보호 열 불변
        got = con.execute(f'SELECT * FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        for c in IN.names():                                               # 전 열 = 새 계산값
            x, y = exp[c].to_numpy(float), got[c].to_numpy(float)
            assert np.array_equal(np.isnan(x), np.isnan(y)), (t, c)
            np.testing.assert_array_equal(x[~np.isnan(x)], y[~np.isnan(y)])
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    assert meta['ind_columns'] == str(len(IN.COLUMNS))
    assert json.loads(meta['ind_updcols_added']) == MACD6 and json.loads(meta['ind_updcols_updated']) == upd
    ch = json.loads(meta['ind_updcols_changed'])['ind_daily']
    assert ch['rsi_gold_pct']['changed'] > 0 and meta['ind_updcols_backup'] == a.backup
    # 재실행: 이제 8열 모두 존재 → 전부 값 교체(같은 값), 보호 열 불변. 백업 파일이 이미 있으면 중단
    with pytest.raises(SystemExit):
        BD._precheck_updcols(a)
    a2 = _args(path, tmp_path, backup=str(tmp_path / 'bk2.duckdb'))
    assert BD._precheck_updcols(a2) == (list(BD.UPDCOLS_20261204), [])
    before = _state(path)[0]
    BD._load_updcols(a2, fr, ['x'], 0, 0)
    assert _state(path)[0] == before
    # 실행 이력(코드 리뷰 권고 1): 기존 키 = 마지막 실행값, ind_updcols_history 에 1회차 기록이 남는다
    con = duckdb.connect(path, read_only=True)
    meta2 = dict(con.execute('SELECT * FROM meta').fetchall())
    con.close()
    hist = json.loads(meta2['ind_updcols_history'])
    assert len(hist) == 2
    assert hist[0]['backup'] == a.backup and hist[0]['added'] == MACD6 and hist[0]['changed']['ind_daily']['rsi_gold_pct']['changed'] > 0
    assert hist[1]['backup'] == a2.backup and hist[1]['added'] == [] and hist[1]['changed']['ind_daily']['rsi_gold_pct']['changed'] == 0
    assert meta2['ind_updcols_backup'] == a2.backup and json.loads(meta2['ind_updcols_added']) == []


def test_updcols_drift_in_protected_column_aborts_without_change(tmp_path):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'drift.duckdb')
    _pre_db(path, fr)
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'bbw'] += 1.0                                # 보호 열 drift
    before = _state(path)
    a = _args(path, tmp_path)
    with pytest.raises(SystemExit, match='보호 열'):
        BD._load_updcols(a, bad, ['x'], 0, 0)
    assert _state(path) == before and not os.path.exists(a.backup)
    # ETF 행만 drift 여도 중단(ETF 제외 해시 · 전체 해시 둘 다 비교)
    bad2 = {k: v.copy() for k, v in fr.items()}
    i = bad2['ind_weekly'].index[bad2['ind_weekly']['ticker'] == '069500'][50]
    bad2['ind_weekly'].loc[i, 'vwap'] *= 1.001
    with pytest.raises(SystemExit):
        BD._load_updcols(a, bad2, ['x'], 0, 0)
    assert _state(path) == before
    # --allow-drift 라도 대상 열 입력과 겹치는 drift(OHLC 만 쓰는 열 bbw · rsi)는 중단(코드 리뷰 권고 2)
    for col in ('bbw', 'rsi'):
        b3 = {k: v.copy() for k, v in fr.items()}
        b3['ind_daily'].loc[300, col] += 1.0
        with pytest.raises(SystemExit, match='겹침'):
            BD._load_updcols(_args(path, tmp_path, allow_drift=True), b3, ['x'], 0, 0)
        assert _state(path) == before and not os.path.exists(a.backup)
    # --allow-drift: 겹치지 않는 drift(거래량 열 vpt_vol)는 진행하되 보호 열은 drift 값으로 바뀌지 않고 meta 에 기록
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'vpt_vol'] += 1.0
    a3 = _args(path, tmp_path, allow_drift=True)
    import duckdb
    keep = [c for c in before[0]['ind_daily'][0] if c not in ('rsi_gold_pct', 'rsi_dead_pct')]
    con = duckdb.connect(path, read_only=True)
    h0 = BD._old_hash(con, 'ind_daily', keep)
    con.close()
    BD._load_updcols(a3, bad, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert BD._old_hash(con, 'ind_daily', keep) == h0                        # 보호 열 불변
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    v = con.execute("SELECT vpt_vol FROM ind_daily WHERE ticker = '000001' ORDER BY date").df()['vpt_vol'].to_numpy()
    con.close()
    assert v[300] == pytest.approx(fr['ind_daily'].loc[300, 'vpt_vol'])  # drift 값이 아니라 원래 값
    assert meta['ind_updcols_allow_drift'] == 'true'
    assert json.loads(meta['ind_updcols_drift'])['ind_daily']['mismatch'] == {'vpt_vol': 1}
    assert json.loads(meta['ind_updcols_history'])[-1]['allow_drift'] is True


@pytest.mark.parametrize('which', ['only_db', 'only_new'])
def test_updcols_key_mismatch_aborts_even_with_allow_drift(tmp_path, which):
    import build as BD
    fr = _frames()
    path = str(tmp_path / f'key_{which}.duckdb')
    _pre_db(path, fr)
    T = {k: v.copy() for k, v in fr.items()}
    if which == 'only_db':
        T['ind_daily'] = T['ind_daily'].drop(index=400).reset_index(drop=True)
    else:
        extra = T['ind_daily'].iloc[[0]].copy(); extra['date'] = extra['date'] - pd.Timedelta(days=3)
        T['ind_daily'] = pd.concat([T['ind_daily'], extra], ignore_index=True)
    before = _state(path)
    a = _args(path, tmp_path, allow_drift=True)
    with pytest.raises(SystemExit, match='키 불일치'):
        BD._load_updcols(a, T, ['x'], 0, 0)
    assert _state(path) == before


def test_updcols_exception_in_transaction_rolls_back(tmp_path, monkeypatch):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'rb.duckdb')
    _pre_db(path, fr)
    before = _state(path)

    def boom():
        raise RuntimeError('트랜잭션 중 실패 모의')
    monkeypatch.setattr(BD, 'git_rev', boom)          # ALTER · UPDATE 뒤, COMMIT 전에 호출됨
    a = _args(path, tmp_path)
    with pytest.raises(RuntimeError):
        BD._load_updcols(a, fr, ['x'], 0, 0)
    assert _state(path) == before                     # 열 추가 · RSI 값 · meta 모두 원상태
    a2 = _args(path, tmp_path, backup=str(tmp_path / 'bk_retry.duckdb'))
    assert BD._precheck_updcols(a2)[1] == MACD6       # 다시 실행 가능


def test_updcols_precheck_rejections(tmp_path, monkeypatch):
    import sys
    import config as C
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pc.duckdb')
    _pre_db(path, fr)
    with pytest.raises(SystemExit, match='--backup'):
        BD._precheck_updcols(_args(path, tmp_path, backup=''))                 # 백업 필수
    with pytest.raises(SystemExit, match='열 사전에 없는'):
        BD._precheck_updcols(_args(path, tmp_path, ind_updcols='rsi_gold_pct,nope'))
    with pytest.raises(SystemExit, match='맨 끝|열 사전 − 추가 열'):
        BD._precheck_updcols(_args(path, tmp_path, ind_updcols='macd'))       # MACD 6열 중 일부만 → 열 순서 깨짐
    with pytest.raises(SystemExit, match='본 DB'):
        BD._precheck_updcols(_args(C.DB_PATH, tmp_path, tickers='005930'))   # 본 DB + --tickers 금지(파일을 열기 전에 중단)
    monkeypatch.setattr(sys, 'argv', ['build.py', '--ind-updcols', 'macd', '--ind-addcols', '--out', path])
    with pytest.raises(SystemExit, match='하나만'):
        BD.main()
    assert not os.path.exists(str(tmp_path / 'bk.duckdb'))


@pytest.mark.parametrize('mode', ['copy_error', 'bad_copy'])
def test_updcols_backup_failure_removes_partial_and_keeps_db(tmp_path, monkeypatch, mode):
    """백업 실패 경로(코드 리뷰 권고 4 · 참고): ① 복사 중 예외(부분 파일 남김) ② 복사본 내용이 원본과 다름(행 수 · 보호 열 해시 불일치) →
    중단 · 부분 백업 파일 삭제 · DB 불변."""
    import shutil
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'bkfail.duckdb')
    _pre_db(path, fr)
    other = str(tmp_path / 'other.duckdb')
    fr2 = {k: v.copy() for k, v in fr.items()}
    fr2['ind_daily'] = fr2['ind_daily'].iloc[:-1]
    _pre_db(other, fr2)                                    # 행 하나가 적은 DB
    before = _state(path)
    real = shutil.copy2

    def fake(src, dst, *k, **kw):
        if mode == 'copy_error':
            open(dst, 'wb').write(b'partial')
            raise OSError('디스크 가득 모의')
        return real(other, dst)
    monkeypatch.setattr(BD.shutil, 'copy2', fake)
    a = _args(path, tmp_path)
    with pytest.raises(SystemExit, match='백업 실패'):
        BD._load_updcols(a, fr, ['x'], 0, 0)
    assert not os.path.exists(a.backup)
    assert _state(path) == before


def test_updcols_backup_remove_failure_message(tmp_path, monkeypatch):
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'bkrm.duckdb')
    _pre_db(path, fr)
    before = _state(path)

    def fake(src, dst, *k, **kw):
        open(dst, 'wb').write(b'partial')
        raise OSError('복사 실패 모의')

    def no_rm(p):
        raise OSError('삭제 불가 모의')
    monkeypatch.setattr(BD.shutil, 'copy2', fake)
    monkeypatch.setattr(BD.os, 'remove', no_rm)
    a = _args(path, tmp_path)
    with pytest.raises(SystemExit, match='수동으로 지운 뒤'):
        BD._load_updcols(a, fr, ['x'], 0, 0)
    assert _state(path) == before


def test_same_db_uses_realpath(tmp_path):
    import build as BD
    real = tmp_path / 'r.duckdb'; real.write_bytes(b'')
    link = tmp_path / 'l.duckdb'; os.symlink(real, link)
    assert BD._same_db(str(link), str(real)) and not BD._same_db(str(tmp_path / 'x.duckdb'), str(real))
