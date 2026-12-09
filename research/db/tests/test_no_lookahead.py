"""미래 정보 없음: t 에서 자른 데이터로 계산한 t 봉 지표 수치(ind_*) = 전체 데이터 계산의 t 봉 값. 주봉은 마감 주만.
(2026-11-30: feat_* 차트 문자열 기준 → ind_* 수치 기준으로 전환 — 같은 truncation 검증, 대상 열은 ind_num.names() 전부)"""
import numpy as np
import pandas as pd
import pytest

import ind_num as IN
import prep as PR
import config as C  # noqa: F401  (sys.path 에 엔진 경로 추가)


def synth(n=700, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range('2021-01-04', periods=n)
    ret = rng.normal(0, 0.02, n)
    c = 10000 * np.exp(np.cumsum(ret))
    o = c * (1 + rng.normal(0, 0.005, n)); h = np.maximum(o, c) * (1 + abs(rng.normal(0, 0.006, n))); l = np.minimum(o, c) * (1 - abs(rng.normal(0, 0.006, n)))
    v = rng.integers(10_000, 200_000, n).astype(float)
    return pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v, trdval=v * c, c_raw=c, adj_f=1.0, mktcap=1.0, source='x'), index=idx)


def _same(a, b, ctx):
    for col in IN.names():
        x, y = a[col], b[col]
        assert (pd.isna(x) and pd.isna(y)) or x == pytest.approx(y, rel=1e-9, abs=1e-9), (ctx, col, x, y)


def test_daily_truncation_equals_full():
    """t 에서 자른 데이터로 계산한 t 봉 지표 수치(ind_daily 전 열) = 전체 데이터 계산의 t 봉 값 (구 feat 차트 문자열 검증 대체, 열 범위는 같거나 넓음)."""
    d = synth()[['o', 'h', 'l', 'c', 'v']]
    full = IN.frame(d, 10.0).set_index('date')
    for t in (400, 523, 640, 699):
        part = IN.frame(d.iloc[:t + 1], 10.0).set_index('date')
        assert part.index[-1] == d.index[t]
        _same(part.iloc[-1], full.loc[d.index[t]], ('daily', t))


def test_weekly_only_closed_weeks_and_no_leak():
    d = synth()
    # 수요일에서 자르면 그 주는 미완성 → 마지막 주봉 라벨은 직전 주 금요일
    t_wed = [i for i, x in enumerate(d.index) if x.weekday() == 2][60]
    w = PR.weekly(d.iloc[:t_wed + 1])
    assert w.index[-1] < d.index[t_wed] and w.index[-1].weekday() == 4 and w.index[-1].isocalendar()[1] != d.index[t_wed].isocalendar()[1]
    # 마감 주 라벨 t 의 ind_weekly 값: 전체로 집계한 주봉에서 그 주 이전까지만 자른 계산 = 전체 계산
    wf = PR.weekly(d)
    tw = 80
    cols = ['o', 'h', 'l', 'c', 'v']
    full = IN.frame(wf[cols], 10.0).set_index('date')
    wc = PR.weekly(d[d.index <= wf.index[tw]])
    assert len(wc) == tw + 1 and wc.index[-1] == wf.index[tw]
    cut = IN.frame(wc[cols], 10.0).set_index('date')
    _same(cut.iloc[-1], full.loc[wf.index[tw]], ('weekly', tw))


def test_adjust_split_event():
    # 2:1 분할(기준가 = 전일 종가/2): 이전 봉 가격 × 0.5, 거래량 × 2
    idx = pd.bdate_range('2024-01-02', periods=4)
    g = pd.DataFrame(dict(date=idx, ticker='X', name='x', mkt='KOSPI', sect_tp='', o=[1000, 1010, 500, 505], h=[1010, 1020, 510, 510],
                          l=[990, 1000, 495, 500], c=[1000, 1010, 505, 508], cmp=[0, 10, 0, 3], vol=[100, 100, 200, 200],
                          trdval=1.0, mktcap=1.0, shares=1.0, source='krx_openapi'))
    # t=2 기준가 = 505 - 0 = 505 ≠ 직전 종가 1010 → f = 0.5 (참고: cmp 는 기준가 대비 등락)
    b, ev = PR.adjust(g)
    assert list(ev['factor']) == [0.5]
    assert abs(b['c'].iloc[0] - 500.0) < 1e-9 and abs(b['v'].iloc[0] - 200.0) < 1e-9 and abs(b['c'].iloc[3] - 508) < 1e-9


def test_adjust_split_snap_rounding():
    # 5:1 분할, 기준가 호가 반올림으로 f = 0.2007 → 정확한 0.2 로 스냅
    assert PR.snap_ratio(0.2007) == 0.2
    assert PR.snap_ratio(0.98) == 0.98            # 배당락급(|f-1| < 0.1)은 스냅 안 함
    assert PR.snap_ratio(0.64) == 0.64            # p/q 에 안 맞는 권리락은 그대로


def test_adjust_split_5to1_continuity_and_invariants():
    # 5:1 분할: 기준가 = 전일 종가/5. 이전 가격 × F(=0.2), 거래량 ÷ F(=×5), 분할 전후 연속, 가격 × 거래량(거래대금) 불변
    idx = pd.bdate_range('2024-01-02', periods=5)
    c = [1000, 1020, 204, 206, 210]          # 분할일 종가 204 (전일 1020 → 기준가 204, 등락 0)
    g = pd.DataFrame(dict(date=idx, ticker='X', name='x', mkt='KOSPI', sect_tp='', o=[1000, 1010, 204, 205, 208], h=[1010, 1030, 208, 208, 212],
                          l=[990, 1000, 200, 203, 206], c=c, cmp=[0, 20, 0, 2, 4], vol=[100, 100, 500, 500, 500],
                          trdval=1.0, mktcap=1.0, shares=1.0, source='krx_openapi'))
    b, ev = PR.adjust(g)
    assert list(ev['factor']) == [0.2] and len(ev) == 1
    F = [0.2, 0.2, 1, 1, 1]
    for i in range(5):
        assert abs(b['c'].iloc[i] - g['c'].iloc[i] * F[i]) < 1e-9 and abs(b['o'].iloc[i] - g['o'].iloc[i] * F[i]) < 1e-9
        assert abs(b['v'].iloc[i] - g['vol'].iloc[i] / F[i]) < 1e-9
        assert abs(b['c'].iloc[i] * b['v'].iloc[i] - g['c'].iloc[i] * g['vol'].iloc[i]) < 1e-6      # c × v 불변
    assert abs(b['c'].iloc[1] - b['c'].iloc[2]) / b['c'].iloc[2] < 0.01                              # 연속(204 vs 204)
    assert list(b['adj_f'].round(6)) == F


def test_full_schema_has_only_approved_tables_and_no_views():
    """전체 빌드 스키마(DS.create_all) = 승인 표 9개뿐, VIEW 0 (2026-11-30 정리: feat/sig/market/VIEW 생성 경로 제거 회귀 방지)."""
    import duckdb
    import dbschema as DS
    con = duckdb.connect(':memory:'); DS.create_all(con)
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE'").fetchall()}
    views = con.execute("SELECT table_name FROM information_schema.tables WHERE table_type = 'VIEW'").fetchall()
    assert tables == {'bars_daily', 'bars_weekly', 'symbols', 'price_events', 'meta', 'status_daily', 'universe_monthly', 'ind_daily', 'ind_weekly'}
    assert views == []
