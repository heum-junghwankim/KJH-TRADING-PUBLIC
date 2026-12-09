"""Triple-Stochastic-Wave 배경 = 종가 vs EMA(20) · DEMA(20) (변경 2026-12-09) — Pine 원문 대조 · 봉 단위 직역 참조 · 경계 · 열 사전 ·
build.py --ind-updcols stoch_wave(표 끝 추가) 경로."""
import os
import types

import numpy as np
import pandas as pd
import pytest

import chart_num as CN
import dbschema as DS
import ind_num as IN
import triple_stoch as TSM

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
PINE = os.path.join(REPO, 'pinescript', 'TRIPLE-STOCH', 'triple-stochastic-wave.pine')


@pytest.fixture(autouse=True)
def _cols_as_of_stoch_wave(request, monkeypatch):
    """test_updcols_* 는 'stoch_wave 만 추가' 시나리오 → 열 사전을 그 시점(stoch_wave 까지)으로 고정.
    (구: 고정 없음 — 변경 2026-12-09 VRVP 6열이 열 사전 끝에 붙으며 '추가 열 = 열 사전 맨 끝' 조건이 깨져 고정 추가.) 한 번에 적재하는 경로는 test_vrvp_sr.py."""
    if request.node.name.startswith('test_updcols'):
        i = IN.names().index('stoch_wave') + 1
        monkeypatch.setattr(IN, 'COLUMNS', IN.COLUMNS[:i])
    yield


def _synth(n=400, seed=11):
    rng = np.random.default_rng(seed)
    c = 10000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2020-01-01', periods=n))


def _pine_ema(src, length):
    """Pine 문서 pine_ema 직역(봉 단위): sum := na(sum[1]) ? ta.sma(src, length) : alpha * src + (1 − alpha) * nz(sum[1]).
    ta.sma 는 창에 na 가 있으면 na. common.ema 와 독립 구현(대조용)."""
    a = 2.0 / (length + 1)
    out = np.full(len(src), np.nan)
    for i in range(len(src)):
        prev = out[i - 1] if i > 0 else np.nan
        if np.isnan(prev):
            w = src[max(0, i - length + 1):i + 1]
            out[i] = np.mean(w) if (i >= length - 1 and not np.isnan(w).any()) else np.nan
        else:
            out[i] = a * src[i] + (1 - a) * prev
    return out


def _pine_bg_ref(c, length=20):
    """triple-stochastic-wave.pine 92~94행 직역: bg_dema = 2 * bg_ema - ta.ema(bg_ema, ema_len),
    녹 = close > bg_ema and close > bg_dema, 적 = close < bg_ema and close < bg_dema (na 비교 = false → 배경 없음 = 0)."""
    e = _pine_ema(c, length)
    de = 2 * e - _pine_ema(e, length)
    out = np.zeros(len(c))
    for i in range(len(c)):
        if np.isnan(e[i]) or np.isnan(de[i]):
            continue
        if c[i] > e[i] and c[i] > de[i]:
            out[i] = 1
        elif c[i] < e[i] and c[i] < de[i]:
            out[i] = -1
    return e, de, out


@pytest.mark.parametrize('seed', [11, 12, 13])
def test_wave_bg_matches_pine_literal_reference(seed):
    df = _synth(seed=seed)
    X = TSM.compute(df)
    c = df['c'].to_numpy(float)
    e, de, ref = _pine_bg_ref(c, TSM.EMA_LEN)
    np.testing.assert_allclose(X['ema20'], e, rtol=1e-12, equal_nan=True)
    np.testing.assert_allclose(X['dema20'], de, rtol=1e-12, equal_nan=True)
    np.testing.assert_array_equal(X['wave_bg'], ref)
    # 워밍업: EMA 첫 값 = 19번 봉, DEMA 첫 값 = 38번 봉(2 × 20 − 2) — 그 전은 0
    assert np.isnan(X['dema20'][:38]).all() and not np.isnan(X['dema20'][38])
    assert (X['wave_bg'][:38] == 0).all()
    # 세 값 모두 나오고, '한쪽만'(EMA 와 DEMA 사이) 봉은 0
    assert set(np.unique(X['wave_bg'])) == {-1, 0, 1}
    lo, hi = np.fmin(X['ema20'], X['dema20']), np.fmax(X['ema20'], X['dema20'])
    between = (c > lo) & (c < hi)
    assert between.any() and (X['wave_bg'][between] == 0).all()


def test_wave_bg_ignores_stochastic_order():
    """배경은 서열 · Wave Gap 과 무관: 고가 · 저가만 바꿔(스토캐스틱 변화) 종가가 같으면 wave_bg 동일."""
    df = _synth(seed=21)
    X1 = TSM.compute(df)
    d2 = df.copy()
    d2['h'] = d2['h'] * 1.05
    d2['l'] = d2['l'] * 0.9
    X2 = TSM.compute(d2)
    assert not np.allclose(X1['fast'], X2['fast'], equal_nan=True)
    np.testing.assert_array_equal(X1['wave_bg'], X2['wave_bg'])


def test_wave_bg_equality_boundaries():
    """종가 = EMA = DEMA(상수 가격) → 0. 가속 상승(지수) → 종가 > EMA · DEMA → +1, 그 거울상(가속 하락) → −1.
    (참고: 지수 감소 100 × 0.99^i 는 DEMA 가 종가 아래로 내려가 '한쪽만' = 0 — 거울상을 쓴 이유)"""
    n = 120
    flat = pd.DataFrame(dict(o=100.0, h=101.0, l=99.0, c=100.0, v=1.0), index=pd.bdate_range('2020-01-01', periods=n))
    assert (TSM.compute(flat)['wave_bg'] == 0).all()
    up = 100 * 1.01 ** np.arange(n)
    du = pd.DataFrame(dict(o=up, h=up * 1.001, l=up * 0.999, c=up, v=1.0), index=flat.index)
    w = TSM.compute(du)['wave_bg']
    assert (w[:38] == 0).all() and (w[38:] == 1).all()
    dn = 1000 - up                                     # EMA 는 선형 → 거울상의 EMA · DEMA = 거울상
    dd = pd.DataFrame(dict(o=dn, h=dn * 1.001, l=dn * 0.999, c=dn, v=1.0), index=flat.index)
    w = TSM.compute(dd)['wave_bg']
    assert (w[:38] == 0).all() and (w[38:] == -1).all()


def test_dema_same_as_auto_vwap_ribbon():
    """엔진 DEMA 재현 = auto_vwap 리본 dema(같은 common.ema 연쇄, 소스 close · 길이 20) — DB rib_dema 와 같은 값."""
    df = _synth(seed=31)
    R = CN.compute(df, 10.0)
    X = TSM.compute(df)
    np.testing.assert_array_equal(np.isnan(X['dema20']), np.isnan(R['rib_dema']))
    np.testing.assert_allclose(X['dema20'], R['rib_dema'], rtol=1e-12, equal_nan=True)
    # (구) np.testing.assert_array_equal(R['stoch_wave'], X['wave_bg'].astype(float)) — 변경 2026-12-09 권고 3: 워밍업 NULL
    warm = np.isnan(X['ema20']) | np.isnan(X['dema20'])
    assert warm[:38].all() and not warm[38:].any()
    assert np.isnan(R['stoch_wave'][warm]).all()
    np.testing.assert_array_equal(R['stoch_wave'][~warm], X['wave_bg'][~warm].astype(float))
    assert (X['wave_bg'][warm] == 0).all()                                  # 엔진 wave_bg(차트 표시)는 0 유지


def test_pine_source_background_lines():
    L = open(PINE, encoding='utf-8').read().split('\n')
    assert L[91] == 'bg_dema = 2 * bg_ema - ta.ema(bg_ema, ema_len)'
    assert L[92].startswith('bgcolor(close > bg_ema and close > bg_dema ? color.new(#2E7D32, 80) : na, title="Bull Wave Background"')
    assert L[93].startswith('bgcolor(close < bg_ema and close < bg_dema ? color.new(#C62828, 80) : na, title="Bear Wave Background"')
    # 구 bgcolor 2줄은 주석으로 원문 보존
    tag = '// (구, 변경 2026-12-09: 배경 = 종가 vs EMA20 · DEMA20) bgcolor(stoch_'
    assert sum(1 for x in L if x.startswith(tag)) == 2
    # 실행되는 bgcolor 는 새 2줄뿐
    assert [i + 1 for i, x in enumerate(L) if x.startswith('bgcolor(')] == [93, 94]
    # ema_len 기본 20 = 엔진 EMA_LEN, bg_ema 소스 close
    assert any(x.startswith('ema_len = input.int(20, "EMA Length"') for x in L) and TSM.EMA_LEN == 20
    assert 'bg_ema = ta.ema(close, ema_len)' in L
    # Wave Gap 입력은 남기고 tooltip 에 미사용 표기
    wg = [x for x in L if x.startswith('wave_gap = input.float(')]
    assert len(wg) == 1 and '배경에 미사용(2026-12-09)' in wg[0]


def test_column_dictionary_stoch_wave_tail():
    col = {n: (t, d, src) for n, t, d, src in IN.COLUMNS}
    # (구) assert IN.names()[-1] == 'stoch_wave' — 변경 2026-12-09: 그 뒤에 VRVP 6열이 붙음(stoch_wave 뒤는 이후 추가 열만)
    # (구) assert IN.names()[IN.names().index('stoch_wave') + 1:] == [VRVP 6열] — 변경 2026-12-09: 그 뒤에 VRVP 값 칸 배경 3열(_touch)이 붙음
    # (구) assert IN.names()[IN.names().index('stoch_wave') + 1:] == [VRVP 6열 + 배경 3열] — 변경 2026-12-09: 그 뒤에 추세 확인 R2 9열이 붙음
    assert IN.names()[IN.names().index('stoch_wave') + 1:] == ['vrvp50_pos', 'vrvp50_poc_pct', 'vrvp100_pos', 'vrvp100_poc_pct', 'vrvp200_pos', 'vrvp200_poc_pct',
                                                               'vrvp50_touch', 'vrvp100_touch', 'vrvp200_touch'] + ['trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir'] + ['trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run']   # (구) R2 9열에서 끝 — 변경 2026-12-10: 지속 봉 · 초장기 7열이 붙음
    assert col['stoch_wave'][0] == 'TINYINT'
    assert col['stoch_wave'][2] == ('TRIPLE-STOCH/triple-stochastic-wave.pine', 93, 'title="Bull Wave Background"')
    assert 'DEMA' in col['stoch_wave'][1] and '변경 2026-12-09' in col['stoch_wave'][1]


# ---------------------------------------------------------------- build.py --ind-updcols stoch_wave (표 끝 추가)
def _frames():
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    e = _synth(n=500, seed=6)
    fr['ind_daily'] = pd.concat([fr['ind_daily'], IN.frame(e, 5.0).assign(ticker='069500')], ignore_index=True)
    fr['ind_weekly'] = pd.concat([fr['ind_weekly'], IN.frame(e.iloc[::5], 5.0).assign(ticker='069500')], ignore_index=True)
    return fr


def _pre_db(path, fr):
    """2026-12-09 직전 본 DB 흉내: stoch_wave 열 없음(그 외 열 = 새 계산값)."""
    import duckdb
    con = duckdb.connect(path)
    con.execute('CREATE TABLE meta (key VARCHAR, value VARCHAR)')
    sp = DS.spec()
    for t in IN.TABLES:
        cols = [(n, ty) for n, ty in sp[t] if n != 'stoch_wave']
        con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in cols)})")
        df = DS._conv(fr[t].copy(), cols)
        sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                        (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in cols)
        con.register('_s', df)
        con.execute(f'INSERT INTO {t} SELECT {sel} FROM _s')
        con.unregister('_s')
    con.close()


def test_updcols_adds_stoch_wave_only(tmp_path):
    import duckdb
    import build as BD
    fr = _frames()
    path = str(tmp_path / 'pre.duckdb')
    _pre_db(path, fr)
    a = types.SimpleNamespace(out=path, tickers='', allow_drift=False, backup=str(tmp_path / 'bk.duckdb'), ind_updcols='stoch_wave')
    assert BD._precheck_updcols(a) == ([], ['stoch_wave'])
    con = duckdb.connect(path, read_only=True)
    keep = BD._ind_cols(con, 'ind_daily')
    h0 = {t: BD._old_hash(con, t, keep) for t in IN.TABLES}
    con.close()
    BD._load_updcols(a, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    for t in IN.TABLES:
        assert BD._ind_cols(con, t) == ['ticker', 'date'] + IN.names()
        assert BD._old_hash(con, t, keep) == h0[t]                          # 기존 열 불변
        got = con.execute(f'SELECT ticker, date, stoch_wave FROM {t} ORDER BY ticker, date').df()
        exp = fr[t].sort_values(['ticker', 'date']).reset_index(drop=True)
        np.testing.assert_array_equal(got['stoch_wave'].to_numpy(float), exp['stoch_wave'].to_numpy(float))
        assert set(got['stoch_wave'].dropna().unique()) <= {-1, 0, 1}
        # (구) got['stoch_wave'].notna().all() — 워밍업 NULL(변경 2026-12-09 권고 3): 종목별 앞 38봉만 NULL
        nn = got.groupby('ticker')['stoch_wave'].apply(lambda x: int(x.isna().sum()))
        assert (nn == 38).all()
    con.close()
    assert os.path.exists(a.backup)
