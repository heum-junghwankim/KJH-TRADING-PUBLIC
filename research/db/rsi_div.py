"""RSI(hlc3, 14) · RSI 다이버전스 — Pine `pinescript/RSI-DIV/rsi-divergence-lines.pine`(A안 켜짐 기본값)과 같은 규칙의 Python 재현.
(변경 2026-11-22: RSI 다이버전스 열)

- RSI: Pine ta.rsi = RMA(Wilder, SMA 시드). 소스 hlc3. 첫 유효값 = 길이 번째 봉(index len), 그 앞 NaN.
- 피벗: ta.pivotlow/pivothigh(osc, lbL=5, lbR=1). 동률 처리 = 왼쪽 동률 허용(<= / >=), 오른쪽은 엄격(<  / >) → 동률 고원이면 마지막 봉이 피벗.
  (TradingView 문서에 동률 규칙 명시 없음 — 알려진 동작을 따랐고 차트 대조는 미실시. 실데이터 영향 범위는 보고서 참조)
- 시점 누수 없음: 신호는 피벗 봉이 아니라 확정 봉(피벗 봉 + lbR)의 인덱스에 기록. 확정 봉까지의 데이터만 쓴다.
- prev 피벗은 성립 여부와 무관하게 매 피벗(같은 종류)마다 교체.
"""
import numpy as np

from common import rma

RSI_LEN = 14
LB_L, LB_R = 5, 1
RANGE_MIN, RANGE_MAX = 5, 60
OB, OS = 70.0, 30.0


def rsi_hlc3(h, l, c, n=RSI_LEN):
    src = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
    ch = np.full(len(src), np.nan)
    ch[1:] = src[1:] - src[:-1]
    up = rma(np.where(np.isnan(ch), np.nan, np.maximum(ch, 0.0)), n)
    dn = rma(np.where(np.isnan(ch), np.nan, np.maximum(-ch, 0.0)), n)
    out = np.full(len(src), np.nan)
    ok = ~(np.isnan(up) | np.isnan(dn))
    with np.errstate(divide='ignore', invalid='ignore'):
        r = 100.0 - 100.0 / (1.0 + up / dn)
    r = np.where(dn == 0, 100.0, np.where(up == 0, 0.0, r))
    out[ok] = r[ok]
    return out


def is_pivot(osc, p, kind, lbL=LB_L, lbR=LB_R):
    """p 봉이 피벗인가 (kind 'low' | 'high'). 창 [p-lbL, p+lbR] 에 NaN 이 있으면 피벗 아님."""
    if p - lbL < 0 or p + lbR >= len(osc):
        return False
    w = osc[p - lbL:p + lbR + 1]
    if np.isnan(w).any():
        return False
    x = osc[p]
    left, right = osc[p - lbL:p], osc[p + 1:p + lbR + 1]
    if kind == 'low':
        return bool((left >= x).all() and (right > x).all())
    return bool((left <= x).all() and (right < x).all())


def rsi_div(h, l, c, n=RSI_LEN, lbL=LB_L, lbR=LB_R, rmin=RANGE_MIN, rmax=RANGE_MAX, ob=OB, os_=OS, require_obos=True):
    """반환 dict (길이 n 배열): rsi, bull, bear(0/1), bull_p1_rsi, bear_p1_rsi(첫 피벗 RSI, 신호 아니면 NaN), bull_gap, bear_gap(피벗 간 봉 수, 신호 아니면 NaN).
    신호는 확정 봉(= 피벗 봉 + lbR) 인덱스에 기록."""
    h = np.asarray(h, float); l = np.asarray(l, float)
    osc = rsi_hlc3(h, l, c, n)
    N = len(osc)
    res = {'rsi': osc, 'bull': np.zeros(N, int), 'bear': np.zeros(N, int)}
    for k in ('bull_p1_rsi', 'bear_p1_rsi', 'bull_gap', 'bear_gap'):
        res[k] = np.full(N, np.nan)
    for kind, name, px in (('low', 'bull', l), ('high', 'bear', h)):
        prev = None                                   # (bar, osc, price)
        for p in range(lbL, N - lbR):
            if not is_pivot(osc, p, kind, lbL, lbR):
                continue
            t = p + lbR
            if prev is not None:
                gap = p - prev[0]
                if kind == 'low':
                    cond = osc[p] > prev[1] and px[p] < prev[2] and (not require_obos or prev[1] <= os_)
                else:
                    cond = osc[p] < prev[1] and px[p] > prev[2] and (not require_obos or prev[1] >= ob)
                if rmin <= gap <= rmax and cond:
                    res[name][t] = 1; res[name + '_p1_rsi'][t] = prev[1]; res[name + '_gap'][t] = gap
            prev = (p, osc[p], px[p])
    return res
