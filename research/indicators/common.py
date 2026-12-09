"""Pine Script v6 내장 함수의 Python 등가 구현 (float64, 봉 단위 배열).

원칙: Pine 산식을 그대로 옮긴다. 초기값(시드)도 Pine과 같게 맞춘다.
- ta.ema / ta.rma: 첫 값 = 처음 n개 유효값의 SMA, 이후 재귀 (research/btc_bt/src_v2/ind.py ema 재사용).
- ta.stdev: 모표준편차(biased).
- ta.highest/lowest/sma/sum: 창 안에 na가 있으면 na.
"""
import math
import numpy as np
import pandas as pd


def sma(x, n):
    return pd.Series(np.asarray(x, float)).rolling(n).mean().values


def rsum(x, n):
    return pd.Series(np.asarray(x, float)).rolling(n).sum().values


def stdev(x, n):
    return pd.Series(np.asarray(x, float)).rolling(n).std(ddof=0).values


def highest(x, n):
    return pd.Series(np.asarray(x, float)).rolling(n).max().values


def lowest(x, n):
    return pd.Series(np.asarray(x, float)).rolling(n).min().values


def ema(x, n, alpha=None):
    """ta.ema(alpha=2/(n+1)) / ta.rma(alpha=1/n). SMA 시드. (btc_bt ind.py와 같은 구현)"""
    x = np.asarray(x, float)
    a = 2.0 / (n + 1) if alpha is None else alpha
    out = np.full(len(x), np.nan)
    s = np.nan
    buf = []
    for i, v in enumerate(x):
        if np.isnan(s):
            if np.isnan(v):
                buf = []
                continue
            buf.append(v)
            if len(buf) == n:
                s = np.mean(buf)
                out[i] = s
        else:
            if np.isnan(v):
                out[i] = np.nan
                continue
            s = a * v + (1 - a) * s
            out[i] = s
    return out


def rma(x, n):
    return ema(x, n, alpha=1.0 / n)


def vwma(c, v, n):
    return sma(c * v, n) / sma(v, n)


def shift(x, k):
    """x[k] (Pine 히스토리 참조). k>0 = 과거."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if k == 0:
        return x.copy()
    out[k:] = x[:-k]
    return out


def true_range(h, l, c):
    pc = shift(c, 1)
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    tr[np.isnan(pc)] = (h - l)[np.isnan(pc)]
    return tr


def atr(h, l, c, n=14):
    return rma(true_range(h, l, c), n)


def crossover(a, b):
    a1, b1 = shift(a, 1), shift(b, 1)
    return (a > b) & (a1 <= b1)


def crossunder(a, b):
    a1, b1 = shift(a, 1), shift(b, 1)
    return (a < b) & (a1 >= b1)


def barssince(cond):
    out = np.full(len(cond), np.nan)
    last = None
    for i, f in enumerate(cond):
        if f:
            last = i
        if last is not None:
            out[i] = i - last
    return out


def pine_round(x):
    """Pine math.round: 0.5는 0에서 먼 쪽으로."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return np.nan
    return math.copysign(math.floor(abs(x) + 0.5), x)


def round_to_mintick(x, mt):
    if np.isnan(x):
        return np.nan
    return pine_round(x / mt) * mt


def pct1(v, base):
    """테이블 '% 소수 1자리' 표시값(math.round(x*10)/10)."""
    if np.isnan(v) or np.isnan(base) or base <= 0:
        return np.nan
    return pine_round((v - base) / base * 100 * 10) / 10.0


def fmt_pct1(p):
    if np.isnan(p):
        return "-"
    if p == 0:
        return "0.0%"
    return ("+" if p > 0 else "") + f"{p:.1f}%"


def fmt_price(p, mt):
    """Pine f_srLineFmt: mintick 소수 자리수로 '#,##0[.00]' 표시."""
    if np.isnan(p):
        return "-"
    d = 0
    for i in range(9):
        d = i
        x = mt * 10 ** i
        if abs(x - round(x)) < 1e-6:
            break
    return f"{p:,.{d}f}"
