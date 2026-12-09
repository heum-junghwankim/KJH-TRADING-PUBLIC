"""RSI(hlc3, 14) · RSI 다이버전스 열 (변경 2026-11-22: RSI 다이버전스 열) — 손계산 · A안 · 시점 누수 · 주봉."""
import numpy as np
import pandas as pd
import pytest

import prep as PR
import rsi_div as RD
from tests.test_no_lookahead import synth


def test_rsi_hand_calc_len3():
    # hlc3 = 10,11,10,12,13 → 변화 +1,-1,+2,+1. RMA(3) 시드 = 처음 3개 변화의 SMA
    p = np.array([10., 11., 10., 12., 13.])
    r = RD.rsi_hlc3(p, p, p, n=3)
    assert np.isnan(r[:3]).all()
    assert r[3] == pytest.approx(75.0)                        # up=(1+0+2)/3=1, dn=(0+1+0)/3=1/3 → 100-100/(1+3)
    up4, dn4 = (1 * 2 + 1) / 3, (1 / 3 * 2 + 0) / 3
    assert r[4] == pytest.approx(100 - 100 / (1 + up4 / dn4))  # 81.818...


def test_rsi_hlc3_uses_all_three_and_saturates():
    h = np.array([11., 12, 13, 14, 15, 16]); l = np.array([9., 10, 11, 12, 13, 14]); c = np.array([10., 11, 12, 13, 14, 15])
    r = RD.rsi_hlc3(h, l, c, n=3)
    assert r[3] == 100.0 and r[5] == 100.0                    # 하락 없음 → 100 (Pine: down == 0 → 100)
    r2 = RD.rsi_hlc3(-h + 30, -l + 30, -c + 30, n=3)
    assert r2[3] == 0.0                                       # 상승 없음 → 0


def _case(osc_pts, low_pts=None, high_pts=None, n=30, monkeypatch=None, **kw):
    osc = np.full(n, 50.0)
    for i, v in osc_pts.items():
        osc[i] = v
    l = np.full(n, 20.0); h = np.full(n, 30.0); c = np.full(n, 25.0)
    for i, v in (low_pts or {}).items():
        l[i] = v
    for i, v in (high_pts or {}).items():
        h[i] = v
    monkeypatch.setattr(RD, 'rsi_hlc3', lambda *a, **k: osc)
    return RD.rsi_div(h, l, c, **kw)


def test_bull_signal_on_confirm_bar_not_pivot_bar(monkeypatch):
    # 저점 피벗 8(RSI 25, 저가 10) → 15(RSI 35, 저가 9): 간격 7, RSI 상승 · 저가 하락 · 첫 RSI <= 30
    r = _case({8: 25., 15: 35.}, low_pts={8: 10., 15: 9.}, monkeypatch=monkeypatch)
    assert r['bull'].sum() == 1 and r['bull'][16] == 1 and r['bull'][15] == 0   # 신호 = 피벗(15) + lbR(1)
    assert r['bull_p1_rsi'][16] == 25.0 and r['bull_gap'][16] == 7
    assert r['bear'].sum() == 0 and np.isnan(r['bull_p1_rsi'][15])


def test_bull_blocked_by_a_condition_and_enabled_when_off(monkeypatch):
    pts = dict(osc_pts={8: 35., 15: 45.}, low_pts={8: 10., 15: 9.})
    assert _case(**pts, monkeypatch=monkeypatch)['bull'].sum() == 0              # 첫 피벗 RSI 35 > 30 → A안으로 막힘
    assert _case(**pts, monkeypatch=monkeypatch, require_obos=False)['bull'][16] == 1   # A안 끄면 성립
    # 경계 30 포함
    assert _case({8: 30., 15: 40.}, low_pts={8: 10., 15: 9.}, monkeypatch=monkeypatch)['bull'][16] == 1


def test_bear_signal_and_boundary(monkeypatch):
    r = _case({8: 75., 15: 65.}, high_pts={8: 31., 15: 32.}, monkeypatch=monkeypatch)
    assert r['bear'].sum() == 1 and r['bear'][16] == 1 and r['bear_p1_rsi'][16] == 75.0 and r['bear_gap'][16] == 7
    assert _case({8: 65., 15: 60.}, high_pts={8: 31., 15: 32.}, monkeypatch=monkeypatch)['bear'].sum() == 0    # 첫 RSI 65 < 70
    assert _case({8: 70., 15: 60.}, high_pts={8: 31., 15: 32.}, monkeypatch=monkeypatch)['bear'][16] == 1      # 경계 70 포함


def test_range_and_prev_replacement(monkeypatch):
    # 간격 4(<5) 불성립
    assert _case({8: 25., 12: 35.}, low_pts={8: 10., 12: 9.}, monkeypatch=monkeypatch)['bull'].sum() == 0
    # 간격 60 은 포함, 61 은 제외 (RSI 상승 조건 + lbL 5 때문에 간격 5 는 구조적으로 불가: 첫 피벗이 두 번째 피벗의 왼쪽 창 안에 들어 더 낮은 값이면 피벗이 아님)
    big = lambda g: _case({8: 25., 8 + g: 35.}, low_pts={8: 10., 8 + g: 9.}, n=90, monkeypatch=monkeypatch)['bull'].sum()
    assert big(6) == 1 and big(60) == 1 and big(61) == 0
    # prev 는 성립 여부와 무관하게 교체: 8(25) → 15(45, 성립 아님: 저가 안 낮음) → 22(55): 첫 피벗이 15(RSI 45)라 A안으로 막힘
    r = _case({8: 25., 15: 45., 22: 48.}, low_pts={8: 10., 15: 11., 22: 8.}, monkeypatch=monkeypatch)
    assert r['bull'].sum() == 0


def test_tie_rule_left_allowed_right_strict(monkeypatch):
    osc = np.array([50., 50, 50, 50, 50, 40, 40, 50, 50, 50])
    assert not RD.is_pivot(osc, 5, 'low') and RD.is_pivot(osc, 6, 'low')       # 동률 고원: 마지막 봉이 피벗
    assert RD.is_pivot(np.array([50., 50, 50, 50, 50, 60, 50, 50]), 5, 'high')


def test_no_lookahead_truncation_and_future_change():
    d = synth(400, seed=11)
    full = RD.rsi_div(d['h'].to_numpy(), d['l'].to_numpy(), d['c'].to_numpy())
    for t in np.flatnonzero(full['bull'] + full['bear'])[:5]:
        part = RD.rsi_div(d['h'].to_numpy()[:t + 1], d['l'].to_numpy()[:t + 1], d['c'].to_numpy()[:t + 1])
        for k in ('bull', 'bear'):
            assert part[k][t] == full[k][t]                                      # t 까지 데이터만으로 같은 신호
        pre = RD.rsi_div(d['h'].to_numpy()[:t], d['l'].to_numpy()[:t], d['c'].to_numpy()[:t])
        assert pre['bull'].sum() + pre['bear'].sum() == (full['bull'][:t] + full['bear'][:t]).sum()   # 확정 전(t−1)에는 없음
    # 미래 봉을 바꿔도 과거 값 불변
    h2, l2, c2 = d['h'].to_numpy().copy(), d['l'].to_numpy().copy(), d['c'].to_numpy().copy()
    h2[300:] *= 1.3; l2[300:] *= 0.7; c2[300:] *= 1.1
    alt = RD.rsi_div(h2, l2, c2)
    for k in ('rsi', 'bull', 'bear'):
        np.testing.assert_array_equal(alt[k][:300], full[k][:300])
