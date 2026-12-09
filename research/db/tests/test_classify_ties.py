"""① 우선주 분류는 코드 끝자리로만 ② 수정주가 이벤트 경계 동률 유지(부동소수 2e-13 깨짐 회귀)."""
import numpy as np
import pandas as pd

import prep as PR
import universe as UN


def test_preferred_by_code_only():
    # listing 이 '우선주'(사명 끝 '우' 추정)라도 코드 끝자리 0 이면 보통주: 에코글로우 · 이오플로우 · 성우 · 연우
    for t, nm in (('159910', '에코글로우'), ('294090', '이오플로우'), ('458650', '성우'), ('115960', '연우')):
        assert UN.classify(t, nm, '우선주') == '보통주'
    # 코드 끝자리 ≠ 0 이면 listing 이 보통주라 해도 우선주 / 진짜 우선주는 그대로
    assert UN.classify('005935', '삼성전자우', '우선주') == '우선주'
    assert UN.classify('00593K', '어떤우', '보통주') == '우선주'
    # SPAC · 리츠는 그대로
    assert UN.classify('123450', 'OO스팩', 'SPAC') == 'SPAC'


def _frame(close, cmp_, vol=None):
    idx = pd.bdate_range('2024-01-02', periods=len(close))
    return pd.DataFrame(dict(date=idx, ticker='X', name='x', mkt='KOSPI', sect_tp='', o=close, h=np.array(close) + 5, l=np.array(close) - 5, c=close,
                             cmp=cmp_, vol=vol or [100] * len(close), trdval=1.0, mktcap=1.0, shares=1.0, source='krx_openapi'))


def test_event_boundary_tie_exact_non_snapped():
    # 권리락(f = 0.8 근처, 스냅 안 됨): 이벤트일 종가 = 기준가(cmp = 0) → 조정 후 전일 종가 = 당일 종가 정확히 같아야 함(부동소수 노이즈 금지)
    # 기준가 = 직전 종가 × 0.8123 을 호가 반올림한 정수로 둔다
    prev = 12345
    base = int(round(prev * 0.8123))
    g = _frame([12000, prev, base, base, base + 100], [0, 345, 0, 0, 100])
    b, ev = PR.adjust(g)
    assert len(ev) == 1 and ev['snapped'].iloc[0] == 0
    assert b['c'].iloc[1] == b['c'].iloc[2]                     # 정확한 동률(==)
    assert b['c'].iloc[2] == b['c'].iloc[3]


def test_consecutive_events_keep_ties():
    # 이벤트일이 연속(t=2, t=3): 두 경계 모두 종가 동률(cmp = 0) 유지
    g = _frame([10000, 10000, 8100, 7300, 7300], [0, 0, 0, 0, 0])
    b, ev = PR.adjust(g)
    assert len(ev) == 2
    c = b['c'].to_numpy()
    assert c[1] == c[2] == c[3] == c[4] and c[0] == c[1]


def test_event_day_return_equals_krx_return():
    # 이벤트일 조정 수익률 = c_t / base_t − 1 (KRX 등락), 스냅 오차가 종가에 남지 않음
    g = _frame([1000, 1000, 201, 205], [0, 0, 1, 4])             # 5:1 분할, 기준가 = 200
    b, ev = PR.adjust(g)
    assert abs(b['c'].iloc[2] / b['c'].iloc[1] - 1 - 1 / 200) < 1e-12


# ---- 경계 고정 테스트 (코드 리뷰 권고 반영) -------------------------------------------------------------
def test_snap_error_moves_to_previous_bar():
    # 종가 [1000, 1000, 205], 전일대비 [0, 0, 4] → 기준가 201, f_raw 0.201 → 0.2 로 스냅
    g = _frame([1000, 1000, 205], [0, 0, 4])
    b, ev = PR.adjust(g)
    assert ev['snapped'].iloc[0] == 1 and abs(ev['factor'].iloc[0] - 0.2) < 1e-15
    # 단언 1: 이벤트일 수익률 = c_2 / base_2 − 1 (스냅 오차가 이벤트일 수익률에 없음)
    assert abs(b['c'].iloc[2] / b['c'].iloc[1] - 1 - (205 / 201 - 1)) < 1e-12
    # 단언 2: 직전 봉은 h ≥ max(o, c), l ≤ min(o, c) 이고 o 는 그대로(1000 × 0.2)
    for i in (0, 1):
        assert b['h'].iloc[i] >= max(b['o'].iloc[i], b['c'].iloc[i]) and b['l'].iloc[i] <= min(b['o'].iloc[i], b['c'].iloc[i])
        assert abs(b['o'].iloc[i] - 1000 * 0.2) < 1e-12
    # 스냅 오차는 직전 봉으로 이동: c 가 c_raw × adj_f 와 다르다
    assert abs(b['c'].iloc[1] - b['c_raw'].iloc[1] * b['adj_f'].iloc[1]) > 0.5


def test_multiple_prev_bars_same_raw_close_propagate_to_seg0():
    # 원종가가 같은 앞 봉 3개(seg0 = 0 까지): 모두 이벤트일 종가와 같은 값, 다른 원종가 봉(0번)은 영향 없음
    g = _frame([900, 1000, 1000, 1000, 800], [0, 100, 0, 0, 0])      # 4번 이벤트: 기준가 800 (직전 1000 → f 0.8)
    b, ev = PR.adjust(g)
    assert len(ev) == 1
    c = b['c'].to_numpy()
    assert c[1] == c[2] == c[3] == c[4] and c[0] != c[1]
    assert abs(c[0] - 900 * 0.8) < 1e-9                              # 이벤트와 무관한 봉은 원래 곱 그대로


def test_propagation_stops_at_previous_event_segment():
    # 두 이벤트(2번, 5번): 5번 이벤트의 전파는 직전 이벤트일(2번)에서 멈추고 1번 봉은 2번 이벤트만 따름
    g = _frame([1000, 1000, 500, 500, 500, 250], [0, 0, 0, 0, 0, 0])
    b, ev = PR.adjust(g)
    assert len(ev) == 2
    c = b['c'].to_numpy()
    assert c[0] == c[1] == c[2] == c[3] == c[4] == c[5] == 250.0       # 모든 경계 동률(cmp = 0)


def test_halted_bar_between_events_is_skipped():
    # 거래정지 봉(o = 0)은 제외되고, 정지 전후 이벤트 경계는 직전 유효 봉 기준으로 동률 유지
    g = _frame([1000, 1000, 500, 500], [0, 0, 0, 0])
    g.loc[1, ['o', 'h', 'l']] = 0; g.loc[1, 'vol'] = 0                # 정지: 시가 0, 종가 = 직전 종가
    b, ev = PR.adjust(g)
    assert len(b) == 3 and len(ev) == 1
    assert b['c'].iloc[0] == b['c'].iloc[1] == b['c'].iloc[2]


def test_no_events_values_unchanged():
    g = _frame([1000, 1010, 1005, 1020], [0, 10, -5, 15])
    b, ev = PR.adjust(g)
    assert len(ev) == 0
    assert (b['c'].to_numpy() == g['c'].to_numpy()).all() and (b['o'].to_numpy() == g['o'].to_numpy()).all()
    assert (b['h'].to_numpy() == g['h'].to_numpy()).all() and (b['adj_f'].to_numpy() == 1.0).all()


def test_event_on_last_bar_and_on_index_1():
    # 인덱스 1 이벤트(앞 봉 0번 하나)와 마지막 봉 이벤트(인덱스 2)
    g = _frame([1000, 500, 250], [0, 0, 0])
    b, ev = PR.adjust(g)
    assert len(ev) == 2
    assert list(b['c'].to_numpy()) == [250.0, 250.0, 250.0]
    assert list(b['adj_f'].round(6)) == [0.25, 0.5, 1.0]
