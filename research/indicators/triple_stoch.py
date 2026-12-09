"""pinescript/TRIPLE-STOCH/triple-stochastic-wave.pine 재현 (5/3/3, 10/6/6, 20/9/9, Basis K선).

compute(df, mt): 봉별 Fast/Mid/Slow(K)·D, 서열 상태(1 정배열 / -1 역배열 / 0 중립).
order_table(X, t, mode, mt):
  mode='closed'   = Table Base Bar '완성봉'(t가 마지막 확정봉, 목표 = 다음 봉 종가)
  mode='realtime' = '실시간봉'(t가 현재 봉, 목표 = t봉 자신의 종가를 다시 매김)
"""
import numpy as np
from common import sma, rsum, highest, lowest, pine_round, ema

EMA_LEN = 20                 # Pine ema_len 기본(배경 필터 · 테이블 1행 EMA(20))
OVERBOUGHT, OVERSOLD = 80, 20  # Pine overbought · oversold 기본
WAVE_GAP = 4.0               # Pine wave_gap 입력 기본값(triple-stochastic-wave.pine 46줄, 변경 2026-11-26 B안 4pt, 구 기본 5)

CFG = [(5, 3, 3), (10, 6, 6), (20, 9, 9)]


def compute(df, mt=0.01, cfg=CFG):
    h, l, c = [df[k].values.astype(float) for k in 'hlc']
    X = dict(h=h, l=l, c=c, lines=[])
    for (L, sk, sd) in cfg:
        hh, ll = highest(h, L), lowest(l, L)
        raw = 100.0 * (c - ll) / np.maximum(hh - ll, mt)
        k = sma(raw, sk); d = sma(k, sd)
        X['lines'].append(dict(L=L, sk=sk, sd=sd, raw=raw, k=k, d=d, hhC=hh, llC=ll,
                               hh0=highest(h, max(L - 1, 1)) if L > 1 else np.full(len(c), np.nan),
                               ll0=lowest(l, max(L - 1, 1)) if L > 1 else np.full(len(c), np.nan),
                               rs0=rsum(raw, max(sk - 1, 1)) if sk > 1 else np.zeros(len(c)),
                               ks0=rsum(k, max(sd - 1, 1)) if sd > 1 else np.zeros(len(c))))
    f, m, s = [ln['k'] for ln in X['lines']]
    X['fast'], X['mid'], X['slow'] = f, m, s
    X['state'] = np.where((f > m) & (m > s), 1, np.where((f < m) & (m < s), -1, 0))
    X['ready_len'] = max(L + sk + sd for L, sk, sd in cfg)
    # 차트 배경(Pine 68~70): wave = 서열 ∧ 종가 vs EMA(20) — 정배열 ∧ 종가 > EMA = 1(녹) · 역배열 ∧ 종가 < EMA = −1(적) · 그 외 0.
    # state(서열만)는 불변 — wave는 표시 · 기록용 새 필드(변경 2026-11-21).
    e = ema(c, EMA_LEN); X['ema20'] = e
    with np.errstate(invalid='ignore'):
        X['wave'] = np.where((X['state'] == 1) & (c > e), 1, np.where((X['state'] == -1) & (c < e), -1, 0))
    # wave_bg = 차트 배경 그대로(Pine 69~78, 2026-11-24 과열 억제): wave와 같되, 화면 Basis 세 선(엔진 K/D 선택과 같음 — 기본 K선 = X['fast'|'mid'|'slow'])
    # 중 값 ≥ Overbought(80)가 2개 이상 또는 값 ≤ Oversold(20)가 2개 이상이면 0(bg_heat_off). 혼합(과매수 1 + 과매도 1)은 억제 아님. 현재 봉 값.
    # wave(과열 억제 전, 구 의미)는 불변 — 새 필드만 추가.
    with np.errstate(invalid='ignore'):
        ob_cnt = (f >= OVERBOUGHT).astype(int) + (m >= OVERBOUGHT).astype(int) + (s >= OVERBOUGHT).astype(int)
        os_cnt = (f <= OVERSOLD).astype(int) + (m <= OVERSOLD).astype(int) + (s <= OVERSOLD).astype(int)
    X['heat_off'] = (ob_cnt >= 2) | (os_cnt >= 2)
    # (구, 2026-11-24 ~ 2026-11-26) wave_bg = 과열 억제 적용: np.where(X['heat_off'], 0, X['wave']) — 과열 2선 이상이면 0. heat_off 열은 계산 · 기록 유지(wave_bg에서만 제외).
    # 새 wave_bg (2026-11-26 변경, Pine bg_bull_gap · bg_bear_gap 84~87줄과 동일): 정배열(엄격) ∧ (fast − mid ≥ WAVE_GAP) ∧ (mid − slow ≥ WAVE_GAP) ∧ 종가 > EMA = 1,
    # 역배열 ∧ (mid − fast ≥ WAVE_GAP) ∧ (slow − mid ≥ WAVE_GAP) ∧ 종가 < EMA = −1, 그 외 0. 과열 억제 없음. 선 = 엔진 Basis(K선) fast/mid/slow. NaN은 비교 False → 0.
    # (구, 2026-11-26 ~ 2026-12-09 — 변경 2026-12-09: 배경 = 종가 vs EMA20 · DEMA20 으로 대체, 원문 보존)
    # with np.errstate(invalid='ignore'):
    #     bull_bg = (f > m) & (m > s) & ((f - m) >= WAVE_GAP) & ((m - s) >= WAVE_GAP) & (c > e)
    #     bear_bg = (f < m) & (m < s) & ((m - f) >= WAVE_GAP) & ((s - m) >= WAVE_GAP) & (c < e)
    # X['wave_bg'] = np.where(bull_bg, 1, np.where(bear_bg, -1, 0))
    # 새 wave_bg (변경 2026-12-09, Pine triple-stochastic-wave.pine bg_dema · bgcolor 92~94줄과 동일): 종가 > EMA(20) ∧ 종가 > DEMA(20) = 1(녹),
    # 종가 < EMA ∧ 종가 < DEMA = −1(적), 그 외(한쪽만 · 같음 · NaN) 0. 스토캐스틱 서열 · Wave Gap 은 배경에서 제외(state · wave · heat_off 는 불변).
    # DEMA = 2 × EMA − EMA(EMA), 소스 close, 길이 EMA_LEN 공통. EMA 는 common.ema(SMA 시드) 연쇄 — auto_vwap 리본 dema(e1 = ema(c), e2 = ema(e1))와 같은 재현.
    X['dema20'] = dema20 = 2 * e - ema(e, EMA_LEN)
    with np.errstate(invalid='ignore'):
        bull_bg = (c > e) & (c > dema20)
        bear_bg = (c < e) & (c < dema20)
    X['wave_bg'] = np.where(bull_bg, 1, np.where(bear_bg, -1, 0))
    return X


def _zone_list(fv, mv, sv, over, cfg=CFG):
    """Pine f_zoneList(222~230): 과매수(≥ 80) · 과매도(≤ 20)인 선의 Length를 Fast · Mid · Slow 순 '5선, 10선, 20선', 없으면 '-'."""
    hit = [(v >= OVERBOUGHT) if over else (v <= OVERSOLD) for v in (fv, mv, sv)]
    r = [f"{L}선" for (L, _, _), h_ in zip(cfg, hit) if h_]
    return ", ".join(r) if r else "-"


def chart_table(X, t):
    """차트 테이블 3행(Pine 356~378, Table Base Bar 기준봉 = t): 'EMA(20)' 이격률 · 과매수 · 과매도. 키는 'chart.' 접두."""
    c, e = X['c'][t], X['ema20'][t]
    ok = not (np.isnan(e) or np.isnan(c) or e == 0)
    if ok:
        dev = int(pine_round(c / e * 1000)) - 1000
        txt = "0.0%" if dev == 0 else ("-" if dev < 0 else "") + f"{abs(dev) // 10}.{abs(dev) % 10}%"
    else:
        dev, txt = None, "-"
    fv, mv, sv = X['fast'][t], X['mid'][t], X['slow'][t]
    return {f'chart.EMA({EMA_LEN})': txt, f'EMA({EMA_LEN})_dev_pct': (None if dev is None else dev / 10.0),
            'chart.과매수': _zone_list(fv, mv, sv, True), 'chart.과매도': _zone_list(fv, mv, sv, False)}
    # wave(봉별 배경)는 compute()의 X['wave'] — 테이블 칸이 아니라 여기서 반환하지 않는다(run_daily 'stoch.wave' 열과 중복 방지)


def _line_at(S, c):
    a, w, ll, r = S
    raw = 0.0 if np.isnan(ll) else max(0.0, min(100.0, 100.0 * (c - ll) / r))
    return a + w * raw


def _order_at(F, M, S, c):
    fv, mv, sv = _line_at(F, c), _line_at(M, c), _line_at(S, c)
    return 1 if (fv > mv and mv > sv) else (-1 if (fv < mv and mv < sv) else 0)


def _pos_part(ha, hb, a, b, sg):
    pa, pb = sg * ha, sg * hb
    if pa > 0 and pb > 0:
        return a, b
    if pa > 0 or pb > 0:
        rt = a + (b - a) * pa / (pa - pb)
        return (a, rt) if pa > 0 else (rt, b)
    return np.nan, np.nan


def _near_tick(F, M, S, lo, hi, n0, T, mt):
    if np.isnan(lo) or not hi >= lo:
        return np.nan
    if n0 * mt < lo:
        t = np.ceil(lo / mt - 1e-9)
        if _order_at(F, M, S, t * mt) != T:
            t += 1
        if t * mt > hi + mt:
            t = np.nan
    elif n0 * mt > hi:
        t = np.floor(hi / mt + 1e-9)
        if _order_at(F, M, S, t * mt) != T:
            t -= 1
        if t * mt < lo - mt:
            t = np.nan
    else:
        t = n0 + 1 if _order_at(F, M, S, (n0 + 1) * mt) == T else n0 - 1
    if not np.isnan(t) and t > 0 and _order_at(F, M, S, t * mt) == T:
        return t
    return np.nan


def _best_score(fa, fb, ga, gb, a, b, sf, sg):
    ha1, hb1, ha2, hb2 = sf * fa, sf * fb, sg * ga, sg * gb
    bx, bs = a, min(ha1, ha2)
    sb = min(hb1, hb2)
    if sb > bs:
        bx, bs = b, sb
    da, db = ha1 - ha2, hb1 - hb2
    if da * db < 0:
        t = da / (da - db)
        sx = ha1 + (hb1 - ha1) * t
        if sx > bs:
            bx, bs = a + (b - a) * t, sx
    return bs, bx


def _pct_txt(v):
    n = pine_round(v * 10)
    return "0.0%" if n == 0 else ("+" if n > 0 else "") + f"{n / 10.0:,.1f}%"


def order_table(X, t, mode='closed', mt=0.01):
    c = X['c']; base = c[t]; ref = int(X['state'][t])
    lines = []
    for ln in X['lines']:
        sk, sd = ln['sk'], ln['sd']; w = 1.0 / sk
        if mode == 'realtime':
            lines.append((ln['k'][t] - w * ln['raw'][t], w, ln['llC'][t], max(ln['hhC'][t] - ln['llC'][t], mt)))
        else:
            ll = ln['ll0'][t]
            lines.append((ln['rs0'][t] / sk, w, ll, np.nan if np.isnan(ll) else max(ln['hh0'][t] - ll, mt)))
    F, M, S = lines
    if t < X['ready_len'] or any(np.isnan(L[0]) for L in lines):
        return dict(정배열="-", 중립="-", 역배열="-", ref=ref)
    n0 = pine_round(base / mt)
    flat = ref if mode == 'realtime' else _order_at(F, M, S, n0 * mt)
    pts = []
    for L in lines:
        if not np.isnan(L[2]):
            pts += [L[2], L[2] + L[3]]
    pts.append(base); pMax = max(pts); pts += [mt, pMax + base]; pts.sort()
    best = [np.nan] * 3; nearSc = [np.nan] * 3; nearC = [np.nan] * 3
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if not (b > a and b > 0):
            continue
        fa = _line_at(F, a) - _line_at(M, a); fb = _line_at(F, b) - _line_at(M, b)
        ga = _line_at(M, a) - _line_at(S, a); gb = _line_at(M, b) - _line_at(S, b)
        for cmb in range(4):
            sf = 1.0 if cmb in (0, 2) else -1.0
            sg = 1.0 if cmb in (0, 3) else -1.0
            T = 1 if cmb == 0 else (-1 if cmb == 1 else 0)
            if T == flat:
                continue
            bs, bx = _best_score(fa, fb, ga, gb, a, b, sf, sg)
            k = 1 - T; cs = nearSc[k]
            if np.isnan(cs) or bs > cs + 1e-9 or (abs(bs - cs) <= 1e-9 and abs(bx - base) < abs(nearC[k] - base)):
                nearSc[k] = bs; nearC[k] = bx
            flo, fhi = _pos_part(fa, fb, a, b, sf)
            glo, ghi = _pos_part(ga, gb, a, b, sg)
            if not np.isnan(flo) and not np.isnan(glo):
                tt = _near_tick(F, M, S, max(flo, glo), min(fhi, ghi), n0, T, mt)
                cb = best[k]
                if not np.isnan(tt) and (np.isnan(cb) or abs(tt - n0) < abs(cb - n0) or (abs(tt - n0) == abs(cb - n0) and tt > cb)):
                    best[k] = tt
    out = {}
    for idx, nm in enumerate(("정배열", "중립", "역배열")):
        T = 1 - idx
        if T == flat:
            out[nm] = "현재" if T == ref else "0.0%"
        elif np.isnan(best[idx]):
            out[nm] = "불가" if np.isnan(nearSc[idx]) else f"불가 ({_pct_txt((nearC[idx] - base) / base * 100)})"
        else:
            out[nm] = _pct_txt((best[idx] * mt - base) / base * 100)
    out['ref'] = ref
    return out
