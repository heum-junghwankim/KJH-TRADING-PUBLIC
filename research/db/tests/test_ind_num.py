"""지표 수치 표 ind_daily / ind_weekly (변경 2026-11-30: 지표 수치 DB 동기화) — 신규 재현 함수 손계산 · 성질 검사 · 열 사전 일치 · 시점 누수."""
import os
import re

import numpy as np
import pandas as pd
import pytest

import chart_num as CN
import dbschema as DS
import ind_num as IN
from common import ema

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
README = os.path.join(REPO, 'research', 'db', 'README.md')
APPROVED_STATE_COLS = {'sonar_x_dir', 'td_x_dir', 'de_x_dir', 'trend_s_state', 'trend_m_state', 'trend_l_state'}   # 변경 2026-12-01
APPROVED_STATE_COLS |= {'bbw_squeeze', 'bbw_color'}   # 변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가
APPROVED_STATE_COLS |= {'macd_hist_color'}             # 변경 2026-12-04: RSI · MACD DB 동기화 — MACD 히스토그램 색 상태
APPROVED_STATE_COLS |= {'trend_xl_dir'}   # 변경 2026-12-10: 초장기추세(200) R2 방향 코드(지속 봉 _run 은 SMALLINT 수치 열이라 해당 없음)
APPROVED_STATE_COLS |= {'trend_s_dir', 'trend_m_dir', 'trend_l_dir'}   # 변경 2026-12-09: 레거시 · 뉴 추세 모두 저장 — 추세 확인 R2 방향 코드


def _synth(n=400, seed=7):
    rng = np.random.default_rng(seed)
    c = 10000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v), index=pd.bdate_range('2020-01-01', periods=n))


# ---------------------------------------------------------------- 손계산
def test_wma_hand():
    x = np.array([1.0, 2.0, 3.0, 4.0])
    w = CN.wma(x, 3)
    assert np.isnan(w[:2]).all()
    assert w[2] == pytest.approx((1 * 1 + 2 * 2 + 3 * 3) / 6)
    assert w[3] == pytest.approx((2 * 1 + 3 * 2 + 4 * 3) / 6)
    w2 = CN.wma(np.array([np.nan, 1.0, 2.0, 3.0]), 3)
    assert np.isnan(w2[2]) and w2[3] == pytest.approx((1 + 4 + 9) / 6)


def test_hl_range_hand():
    h = np.array([100, 110, 99, 99, 108.9, 100.0])
    l = np.array([90, 90, 81, 90, 90, 90.0])
    hi, lo = CN.hl_range(h, l, n=5)
    assert np.isnan(hi[:5]).all()
    chg_h = [10.0, 10.0, 0.0, 10.0, abs(100 - 108.9) / 108.9 * 100]
    chg_l = [0.0, 10.0, abs(90 - 81) / 81 * 100, 0.0, 0.0]
    assert hi[5] == pytest.approx(np.mean(chg_h))
    assert lo[5] == pytest.approx(np.mean(chg_l))


def test_hl_pos_hand():
    h = np.array([10, 12, 11, 10.5]); l = np.array([9, 9.5, 8, 9.0]); c = np.array([9.5, 11, 9, 10.0])
    hi, lo = CN.hl_pos(h, l, c, n=3)
    assert np.isnan(hi[:2]).all()
    assert hi[3] == pytest.approx((12 - 10) / 10 * 100)      # HH = 12 (t−2), 고가 10.5 ≠ HH
    assert lo[3] == pytest.approx((8 - 10) / 10 * 100)       # LL = 8 (t−1)
    assert hi[2] == pytest.approx((12 - 9) / 9 * 100) and lo[2] == 0.0   # 기준봉 저가 = LL → 0 고정


def test_vpt_nums_hand():
    h = np.array([10, 10, 10, 10, 10.0]); l = np.array([0, 0, 0, 0, 0.0]); c = np.array([8, 8, 8, 8, 8.0]); v = np.full(5, 100.0)
    V = CN.vpt_nums(h, l, c, v, avg_len=5, N=5)
    assert V['buy'][4] == pytest.approx(80.0)
    assert V['dir_l'][4] == pytest.approx(4.0) and V['dir_r'][4] == 1.0      # 매수 400 : 매도 100 → (4.0 : 1.0)
    V2 = CN.vpt_nums(h, l, 10 - c, v, avg_len=5, N=5)
    assert V2['dir_l'][4] == 1.0 and V2['dir_r'][4] == pytest.approx(4.0)   # 매도 우세 → (1.0 : 4.0)
    assert V['sma_l'][4] == pytest.approx(1.0)
    V3 = CN.vpt_nums(h, l, np.full(5, 10.0), v, avg_len=5, N=5)              # 종가 = 고가 → 매도 합 0 → inf
    assert np.isinf(V3['dir_l'][4])


def test_bbw_hand():
    c = np.arange(1, 21, dtype=float)
    w, ma = CN.bbw(c, n=20, mult=2.0, ma_len=1)
    sd = np.std(c)          # 모표준편차
    assert w[19] == pytest.approx(4 * sd / c.mean() * 100)
    assert ma[19] == pytest.approx(w[19])


def test_obv_hand():
    c = np.array([10, 11, 11, 9, 12.0]); v = np.array([5, 3, 4, 2, 7.0])
    assert CN.obv(c, v).tolist() == [0, 3, 3, 1, 8]


def test_run_of_state():
    st = np.array([np.nan, 1, 1, -1, -1, -1, 0, np.nan, 1])
    assert CN.run_of_state(st).tolist() == [0, 1, 2, 1, 2, 3, 1, 0, 1]


# ---------------------------------------------------------------- 성질 검사 (닫힌 해 · 이분법이 정의대로 교차를 만든다)
def test_de_cross_price_makes_dema_equal_ema():
    df = _synth()
    import auto_vwap as AV
    X = AV.compute(df[['o', 'h', 'l', 'c', 'v']], 1.0)
    cx = CN.cross_prices(X)
    t = len(df) - 1
    c2 = np.r_[df['c'].to_numpy(), cx['de_x'][t]]
    e1 = ema(c2, 20); e2 = ema(e1, 20)
    assert abs((2 * e1[-1] - e2[-1]) - e1[-1]) < 1e-6 * e1[-1]          # 다음 봉 종가 = C* → DEMA = EMA


def test_td_cross_price_makes_tema_equal_dema():
    df = _synth(seed=3)
    import auto_vwap as AV
    X = AV.compute(df[['o', 'h', 'l', 'c', 'v']], 1.0)
    cx = CN.cross_prices(X)
    t = len(df) - 1
    c2 = np.r_[df['c'].to_numpy(), cx['td_x'][t]]
    e1 = ema(c2, 20); e2 = ema(e1, 20); e3 = ema(e2, 20)
    assert abs((3 * e1[-1] - 3 * e2[-1] + e3[-1]) - (2 * e1[-1] - e2[-1])) < 1e-6 * e1[-1]


@pytest.mark.parametrize('seed', [1, 2, 5, 11])
def test_rsi_gold_dead_root(seed):
    """해 c' 에서 마지막 봉을 (o, max(h,c'), min(l,c'), c') 로 바꿔 전체 재계산하면 RSI = Signal."""
    df = _synth(seed=seed)
    o, h, l, c = [df[k].to_numpy(float) for k in 'ohlc']
    rsi, sig, gold, dead = CN.rsi_gold_dead(o, h, l, c)
    t = len(c) - 1
    assert np.isnan(gold[t]) or np.isnan(dead[t])                  # 한 상태만
    pct = gold[t] if np.isfinite(gold[t]) else dead[t]
    if not np.isfinite(pct):
        pytest.skip('해 없음(불가) 표본')
    # (구, 2026-12-04 이전 의미) assert (rsi[t] < sig[t]) == np.isfinite(gold[t])
    # 변경 2026-12-04: 골드 = RSI > Signal 일 때 하락 % (≤ 0), 데드 = RSI < Signal 일 때 상승 % (≥ 0)
    assert (rsi[t] > sig[t]) == np.isfinite(gold[t])
    assert (gold[t] <= 0) if np.isfinite(gold[t]) else (dead[t] >= 0)
    cp = c[t] * (1 + pct / 100)
    h2, l2, c2 = h.copy(), l.copy(), c.copy()
    h2[t] = max(h[t], cp); l2[t] = min(l[t], cp); c2[t] = cp
    r2, s2, _, _ = CN.rsi_gold_dead(o, h2, l2, c2)
    assert abs(r2[t] - s2[t]) < 1e-6


def test_rsi_matches_rsi_div_module():
    import rsi_div as RDV
    df = _synth(seed=9)
    o, h, l, c = [df[k].to_numpy(float) for k in 'ohlc']
    rsi, _, _, _ = CN.rsi_gold_dead(o, h, l, c)
    np.testing.assert_allclose(rsi, RDV.rsi_hlc3(h, l, c), equal_nan=True)


# ---------------------------------------------------------------- 시점 누수: 잘라서 계산한 값 = 전체로 계산한 값
def test_no_lookahead():
    df = _synth(n=420, seed=4)
    full = IN.frame(df, 1.0).set_index('date')
    for cut in (300, 360):
        part = IN.frame(df.iloc[:cut], 1.0).set_index('date')
        a, b = part.iloc[-1], full.loc[part.index[-1]]
        for col in IN.names():
            x, y = a[col], b[col]
            assert (pd.isna(x) and pd.isna(y)) or x == pytest.approx(y, rel=1e-9, abs=1e-9), (cut, col)


# ---------------------------------------------------------------- 열 사전 일치
def test_columns_unique_and_computed():
    n = IN.names()
    assert len(n) == len(set(n))
    R = CN.compute(_synth(n=300))
    missing = [c for c in n if c not in R]
    assert not missing, missing
    assert all(len(R[c]) == 300 for c in n)


def test_column_types_and_text_free():
    for name, ty, desc, src in IN.COLUMNS:
        assert ty in ('DOUBLE', 'SMALLINT', 'TINYINT'), name
        # (구) assert not name.endswith(('_raw', '_state', '_code', '_dir', '_color')), f'텍스트/상태 열 금지: {name}'
        # 예외(변경 2026-12-01: 상태 열 6개 추가): 승인된 6열만 TINYINT 상태 코드로 허용, 그 외 텍스트/상태 열은 여전히 금지
        if name.endswith(('_raw', '_state', '_code', '_dir', '_color')):
            assert name in APPROVED_STATE_COLS and ty == 'TINYINT', f'텍스트/상태 열 금지: {name}'
        assert desc and len(src) == 3


def test_pine_source_lines():
    """열 사전의 Pine 출처 줄에 표지 문자열이 있다(Pine 파일이 바뀌어 줄이 밀리면 실패 → 열 사전 갱신)."""
    for name, _, _, (f, ln, marker) in IN.COLUMNS:
        lines = open(os.path.join(REPO, 'pinescript', f), encoding='utf-8').read().split('\n')
        assert marker in lines[ln - 1], f'{name}: pinescript/{f}:{ln} 에 {marker!r} 없음'


def test_schema_spec_contains_ind_tables():
    sp = DS.spec()
    for t in IN.TABLES:
        assert [c for c, _ in sp[t]] == ['ticker', 'date'] + IN.names()
    assert IN.ddl('ind_daily').startswith('CREATE TABLE ind_daily (')


def test_readme_ind_dictionary_in_sync():
    txt = open(README, encoding='utf-8').read()
    m = re.search(r'<!-- BEGIN IND DICT -->\n(.*?)\n<!-- END IND DICT -->', txt, re.S)
    assert m, 'README 에 IND DICT 마커 없음'
    assert m.group(1).strip() == IN.dict_markdown().strip(), '`python research/db/ind_num.py --sync-readme` 실행 필요'


# ---------------------------------------------------------------- 상태 열 6개 (변경 2026-12-01)
def test_cross_weak_hand():
    # 골든(st=1) 전환가 p 가 종가 아래(base 대비 −): 틱 반올림(floor) 후 n<0 → 약화 아님 / p 가 종가 위(+) → n>0 → 약화
    c = np.array([100.0, 100.0, 100.0, 100.0, 100.0])
    st = np.array([1.0, 1.0, -1.0, -1.0, 1.0])
    p = np.array([95.0, 105.0, 105.0, 95.0, 100.04])
    up = ~(st > 0)
    w = CN.cross_weak(st, p, up, c, 1.0)
    assert list(w) == [False, True, False, True, False]     # 마지막: floor(100.04)=100 → n=0 → 약화 아님
    # 틱 반올림이 판정을 바꾸는 경우: 골든 · p=100.4 · 호가 5 → floor → 100 → n=0 → False (원값 +0.4% 로는 n=+4 → True 였을 것)
    assert not CN.cross_weak(np.array([1.0]), np.array([100.4]), np.array([False]), np.array([100.0]), 5.0)[0]
    # 데드(st=-1) · p=94.9 · 호가 5: up=True → ceil(94.9/5)=19 → 95 → n=-50 → 약화
    assert CN.cross_weak(np.array([-1.0]), np.array([94.9]), np.array([True]), np.array([100.0]), 5.0)[0]
    # 가드: NaN · base <= 0
    assert not CN.cross_weak(np.array([np.nan]), np.array([105.0]), np.array([False]), np.array([100.0]), 1.0)[0]
    assert not CN.cross_weak(np.array([1.0]), np.array([np.nan]), np.array([False]), np.array([100.0]), 1.0)[0]
    assert not CN.cross_weak(np.array([1.0]), np.array([105.0]), np.array([False]), np.array([0.0]), 1.0)[0]


def test_x_dir_code_hand():
    st = np.array([1.0, 1.0, -1.0, -1.0, 0.0, np.nan])
    p = np.array([95.0, 105.0, 105.0, 95.0, 105.0, 105.0])
    code = CN.x_dir_code(st, p, ~(st > 0), np.full(6, 100.0), 1.0)
    # 골든 · p<c → +2 / 골든 · p>c(약화) → +1 / 데드 · p>c → −2 / 데드 · p<c(약화) → −1 / 상태 0 · NaN → NaN
    assert code[:4].tolist() == [2.0, 1.0, -2.0, -1.0] and np.isnan(code[4:]).all()


def test_trend_state_code_hand():
    T = dict(ready=np.array([False, True, True, True, True, True, True]),
             up=np.array([True, True, True, True, False, False, False]),
             weak=np.array([False, False, True, False, True, False, False]),
             strong=np.array([False, False, False, True, False, True, False]))
    out = CN.trend_state_code(T)
    assert np.isnan(out[0])
    assert out[1:].tolist() == [2.0, 1.0, 3.0, -1.0, -3.0, -2.0]


def test_state_columns_values_and_consistency():
    df = _synth(n=900, seed=11)
    R = CN.compute(df, 10.0)
    for k in ('trend_s_state', 'trend_m_state', 'trend_l_state'):
        v = R[k][~np.isnan(R[k])]
        assert set(np.unique(v)) <= {-3.0, -2.0, -1.0, 1.0, 2.0, 3.0}
    for k in ('sonar_x_dir', 'td_x_dir', 'de_x_dir'):
        v = R[k][~np.isnan(R[k])]
        assert set(np.unique(v)) <= {-2.0, -1.0, 1.0, 2.0} and len(v) > 0
    # 크로스 봉(trend_*_bars = 0) 은 확립 전 → 부호만 있는 ±2
    for nm in ('trend_s', 'trend_m', 'trend_l'):
        cross = R[nm + '_bars'] == 0
        if cross.any():
            assert set(np.abs(R[nm + '_state'][cross])) == {2.0}
    # 교차 코드 부호 = 상태(Sonar): dir>0 ⇔ sonar_x_pct 가 있는 골든 상태 — Sonar 상태 0(NULL) 에서는 dir 도 NaN
    assert np.array_equal(np.isnan(R['sonar_x_dir']), np.isnan(R['sonar_x_pct']))


# ---------------------------------------------------------------- BBW 상태 열 2개 (변경 2026-12-03)
def test_bbw_squeeze_boundary_and_warmup():
    n = 5
    w = np.array([np.nan, 10.0, 9.0, 8.0, 7.0, 7.0 * 1.05, 7.0 * 1.05 * 1.0001, 6.0, np.nan, 6.0])
    sq = CN.bbw_squeeze(w, n=n, tol=5.0)
    # 0..4: bar_index < 5 → NULL. 5: 창 [1..5] 최저 7 → 7.35 ≤ 7×1.05 경계 포함 → 1
    assert np.isnan(sq[:5]).all()
    assert sq[5] == 1.0
    assert sq[6] == 0.0                     # 경계 바로 위 → 0
    assert sq[7] == 1.0                     # 새 최저 = 자기 자신 → 1
    assert np.isnan(sq[8])                  # bbw na → NULL
    assert np.isnan(sq[9])                  # 창 안에 na → lowest na → NULL
    # 허용치 0 이면 정확히 최저일 때만
    sq0 = CN.bbw_squeeze(np.array([5.0, 4.0, 4.0, 4.0001]), n=2, tol=0.0)
    assert np.isnan(sq0[:2]).all() and sq0[2] == 1.0 and sq0[3] == 0.0


def test_bbw_squeeze_warmup_uses_full_series():
    """bar_index 는 원천 첫 봉 기준: 앞 이력을 잘라 계산하면 워밍업 NULL 이 뒤로 밀린다(저장 구간 이전 이력으로 워밍업)."""
    c = _synth(n=300)['c'].to_numpy()
    w, _ = CN.bbw(c)
    full = CN.bbw_squeeze(w)
    # bbw 첫 값 = 봉 19 → 120봉 창이 bbw 로 다 차는 첫 봉 = 19 + 119 = 138 (bar_index ≥ 120 이어도 창에 na 가 있으면 lowest na → NULL)
    assert np.isnan(full[:138]).all() and np.isfinite(full[138:]).all()
    assert set(np.unique(full[138:])) <= {0.0, 1.0}
    # 저장 구간만 잘라 계산하면 워밍업이 다시 생긴다 → 원천 전 구간으로 계산 후 자르는 것이 맞다(ind_num.frame)
    cut = CN.bbw_squeeze(CN.bbw(c[150:])[0])
    assert np.isnan(cut[:138]).all() and np.array_equal(cut[138:], full[288:])


def test_bbw_color_code_branches():
    has = np.array([False, True, True, True, True, True, True, True, True])
    up = np.array([True, True, True, False, False, False, False, False, False])
    dn = np.array([False, False, False, True, True, False, False, False, False])
    uw = np.array([True, True, False, False, False, False, False, False, False])
    lw = np.array([False, False, False, True, False, False, False, False, False])
    sup = np.array([False, False, False, False, False, True, False, True, False])
    res = np.array([False, False, False, False, False, False, True, True, False])
    code = CN.bbw_color_code(has, up, dn, uw, lw, sup, res)
    assert np.isnan(code[0])                                   # VWAP 없음 → NULL
    assert code[1:].tolist() == [2.0, 1.0, -2.0, -1.0, 1.0, -1.0, 1.0, 0.0]
    # 상승 중 하단워킹(이론상 불가 조합이라도 Pine 식대로 '워킹' → +2), 평탄 중 상단/하단워킹 우선순위
    c2 = CN.bbw_color_code(np.array([True, True, True]), np.array([True, False, False]), np.array([False, False, False]),
                           np.array([False, True, False]), np.array([True, False, True]), np.array([False, False, True]), np.array([False, True, False]))
    assert c2.tolist() == [2.0, 1.0, -1.0]                     # 평탄: 상단워킹 > 저항, 하단워킹 > 지지


def test_vw_walk_latch_set_and_release():
    n = 10
    T, F = True, False
    has = np.array([T] * n); above = np.array([T] * n); up = np.array([T] * n); dn = np.array([F] * n)
    uf = np.zeros(n, bool); lr = np.zeros(n, bool)
    ub = np.zeros(n, bool); db = np.zeros(n, bool)
    ub[1] = True; uf[4] = True                                 # 1 에서 상방 돌파 → 1 유지 → 4 에서 상단2 하락으로 해제
    out = CN.vw_walk_latch(has, uf, lr, above, up, dn, ub, db)
    assert out.tolist() == [0, 1, 1, 1, 0, 0, 0, 0, 0, 0]
    # 해제 조건 각각(1 래치): VWAP 없음 · VWAP 아래 · 비상승
    for k in ('has', 'above', 'up'):
        a = dict(has=has.copy(), above=above.copy(), up=up.copy())
        a[k][3] = False
        o = CN.vw_walk_latch(a['has'], np.zeros(n, bool), lr, a['above'], a['up'], dn, ub, db)
        assert o[2] == 1 and o[3] == 0 and o[4] == 0, k
    # −1 래치: 하방 돌파 후 하단2 상승 · VWAP 위 · 비하락 각각으로 해제
    below = np.zeros(n, bool); dn2 = np.ones(n, bool); up2 = np.zeros(n, bool)
    db2 = np.zeros(n, bool); db2[1] = True
    for k in ('lr', 'above', 'dn'):
        a = dict(lr=np.zeros(n, bool), above=below.copy(), dn=dn2.copy())
        if k == 'dn':
            a['dn'][3] = False
        else:
            a[k][3] = True
        o = CN.vw_walk_latch(has, np.zeros(n, bool), a['lr'], a['above'], up2, a['dn'], np.zeros(n, bool), db2)
        assert o[1] == -1 and o[2] == -1 and o[3] == 0, k
    # 같은 봉에서 해제 후 돌파 → 다시 설정(해제가 먼저, 돌파가 나중)
    ub3 = np.zeros(n, bool); ub3[1] = True; ub3[4] = True
    o = CN.vw_walk_latch(has, uf, lr, above, up, dn, ub3, db)
    assert o[4] == 1


def test_bbw_vwap_matches_auto_vwap_set():
    """BBW Pine 이식 VWAP(최근 20봉 · hlc3 · 로그 σ) = auto_vwap.vwap_set(같은 Pine 누적-차분) — 소스 > 0 · 거래량 유효 구간."""
    import auto_vwap as AV
    df = _synth(n=400, seed=21)
    h, l, c, v = [df[k].to_numpy(float) for k in 'hlcv']
    B = CN.bbw_vwap(h, l, c, v)
    A = AV.vwap_set((h + l + c) / 3, v, 20)
    for kb, ka in (('vw', 'vw'), ('u1', 'u1'), ('l1', 'l1'), ('u2', 'u2'), ('l2', 'l2')):
        np.testing.assert_allclose(B[kb], A[ka], rtol=1e-12, equal_nan=True)
    assert B['has'].all()


def test_bbw_vwap_volume_na_and_zero():
    h = np.full(30, 11.0); l = np.full(30, 9.0); c = np.full(30, 10.0)
    v = np.full(30, 100.0); v[:3] = 0.0
    B = CN.bbw_vwap(h, l, c, v, n=5)
    assert not B['has'][:3].any() and B['has'][3:].all()      # 창 거래량 0 → VWAP 없음
    v2 = np.full(30, 100.0); v2[10] = np.nan
    B2 = CN.bbw_vwap(h, l, c, v2, n=5)
    assert B2['has'][:10].all() and not B2['has'][10:].any()   # 거래량 na → 누적 na → 이후 계산 불가(Pine 과 같음)
    code = CN.bbw_color(c, h, l, c, v2)
    assert np.isnan(code[10:]).all() and np.isfinite(code[:10]).all()


def test_bbw_state_columns_values():
    df = _synth(n=900, seed=13)
    R = CN.compute(df, 10.0)
    sq, col = R['bbw_squeeze'], R['bbw_color']
    assert set(np.unique(sq[~np.isnan(sq)])) <= {0.0, 1.0} and (sq == 1).any()
    assert np.isnan(sq[:138]).all() and np.isfinite(sq[138:]).all()
    assert set(np.unique(col[~np.isnan(col)])) <= {-2.0, -1.0, 0.0, 1.0, 2.0}
    assert np.isfinite(col).all()                                # 거래량 > 0 → 첫 봉부터 VWAP 있음


def _mini_db(path, frames):
    """ADDCOLS 없는 ind_* 표 + meta 만 가진 작은 DB(본 DB 의 2026-12-02 상태 흉내)."""
    import duckdb
    import build as BD
    con = duckdb.connect(path)
    con.execute('CREATE TABLE meta (key VARCHAR, value VARCHAR)')
    sp = DS.spec()
    for t in IN.TABLES:
        base = set(BD._addcols_names())   # 2026-12-04 MACD 6열 등 그 뒤에 붙은 열은 2026-12-02 DB 에 없었다
        cols = [(n, ty) for n, ty in sp[t] if n not in BD.ADDCOLS and (n in base or n in ('ticker', 'date'))]   # (구) n not in BD.ADDCOLS
        con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in cols)})")
        df = DS._conv(frames[t], cols)
        sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                        (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in cols)
        con.register('_s', df)
        con.execute(f'INSERT INTO {t} SELECT {sel} FROM _s')
        con.unregister('_s')
    con.close()


def test_build_addcols_keeps_old_columns_and_fills_new(tmp_path):
    """build.py --ind-addcols 경로(변경 2026-12-03): 기존 열 해시 불변 · 새 열 = 계산값 · 재실행 차단 · 원천 불일치(drift) 시 DB 변경 없이 중단."""
    import types
    import duckdb
    import build as BD
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    path = str(tmp_path / 'mini.duckdb')
    _mini_db(path, fr)
    a = types.SimpleNamespace(out=path, tickers='', allow_drift=False)
    # drift: 기존 열 값 하나를 바꾼 재계산 → 중단, DB 불변
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'bbw'] += 1.0
    BD._precheck_addcols(a)
    with pytest.raises(SystemExit):
        BD._load_addcols(a, bad, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert 'bbw_squeeze' not in BD._ind_cols(con, 'ind_daily')
    old = BD._ind_cols(con, 'ind_daily')
    h0 = BD._old_hash(con, 'ind_daily', old)
    con.close()
    # 정상
    BD._precheck_addcols(a)
    BD._load_addcols(a, fr, ['x'], 0, 0)
    con = duckdb.connect(path, read_only=True)
    assert BD._ind_cols(con, 'ind_daily') == ['ticker', 'date'] + BD._addcols_names()   # (구) + IN.names()
    assert BD._old_hash(con, 'ind_daily', old) == h0
    got = con.execute('SELECT bbw_squeeze, bbw_color FROM ind_daily ORDER BY date').df()
    con.close()
    for c in BD.ADDCOLS:
        exp = fr['ind_daily'][c].to_numpy(float)
        g = got[c].to_numpy(float)
        assert np.array_equal(np.isnan(exp), np.isnan(g)) and np.array_equal(exp[~np.isnan(exp)], g[~np.isnan(g)])
    with pytest.raises(SystemExit):
        BD._precheck_addcols(a)          # 재실행 차단(덮어쓰기 금지)


# ---------------------------------------------------------------- 코드 리뷰 권고 2 (2026-12-03): Pine 직역 참조 구현 대조 · addcols 실패 경로
def _ref_bbw_color(O, H, L, C, V, n=20):
    """bollinger-band-width.pine 112~220 을 봉 단위 루프로 직역(Recent Bars · hlc3 · Log · 1.0/2.0). chart_num.bbw_color(벡터) 대조용."""
    import math
    nan = float('nan')
    isn = lambda x: x != x
    N = len(C)
    keys = ('pv', 'v', 'p2v', 'lpv', 'l2v', 'inv')
    cur = dict.fromkeys(keys, 0.0); hist = []
    vw, u1, l1, u2, l2, has = [], [], [], [], [], []
    for i in range(N):
        s = (H[i] + L[i] + C[i]) / 3; lg = math.log(s) if s > 0 else nan
        cur['pv'] += s * V[i]; cur['v'] += V[i]; cur['p2v'] += s * s * V[i]
        cur['lpv'] += 0.0 if isn(lg) else lg * V[i]; cur['l2v'] += 0.0 if isn(lg) else lg * lg * V[i]
        cur['inv'] += V[i] if isn(lg) else 0.0
        hist.append(dict(cur))
        anc = hist[i - n] if i >= n else None
        g = {k: cur[k] - ((0.0 if isn(anc[k]) else anc[k]) if anc else 0.0) for k in keys}
        v_ = a1 = b1 = a2 = b2 = nan
        calc = (not isn(g['v'])) and g['v'] > 0
        if calc:
            v_ = g['pv'] / g['v']
            sd = math.sqrt(max(g['l2v'] / g['v'] - (g['lpv'] / g['v']) ** 2, 0))
            if g['inv'] == 0 and v_ > 0:
                a1, b1, a2, b2 = v_ * math.exp(sd), v_ * math.exp(-sd), v_ * math.exp(2 * sd), v_ * math.exp(-2 * sd)
        vw.append(v_); u1.append(a1); l1.append(b1); u2.append(a2); l2.append(b2); has.append(calc and not isn(v_))
    bw = lambda j: (u2[j] - l2[j]) if (j >= 0 and has[j] and not isn(u2[j]) and not isn(l2[j])) else nan
    walk = 0; con_h = []; out = []
    for i in range(N):
        h_, c = has[i], C[i]
        above = h_ and c > vw[i]
        nl = h_ and not isn(l1[i]) and c < l1[i]
        nu = h_ and not isn(u1[i]) and c > u1[i]
        b, b5 = bw(i), bw(i - 5)
        sl = vw[i] - vw[i - 5] if (h_ and i >= 5 and not isn(vw[i - 5])) else nan
        th = b * 0.03 if not isn(b) else nan
        up = not isn(sl) and not isn(th) and sl > th
        dn = not isn(sl) and not isn(th) and sl < -th
        fl = h_ and not up and not dn
        bexp = h_ and not isn(b5) and b > b5
        bcon = h_ and not isn(b5) and b < b5
        con_h.append(bcon)
        pre = bcon or fl or (i >= 1 and con_h[i - 1]) or (i >= 2 and con_h[i - 2])
        ub = pre and c > O[i] and not isn(u2[i]) and c > u2[i]
        db = pre and c < O[i] and not isn(l2[i]) and c < l2[i]
        l2o = l2[i - 3] if i >= 3 else nan; u2o = u2[i - 3] if i >= 3 else nan
        lr = h_ and not isn(l2o) and l2[i] > l2o
        uf = h_ and not isn(u2o) and u2[i] < u2o
        if walk == 1 and ((not h_) or uf or (not above) or (not up)):
            walk = 0
        if walk == -1 and ((not h_) or lr or above or (not dn)):
            walk = 0
        if ub:
            walk = 1
        if db:
            walk = -1
        uw = (walk == 1 or (bexp and up and nu)) and above and up
        lw = (walk == -1 or (bexp and dn and nl)) and (not above) and dn
        sp = (not uw) and (not lw) and (bcon or fl) and nl
        rs = (not uw) and (not lw) and (bcon or fl) and nu
        if not h_:
            code = nan
        elif up:
            code = 2 if (uw or lw) else 1
        elif dn:
            code = -2 if (uw or lw) else -1
        elif uw:
            code = 1
        elif lw:
            code = -1
        elif sp:
            code = 1
        elif rs:
            code = -1
        else:
            code = 0
        out.append(code)
    return np.array(out, float)


@pytest.mark.parametrize('seed', [13, 21, 33])
def test_bbw_color_matches_pine_literal_reference(seed):
    df = _synth(n=900, seed=seed)
    o, h, l, c, v = [df[k].to_numpy(float) for k in 'ohlcv']
    v[50:53] = 0.0                                   # 창 거래량이 0 이 되지는 않지만 누적 경로를 흔든다
    got = CN.bbw_color(o, h, l, c, v)
    ref = _ref_bbw_color(o, h, l, c, v)
    assert np.array_equal(np.isnan(got), np.isnan(ref))
    assert np.array_equal(got[~np.isnan(got)], ref[~np.isnan(ref)])
    assert set(np.unique(got[~np.isnan(got)])) == {-2.0, -1.0, 0.0, 1.0, 2.0}   # 5개 코드 모두 출현


def test_bbw_color_reference_volume_na():
    df = _synth(n=200, seed=2)
    o, h, l, c, v = [df[k].to_numpy(float) for k in 'ohlcv']
    v[120] = np.nan
    got, ref = CN.bbw_color(o, h, l, c, v), _ref_bbw_color(o, h, l, c, v)
    assert np.array_equal(np.isnan(got), np.isnan(ref)) and np.isnan(got[120:]).all()
    assert np.array_equal(got[:120], ref[:120])


def _mini_setup(tmp_path, name):
    d = _synth(n=500, seed=5)
    fr = {'ind_daily': IN.frame(d, 10.0).assign(ticker='000001'), 'ind_weekly': IN.frame(d.iloc[::5], 10.0).assign(ticker='000001')}
    path = str(tmp_path / name)
    _mini_db(path, fr)
    return fr, path


def _all_hash(path):
    import duckdb
    import build as BD
    con = duckdb.connect(path, read_only=True)
    try:
        return {t: (BD._ind_cols(con, t), BD._old_hash(con, t, BD._ind_cols(con, t))) for t in IN.TABLES}, \
            con.execute('SELECT * FROM meta ORDER BY key').fetchall()
    finally:
        con.close()


def test_build_addcols_allow_drift_records_meta(tmp_path):
    import types
    import json
    import duckdb
    import build as BD
    fr, path = _mini_setup(tmp_path, 'drift.duckdb')
    bad = {k: v.copy() for k, v in fr.items()}
    bad['ind_daily'].loc[300, 'bbw'] += 1.0
    old_cols, h_before = _all_hash(path)[0]['ind_daily']
    a = types.SimpleNamespace(out=path, tickers='', allow_drift=True, backup=str(tmp_path / 'bk.duckdb'))
    BD._load_addcols(a, bad, ['x'], 0, 0)
    assert os.path.exists(a.backup)                                      # 쓰기 전 백업
    con = duckdb.connect(path, read_only=True)
    meta = dict(con.execute('SELECT * FROM meta').fetchall())
    assert BD._old_hash(con, 'ind_daily', old_cols) == h_before == _all_hash(a.backup)[0]['ind_daily'][1]   # 기존 열은 drift 값으로 바뀌지 않음
    con.close()
    assert meta['ind_addcols_allow_drift'] == 'true'
    assert json.loads(meta['ind_addcols_drift'])['ind_daily']['mismatch'] == {'bbw': 1}
    assert meta['ind_addcols_backup'] == a.backup
    # (구) == '66' — 2026-12-09 ma 6열이 열 사전에서 폐지(변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제)되어 BBW 경로 기준 열 수(열 사전 앞부분 bbw_color 까지)는 60.
    #     이 경로(--ind-addcols)는 2026-12-03 BBW 적재 전용 기록 경로로, 본 DB 에는 이미 적용돼 다시 실행되지 않는다.
    assert 'ind_addcols_at' in meta and meta['ind_columns'] == str(len(BD._addcols_names())) == '60'   # 2026-12-04: BBW 경로 기준 열 수 고정
    # 백업 파일이 이미 있으면 중단
    fr2, path2 = _mini_setup(tmp_path, 'drift2.duckdb')
    a2 = types.SimpleNamespace(out=path2, tickers='', allow_drift=False, backup=a.backup)
    before = _all_hash(path2)
    with pytest.raises(SystemExit):
        BD._load_addcols(a2, fr2, ['x'], 0, 0)
    assert _all_hash(path2) == before


@pytest.mark.parametrize('which', ['only_db', 'only_new'])
def test_build_addcols_key_mismatch_aborts_even_with_allow_drift(tmp_path, which):
    import types
    import build as BD
    fr, path = _mini_setup(tmp_path, f'key_{which}.duckdb')
    T = {k: v.copy() for k, v in fr.items()}
    if which == 'only_db':
        T['ind_daily'] = T['ind_daily'].drop(index=400).reset_index(drop=True)
    else:
        extra = T['ind_daily'].iloc[[-1]].copy(); extra['date'] = extra['date'] + pd.Timedelta(days=3)
        T['ind_daily'] = pd.concat([T['ind_daily'], extra], ignore_index=True)
    before = _all_hash(path)
    a = types.SimpleNamespace(out=path, tickers='', allow_drift=True, backup='')
    with pytest.raises(SystemExit):
        BD._load_addcols(a, T, ['x'], 0, 0)
    assert _all_hash(path) == before


def test_build_addcols_exception_in_transaction_rolls_back(tmp_path, monkeypatch):
    import types
    import build as BD
    fr, path = _mini_setup(tmp_path, 'rb.duckdb')
    before = _all_hash(path)

    def boom():
        raise RuntimeError('트랜잭션 중 실패 모의')
    monkeypatch.setattr(BD, 'git_rev', boom)          # ALTER · UPDATE 뒤, COMMIT 전에 호출됨
    a = types.SimpleNamespace(out=path, tickers='', allow_drift=False, backup='')
    with pytest.raises(RuntimeError):
        BD._load_addcols(a, fr, ['x'], 0, 0)
    assert _all_hash(path) == before                  # 열 추가 · 값 · meta 모두 원상태
    BD._precheck_addcols(a)                           # 다시 실행 가능(열 없음)


def test_build_cli_allow_drift_requires_addcols(monkeypatch):
    import sys
    import build as BD
    monkeypatch.setattr(sys, 'argv', ['build.py', '--allow-drift', '--out', '/nonexistent.duckdb'])
    with pytest.raises(SystemExit, match='--ind-addcols'):
        BD.main()
