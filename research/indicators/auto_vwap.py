"""pinescript/VWAP/auto-vwap.pine 재현 (기본 입력값 = 2026-11-10 차트 설정과 같음).

compute(df, mt) -> dict: 봉별 시계열(플롯·상태).
table_at(X, t, mt) -> dict: t봉을 '마지막 봉'으로 볼 때의 상태 테이블 값.
  - 추세 확인·지지/저항(완성봉 기준): t봉 자체 값.
  - 기울기·교차·변동성 전환가: t봉까지 확정, 목표 = t+1봉 종가 (= 완성봉 모드에서 t가 직전 확정봉일 때,
    또는 실시간봉 모드에서 t가 현재 봉일 때의 값).
  - ATR(14) 행: Pine은 atr[tblConfOff]·close[tblConfOff]를 쓴다(2026-11-10 수정, 구 [1] 고정은 장 마감 후 하루 늦음).
    table_at(conf_off=1): t가 형성 중 봉 → t−1봉 ATR / conf_off=0: t가 마감된 마지막 봉(장 마감 KOSPI) → t봉 ATR.
    ATR_t·ATR_t-1 두 값도 함께 낸다.
"""
import math
import numpy as np
from common import (fmt_price, sma, stdev, highest, lowest, ema, rma, vwma, shift, atr as _atr,
                    crossover, crossunder, barssince, round_to_mintick, pct1, fmt_pct1, pine_round)

P = dict(recent=20, setB=50, wS=20, wL=50, mult1=1.0, mult2=2.0, ltLen1=100, ltLen2=200,
         look=5, flatTol=0.25, warnPct=4.0, srMin=20.0, srMax=60.0, srRLo=0.5, srRHi=2.0, srMult=1.0,
         ribbon=20, sonarN=20, sonarK=9, sonarM=9, wpr=20, wprLo=-80, wprHi=-20,
         abnVib=10, abnOB=70.0, abnOS=30.0, abnLen=20, abnBB=2.0, abnBody=0.3,
         dispLen=20, dispLen2=50, dispThr=10.0, dispStat=50, dispMult=1.5)
ENTRY_PCT_CAP = 50.0


# ---------------------------------------------------------------- VWAP (최근 N봉 롤링, Pine 누적-차분 그대로)
def vwap_set(src, v, n, m1=1.0, m2=2.0):
    """Pine computeVwapSet: window = cum - nz(cum[n]) → 초기 n봉은 확장창(누적)."""
    N = len(src)
    v0 = np.where(np.isnan(v), 0.0, v)  # Pine: += na → na 전파. 거래량 na면 아래에서 전부 na 처리
    lg = np.log(src)
    cpv = np.cumsum(src * v0); cv = np.cumsum(v0); clpv = np.cumsum(lg * v0); cl2v = np.cumsum(lg * lg * v0)
    def win(c):
        a = np.concatenate([np.zeros(n), c[:-n]]) if n < N else np.zeros(N)
        return c - a
    wpv, wv, wlpv, wl2v = win(cpv), win(cv), win(clpv), win(cl2v)
    ok = wv > 0
    if np.isnan(v).any():  # 거래량 없는 종목(KRX:KOSPI): Pine 누적에 na가 들어가 이후 전부 na
        first = np.argmax(np.isnan(v))
        ok[first:] = False
    vw = np.where(ok, wpv / np.where(ok, wv, 1), np.nan)
    sd = np.sqrt(np.maximum(wl2v / np.where(ok, wv, 1) - (wlpv / np.where(ok, wv, 1)) ** 2, 0))
    sd[~ok] = np.nan
    return dict(vw=vw, u1=vw * np.exp(sd * m1), l1=vw * np.exp(-sd * m1), u2=vw * np.exp(sd * m2),
                l2=vw * np.exp(-sd * m2), cpv=cpv, cv=cv, clpv=clpv, cl2v=cl2v, sd=sd)


def walk_state_series(c, S, slopeLen=5):
    vw, u1, l1, u2, l2 = S['vw'], S['u1'], S['l1'], S['u2'], S['l2']
    has = ~np.isnan(vw)
    bw2 = np.where(has, u2 - l2, np.nan)
    oU1 = has & (c > u1); oL1 = has & (c < l1); oU2 = has & (c > u2); oL2 = has & (c < l2)
    vwo = shift(vw, slopeLen)
    sl = np.where(has & ~np.isnan(vwo), vw - vwo, np.nan)
    thr = bw2 * 0.03
    sUp = ~np.isnan(sl) & ~np.isnan(thr) & (sl > thr)
    sDn = ~np.isnan(sl) & ~np.isnan(thr) & (sl < -thr)
    sFl = has & ~sUp & ~sDn
    bwo = shift(bw2, slopeLen)
    bExp = has & ~np.isnan(bwo) & (bw2 > bwo)
    brU = has & oU2 & ~bExp & (sFl | sDn)
    brL = has & oL2 & ~bExp & (sFl | sUp)
    wU = has & oU1 & (sUp | (sFl & bExp)) & ~brU
    wD = has & oL1 & (sDn | (sFl & bExp)) & ~brL
    st = np.where(wU, 1, np.where(wD, -1, 0))
    run = np.zeros(len(c), int)
    for i in range(len(c)):
        if not has[i]:
            run[i] = 0
        elif i > 0 and has[i - 1] and st[i] == st[i - 1]:
            run[i] = run[i - 1] + 1
        else:
            run[i] = 1
    return st, run, has, bw2


def _walk_state_at(c, fPV, fV, fLPV, fL2V, vU, vwOld, bwOld, m1=1.0, m2=2.0):
    wV = fV + vU
    if not (wV > 0 and c > 0):
        return 0
    lg = math.log(c)
    vw = (fPV + c * vU) / wV
    sdl = math.sqrt(max((fL2V + lg * lg * vU) / wV - ((fLPV + lg * vU) / wV) ** 2, 0))
    u1, l1, u2, l2 = vw * math.exp(sdl * m1), vw * math.exp(-sdl * m1), vw * math.exp(sdl * m2), vw * math.exp(-sdl * m2)
    bw = u2 - l2
    oU1, oL1, oU2, oL2 = c > u1, c < l1, c > u2, c < l2
    sl = np.nan if np.isnan(vwOld) else vw - vwOld
    thr = bw * 0.03
    sUp = (not np.isnan(sl)) and sl > thr
    sDn = (not np.isnan(sl)) and sl < -thr
    sFl = not sUp and not sDn
    bExp = (not np.isnan(bwOld)) and bw > bwOld
    brU = oU2 and not bExp and (sFl or sDn)
    brL = oL2 and not bExp and (sFl or sUp)
    wkU = oU1 and (sUp or (sFl and bExp)) and not brU
    wkD = oL1 and (sDn or (sFl and bExp)) and not brL
    return 1 if wkU else (-1 if wkD else 0)


def walk_edge(tgt, base, args):
    STEP0, GROW, SPAN, BIS = 0.0002, 1.04, ENTRY_PCT_CAP / 100 + 0.01, 30
    f = lambda p: _walk_state_at(p, *args) == tgt
    in0 = f(base)
    edge, edgeUp, bestD = np.nan, False, np.nan
    for side in (0, 1):
        sgn = 1.0 if side == 0 else -1.0
        dPrev, d, dHit = 0.0, STEP0, np.nan
        while np.isnan(dHit) and d <= SPAN:
            if f(base * (1 + sgn * d)) != in0:
                dHit = d
            else:
                dPrev = d; d *= GROW
        if not np.isnan(dHit):
            lo, hi = dPrev, dHit
            for _ in range(BIS):
                mid = (lo + hi) / 2
                if f(base * (1 + sgn * mid)) == in0:
                    lo = mid
                else:
                    hi = mid
            if np.isnan(bestD) or hi < bestD:
                bestD = hi
                edge = base * (1 + sgn * (lo if in0 else hi))
                edgeUp = (side == 0) != in0
    return edge, edgeUp


# ---------------------------------------------------------------- 추세 확인(단·중·장기)
def trend_cells(fast, slow, mover, c, atr14, look=5, tol=0.25, warn=4.0):
    ready = ~np.isnan(fast) & ~np.isnan(slow)
    up = ready & (fast > slow)
    gap = np.where(ready, np.abs(fast - slow), np.nan)
    gpct = np.where(ready & (c != 0), gap / c * 100, np.nan)
    gold = ready & crossover(fast, slow)
    dead = ready & crossunder(fast, slow)
    bs = barssince(gold | dead)
    est = ~(np.isnan(bs) | (bs < look))
    gchg = np.where(est & ~np.isnan(gap) & ~np.isnan(shift(gap, look)), gap - shift(gap, look), np.nan)
    db = np.where(np.isnan(atr14), 0.0, atr14 * tol)
    widen = ~np.isnan(gchg) & (gchg > db)
    narrow = ~np.isnan(gchg) & (gchg < -db)
    near = est & ~np.isnan(gpct) & (gpct <= warn) & ~widen
    n = len(c); state = []; state2 = []; mv = np.full(n, np.nan); crossV = np.nan
    weak = np.zeros(n, bool); strong = np.zeros(n, bool)
    for i in range(n):
        if gold[i] or dead[i]:
            crossV = mover[i]
        if not np.isnan(crossV) and crossV != 0 and ready[i]:
            mv[i] = (mover[i] / crossV - 1) * 100
        d = "상승" if up[i] else "하락"
        if not ready[i]:
            s = s2 = "-"
        elif dead[i]:
            s = s2 = "데드 크로스"
        elif gold[i]:
            s = s2 = "골든 크로스"
        elif not est[i]:
            s = s2 = d
        elif near[i] or (not widen[i] and narrow[i]):
            s, s2 = "약한 " + d, "약" + d; weak[i] = True
        elif widen[i]:
            s, s2 = "강한 " + d, "강" + d; strong[i] = True
        else:
            s = s2 = d
        state.append(s); state2.append(s2)
    # state = 구 표기(엔진 호환, 불변) / state2 = 차트 신 표기(Pine 1149행, 2026-11-21 축약: 약상승 · 강하락 등)
    # weak · strong = 상태어 '약' · '강' 여부(표시 문자열 대신 엔진이 읽는 구조화 필드, 변경 2026-11-21 A안). 크로스 봉 · 미준비 봉은 False.
    return dict(state=np.array(state, object), state2=np.array(state2, object), move=mv, bars=bs, up=up, ready=ready,
                weak=weak, strong=strong, gold=gold, dead=dead)


def trend_text(T, i):
    s = T['state'][i]
    if s in ("-", "데드 크로스", "골든 크로스"):
        return s
    m, b = T['move'][i], T['bars'][i]
    if np.isnan(m) or np.isnan(b):
        return s
    return f"{s} ({'+' if m >= 0 else ''}{pine_round(m * 10) / 10:.1f}% | {int(b)}봉)"


def trend_text_chart(T, i):
    """차트 추세 확인 셀(Pine 1158~1162 · 1190~1194 · 1220~1224): 신 상태어(state2) + ' (±x.x% | N봉)'."""
    s = T['state2'][i]
    if s in ("-", "데드 크로스", "골든 크로스"):
        return s
    m, b = T['move'][i], T['bars'][i]
    if np.isnan(m) or np.isnan(b):
        return s
    return f"{s} ({'+' if m >= 0 else ''}{pine_round(m * 10) / 10:.1f}% | {int(b)}봉)"


# ---------------------------------------------------------------- 지지/저항
def sr_state(center, sig, c, h, l, P=P):
    up1 = center + P['srMult'] * sig; lo1 = center - P['srMult'] * sig
    r = (up1 - lo1) / center
    rl, rh = P['srRLo'] / 100, P['srRHi'] / 100
    t = np.clip((r - rl) / (rh - rl), 0, 1)
    pct = np.clip(P['srMax'] - t * (P['srMax'] - P['srMin']), 0, 100) / 100
    un = center + pct * (up1 - center); ln_ = center - pct * (center - lo1)
    res = ((c >= ln_) & (c <= center)) | ((c < ln_) & (h > ln_))
    sup = ~res & (((c >= center) & (c <= un)) | ((c > un) & (l < un)))
    st = np.where(sup, "지지", np.where(res, "저항", np.where(c > center, "위", "아래"))).astype(object)
    st[np.isnan(center)] = "-"
    st[~np.isnan(center) & np.isnan(sig)] = np.where(c > center, "위", "아래")[~np.isnan(center) & np.isnan(sig)]
    return st


def vw_sigma(c, v, center, n):
    vA = sma(v, n)
    ex2 = np.where(vA == 0, np.nan, sma(c * c * v, n) / vA)
    return np.sqrt(np.maximum(ex2 - center * center, 0))


# ---------------------------------------------------------------- cRSI(비정상 캔들용, Pine nz 시드 그대로)
def abn_crsi(c, cyclelen=10, vib=10):
    ch = c - shift(c, 1)
    up = rma(np.maximum(ch, 0), cyclelen); dn = rma(-np.minimum(ch, 0), cyclelen)
    rsi = np.where(dn == 0, 100.0, np.where(up == 0, 0.0, 100 - 100 / (1 + up / np.where(dn == 0, 1, dn))))
    rsi[np.isnan(up) | np.isnan(dn)] = np.nan
    tq = 2.0 / (vib + 1); lag = int((vib - 1) / 2)
    out = np.full(len(c), np.nan); prev = np.nan
    for i in range(len(c)):
        r4 = rsi[i - lag] if i >= lag else np.nan
        val = tq * (2 * rsi[i] - (0.0 if np.isnan(r4) else r4)) + (1 - tq) * (0.0 if np.isnan(prev) else prev)
        out[i] = val; prev = val
    return out


# ---------------------------------------------------------------- 메인
def compute(df, mt=0.01, P=P):
    o, h, l, c, v = [df[k].values.astype(float) for k in 'ohlcv']
    n = len(c); X = dict(o=o, h=h, l=l, c=c, v=v)
    src = (h + l + c) / 3
    A = vwap_set(src, v, P['recent']); B = vwap_set(src, v, P['setB'])
    X.update(vwap=A['vw'], up1=A['u1'], lo1=A['l1'], up2A=A['u2'], lo2A=A['l2'], up2B=B['u2'], lo2B=B['l2'])
    S20 = A if P['wS'] == P['recent'] else vwap_set(src, v, P['wS'])
    S50 = B if P['wL'] == P['setB'] else vwap_set(src, v, P['wL'])
    X['S20'], X['S50'] = S20, S50
    X['walk20'], X['run20'], X['has20'], X['bw20'] = walk_state_series(c, S20)
    X['walk50'], X['run50'], X['has50'], X['bw50'] = walk_state_series(c, S50)
    X['atr'] = _atr(h, l, c, 14)
    X['volQ'] = vol_q(S20['sd'])
    # 이격도
    m20 = sma(c, P['dispLen']); m50 = sma(c, P['dispLen2'])
    d20 = c / m20 * 100; d50 = c / m50 * 100; dsd = stdev(d20, P['dispStat'])
    ok = ~np.isnan(d20) & ~np.isnan(dsd) & (dsd > 0)
    over = (d20 - 100 >= P['dispThr']).astype(int) + (ok & (d20 - 100 >= P['dispMult'] * dsd)).astype(int)
    under = (100 - d20 >= P['dispThr']).astype(int) + (ok & (100 - d20 >= P['dispMult'] * dsd)).astype(int)
    X['disp20'], X['disp50'] = d20, d50
    X['dispState'] = np.where((over == 2) | (under == 2), "되돌림 확실", np.where((over >= 1) | (under >= 1), "되돌림 주의", "중립"))
    # 리본
    a = 2.0 / (P['ribbon'] + 1); b = 1 - a
    e1 = ema(c, P['ribbon']); e2 = ema(e1, P['ribbon']); e3 = ema(e2, P['ribbon'])
    X['e1'], X['e2'], X['e3'] = e1, e2, e3
    X['ema'], X['dema'], X['tema'] = e1, 2 * e1 - e2, 3 * e1 - 3 * e2 + e3
    for k in ('ema', 'dema', 'tema'):
        y = np.log(np.where(X[k] > 0, X[k], np.nan)); X[k + 'Sl'] = y - shift(y, 1)
    # Sonar
    se = ema(c, P['sonarN']); son = se - shift(se, P['sonarK']); sig = ema(son, P['sonarM'])
    ready = (np.arange(n) >= P['sonarN'] + P['sonarK'] + P['sonarM'] - 2) & ~np.isnan(son) & ~np.isnan(sig)
    st = np.zeros(n, int); p = 0
    for i in range(n):
        if not ready[i]:
            p = 0
        elif son[i] - sig[i] > 0:
            p = 1
        elif son[i] - sig[i] < 0:
            p = -1
        st[i] = p
    X['sonarEma'], X['sonar'], X['sonarSig'], X['sonarState'] = se, son, sig, st
    # %R 원
    hh = highest(h, P['wpr']); ll = lowest(l, P['wpr'])
    wpr = 100 * (c - hh) / (hh - ll); wp1 = shift(wpr, 1); c1 = shift(c, 1)
    X['wpr'] = wpr
    X['wprBull'] = ((wp1 < P['wprLo']) & (c < c1) & (wpr > wp1)).astype(int)
    X['wprBear'] = ((wp1 > P['wprHi']) & (c > c1) & (wpr < wp1)).astype(int)
    # 비정상 캔들 (barcolor)
    acr = abn_crsi(c, max(1, int(P['abnLen'] / 2)), P['abnVib'])
    bb = sma(c, P['abnLen']); bd = stdev(c, P['abnLen']) * P['abnBB']
    rng = np.maximum(h - l, mt)
    upO = np.maximum(h - (bb + bd), 0); loO = np.maximum((bb - bd) - l, 0)
    bear = (acr >= P['abnOB']) & (upO > 0) & (upO / rng >= P['abnBody'])
    bull = (acr <= P['abnOS']) & (loO > 0) & (loO / rng >= P['abnBody'])
    neutral = (over == 0) & (under == 0)
    cs = np.zeros(n, int); s = 0
    for i in range(n):
        if neutral[i]: s = 0
        if bull[i]: s = 1
        if bear[i]: s = -1
        cs[i] = s
    X['abnCrsi'] = acr; X['abnCandle'] = cs  # 1 = 비정상 매도(과매도, 파랑) / -1 = 비정상 매수(과매수, 붉은)
    # VWMA·추세·지지/저항
    w20, w50 = vwma(c, v, 20), vwma(c, v, 50)
    w100, w200 = vwma(c, v, P['ltLen1']), vwma(c, v, P['ltLen2'])
    X['vwma20'], X['vwma50'], X['vwma100'], X['vwma200'] = w20, w50, w100, w200
    X['st'] = trend_cells(w20, w50, w20, c, X['atr'], P['look'], P['flatTol'], P['warnPct'])
    X['mt'] = trend_cells(w50, w100, w50, c, X['atr'], P['look'], P['flatTol'], P['warnPct'])
    X['lt'] = trend_cells(w100, w200, w100, c, X['atr'], P['look'], P['flatTol'], P['warnPct'])
    X['sr50'] = sr_state(w50, vw_sigma(c, v, w50, 50), c, h, l)
    X['sr100'] = sr_state(w100, vw_sigma(c, v, w100, P['ltLen1']), c, h, l)
    X['sr200'] = sr_state(w200, vw_sigma(c, v, w200, P['ltLen2']), c, h, l)
    # ---- 차트 테이블 신 표기용 봉별 필드(2026-11-21 변경: 엔진 지표 동기화 3단계, 표시 · 기록 전용 — 신호 계산 · 가격 미사용)
    X['temaSlRun'] = _sgn_run(_sgn(X['temaSl'])); X['demaSlRun'] = _sgn_run(_sgn(X['demaSl']))
    X['emaSlRun'] = _sgn_run(_sgn(X['emaSl']))                                  # Pine 1014~1024 f_slopeSgn · f_slopeRun
    X['tdxRun'] = _tdx_run(X['tema'], X['dema'])                                  # Pine 925~926
    X['sonarRun'] = _state_run(X['sonarState'])                                               # Pine 829~830
    for k in ('vwma50', 'vwma100', 'vwma200'):                                    # Pine 1342~1352 f_srSgn · f_srRun
        X[k + 'Run'] = _sgn_run(_sr_sgn(X[k], c))
    X['volQAvg'] = sma(X['volQ'], 20)                                             # Pine 1421 ta.sma(volQ, 20)
    X['hh14'], X['ll14'] = highest(h, 14), lowest(l, 14)                          # Pine 1378~1379
    X.update(pierce_fields(o, c, X['atr'], {'200': w200, '100': w100, '50': w50, 'ema': X['ema']}))
    X['P'] = P; X['mt_'] = mt
    return X


# ---------------------------------------------------------------- 연속 봉 수 · 선 관통 캔들 (차트 신 표기 필드)
def _sgn(x):
    x = np.asarray(x, float)
    return np.where(np.isnan(x), np.nan, np.sign(x))


def _sr_sgn(ma, c):
    """Pine f_srSgn: 선 > 종가 = 1 · 선 < 종가 = −1 · 같음 = 0 · na = na."""
    ok = ~np.isnan(ma) & ~np.isnan(c)
    return np.where(ok, np.where(ma > c, 1.0, np.where(ma < c, -1.0, 0.0)), np.nan)


def _sgn_run(sg):
    """Pine f_slopeRun · f_srRun: sgn na → 0, 직전 sgn과 같고 직전 run > 0이면 +1, 아니면 1."""
    n = len(sg); run = np.zeros(n, int)
    for i in range(n):
        if np.isnan(sg[i]):
            run[i] = 0
        elif i > 0 and not np.isnan(sg[i - 1]) and sg[i] == sg[i - 1] and run[i - 1] > 0:
            run[i] = run[i - 1] + 1
        else:
            run[i] = 1
    return run


def _tdx_run(tema, dema):
    """Pine tdxRun: TEMA · DEMA 둘 다 유효한 연속 구간에서 골든 여부가 바뀐 봉 = 1, 무효 봉 = 0."""
    ok = ~np.isnan(tema) & ~np.isnan(dema); gold = ok & (tema > dema)
    n = len(tema); run = np.zeros(n, int)
    for i in range(n):
        if not ok[i]:
            run[i] = 0
        elif i > 0 and ok[i - 1] and gold[i] == gold[i - 1]:
            run[i] = run[i - 1] + 1
        else:
            run[i] = 1
    return run


def _state_run(st):
    """Pine sonarRun: 직전 상태와 같으면 +1, 아니면 1(첫 봉 1)."""
    n = len(st); run = np.zeros(n, int)
    for i in range(n):
        run[i] = run[i - 1] + 1 if (i > 0 and st[i] == st[i - 1]) else 1
    return run


PIERCE_MIN_W = 0.1      # Pine bigPierceMinWidth 기본(ATR 배수)
PIERCE_GAP_W = 50.0     # Pine bigPierceGapW 기본(%)
PIERCE_ORDER = ('200', '100', '50', 'ema')   # Pine 768 색 우선순위 200 > 100 > 50 > 리본 EMA


def _pierce_one(ln, o, c, pc, atr, m=PIERCE_MIN_W, w=PIERCE_GAP_W / 100.0):
    """Pine f_pierce(749~756) 봉별: 위 관통 d=+1(pc < 선 ∧ 종가 ≥ 선 + m·ATR) · 아래 d=−1(pc > 선 ∧ 종가 ≤ 선 − m·ATR),
    eff = w·d·(시가 − pc) + d·(종가 − 시가) > ATR(엄격)이면 관통. 반환 (관통 bool 배열, 방향 d 배열 — 관통 아니면 0)."""
    ok = ~np.isnan(ln) & ~np.isnan(pc) & ~np.isnan(atr)
    with np.errstate(invalid='ignore'):
        up = ok & (pc < ln) & (c >= ln + m * atr)
        dn = ok & ~up & (pc > ln) & (c <= ln - m * atr)
        d = np.where(up, 1.0, np.where(dn, -1.0, 0.0))
        hit = (up | dn) & (w * d * (o - pc) + d * (c - o) > atr)
    return hit, np.where(hit, d, 0.0).astype(int)


def pierce_fields(o, c, atr, lines):
    """선 관통 캔들(Pine 744~768, 2026-11-21 변경 A안 — 전일 종가 기준 · 갭 가중 50% · 최소 폭 0.1 ATR) 봉별 필드.
    표시 · 기록 전용(신호 계산 참조 0건, 신호 계산 반영은 별도 항목). pierceLine = 뚫은 선 중 최우선(200 > 100 > 50 > ema, 없으면 '')."""
    pc = shift(c, 1); out = {}
    for k in PIERCE_ORDER:
        out['pierce' + k], out['pierce' + k + 'Dir'] = _pierce_one(lines[k], o, c, pc, atr)
    n = len(c); top = np.full(n, '', object); tdir = np.zeros(n, int)
    for k in reversed(PIERCE_ORDER):          # 낮은 순위부터 덮어써 최우선 선이 남게
        hit = out['pierce' + k]
        top[hit] = k; tdir[hit] = out['pierce' + k + 'Dir'][hit]
    out['pierce'] = top != ''
    out['pierceLine'], out['pierceDir'] = top, tdir
    return out


def _entry_tick(p, up, mt):
    return math.ceil(p / mt) * mt if up else math.floor(p / mt) * mt


def entry_val(p, up, base, mt):
    """f_entryVal 판정부 → (틱 반올림 가격, 기준가 대비 % 1자리, 불가 여부). p na면 (nan, nan, False) — 표시 '-'."""
    if np.isnan(p):
        return np.nan, np.nan, False
    pr = _entry_tick(p, up, mt)
    pc = pct1(pr, base)
    return pr, pc, bool(p <= 0 or abs(pine_round((pr - base) / base * 1000)) > ENTRY_PCT_CAP * 10)


def entry_cell(ev, p, up, base, mt):
    """f_entryText → (표시 텍스트, 가격, %)"""
    pr, pc, na_ = entry_val(p, up, base, mt)
    if np.isnan(p):
        return ev + " : -", np.nan, np.nan
    if na_:
        return f"{ev} : 불가 ({fmt_pct1(pc)})", pr, pc
    return f"{ev} : {fmt_price(pr, mt)} ({fmt_pct1(pc)})", pr, pc


def entry_val_pct(p, up, base, mt):
    """Pine f_entryValPct(1497~1508): '-' / '불가 (±x.x%)' / '±x.x%'(가격 없이 % 단독, 2026-11-21 차트 표기)."""
    pr, pc, na_ = entry_val(p, up, base, mt)
    if np.isnan(p):
        return "-"
    pct = fmt_pct1(pc)
    if na_:
        return "불가" if pct == "-" else f"불가 ({pct})"     # f_naPctText: 기준가 무효면 괄호 없음
    return pct


def _run_txt(t, n):
    """Pine f_slopeRunText(1029) · f_srRunText(1357) · f_crossText 봉 수 꼬리: '-' · '… -' · n < 1이면 그대로."""
    if t in ("-", "소스≠종가") or t.endswith(" -") or n is None or n < 1:
        return t
    return f"{t} | {int(n)}봉"


def cross_text(p, up, base, run, mt):
    """Pine f_crossText(1512~1515): '골든: ' / '데드: ' + % 단독 + ' | N봉'(전환가가 위쪽 = 지금 하락 · 데드 → 골든)."""
    t = entry_val_pct(p, up, base, mt)
    if t == "-":
        return t
    return ("골든: " if up else "데드: ") + (t if run < 1 else f"{t} | {int(run)}봉")


def _f1(x):
    """Pine str.tostring(x, '0.0') 근사(소수 1자리, 0.5 → 0에서 먼 쪽)."""
    return f"{pine_round(x * 10) / 10:.1f}"


def _signed1(v):
    """Pine f_atrSignedPct(1382~1384): 소수 1자리 반올림 후 0이면 '0.0%', 아니면 +/− 부호."""
    r = pine_round(v * 10) / 10
    return "0.0%" if r == 0 else ("+" if r > 0 else "-") + f"{abs(r):.1f}%"


def _walk_pct(p, up, naUp, base, mt):
    """Pine f_walkPct(1649~1650): 경계 없음(p na) → ±51.0%(한계값), 그 외 틱 반올림 가격의 기준가 대비 %(불가 글자 없음)."""
    if np.isnan(p):
        return ("+" if naUp else "-") + f"{(ENTRY_PCT_CAP / 100 + 0.01) * 100:.1f}%"
    return fmt_pct1(pct1(_entry_tick(p, up, mt), base))


VOLQ_N = 120


def vol_q(sd, N=VOLQ_N):
    """σ20 백분위 Q (차트 '변동성 위치(20)' 행 — 구 'σ20 백분위(120)', 2026-11-19 별도 변경으로 개명): 직전 N봉(현재봉 제외) 중 σ20 ≤ 현재 비율 × 100.
    창 안에 NaN이 있거나 t < N이면 NaN(Pine: ta.percentrank + na 개수 가드)."""
    sd = np.asarray(sd, float); n = len(sd); Q = np.full(n, np.nan)
    for t in range(N, n):
        w = sd[t - N:t]
        if np.isfinite(sd[t]) and np.isfinite(w).all():
            Q[t] = (w <= sd[t]).sum() / N * 100
    return Q


def vol_q_text(q):
    """차트 '변동성 위치(20)' 값 '{상태} {Q}%' (Pine 34120d2와 동일, 표시 전용 — 신호 규칙은 숫자 Q를 직접 사용).
    5단계 20 간격, 상한 포함 · 하한 제외: ≤20 매우 수축 · ≤40 수축 · ≤60 보통 · ≤80 확장 · >80 매우 확장.
    구 표기(2026-11-19 이전): '41.7 (보통)' — 30/70 경계 3단계."""
    if not np.isfinite(q):
        return "-"
    st = "매우 수축" if q <= 20.0 else "수축" if q <= 40.0 else "보통" if q <= 60.0 else "확장" if q <= 80.0 else "매우 확장"
    return f"{st} {q:.1f}%"


def table_at(X, t, mt=0.01, conf_off=1, chart=True, chart_conf_off=0):
    """구 키(엔진 · 게이트 기준, 불변) + 엔진용 구조화 필드. chart = 차트 신 표기 'chart.*' 키(기록 전용):
    True = 같이 계산(오류는 그대로 올림) · False = 계산 안 함(엔진 신호 계산 경로) · 'safe' = 계산하되 실패하면 'chart_error'만 남김.
    chart_conf_off = 신 키 완성봉 섹션 기준봉 오프셋(기본 0 = 판정 봉 t, 확정봉이면 Pine tblConfOff = 0). 구 키는 conf_off 그대로."""
    P = X['P']; c = X['c']; R = {}; raw = {}
    a = 2.0 / (P['ribbon'] + 1); b = 1 - a
    # 추세 확인
    for k, nm in (('st', '단기추세'), ('mt', '중기추세'), ('lt', '장기추세')):
        R[nm] = trend_text(X[k], t)
        R[nm + '_move'] = X[k]['move'][t]; R[nm + '_bars'] = X[k]['bars'][t]
        # 구조화 필드(엔진용, 구 · 신 표기와 무관): ready · up(상승 계열) · weak('약') — 변경 2026-11-21 A안
        R[nm + '_ready'] = bool(X[k]['ready'][t]); R[nm + '_up'] = bool(X[k]['up'][t]); R[nm + '_weak'] = bool(X[k]['weak'][t])
    # 지지/저항
    for k, nm in (('vwma50', '50선'), ('vwma100', '100선'), ('vwma200', '200선')):
        val = round_to_mintick(X[k][t], mt)
        R[nm + '_price'] = val; R[nm + '_pct'] = pct1(val, c[t]); R[nm + '_state'] = X['sr' + k[4:]][t]
        R[nm] = "-" if np.isnan(val) else f"{fmt_price(val, mt)} ({fmt_pct1(R[nm + '_pct'])})"
    # 기울기 전환가 (목표 t+1)
    e1, e2, e3 = X['e1'][t], X['e2'][t], X['e3'][t]
    AT, AD, AE = 1 - b ** 3, 1 - b ** 2, a
    BT = b * ((3 - 3 * a + a * a) * e1 - (3 - a) * e2 + e3); BD = b * ((2 - a) * e1 - e2); BE = b * e1
    for nm, line, Bc, Ac, slk in (('TEMA 전환', X['tema'][t], BT, AT, 'temaSl'), ('DEMA 전환', X['dema'][t], BD, AD, 'demaSl'),
                                  ('EMA 전환', X['ema'][t], BE, AE, 'emaSl')):
        sl = X[slk][t]; x = (line - Bc) / Ac
        R[nm], R[nm + '_price'], R[nm + '_pct'] = entry_cell("하락전환" if sl > 0 else "상승전환", x, not (sl > 0), c[t], mt)
        # 구조화 필드: _dir = 전환 방향(+1 상승전환 · −1 하락전환), _na = 불가(±50% 초과 · ≤ 0)
        R[nm + '_dir'] = -1 if sl > 0 else 1; R[nm + '_na'] = entry_val(x, not (sl > 0), c[t], mt)[2]
        raw[nm] = (sl, x, slk)
    # T/D 교차
    A3 = a * b * b; Bx = b * (b * b * e1 - (2 - a) * e2 + e3); tdX = -Bx / A3
    gold = X['tema'][t] > X['dema'][t]
    R['T/D 교차'], R['T/D 교차_price'], R['T/D 교차_pct'] = entry_cell("데드교차" if gold else "골든교차", tdX, not gold, c[t], mt)
    R['T/D 교차_dir'] = -1 if gold else 1; R['T/D 교차_na'] = entry_val(tdX, not gold, c[t], mt)[2]
    raw['T/D 교차'] = (tdX, gold)
    # Sonar 교차
    aS = 2.0 / (P['sonarN'] + 1); bS = 1 - aS
    E0 = X['sonarEma'][t]; Ek = X['sonarEma'][t - (P['sonarK'] - 1)]
    sx = (Ek - bS * E0) / aS + X['sonarSig'][t] / aS
    ss = X['sonarState'][t]
    raw['Sonar 교차'] = (sx, ss)
    if ss == 0:
        R['Sonar 교차'], R['Sonar 교차_price'], R['Sonar 교차_pct'] = "-", np.nan, np.nan
        R['Sonar 교차_dir'], R['Sonar 교차_na'] = 0, False
    else:
        R['Sonar 교차'], R['Sonar 교차_price'], R['Sonar 교차_pct'] = entry_cell("하락교차" if ss > 0 else "상승교차", sx, not (ss > 0), c[t], mt)
        R['Sonar 교차_dir'] = -1 if ss > 0 else 1; R['Sonar 교차_na'] = entry_val(sx, not (ss > 0), c[t], mt)[2]
    # ATR (Pine atr[1]/close[1]: t+1이 읽는 봉일 때 = t봉 값)
    R['ATR_t'] = round_to_mintick(X['atr'][t], mt); R['ATR_t_pct'] = X['atr'][t] / c[t] * 100
    R['ATR_t-1'] = round_to_mintick(X['atr'][t - 1], mt); R['ATR_t-1_pct'] = X['atr'][t - 1] / c[t - 1] * 100
    # 차트 'ATR(14)' 칸 = atr[tblConfOff]·close[tblConfOff] (읽는 봉이 t일 때; 2026-11-10 수정 — 구 [1] 고정)
    #   conf_off=1: t가 형성 중 봉(BTC 실시간) → t−1봉 / conf_off=0: t가 마감된 마지막 봉(장 마감 KRX) → t봉
    _a = X['atr'][t - conf_off]; _c = c[t - conf_off]
    R['ATR(14)'] = f"{fmt_price(round_to_mintick(_a, mt), mt)} ({_a / _c * 100:.2f}%) · RMA"
    # 차트 '변동성 위치(20)' 칸(구 'σ20 백분위(120)') = volQ[tblConfOff] (완성봉 고정, ATR(14)과 같은 기준봉) — 2026-11-11 추가, 2026-11-19 키 · 표기 개명
    R['변동성 위치(20)'] = vol_q_text(X['volQ'][t - conf_off]); R['변동성 위치(20)_Q'] = X['volQ'][t - conf_off]
    # 밴드워킹 전환가 (20·50)
    for nmN, S, st, run, has, bw in ((P['wS'], X['S20'], X['walk20'], X['run20'], X['has20'], X['bw20']),
                                     (P['wL'], X['S50'], X['walk50'], X['run50'], X['has50'], X['bw50'])):
        kU, kD = f"상승확장({nmN})", f"하락확장({nmN})"
        if not has[t]:
            R[kU] = R[kD] = "-"; raw[nmN] = None
            continue
        anc = t - (nmN - 1)
        fs = lambda cum: cum[t] - (cum[anc] if anc >= 0 else 0.0)
        args = (fs(S['cpv']), fs(S['cv']), fs(S['clpv']), fs(S['cl2v']), X['v'][t], S['vw'][t - 4], bw[t - 4])
        base = c[t]; rn = run[t]
        def wtxt(k, tgt, ev, p, up, naUp):
            # 구조화 필드(엔진용): _tgt = 목표 상태(+1 상승 · −1 하락 · 0 횡보), _na = 불가, _pct = 기준가 대비 %(불가면 nan)
            R[k + '_tgt'] = tgt
            if np.isnan(p):
                R[k + '_na'], R[k + '_pct'] = True, np.nan
                return f"{ev} : 불가 ({'>+' if naUp else '<-'}51.0%)", np.nan
            s, pr, pc = entry_cell(ev, p, up, base, mt)
            na_ = entry_val(p, up, base, mt)[2]
            R[k + '_na'], R[k + '_pct'] = na_, (np.nan if na_ else pc)
            if na_:
                return s, pr
            return s[:-1] + f" | {rn}봉)", pr
        if st[t] == 0:
            pU, uU = walk_edge(1, base, args); pD, uD = walk_edge(-1, base, args)
            (R[kU], R[kU + '_price']), (R[kD], R[kD + '_price']) = wtxt(kU, 1, "상승", pU, uU, True), wtxt(kD, -1, "하락", pD, uD, False)
            raw[nmN] = (0, pU, uU, pD, uD)
        else:
            pF, uF = walk_edge(0, base, args)
            if st[t] == 1:
                (R[kU], R[kU + '_price']), R[kD] = wtxt(kU, 0, "횡보", pF, uF, False), "-"
            else:
                R[kU], (R[kD], R[kD + '_price']) = "-", wtxt(kD, 0, "횡보", pF, uF, True)
            raw[nmN] = (int(st[t]), pF, uF)
    # 이격도
    R['이격도'] = f"{X['disp20'][t]:.1f} | {X['disp50'][t]:.1f} ({X['dispState'][t]})"
    R['이격도20'], R['이격도50'] = X['disp20'][t], X['disp50'][t]
    if chart == 'safe':
        try:
            R.update(chart_cells(X, t, mt, raw, chart_conf_off))
        except Exception as e:          # 기록 전용 — 실패해도 구 키 · 구조화 필드(엔진 · 신호 계산 경로)는 그대로
            R['chart_error'] = f'{type(e).__name__}: {e}'
    elif chart:
        R.update(chart_cells(X, t, mt, raw, chart_conf_off))
    return R


def chart_cells(X, t, mt, raw, chart_conf_off=0):
    """차트 테이블 신 표기 'chart.<Pine 행 라벨>' + 기록용 보조 필드(2026-11-21 변경: 엔진 지표 동기화 3단계 — 표시 · 기록 전용,
    신호 계산 · 가격 미사용). raw = table_at이 이미 구한 전환가 · 밴드워킹 경계(재계산 없음).
    기준봉: 추세 · 지지/저항 · ATR · 변동성 위치 = tc(= t − chart_conf_off, 기본 t), 기울기 · 교차 · 밴드워킹 · 이격도 = t(실시간봉 기본)."""
    P = X['P']; c = X['c']; R = {}
    tc = t - chart_conf_off
    for k, nm in (('st', '단기추세'), ('mt', '중기추세'), ('lt', '장기추세')):
        R['chart.' + nm] = trend_text_chart(X[k], tc)
    for k, nm in (('vwma50', '50선'), ('vwma100', '100선'), ('vwma200', '200선')):
        # Pine 1257~1262 · 1357: 선 원값의 기준봉 종가 대비 % 단독 + ' | N봉'(선 위/아래 같은 쪽 연속 봉 수)
        ma = X[k][tc]
        R['chart.' + nm] = "-" if np.isnan(ma) else _run_txt(fmt_pct1(pct1(ma, c[tc])), int(X[k + 'Run'][tc]))
        R[nm + '_run'] = int(X[k + 'Run'][tc])
    for nm in ('TEMA 전환', 'DEMA 전환', 'EMA 전환'):
        sl, x, slk = raw[nm]; run = int(X[slk + 'Run'][t]); R[nm + '_run'] = run
        R['chart.' + nm] = "-" if np.isnan(sl) else _run_txt(("데드:" if sl > 0 else "골든:") + " " +
                                                             entry_val_pct(x, not (sl > 0), c[t], mt), run)
    tdX, gold = raw['T/D 교차']
    R['T/D 교차_run'] = int(X['tdxRun'][t])
    R['chart.T/D 교차'] = "-" if np.isnan(tdX) else cross_text(tdX, not gold, c[t], int(X['tdxRun'][t]), mt)
    sx, ss = raw['Sonar 교차']
    R['Sonar 교차_run'] = int(X['sonarRun'][t])
    R['chart.Sonar 교차'] = "-" if ss == 0 else cross_text(sx, not (ss > 0), c[t], int(X['sonarRun'][t]), mt)
    # ATR(14)(Pine 1374~1391): 'x.x% (−a.a% | +b.b%)' = ATR% (14봉 고점 대비 | 저점 대비)
    _a, _c = X['atr'][tc], c[tc]
    hh, ll, hi_, lo_ = X['hh14'][tc], X['ll14'][tc], X['h'][tc], X['l'][tc]
    hiOk = np.isfinite(hh) and hh > 0 and np.isfinite(_c); loOk = np.isfinite(ll) and ll > 0 and np.isfinite(_c)
    hiP = (0.0 if hi_ == hh else (_c - hh) / hh * 100) if hiOk else np.nan
    loP = (0.0 if lo_ == ll else (_c - ll) / ll * 100) if loOk else np.nan
    R['ATR(14)_hi_pct'], R['ATR(14)_lo_pct'] = hiP, loP
    R['chart.ATR(14)'] = "-" if (np.isnan(_a) or np.isnan(_c) or _c <= 0) else \
        f"{_f1(_a / _c * 100)}%" + (f" ({_signed1(hiP)} | {_signed1(loP)})" if (hiOk and loOk) else "")
    # 변동성 위치(20)(Pine 1419~1425): 'q% (최근 20봉 평균%)', 평균 na면 괄호 생략
    q, qa = X['volQ'][tc], X['volQAvg'][tc]
    R['변동성 위치(20)_avg'] = qa
    R['chart.변동성 위치(20)'] = "-" if np.isnan(q) else f"{_f1(q)}%" + ("" if np.isnan(qa) else f" ({_f1(qa)}%)")
    # 밴드워킹(20)(Pine 1657~1684): 횡보 '워킹 +x.x% | -y.y%' · 워킹 중 '횡보전환 : ±z.z%'. 50 쌍은 차트 미출력(계산 유지)
    for nmN, run in ((P['wS'], X['run20']), (P['wL'], X['run50'])):
        w = raw[nmN]
        R[f"밴드워킹({nmN})_state"] = None if w is None else int(w[0])
        R[f"밴드워킹({nmN})_run"] = None if w is None else int(run[t])
        if nmN != P['wS']:
            continue
        base = c[t]
        if w is None:
            band = "-"
        elif w[0] == 0:
            band = f"워킹 {_walk_pct(w[1], w[2], True, base, mt)} | {_walk_pct(w[3], w[4], False, base, mt)}"
        else:
            band = "횡보전환 : " + _walk_pct(w[1], w[2], w[0] == -1, base, mt)
        R[f"chart.밴드워킹({nmN})"] = band
    # 이격도(20|50)(Pine 1368): '{20} | {50}' 소수 1자리
    # 2026-11-24 차트 표 출력 제거 — 구 키(SMA 기준 · 값 변경 없음 · 삭제 금지). 차트 이격도는 OBV-ADX-DISP 표 3행으로 이동:
    # EMA(20) | VWMA(50) 기준은 obv_adx.table_at()['이격도'] (셀 색 판정 = SMA20 over/underCount — X['dispState']와 같은 산식)
    d20, d50 = X['disp20'][t], X['disp50'][t]
    R['chart.이격도(20|50)'] = ("-" if np.isnan(d20) else _f1(d20)) + " | " + ("-" if np.isnan(d50) else _f1(d50))
    # 선 관통 캔들(기준봉 t, 표시 · 기록 전용 — 신호 계산 · 가격 미사용)
    R['관통 캔들'] = X['pierceLine'][t] or '-'; R['관통 캔들_dir'] = int(X['pierceDir'][t])
    return R
