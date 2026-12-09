"""차트 5종 지표의 테이블 수치(N) + plot 값 — 봉별 배열 재현 (변경 2026-11-30: 지표 수치 DB 동기화 · 엔진 지표화 2단계).

대상(각 저장소 .pine 이 기준, 입력 = Pine 기본값 고정 = 2026-11-30 차트 인벤토리와 같음):
  Auto VWAP (pinescript/VWAP/auto-vwap.pine) · Volume-Pressure-Tracker (VOLUME-PRESSURE) · Triple-Stochastic-Wave (TRIPLE-STOCH)
  · RSI Div Lines (RSI-DIV) · BBW (BB-WIDTH).
원칙:
  - 값은 엔진 원값(반올림 전). 차트 표시는 틱 반올림 · 소수 1자리 등을 거치므로 대조 때만 표시 규칙을 다시 적용한다.
  - (구) 텍스트 상태 · 색 · 상태 코드 · 방향 열은 만들지 않는다.
    예외(변경 2026-12-01: 상태 열 6개 추가): 교차 상태 3열 sonar_x_dir · td_x_dir · de_x_dir(+2 골든 / +1 데드준비 / −1 골든준비 / −2 데드)와
    추세 상태 3열 trend_s_state · trend_m_state · trend_l_state(+3 강상승 ~ −3 강하락) 만 TINYINT 상태 코드로 저장한다(텍스트 · 색은 여전히 없음).
    예외 추가(변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가): bbw_squeeze(1 스퀴즈 / 0 / NULL 워밍업)와
    bbw_color(BBW 막대 색 코드 +2 · +1 · 0 · −1 · −2 / NULL VWAP 없음) 2열도 TINYINT 상태 코드로 저장한다(색 값 자체 · 텍스트는 저장 안 함).
    추가(변경 2026-12-04: RSI · MACD DB 동기화): MACD(pinescript/MACD/cm-ult-macd-mtf.pine, SMA12 · SMA26 · SMA9 · hlc3) 6열
    macd · macd_signal · macd_hist · macd_hist_color(TINYINT +2 · +1 · −1 · −2 / NULL) · macd_gold_pct · macd_dead_pct.
    RSI 골드/데드 2열은 차트 표 행 반전에 맞춰 의미 교체(rsi_gold_pct = RSI > Signal 하락 % ≤ 0, rsi_dead_pct = RSI < Signal 상승 % ≥ 0).
    추가(변경 2026-12-09: 지지·저항 임계가 이평선 기준 → VRVP 기준 전환): vrvp50/100/200_pos · _poc_pct 6열(vrvp_sr, auto-vwap.pine 2591~2644, srOff = 0)
    · 폐지 ma50/100/200_pct · _bars 6열 출력 제거(계산 루프 주석 보존, VWMA 는 auto_vwap 그대로).
    추가(변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화): vrvp50/100/200_touch 3열(TINYINT 상태 코드 +1 초록 지지 / −1 빨강 저항 / 0 회색 / NULL,
    vrvp_touch · srp_atr, auto-vwap.pine 2645~2674 · 2159~2161, srOff = 0) — 색 값 자체는 저장하지 않는다.
    추가(변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장"): 추세 확인 R2 9열 trend_{s,m,l}_ret(% 단위) · _z · _dir(TINYINT +1 / 0 / −1 / NULL)
    (trend_r2, auto-vwap.pine 2702~2721, trendOff = 0). 레거시 trend_*_pct · _bars · _state(VWMA 교차 1185~1293)는 그대로 저장한다. (2026-12-10 auto-vwap.pine +32줄 → R2 블록 2734~2755)
    추가(변경 2026-12-10: 추세 확인 DB 동기화): 초장기추세(200) R2 3열 trend_xl_ret · _z · _dir(TREND_R2_LENS 에 N = 200)
    + 지속 봉 4열 trend_{s,m,l,xl}_run(SMALLINT, trend_run = f_trR2Run 2717, trendOff = 0, 방향 NULL 이면 NULL). 레거시 trend_*_bars 와 별개. (Pine 출처: 지속 봉 2710~2729)
  - 기존 엔진 모듈(auto_vwap · triple_stoch · rsi_div · common)은 import 만 하고 수정하지 않는다. 기존 키(예: atr_hi_pct 구 정의)는 건드리지 않는다.
  - 모든 계산은 봉 t 까지의 데이터만 쓴다(미래 참조 없음). 교차 전환가는 Pine 실시간봉 모드(crossOff = 0)를 확정봉 t 에 적용한 값
    = '다음 봉 종가가 얼마면 교차가 바뀌는가'의 t 봉 종가 대비 %.

compute(df, mt) -> dict {열 이름: 길이 N 배열}. 열 이름 · 순서는 research/db/ind_num.py 의 열 사전과 같다.
"""
import numpy as np

import auto_vwap as AV
import triple_stoch as TS
from common import sma, rsum, ema, rma, shift, highest, lowest
from common import true_range, atr as _atr   # 변경 2026-12-09: VRVP 값 칸 배경(S&R 박스 터치) srpAtr
from rsi_div import RSI_LEN

# ---- Pine 기본 입력값 (차트 인벤토리 2026-11-30 = 각 .pine defval)
HL_RANGE_LEN = 5         # auto-vwap.pine 113 hlRangeLen
HL_POS_LEN = 14          # auto-vwap.pine 1462~1463 ta.highest(high, 14) / ta.lowest(low, 14)
VPT_AVG_LEN = 20         # volume-pressure-tracker.pine avgLineLength
VPT_N = 5                # pressureLen
RSI_SIG_LEN = 14         # rsi-divergence-lines.pine signalLen (Signal Type WMA)
GD_ITERS = 40            # 골드/데드 이분법 횟수(Pine for i = 1 to 40) — (구) DB 값도 이 횟수 · 범위([0.5c, c] · [c, 2c])로 계산(2026-12-04 이전)
# ---- 골드/데드 % DB 값 탐색 규칙 (변경 2026-12-04: RSI · MACD DB 동기화) — RSI · MACD 공통.
#      차트 표는 |%| ≥ 99.9 를 경계 문구('+99.9% 이상' · '-99.9% 이하')로 자르지만 DB 는 자르지 않고 실제 계산값을 저장한다.
#      하락 탐색 [0.001c, c](Pine 과 같음, −99.9% 가 한계) · 상승 탐색 [c, 100c](Pine 표는 [c, 2c]). 범위 안에 해가 없으면 NULL.
GD_DN_LO = 0.001         # 하락 탐색 하한 = 0.001 × 종가 (rsi-divergence-lines.pine 217 · cm-ult-macd-mtf.pine 265 와 같음)
GD_UP_HI = 100.0         # 상승 탐색 상한 = 100 × 종가 (DB 전용, 차트 표는 2 × 종가)
GD_DB_ITERS = 60         # 이분법 횟수: 상승 폭 99c 를 60회 반으로 → 99c/2^60 ≈ 8.6e-17·c (배정밀도 한계). 하락 폭 < c. (Pine MACD 표도 60회)
BBW_LEN, BBW_MULT, BBW_MA_LEN = 20, 2.0, 20   # bollinger-band-width.pine length · mult · maLen (MA Type SMA)
OBV_SCALE = 1e5          # auto-vwap.pine 912 OBV (10만)
# ---- 지지·저항 임계가 = VRVP 기준 (변경 2026-12-09: 이평선 기준 → VRVP 기준 전환) — auto-vwap.pine 파일 끝 블록(2591~2644, srOff = 0)
VRVP_ROWS = 80           # auto-vwap.pine 2317 vrvpRows 기본값 80 (세 프로파일 공통)
VRVP_LENS = (50, 100, 200)   # 표 행 VRVP(50) · VRVP(100) · VRVP(200) (2593 srVpN)
VRVP_FLAT_EPS = 1e-9     # 퇴화 구간(최고 고가 = 최저 저가) → 최고 고가 = 최저 저가 + 1e-9 (2607)
VRVP_CHUNK = 1024        # 메모리 상한용 봉 묶음(결과 불변)
# ---- VRVP 값 칸 배경 = S&R Power Channel 박스 터치 (변경 2026-12-09: 배경색 DB화) — auto-vwap.pine 2645~2674(커밋 bf2c389 기준), srOff = 0
SRP_ATR_LEN = 200        # auto-vwap.pine 2159 srpAtrRaw = ta.atr(200)
SRP_ATR_MULT = 0.5       # auto-vwap.pine 2161 srpAtr = (… ) * 0.5
SRP_TOUCH_LENS = {50: 50, 100: 100, 200: 200}   # VRVP(N) 행 → S&R 세트 길이: VRVP(50) ↔ 세트 2 srpLen50 · VRVP(100) ↔ 세트 3 srpLen100 · VRVP(200) ↔ 세트 4 srpLen200 (2139~2143 기본값, 2647 매핑)
# ---- 추세 확인 3행 R2 (변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장") — auto-vwap.pine 파일 끝 R2 블록(2702~2721, 커밋 f2dfd21), trendOff = 0(확정봉 t). (2026-12-10 auto-vwap.pine +32줄 → R2 블록 2734~2755)
#      레거시 trend_*_pct · _bars · _state(VWMA 교차, 1185~1293)는 그대로 두고 별도 9열을 더한다.
# (구) TREND_R2_LENS = (('trend_s', 20), ('trend_m', 50), ('trend_l', 100))   # 2704 trR2N = 20 / 50 / 100
# (2026-12-10 변경: 추세 확인 4행 초장기추세(200) DB 동기화) N = 200 추가 — 접두어 trend_xl(s · m · l 다음 'extra-long'; 'trend_x' 는 교차 열 *_x_dir · *_x_pct · *_x_bars 와 이름 패턴이 겹쳐 쓰지 않음)
TREND_R2_LENS = (('trend_s', 20), ('trend_m', 50), ('trend_l', 100), ('trend_xl', 200))   # 2736 trR2N = 20 / 50 / 100 / 200
TREND_R2_TOL = 0.25      # auto-vwap.pine 108 ltFlatTol 기본값(구 추세 데드밴드와 같은 입력 공유)


# ---------------------------------------------------------------- 공용
def wma(x, n):
    """ta.wma: 가중치 1..n(최근 봉 n). 창 안에 NaN 이 있으면 NaN."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    w = np.arange(1, n + 1, dtype=float)
    out[n - 1:] = np.convolve(x, w[::-1], mode='valid') / w.sum()
    return out


def run_of_state(st):
    """Pine deRun · tdxRun 형: 상태 na → 0, 직전 상태가 유효하고 같으면 +1, 아니면 1. st: float 배열(NaN = na)."""
    st = np.asarray(st, float)
    n = len(st)
    run = np.zeros(n, int)
    for i in range(n):
        if np.isnan(st[i]):
            run[i] = 0
        elif i > 0 and not np.isnan(st[i - 1]) and st[i] == st[i - 1]:
            run[i] = run[i - 1] + 1
        else:
            run[i] = 1
    return run


def _pct(p, base):
    with np.errstate(divide='ignore', invalid='ignore'):
        return np.where(np.isfinite(p) & np.isfinite(base) & (base > 0), (p - base) / base * 100.0, np.nan)


# ---------------------------------------------------------------- Auto VWAP 신규 칸
def cross_prices(X):
    """교차 전환가 3행(Sonar · T/D · D/E) 봉별 가격 · 상태 · 유지 봉 수. X = auto_vwap.compute 결과.
    Sonar: auto-vwap.pine 1115 (= auto_vwap.table_at 의 sx 식, 벡터화) / T/D: f_crossX 937 (= table_at tdX 식) / D/E: f_deX 1057~1060.
    반환 dict: sonar_x · sonar_st(1 · −1 · 0) · sonar_run · td_x · td_gold · td_run · de_x · de_st(1 · −1 · 0 · NaN) · de_run."""
    P = X['P']
    a = 2.0 / (P['ribbon'] + 1); b = 1 - a
    e1, e2, e3 = X['e1'], X['e2'], X['e3']
    # T/D: X = −B/(αβ²), B = β(β²·e1 − (2 − α)·e2 + e3)
    A3 = a * b * b
    td_x = -(b * (b * b * e1 - (2 - a) * e2 + e3)) / A3
    # D/E: C* = (e2 − β·e1)/α
    de_x = (e2 - b * e1) / a
    dema, emal = X['dema'], X['ema']
    with np.errstate(invalid='ignore'):
        de_st = np.where(np.isnan(dema) | np.isnan(emal), np.nan, np.where(dema > emal, 1.0, np.where(dema < emal, -1.0, 0.0)))
    # Sonar: sx = (E[t−(K−1)] − β·E[t])/α + sig[t]/α
    aS = 2.0 / (P['sonarN'] + 1); bS = 1 - aS
    E0 = X['sonarEma']; Ek = shift(E0, P['sonarK'] - 1)
    sonar_x = (Ek - bS * E0) / aS + X['sonarSig'] / aS
    st = X['sonarState']
    sonar_x = np.where(st == 0, np.nan, sonar_x)
    td_ok = ~np.isnan(X['tema']) & ~np.isnan(X['dema'])
    return dict(sonar_x=sonar_x, sonar_st=st, sonar_run=X['sonarRun'], td_x=np.where(td_ok, td_x, np.nan),
                td_gold=X['tema'] > X['dema'], td_run=X['tdxRun'], de_x=de_x, de_st=de_st, de_run=run_of_state(de_st))


def _pine_round(x):
    """Pine math.round(반올림, 0.5 는 0 에서 먼 쪽) 벡터판. common.pine_round 와 같은 식(NaN 은 NaN)."""
    x = np.asarray(x, float)
    return np.sign(x) * np.floor(np.abs(x) + 0.5)


def cross_weak(st, p, up, base, mt):
    """auto-vwap.pine f_crossWeak(1681) 벡터판 — 교차 3행 '약화' 판정. 모든 입력은 봉 t 값(확정봉 t, 실시간봉 모드 crossOff = 0).
    pr = 전환가 p 를 호가 mt 로 틱 반올림(up(위쪽 전환 = 지금 데드) → ceil, 아니면 floor, f_entryTick), n = round((pr − base)/base × 100 × 10),
    약화 = (골든 st > 0 & n > 0) 또는 (데드 st < 0 & n < 0). st · p · base NaN, base ≤ 0, n == 0 → False. mt 는 종목 · TF 의 호가(원주가 KRX 호가 단위, 차트 syminfo.mintick 과 같은 방식 = 마지막 봉 값 상수)."""
    st = np.asarray(st, float); p = np.asarray(p, float); base = np.asarray(base, float); up = np.asarray(up, bool)
    ok = np.isfinite(st) & np.isfinite(p) & np.isfinite(base) & (base > 0) & (mt > 0)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        pr = np.where(up, np.ceil(p / mt) * mt, np.floor(p / mt) * mt)
        n = _pine_round((pr - base) / base * 100 * 10)
        return ok & (((st > 0) & (n > 0)) | ((st < 0) & (n < 0)))


def x_dir_code(st, p, up, base, mt):
    """교차 상태 코드(변경 2026-12-01): 골든(st > 0) → +2, 단 약화면 +1(데드 준비) / 데드(st < 0) → −2, 단 약화면 −1(골든 준비) / st 0 · NaN → NaN."""
    st = np.asarray(st, float)
    w = cross_weak(st, p, up, base, mt)
    with np.errstate(invalid='ignore'):
        gold = st > 0; dead = st < 0
    return np.where(gold, np.where(w, 1.0, 2.0), np.where(dead, np.where(w, -1.0, -2.0), np.nan))


def trend_state_code(T):
    """추세 상태 코드(변경 2026-12-01) — Pine stStateBase · mtStateBase · ltStateBase(auto-vwap.pine 1216 · 1251 · 1281) 와 같은 판정(auto_vwap.trend_cells 의
    ready · up · weak · strong 재사용: 약 = nearCross 또는 narrowing(비-widening), 강 = widening, 크로스 봉 · 확립 전 = 보통).
    +3 강상승 / +2 상승(크로스 봉 · 확립 전 · 평탄 포함) / +1 약상승 / −1 약하락 / −2 하락 / −3 강하락 / 미준비(ready false) NaN.
    골든 · 데드 크로스 봉은 별도 열 없이 state 부호 + trend_*_bars = 0 으로 식별한다."""
    mag = np.where(T['strong'], 3.0, np.where(T['weak'], 1.0, 2.0))
    return np.where(T['ready'], np.where(T['up'], mag, -mag), np.nan)


def hl_range(h, l, n=HL_RANGE_LEN):
    """고저 변동폭(N) — auto-vwap.pine 1524~1527: chg = |x − x[1]| ÷ x[1] × 100(x[1] ≤ 0 · na → na), 값 = SMA(chg, N). (고점, 저점)."""
    h = np.asarray(h, float); l = np.asarray(l, float)
    out = []
    for x in (h, l):
        x1 = shift(x, 1)
        with np.errstate(divide='ignore', invalid='ignore'):
            chg = np.where(x1 > 0, np.abs((x - x1) / x1 * 100.0), np.nan)
        out.append(sma(chg, n))
    return out[0], out[1]


def hl_pos(h, l, c, n=HL_POS_LEN):
    """고저 위치(14) 신 정의(2026-11-29 변경, auto-vwap.pine 1476~1477): 분모 = 현재가(기준봉 종가).
    앞 = (HH − 종가) ÷ 종가 × 100 (≥ 0), 뒤 = (LL − 종가) ÷ 종가 × 100 (≤ 0). 기준봉 고가 == HH 면 앞 0, 저가 == LL 이면 뒤 0.
    (기존 auto_vwap 'ATR(14)_hi_pct' · DB atr_hi_pct 는 구 정의(분모 HH/LL) — 별개 키, 건드리지 않음.)"""
    h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float)
    hh, ll = highest(h, n), lowest(l, n)
    with np.errstate(divide='ignore', invalid='ignore'):
        hi_ok = np.isfinite(hh) & (hh > 0) & np.isfinite(c) & (c > 0)
        lo_ok = np.isfinite(ll) & (ll > 0) & np.isfinite(c) & (c > 0)
        hi = np.where(hi_ok, np.where(h == hh, 0.0, (hh - c) / c * 100.0), np.nan)
        lo = np.where(lo_ok, np.where(l == ll, 0.0, (ll - c) / c * 100.0), np.nan)
    return hi, lo


def obv(c, v):
    """ta.obv = cum(sign(change(close)) × volume). 첫 봉 change na → 0 으로 누적(절대값은 원천 첫 봉 기준 — 차트와 시작점이 다르다)."""
    c = np.asarray(c, float); v = np.asarray(v, float)
    s = np.sign(c - shift(c, 1))
    inc = np.where(np.isnan(s) | np.isnan(v), 0.0, s * v)
    return np.cumsum(inc)


# ---------------------------------------------------------------- Volume-Pressure-Tracker
def vpt_nums(h, l, c, v, avg_len=VPT_AVG_LEN, N=VPT_N, k=1.2):
    """volume-pressure-tracker.pine 8~9 · 53~55 · 75~107. 반환: buy(Buy Volume plot) · vol_sma(Total Volume SMA) ·
    dir_l · dir_r(방향 행 'a : b' 두 수, 매수 우세 (R : 1) · 매도 우세 (1 : R) · 중립 (R : 1), R = 큰 합 ÷ 작은 합, 작은 합 0 → inf, 데이터 없음 NaN) ·
    sma_l(SMA 행 왼쪽 = 최근 N봉 평균 ÷ 20봉 평균, 오른쪽은 항상 1.0 이라 저장 안 함)."""
    h, l, c, v = [np.asarray(x, float) for x in (h, l, c, v)]
    hl = h == l
    rng = np.where(hl, 1.0, h - l)
    buy = np.where(hl, v * 0.5, v * (c - l) / rng)
    sell = np.where(hl, v * 0.5, v * (h - c) / rng)
    avg = sma(v, avg_len)
    sb, ss = rsum(buy, N), rsum(sell, N)
    tot = sb + ss
    has = np.isfinite(tot) & (tot > 0)
    pB = has & (sb > k * ss); pS = has & (ss > k * sb)
    mx, mn = np.fmax(sb, ss), np.fmin(sb, ss)
    with np.errstate(divide='ignore', invalid='ignore'):
        R = np.where(mn == 0, np.inf, mx / np.where(mn == 0, 1.0, mn))
    dir_l = np.where(~has, np.nan, np.where(pS, 1.0, R))
    dir_r = np.where(~has, np.nan, np.where(pS, R, 1.0))
    rec = sma(v, N)
    with np.errstate(divide='ignore', invalid='ignore'):
        sma_l = np.where(avg > 0, rec / np.where(avg > 0, avg, 1.0), np.nan)
    return dict(buy=buy, vol_sma=avg, dir_l=dir_l, dir_r=dir_r, sma_l=sma_l)


# ---------------------------------------------------------------- RSI Div Lines (Signal · 골드/데드)
def _rsi_state(h, l, c, n=RSI_LEN):
    """ta.rsi(hlc3, n) 와 RMA 상태(rsiUp · rsiDn). rsi_div.rsi_hlc3 와 같은 식(값 동일) — 골드/데드 재현에 RMA 상태가 필요해 여기서 함께 낸다."""
    src = (h + l + c) / 3.0
    ch = src - shift(src, 1)
    up = rma(np.where(np.isnan(ch), np.nan, np.maximum(ch, 0.0)), n)
    dn = rma(np.where(np.isnan(ch), np.nan, np.maximum(-ch, 0.0)), n)
    with np.errstate(divide='ignore', invalid='ignore'):
        r = np.where(dn == 0, 100.0, np.where(up == 0, 0.0, 100.0 - 100.0 / (1.0 + up / dn)))
    r = np.where(np.isnan(up) | np.isnan(dn), np.nan, r)
    return src, r, up, dn


def rsi_gold_dead(o, h, l, c, n=RSI_LEN, sig_len=RSI_SIG_LEN, iters=GD_DB_ITERS, dn_lo=GD_DN_LO, up_hi=GD_UP_HI):
    """rsi-divergence-lines.pine 골드/데드 표(소스 hlc3 · Signal WMA) 봉별 벡터화 재현.
    각 봉 t 를 '마지막 봉'으로 보고: 가상 종가 c' 에서 high' = max(h, c') · low' = min(l, c') · 소스 hlc3' 로 RSI(c') 를 RMA 1스텝 갱신,
    Signal(c') = A + B·RSI(c') (WMA: A = (W·WMA[t−1] − Σ osc[t−1..t−n]) / W, B = n / W). D(c') = (1 − B)·RSI(c') − A = 0 의 해를 이분법(iters 회).
    의미(변경 2026-12-04: 차트 표 행 반전에 맞춤 — Pine 253행 데드 행 값 = goldTxt, 255행 골드 행 값 = deadTxt):
      gold_pct = RSI > Signal(골드 행 활성)일 때 RSI 가 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [dn_lo·c, c], Pine deadTxt)
      dead_pct = RSI < Signal(데드 행 활성)일 때 닿는 종가 변화 % (≥ 0, 상승 탐색 [c, up_hi·c], Pine goldTxt)
    RSI == Signal 이면 둘 다 NaN. 범위 안 해 없음 · B ≥ 1(Signal 길이 1) · 미준비도 NaN. 차트처럼 99.9 에서 자르지 않는다(실제 값).
    (구, 2026-12-04 이전: 골드 상태(RSI > Signal) → 데드 % (탐색 [0.5c, c]) / 데드 상태(RSI < Signal) → 골드 % (탐색 [c, 2c]), 이분법 40회 —
     gold_pct = RSI < Signal 일 때 상승 % ≥ 0, dead_pct = RSI > Signal 일 때 하락 % ≤ 0.)
    반환 (rsi, signal, gold_pct, dead_pct) — 종가 대비 %, 반올림 전."""
    o, h, l, c = [np.asarray(x, float) for x in (o, h, l, c)]
    src, osc, U, D = _rsi_state(h, l, c, n)
    sig = wma(osc, sig_len)
    W = sig_len * (sig_len + 1) / 2.0
    sumN = rsum(osc, sig_len)
    A = (W * shift(sig, 1) - shift(sumN, 1)) / W
    B = sig_len / W
    pS, pU, pD = shift(src, 1), shift(U, 1), shift(D, 1)
    ready = np.isfinite(osc) & np.isfinite(sig) & np.isfinite(pS) & np.isfinite(pU) & np.isfinite(pD) & np.isfinite(A) & (c > 0)

    def D_at(x):
        s = (np.maximum(h, x) + np.minimum(l, x) + x) / 3.0
        uu = np.maximum(s - pS, 0.0); dd = np.maximum(pS - s, 0.0)
        au = uu / n + pU * (n - 1) / n; ad = dd / n + pD * (n - 1) / n
        with np.errstate(divide='ignore', invalid='ignore'):
            r = np.where(ad == 0, 100.0, np.where(au == 0, 0.0, 100.0 - 100.0 / (1.0 + au / ad)))
        return (1.0 - B) * r - A

    goUp = ready & (osc < sig)          # 데드 상태 → 상승으로 닿는 가격 → dead_pct (Pine goldTxt, 253행 데드 행 값)
    goDn = ready & (osc > sig)          # 골드 상태 → 하락으로 닿는 가격 → gold_pct (Pine deadTxt, 255행 골드 행 값)
    # (구) lo = np.where(goUp, c, c * 0.5); hi = np.where(goUp, c * 2.0, c)
    lo = np.where(goUp, c, c * dn_lo); hi = np.where(goUp, c * up_hi, c)
    with np.errstate(invalid='ignore'):
        ok = (goUp | goDn) & (B < 1.0) & (D_at(lo) <= 0) & (D_at(hi) >= 0)
    for _ in range(iters):
        mid = (lo + hi) / 2
        with np.errstate(invalid='ignore'):
            up = D_at(mid) >= 0
        hi = np.where(up, mid, hi); lo = np.where(up, lo, mid)
    pct = _pct((lo + hi) / 2, c)
    # (구) gold = np.where(ok & goUp, pct, np.nan); dead = np.where(ok & goDn, pct, np.nan)
    gold = np.where(ok & goDn, pct, np.nan)
    dead = np.where(ok & goUp, pct, np.nan)
    return osc, sig, gold, dead


# ---------------------------------------------------------------- MACD 6열 (변경 2026-12-04: RSI · MACD DB 동기화)
# 원본 pinescript/MACD/cm-ult-macd-mtf.pine(v5). 설정 = 변경 차트 설정(Pine 입력 기본값 close · EMA · EMA 와 다르다):
#   Fast 12 · Slow 26 · Signal 9 · Oscillator MA Type SMA · Signal Line MA Type SMA · Source hlc3 · Indicator TimeFrame = 차트 주기("").
MACD_FAST, MACD_SLOW, MACD_SIG = 12, 26, 9
MACD_OSC_MA, MACD_SIG_MA, MACD_SRC = 'SMA', 'SMA', 'hlc3'


def _macd_cfg_check():
    if (MACD_OSC_MA, MACD_SIG_MA, MACD_SRC) != ('SMA', 'SMA', 'hlc3'):
        raise NotImplementedError('MACD DB 재현은 SMA · SMA · hlc3 설정만 구현(변경 2026-12-04). 다른 설정은 계수 유도를 추가해야 한다.')


def macd_lines(h, l, c, fast=MACD_FAST, slow=MACD_SLOW, sig_len=MACD_SIG):
    """cm-ult-macd-mtf.pine 82~86 (SMA · SMA · hlc3, 차트 주기): macd = SMA_fast(hlc3) − SMA_slow(hlc3), signal = SMA_sig(macd), hist = macd − signal.
    ta.sma 는 창이 차기 전 na. 반환 (macd, signal, hist)."""
    _macd_cfg_check()
    h, l, c = [np.asarray(x, float) for x in (h, l, c)]
    src = (h + l + c) / 3.0
    m = sma(src, fast) - sma(src, slow)
    s = sma(m, sig_len)
    return m, s, m - s


def macd_hist_color(hist):
    """cm-ult-macd-mtf.pine 98~107 히스토그램 색 상태 → 코드. var bool 4개(시작 false)를 봉마다:
      hist == hist[1] 이면 4개 모두 직전 값 유지(래치), 아니면
      histA_IsUp = hist > hist[1] and hist > 0 → +2 (0선 위 증가, col_grow_above)
      histA_IsDown = hist < hist[1] and hist > 0 → +1 (0선 위 감소, col_fall_above)
      histB_IsDown = hist < hist[1] and hist <= 0 → −1 (0선 아래(0 포함) 감소 = 하락 확대, col_grow_below)
      histB_IsUp = hist > hist[1] and hist <= 0 → −2 (0선 아래(0 포함) 증가, col_fall_below)
    hist 또는 hist[1] 이 na 이면 비교가 false → 4개 모두 false(Pine v5 na 비교). 4개 모두 false(color.silver) · hist na → NaN(NULL)."""
    x = np.asarray(hist, float)
    n = len(x)
    out = np.full(n, np.nan)
    st = 0.0          # 0 = 4개 모두 false, 그 외 코드
    for i in range(n):
        cur = x[i]; prev = x[i - 1] if i > 0 else np.nan
        both = not (np.isnan(cur) or np.isnan(prev))
        if both and cur == prev:
            pass                                   # 래치: 직전 상태 유지
        elif both and cur > prev:
            st = 2.0 if cur > 0 else -2.0
        elif both and cur < prev:
            st = 1.0 if cur > 0 else -1.0
        else:
            st = 0.0                               # na 비교 → 모두 false
        out[i] = np.nan if (st == 0.0 or np.isnan(cur)) else st
    return out


def macd_gold_dead(o, h, l, c, fast=MACD_FAST, slow=MACD_SLOW, sig_len=MACD_SIG, iters=GD_DB_ITERS, dn_lo=GD_DN_LO, up_hi=GD_UP_HI):
    """cm-ult-macd-mtf.pine 골드/데드 표(137~300행) 봉별 벡터화 재현(SMA · SMA · hlc3). 각 봉 t 를 '마지막 봉'으로 본다.
    가상 봉: open 불변 · high' = max(h, c') · low' = min(l, c') · close = c' → x(c') = (high' + low' + c')/3 (f_gdSrc mode 2).
    선형 계수(f_gdCoef SMA): fast_ma(c') = fA + x/fast, fA = (Σ src[t−fast+1..t−1])/fast = (sum(src, fast)[1] − src[fast])/fast, slow 도 같음,
    MACD(c') = m0 + mb·x (m0 = fA − sA, mb = 1/fast − 1/slow), Signal(c') = gA + gB·MACD(c') (gA = (sum(macd, sig)[1] − macd[sig])/sig, gB = 1/sig).
    D(c') = MACD(c') − Signal(c'). 이분법(f_gdD · 'dMid·dLo > 0 → lo') iters 회.
      gold_pct = MACD > Signal(골드 행)일 때 Signal 에 닿는 종가 변화 % (≤ 0, 하락 탐색 [dn_lo·c, c])
      dead_pct = MACD < Signal(데드 행)일 때 % (≥ 0, 상승 탐색 [c, up_hi·c] — Pine 표는 [c, 2c])
    NaN: 같음 · 미준비(계수 na — Pine '계산 대기') · 범위 안 해 없음(dLo·dHi > 0) · gB ≥ 1. 차트처럼 99.9 에서 자르지 않는다.
    Pine '재현 불일치' 자기 검증(recOk)은 같은 식으로 계산하므로 생략. 반환 (gold_pct, dead_pct)."""
    _macd_cfg_check()
    o, h, l, c = [np.asarray(x, float) for x in (o, h, l, c)]
    src = (h + l + c) / 3.0
    m, s, _ = macd_lines(h, l, c, fast, slow, sig_len)
    fA = (shift(rsum(src, fast), 1) - shift(src, fast)) / fast
    sA = (shift(rsum(src, slow), 1) - shift(src, slow)) / slow
    gA = (shift(rsum(m, sig_len), 1) - shift(m, sig_len)) / sig_len
    gB = 1.0 / sig_len
    m0 = fA - sA
    mb = 1.0 / fast - 1.0 / slow
    ready = np.isfinite(m) & np.isfinite(s) & np.isfinite(m0) & np.isfinite(gA) & (c > 0) & (gB < 1.0)
    with np.errstate(invalid='ignore'):
        gdUp = ready & (m > s)
        gdDn = ready & (m < s)

    def D_at(x):
        mm = m0 + mb * (np.maximum(h, x) + np.minimum(l, x) + x) / 3.0
        return mm - (gA + gB * mm)

    goUp = gdDn
    lo = np.where(goUp, c, c * dn_lo); hi = np.where(goUp, c * up_hi, c)
    with np.errstate(invalid='ignore'):
        dLo = D_at(lo); dHi = D_at(hi)
        ok = (gdUp | gdDn) & (dLo * dHi <= 0)
    for _ in range(iters):
        mid = (lo + hi) / 2
        with np.errstate(invalid='ignore'):
            mv = D_at(mid) * dLo > 0
        lo = np.where(mv, mid, lo); hi = np.where(mv, hi, mid)
    pct = _pct((lo + hi) / 2, c)
    return np.where(ok & gdUp, pct, np.nan), np.where(ok & gdDn, pct, np.nan)


# ---------------------------------------------------------------- BBW
def bbw(c, n=BBW_LEN, mult=BBW_MULT, ma_len=BBW_MA_LEN):
    """bollinger-band-width.pine: basis = SMA(close, 20), dev = 2·stdev(모), bbw = (upper − lower)/basis × 100, MA = SMA(bbw, 20)."""
    c = np.asarray(c, float)
    from common import stdev
    basis = sma(c, n); dev = mult * stdev(c, n)
    with np.errstate(divide='ignore', invalid='ignore'):
        w = np.where(np.isnan(basis) | (basis == 0), np.nan, (2 * dev) / basis * 100.0)
    return w, sma(w, ma_len)


# ---------------------------------------------------------------- BBW 상태 열 2개 (변경 2026-12-03: BBW 스퀴즈 · 히스토그램 색 DB 저장)
# 입력 = bollinger-band-width.pine 기본값: squeezeLen 120 · squeezeTolPct 5.0 · showSqueeze true(28~29 · 27행),
# VWAP 상태 색 useVwapColor true(44) · vwapHideDWM false(103) · 앵커 Recent Bars(104) · 최근 봉 수 20(106 — 102행 주석의 '최근 50봉'이 아니라 input 기본값 20) ·
# 소스 hlc3(107) · Log Standard Deviation(108) · 밴드 배수 1.0 · 2.0(109~110). Recent Bars 모드에서는 timeframe.change("D")(112) 가 세션 배열 push 에만 쓰여
# 결과에 영향 없음(148~153 이 vwCum*[최근 봉 수] 만 읽음) → 일봉 · 주봉 같은 계산. vwapIsLatestSession(115) 도 Session 모드 전용.
BBW_SQZ_LEN, BBW_SQZ_TOL = 120, 5.0
BBW_VW_BARS, BBW_VW_M1, BBW_VW_M2 = 20, 1.0, 2.0
BBW_VW_SLOPE_LEN, BBW_VW_WALK_SLOPE_LEN = 5, 3      # vwSlopeLen(189) · vwWalkSlopeLen(201)


def bbw_squeeze(w, n=BBW_SQZ_LEN, tol=BBW_SQZ_TOL):
    """bollinger-band-width.pine 81~82: lowestBbw = ta.lowest(bbw, n), 스퀴즈 = bbw ≤ lowestBbw × (1 + tol/100).
    반환 1.0 스퀴즈 / 0.0 아님 / NaN 판정 불가(bbw na · lowest na(창 안 na 포함, common.lowest 규약) · bar_index < n).
    Pine 은 판정 불가를 false(배경 없음)로 그리지만 DB 는 워밍업 미준비를 구분하려 NULL 로 둔다(변경 2026-12-03). bar_index = 원천 시리즈 첫 봉 = 0."""
    w = np.asarray(w, float)
    lo = lowest(w, n)
    idx = np.arange(len(w))
    ok = np.isfinite(w) & np.isfinite(lo) & (idx >= n)
    with np.errstate(invalid='ignore'):
        hit = w <= lo * (1 + tol / 100)
    return np.where(ok, hit.astype(float), np.nan)


def _bshift(x, k):
    """bool 시리즈 x[k] — Pine v6 bool 은 na 가 없어 범위 밖 = false."""
    x = np.asarray(x, bool)
    out = np.zeros(len(x), bool)
    if k < len(x):
        out[k:] = x[:len(x) - k]
    return out


def bbw_vwap(h, l, c, v, n=BBW_VW_BARS, m1=BBW_VW_M1, m2=BBW_VW_M2):
    """bollinger-band-width.pine 112~182 (Recent Bars 모드) 그대로: 누적합 vwCum*(139~144) − nz(vwCum*[n], 0)(148~153).
    로그 소스 na(소스 ≤ 0)는 로그 누적에서 빼고 vwCumInvalidLogVol 에 거래량을 더한다. 거래량 na 는 누적을 na 로 만든다(이후 계산 불가, Pine 과 같음).
    vwShouldCalc = 창 거래량 > 0 (vwapHideDWM false). 밴드 = Log 모드, vwCanLog(창 invalid 거래량 0 & vwap > 0) 일 때만. 반환 dict(has, vw, u1, l1, u2, l2)."""
    h, l, c, v = [np.asarray(x, float) for x in (h, l, c, v)]
    src = (h + l + c) / 3.0
    with np.errstate(invalid='ignore', divide='ignore'):
        lg = np.where(src > 0, np.log(np.where(src > 0, src, 1.0)), np.nan)
    cpv = np.cumsum(src * v); cv = np.cumsum(v); cp2v = np.cumsum(src * src * v)
    clpv = np.cumsum(np.where(np.isnan(lg), 0.0, lg * v))
    cl2v = np.cumsum(np.where(np.isnan(lg), 0.0, lg * lg * v))
    cinv = np.cumsum(np.where(np.isnan(lg), v, 0.0))

    def win(cum):
        a = shift(cum, n)
        return cum - np.where(np.isnan(a), 0.0, a)      # nz(cum[n], 0)
    wpv, wv, wlpv, wl2v, winv = win(cpv), win(cv), win(clpv), win(cl2v), win(cinv)
    with np.errstate(invalid='ignore', divide='ignore'):
        calc = wv > 0
        vw = np.where(calc, wpv / np.where(calc, wv, 1.0), np.nan)
        sdl = np.sqrt(np.maximum(wl2v / np.where(calc, wv, 1.0) - (wlpv / np.where(calc, wv, 1.0)) ** 2, 0))
        can = calc & (winv == 0) & (vw > 0)
        u1 = np.where(can, vw * np.exp(sdl * m1), np.nan); l1 = np.where(can, vw * np.exp(-sdl * m1), np.nan)
        u2 = np.where(can, vw * np.exp(sdl * m2), np.nan); l2 = np.where(can, vw * np.exp(-sdl * m2), np.nan)
    has = calc & ~np.isnan(vw)        # vwHasVwap(185)
    return dict(has=has, vw=vw, u1=u1, l1=l1, u2=u2, l2=l2)


def vw_walk_latch(has, upper_falling, lower_rising, above, slope_up, slope_down, up_bo, dn_bo):
    """bollinger-band-width.pine 204~212 var int vwWalk 래치. 봉마다 순서대로: ① 1 이면 (no VWAP · 상단2 하락 · VWAP 아래 · 비상승) 중 하나로 0,
    ② −1 이면 (no VWAP · 하단2 상승 · VWAP 위 · 비하락) 중 하나로 0, ③ 상방 돌파 → 1, ④ 하방 돌파 → −1. 시작값 0."""
    n = len(has)
    out = np.zeros(n, int)
    w = 0
    for i in range(n):
        if w == 1 and ((not has[i]) or upper_falling[i] or (not above[i]) or (not slope_up[i])):
            w = 0
        if w == -1 and ((not has[i]) or lower_rising[i] or above[i] or (not slope_down[i])):
            w = 0
        if up_bo[i]:
            w = 1
        if dn_bo[i]:
            w = -1
        out[i] = w
    return out


def bbw_color_code(has, slope_up, slope_down, upper_walk, lower_walk, support, resistance):
    """bollinger-band-width.pine 220 vwBandColor 순서 그대로 → 코드. not vwHasVwap → NaN /
    상승: 워킹(상단 or 하단) +2(선명 초록) · 그 외 +1(둔탁 녹 #6E8F72) / 하락: 워킹 −2(선명 빨강) · 그 외 −1(둔탁 빨강 #A57A7A) /
    평탄: 상단워킹 +1 · 하단워킹 −1 · 하단지지 +1 · 상단저항 −1 · 그 외 0(회색 30)."""
    walk = np.asarray(upper_walk, bool) | np.asarray(lower_walk, bool)
    flat = np.where(upper_walk, 1.0, np.where(lower_walk, -1.0, np.where(support, 1.0, np.where(resistance, -1.0, 0.0))))
    code = np.where(slope_up, np.where(walk, 2.0, 1.0), np.where(slope_down, np.where(walk, -2.0, -1.0), flat))
    return np.where(has, code, np.nan)


def bbw_color(o, h, l, c, v):
    """BBW 막대 색 코드(barColor = vwBandColor, useVwapColor true) — bollinger-band-width.pine 184~220 VWAP 상태 판정 이식.
    auto_vwap.walk_state_series 는 래치 · 돌파 규칙이 없는 다른 판정이라 재사용하지 않는다(BBW Pine 기준 별도 구현)."""
    o, h, l, c, v = [np.asarray(x, float) for x in (o, h, l, c, v)]
    V = bbw_vwap(h, l, c, v)
    has, vw, u1, l1, u2, l2 = V['has'], V['vw'], V['u1'], V['l1'], V['u2'], V['l2']
    with np.errstate(invalid='ignore'):
        above = has & (c > vw)                                              # 186
        near_lower = has & ~np.isnan(l1) & (c < l1)                         # 187
        near_upper = has & ~np.isnan(u1) & (c > u1)                         # 188
        bw2 = np.where(has & ~np.isnan(u2) & ~np.isnan(l2), u2 - l2, np.nan)   # 190
        vwo = shift(vw, BBW_VW_SLOPE_LEN)
        slope = np.where(has & ~np.isnan(vwo), vw - vwo, np.nan)            # 191
        thr = bw2 * 0.03                                                    # 192
        s_up = ~np.isnan(slope) & ~np.isnan(thr) & (slope > thr)            # 193
        s_dn = ~np.isnan(slope) & ~np.isnan(thr) & (slope < -thr)           # 194
        s_fl = has & ~s_up & ~s_dn                                          # 195
        bwo = shift(bw2, BBW_VW_SLOPE_LEN)
        b_exp = has & ~np.isnan(bwo) & (bw2 > bwo)                          # 196
        b_con = has & ~np.isnan(bwo) & (bw2 < bwo)                          # 197
        pre = b_con | s_fl | _bshift(b_con, 1) | _bshift(b_con, 2)          # 198
        up_bo = pre & (c > o) & ~np.isnan(u2) & (c > u2)                    # 199
        dn_bo = pre & (c < o) & ~np.isnan(l2) & (c < l2)                    # 200
        l2o = shift(l2, BBW_VW_WALK_SLOPE_LEN); u2o = shift(u2, BBW_VW_WALK_SLOPE_LEN)
        lower_rising = has & ~np.isnan(l2o) & (l2 > l2o)                    # 202
        upper_falling = has & ~np.isnan(u2o) & (u2 < u2o)                   # 203
    walk = vw_walk_latch(has, upper_falling, lower_rising, above, s_up, s_dn, up_bo, dn_bo)   # 204~212
    uw = ((walk == 1) | (b_exp & s_up & near_upper)) & above & s_up         # 213
    lw = ((walk == -1) | (b_exp & s_dn & near_lower)) & ~above & s_dn       # 214
    sup = ~uw & ~lw & (b_con | s_fl) & near_lower                           # 215
    res = ~uw & ~lw & (b_con | s_fl) & near_upper                           # 216
    return bbw_color_code(has, s_up, s_dn, uw, lw, sup, res)


# ---------------------------------------------------------------- 지지·저항 임계가 = VRVP 기준 (변경 2026-12-09)
def vrvp_sr(h, l, c, v, n, rows=VRVP_ROWS, at=None):
    """auto-vwap.pine 2591~2644 '지지·저항 임계가 = VRVP 기준' 블록을 기준봉 오프셋 srOff = 0(확정봉 t)으로 모든 봉에 적용.
    봉 t 의 프로파일 = 봉 t−n+1 .. t(기준봉 포함 과거 n봉). 반환 (pos, poc_pct) — 반올림 전 원값:
      pos     = (기준 가격 close[t] 아래 누적 거래량, 걸친 행 선형 보간) ÷ 총 거래량 × 100, 0~100 클램프 (Pine srVpPos 의 round 전)
      poc_pct = (close[t] ÷ POC 가격 − 1) × 100 (Pine srVpDist 의 round 전). POC = 거래량 최대 행(동률이면 낮은 행), 가격 = 행 중앙.
    NULL(NaN): t < n − 1(원천 첫 봉 기준 봉 수 부족, Pine bar_index − srOff + 1 < N) · close NaN · 구간에 거래량 유효 봉 없음 · 총 거래량 0.
    Pine 과 같은 부동소수 순서: 행 경계 = lo + r × step · lo + (r + 1) × step(행마다 새로 계산), 봉 배분 v × ov ÷ (h − l) 을 오래된 봉부터 행마다 누적,
    총합 · 아래 거래량은 행 0 → rows−1 순서 누적. 봉 루프(n회)만 파이썬이고 봉 묶음 × 행은 numpy 벡터(결과는 봉 단위 직역과 비트 단위 같음 — tests/test_vrvp_sr.py).
    at: 계산할 봉 bool 마스크(None = 전 봉). 창 밖 상태가 없으므로 일부 봉만 계산해도 그 봉 값은 전 봉 계산과 같다(저장 구간만 계산해 시간 절약)."""
    h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float); v = np.asarray(v, float)
    N = len(c)
    pos = np.full(N, np.nan); poc = np.full(N, np.nan)
    if N < n:
        return pos, poc
    with np.errstate(invalid='ignore'):
        valid = np.isfinite(v) & (v > 0) & np.isfinite(h) & np.isfinite(l)     # Pine: not na(v) and v > 0 and not na(high) and not na(low)
    sel = np.ones(N, bool) if at is None else np.asarray(at, bool).copy()
    sel[:n - 1] = False
    sel &= np.isfinite(c)
    idx_all = np.flatnonzero(sel)
    if not idx_all.size:
        return pos, poc
    # 1) 구간 최저 저가 · 최고 고가(거래량 유효 봉만) — 창 최솟값 · 최댓값은 순서와 무관하게 정확
    from numpy.lib.stride_tricks import sliding_window_view
    lo_w = sliding_window_view(np.where(valid, l, np.inf), n).min(axis=1)        # 창 시작 = t − n + 1
    hi_w = sliding_window_view(np.where(valid, h, -np.inf), n).max(axis=1)
    R = np.arange(rows, dtype=float)
    for s in range(0, idx_all.size, VRVP_CHUNK):
        idx = idx_all[s:s + VRVP_CHUNK]
        m = idx.size
        lo = lo_w[idx - n + 1].copy(); hi = hi_w[idx - n + 1].copy()
        has = np.isfinite(lo)
        lo[~has] = 0.0; hi[~has] = 1.0                                          # 계산 불가 봉 자리값(결과는 아래 has 로 NaN)
        hi = np.where(hi == lo, lo + VRVP_FLAT_EPS, hi)                           # 2606~2607
        step = (hi - lo) / rows                                                   # 2608
        lo2, st2 = lo[:, None], step[:, None]
        eLo = lo2 + R * st2                                                       # srVpLo + r * srVpStep
        eHi = lo2 + (R + 1) * st2                                                 # srVpLo + (r + 1) * srVpStep
        tot = np.zeros((m, rows))
        ar = np.arange(m)
        # 2) 봉별 거래량을 겹친 행에 배분 — 오래된 봉부터(2611 for i = srOff + N − 1 to srOff)
        for k in range(n):
            j = idx - n + 1 + k
            ok = valid[j] & has
            if not ok.any():
                continue
            hj = np.where(ok, h[j], 0.0); lj = np.where(ok, l[j], 0.0); vj = np.where(ok, v[j], 0.0)
            flat = ok & (hj == lj)
            if flat.any():                                                        # 2616~2618: 고가 = 저가 → 그 행 전량(행 = min(int(...), rows − 1))
                rf = np.minimum(np.trunc((lj[flat] - lo[flat]) / step[flat]), rows - 1).astype(np.int64)
                tot[ar[flat], rf] = tot[ar[flat], rf] + vj[flat]
            rg = ok & (hj != lj)
            if rg.any():                                                          # 2619~2627
                r0 = np.minimum(rows - 1, np.maximum(0, np.trunc((lj - lo) / step)))
                r1 = np.maximum(r0, np.minimum(rows - 1, np.trunc((hj - lo) / step)))
                hh, ll = hj[:, None], lj[:, None]
                ov = np.maximum(0.0, np.minimum(eHi, hh) - np.maximum(eLo, ll))
                inb = rg[:, None] & (R >= r0[:, None]) & (R <= r1[:, None]) & (ov > 0)
                with np.errstate(invalid='ignore', divide='ignore'):
                    add = vj[:, None] * ov / (hh - ll)
                tot = tot + np.where(inb, add, 0.0)                               # 안 겹친 칸은 + 0.0(값 불변)
        # 3) 총합 · POC(동률 = 낮은 행) · 기준 가격 아래 거래량(걸친 행 선형 보간) — 행 0 → rows−1 순서 누적(2628 · 2631~2640)
        px = c[idx]
        tsum = np.zeros(m); below = np.zeros(m)
        for r in range(rows):
            tr = tot[:, r]
            tsum = tsum + tr
            full = px >= eHi[:, r]
            part = ~full & (px > eLo[:, r])
            below = below + np.where(full, tr, np.where(part, tr * (px - eLo[:, r]) / step, 0.0))
        pk = np.argmax(tot, axis=1)                                               # indexof(max()) = 첫 칸
        poc_px = lo + (pk + 0.5) * step                                           # 2632
        good = has & (tsum > 0)
        with np.errstate(invalid='ignore', divide='ignore'):
            p = np.minimum(1.0, np.maximum(0.0, below / tsum)) * 100              # 2641 (round 전)
            d = (px / poc_px - 1) * 100                                           # 2642 (round 전, 원값 % — Pine 은 ×1000 반올림 ÷ 10)
        pos[idx] = np.where(good, p, np.nan)
        poc[idx] = np.where(good, d, np.nan)
    return pos, poc


# ---------------------------------------------------------------- VRVP 값 칸 배경 = S&R Power Channel 박스 터치 (변경 2026-12-09: 배경색 DB화)
def srp_atr(h, l, c):
    """auto-vwap.pine 2159~2161 srpAtr = (na(ta.atr(200)) ? ta.cum(ta.tr(true)) / (bar_index + 1) : ta.atr(200)) × 0.5.
    ta.atr(200) = 엔진 common.atr(RMA, SMA 시드 — DB atr14_pct 와 같은 구현), ta.tr(true) = common.true_range(첫 봉 = 고가 − 저가).
    ta.cum = 앞에서부터 순차 누적(np.cumsum 은 순차 합). OHLC 에 NaN 이 있으면 누적이 NaN 으로 번진다(Pine ta.cum 의 na 처리 미확인 — 본 DB 원천 OHLC 에는 NaN 없음)."""
    h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float)
    raw = _atr(h, l, c, SRP_ATR_LEN)
    warm = np.cumsum(true_range(h, l, c)) / (np.arange(len(c)) + 1)
    return np.where(np.isnan(raw), warm, raw) * SRP_ATR_MULT


def vrvp_touch(h, l, c, set_len, atr_half=None):
    """auto-vwap.pine 2645~2674 'VRVP(N) 값 칸 배경 = S&R Power Channel 박스 터치'를 srOff = 0(확정봉 t, bar_index = t)으로 모든 봉에 적용.
    반환 코드(float, NaN = NULL): +1 = 초록(지지 박스만 터치, 또는 둘 다 터치 & 종가가 지지 중심에 더 가까움) / −1 = 빨강(저항) / 0 = 회색(미터치 · 둘 다 터치 & 거리 동률) /
    NaN = Pine 판정 블록에 들어가지 못함(2652: e < 2 · srpAtr na · 종가 · 고가 · 저가 na — 차트는 회색).
      e = min(set_len, bar_index)(2647), 박스 창 = 오프셋 0 .. e − 1 = 봉 t − e + 1 .. t(현재 봉 포함; 봉 수 부족 시 e = t 라 첫 봉(t = 0)은 빠짐).
      smx = 창 최고 고가 · smn = 창 최저 저가(2654~2662: 시작값 high · low, 엄격 부등호 → NaN 봉은 건너뜀 = nanmax · nanmin; 현재 봉 고가 · 저가는 NaN 이면 이미 NULL).
      저항 박스 = [smx − srpAtr, smx + srpAtr], 지지 박스 = [smn − srpAtr, smn + srpAtr].
      터치(2665~2666, 경계 포함) = 저가 ≤ 박스 상단 ∧ 고가 ≥ 박스 하단. 둘 다(2667~2670): |종가 − smx| < |종가 − smn| → −1, 반대 → +1, 같으면 0.
    VRVP 값(vrvp_sr)과 독립 — 값이 NULL(봉 수 < N)이어도 박스 판정이 되면 코드가 붙는다(Pine 표시와 같음)."""
    h = np.asarray(h, float); l = np.asarray(l, float); c = np.asarray(c, float)
    N = len(c)
    out = np.full(N, np.nan)
    if N < 3:
        return out
    a = srp_atr(h, l, c) if atr_half is None else np.asarray(atr_half, float)
    t = np.arange(N)
    e = np.minimum(set_len, t)
    hx = np.where(np.isnan(h), -np.inf, h); lx = np.where(np.isnan(l), np.inf, l)
    smx = np.full(N, np.nan); smn = np.full(N, np.nan)
    # 봉 수 충분(t ≥ set_len, e = set_len): 창 t − set_len + 1 .. t
    if N > set_len:
        from numpy.lib.stride_tricks import sliding_window_view
        smx[set_len:] = sliding_window_view(hx, set_len).max(axis=1)[1:]
        smn[set_len:] = sliding_window_view(lx, set_len).min(axis=1)[1:]
    # 봉 수 부족(2 ≤ t < set_len, e = t): 창 1 .. t(첫 봉 제외)
    k = min(set_len, N)
    if k > 2:
        smx[2:k] = np.maximum.accumulate(hx[1:k])[1:]
        smn[2:k] = np.minimum.accumulate(lx[1:k])[1:]
    ok = (e >= 2) & np.isfinite(a) & np.isfinite(c) & np.isfinite(h) & np.isfinite(l) & np.isfinite(smx) & np.isfinite(smn)
    with np.errstate(invalid='ignore'):
        in_res = (l <= smx + a) & (h >= smx - a)                                  # 2665
        in_sup = (l <= smn + a) & (h >= smn - a)                                  # 2666
        d_r = np.abs(c - smx); d_s = np.abs(c - smn)                              # 2668~2669
    both = np.where(d_r < d_s, -1.0, np.where(d_s < d_r, 1.0, 0.0))               # 2670 (동률 = 회색 0)
    code = np.where(in_res & in_sup, both, np.where(in_res, -1.0, np.where(in_sup, 1.0, 0.0)))   # 2671~2674
    out[ok] = code[ok]
    return out


# ---------------------------------------------------------------- 추세 확인 3행 R2 (변경 2026-12-09: 레거시 · 뉴 추세 모두 DB 저장)
def trend_r2(c, atr, n, tol=TREND_R2_TOL):
    """auto-vwap.pine R2 블록(2709~2716)을 trendOff = 0(확정봉 t, bar_index = t, 원천 첫 봉 = 0)으로 모든 봉에 적용. (2026-12-10 auto-vwap.pine +32줄 → 2741~2748)
    atr = ltAtrTable = ta.atr(14)(644, RMA) — 엔진 common.atr(h, l, c, 14) = auto_vwap X['atr'] = DB atr14_pct 의 ATR.
    반환 (ret_pct, z, dir) float 배열(NaN = NULL):
      ret_pct = (c[t] / c[t − n] − 1) × 100 (% 단위 — DB pct 열 관례. Pine trR2Ret 는 비율, 표시는 math.round(ret × 1000) / 10 → 소수 1자리 %)
      z       = (c[t] − c[t − n]) / (atr[t] × √n)                                        (2714) (2026-12-10 auto-vwap.pine +32줄 → 2746)
      dir     = +1 (z ≥ +tol) / −1 (z ≤ −tol) / 0 (그 사이, 횡보) — 두 경계 모두 포함     (2715~2716) (2026-12-10 auto-vwap.pine +32줄 → 2747~2748)
    미준비(2712) = t < n · c[t] na · c[t − n] na · c[t − n] ≤ 0 · atr[t] na · atr[t] ≤ 0 → 세 값 모두 NULL."""
    c = np.asarray(c, float); a = np.asarray(atr, float)
    N = len(c)
    ret = np.full(N, np.nan); z = np.full(N, np.nan); d = np.full(N, np.nan)
    if N <= n:
        return ret, z, d
    c0, cn, a0 = c[n:], c[:-n], a[n:]
    with np.errstate(invalid='ignore', divide='ignore'):
        ok = ~np.isnan(c0) & ~np.isnan(cn) & (cn > 0) & ~np.isnan(a0) & (a0 > 0)
        r = c0 / cn - 1                                                    # 2713 trR2Ret (2026-12-10 auto-vwap.pine +32줄 → 2745)
        zz = (c0 - cn) / (a0 * np.sqrt(n))                                 # 2714 trR2Z (math.sqrt 와 같은 IEEE sqrt) (2026-12-10 auto-vwap.pine +32줄 → 2746)
        up = zz >= tol                                                     # 2715 (2026-12-10 auto-vwap.pine +32줄 → 2747)
        dn = ~up & (zz <= -tol)                                            # 2716
    ret[n:] = np.where(ok, r * 100.0, np.nan)
    z[n:] = np.where(ok, zz, np.nan)
    d[n:] = np.where(ok, np.where(up, 1.0, np.where(dn, -1.0, 0.0)), np.nan)
    return ret, z, d


def trend_run(d):
    """추세 확인 지속 봉(변경 2026-12-10: auto-vwap.pine 2717 f_trR2Run · 2726~2729 var 카운터 trR2Run{N}) — 봉 t 의 R2 방향(+1 / 0 / −1)이 몇 봉째 이어지는지(봉 t 포함).
    Pine 카운터 = f_srRun 식: 방향 na → 0, 직전 방향이 na 아니고 같으며 직전 카운터 > 0 → 직전 + 1, 아니면 1 (= run_of_state 와 같은 식 — 직전 방향이 유효하면 직전 카운터 ≥ 1).
    DB 관례: 방향 NULL(미준비) 봉은 Pine 카운터 0(차트 표는 '-') 대신 NULL 로 저장 → 반환 float 배열(NaN = NULL), 값 있는 봉은 ≥ 1.
    d = trend_r2 의 dir 배열(trendOff = 0). Pine f_trR2Dir 의 z 는 표 계산 줄과 같은 연산 순서라 dir 이 비트 단위로 같다(2708 주석)."""
    d = np.asarray(d, float)
    run = run_of_state(d).astype(float)
    return np.where(np.isnan(d), np.nan, run)


# ---------------------------------------------------------------- 전체
def compute(df, mt=1.0, vrvp_at=None):
    """df: o h l c v (수정주가, 시간 오름차순). 반환 {열 이름: 배열} — research/db/ind_num.py COLUMNS 순서의 계산 열 전부.
    vrvp_at: VRVP 6열을 계산할 봉 bool 마스크(None = 전 봉, 그 밖 봉은 NaN). VRVP 는 창(최대 200봉) 밖 상태가 없어 일부 봉만 계산해도 그 봉 값은 같다 —
    ind_num.frame 이 저장 구간만 넘겨 시간을 줄인다(변경 2026-12-09). 다른 열은 이 인자와 무관."""
    d = df[['o', 'h', 'l', 'c', 'v']]
    o, h, l, c, v = [d[k].to_numpy(float) for k in 'ohlcv']
    X = AV.compute(d, mt)
    S = TS.compute(d, mt)
    R = {}
    for k, nm in (('st', 'trend_s'), ('mt', 'trend_m'), ('lt', 'trend_l')):
        R[nm + '_pct'] = X[k]['move']; R[nm + '_bars'] = X[k]['bars']
    cx = cross_prices(X)
    R['sonar_x_pct'] = _pct(cx['sonar_x'], c); R['sonar_x_bars'] = np.where(np.isnan(R['sonar_x_pct']), np.nan, cx['sonar_run'])
    R['td_x_pct'] = _pct(cx['td_x'], c); R['td_x_bars'] = np.where(np.isnan(R['td_x_pct']), np.nan, cx['td_run'])
    R['de_x_pct'] = _pct(cx['de_x'], c); R['de_x_bars'] = np.where(np.isnan(R['de_x_pct']), np.nan, cx['de_run'])
    # ---- 상태 열 6개(변경 2026-12-01). 교차 상태: Pine 기준 상태 st(Sonar sonarState · T/D tdxState · D/E deState) + f_crossWeak(전환가 · 틱 반올림 · 종가 대비 %).
    #      기준봉 = 확정봉 t(crossOff = 0): base = close[t], 전환가 = 위 sonar_x · td_x · de_x 와 같은 값(재사용). up = not (골든 상태) → 위쪽 전환 ceil / 아래쪽 floor.
    td_st = np.where(np.isnan(X['tema']) | np.isnan(X['dema']), np.nan, np.where(X['tema'] > X['dema'], 1.0, np.where(X['tema'] < X['dema'], -1.0, 0.0)))
    R['sonar_x_dir'] = x_dir_code(cx['sonar_st'], cx['sonar_x'], ~(cx['sonar_st'] > 0), c, mt)
    R['td_x_dir'] = x_dir_code(td_st, cx['td_x'], ~(td_st > 0), c, mt)
    R['de_x_dir'] = x_dir_code(cx['de_st'], cx['de_x'], ~(cx['de_st'] > 0), c, mt)
    R['trend_s_state'] = trend_state_code(X['st']); R['trend_m_state'] = trend_state_code(X['mt']); R['trend_l_state'] = trend_state_code(X['lt'])
    with np.errstate(divide='ignore', invalid='ignore'):
        R['atr14_pct'] = np.where(c > 0, X['atr'] / c * 100.0, np.nan)
    R['hlrng_hi_pct'], R['hlrng_lo_pct'] = hl_range(h, l)
    R['hlpos_hi_pct'], R['hlpos_lo_pct'] = hl_pos(h, l, c)
    R['volq_pct'], R['volq_avg'] = X['volQ'], X['volQAvg']
    # ---- (폐지, 변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, 열 삭제) ma50/100/200_pct · _bars 6열 출력 제거. 이 루프는 6열 전용이라 주석 보존.
    #      VWMA 계산(auto_vwap X['vwma*'] · X['vwma*Run'])은 auto_vwap 모듈 그대로(plot 열 vwma50 · vwma100 · vwma200 이 계속 사용).
    # for k, nm in (('vwma50', 'ma50'), ('vwma100', 'ma100'), ('vwma200', 'ma200')):
    #     R[nm + '_pct'] = _pct(X[k], c)
    #     R[nm + '_bars'] = np.where(np.isnan(R[nm + '_pct']), np.nan, X[k + 'Run'])
    V = vpt_nums(h, l, c, v)
    R['vpt_dir_l'], R['vpt_dir_r'], R['vpt_sma_l'] = V['dir_l'], V['dir_r'], V['sma_l']
    R['stoch_ema_pct'] = _pct(c, S['ema20'])
    rsi, sig, gold, dead = rsi_gold_dead(o, h, l, c)
    R['rsi_gold_pct'], R['rsi_dead_pct'] = gold, dead
    R['bbw'], R['bbw_ma'] = bbw(c)
    # ---- BBW 상태 열 2개(변경 2026-12-03): 스퀴즈 1/0/NULL · 막대 색 코드 ±2 · ±1 · 0 / NULL
    R['bbw_squeeze'] = bbw_squeeze(R['bbw'])
    R['bbw_color'] = bbw_color(o, h, l, c, v)
    # ---- plot 값
    R['vwma50'], R['vwma100'], R['vwma200'] = X['vwma50'], X['vwma100'], X['vwma200']
    R['vwap'], R['vwap_u1'], R['vwap_l1'] = X['vwap'], X['up1'], X['lo1']
    R['vwap_u2a'], R['vwap_l2a'], R['vwap_u2b'], R['vwap_l2b'] = X['up2A'], X['lo2A'], X['up2B'], X['lo2B']
    R['rib_ema'], R['rib_dema'], R['rib_tema'] = X['ema'], X['dema'], X['tema']
    R['wpr_bull'], R['wpr_bear'] = X['wprBull'].astype(float), X['wprBear'].astype(float)
    with np.errstate(divide='ignore', invalid='ignore'):
        R['vwap_disp'] = np.where(np.isfinite(X['vwap']) & (X['vwap'] != 0), c / X['vwap'] * 100.0, np.nan)
    R['obv_1e5'] = obv(c, v) / OBV_SCALE
    R['vpt_vol'], R['vpt_buy'], R['vpt_vol_sma'] = v, V['buy'], V['vol_sma']
    R['stoch_slow'], R['stoch_mid'], R['stoch_fast'] = S['slow'], S['mid'], S['fast']
    R['rsi'], R['rsi_signal'] = rsi, sig
    # ---- MACD 6열(변경 2026-12-04: RSI · MACD DB 동기화) — SMA12 · SMA26 · SMA9, hlc3, 차트 주기
    R['macd'], R['macd_signal'], R['macd_hist'] = macd_lines(h, l, c)
    R['macd_hist_color'] = macd_hist_color(R['macd_hist'])
    R['macd_gold_pct'], R['macd_dead_pct'] = macd_gold_dead(o, h, l, c)
    # ---- Triple-Stochastic-Wave 배경(변경 2026-12-09: 종가 vs EMA20 · DEMA20) — +1 / −1 / 0, 워밍업(EMA20 또는 DEMA20 NaN) NULL
    #      (변경 2026-12-09 권고 3: 워밍업 NULL. 구: 워밍업 0 — R['stoch_wave'] = S['wave_bg'].astype(float)). 엔진 wave_bg(차트 표시 = 배경 없음 0)는 불변.
    R['stoch_wave'] = np.where(np.isnan(S['ema20']) | np.isnan(S['dema20']), np.nan, S['wave_bg'].astype(float))
    # ---- 지지·저항 임계가 = VRVP 기준 6열(변경 2026-12-09) — 봉 t 포함 과거 N봉(50 · 100 · 200) 프로파일, 80행, srOff = 0. vrvp_at = 계산할 봉 마스크(None = 전 봉)
    for n_ in VRVP_LENS:
        R[f'vrvp{n_}_pos'], R[f'vrvp{n_}_poc_pct'] = vrvp_sr(h, l, c, v, n_, at=vrvp_at)
    # ---- VRVP 값 칸 배경 3열(변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화) — S&R Power Channel 세트 2/3/4 박스 터치, +1 초록 / −1 빨강 / 0 회색 / NULL 계산 불가.
    #      전 봉 계산(저렴 — 창 최대 · 최소 + 비교). VRVP 값 열과 독립(값이 NULL 이어도 코드가 붙을 수 있음 — Pine 표시와 같음).
    sa = srp_atr(h, l, c)
    for n_ in VRVP_LENS:
        R[f'vrvp{n_}_touch'] = vrvp_touch(h, l, c, SRP_TOUCH_LENS[n_], atr_half=sa)
    # ---- 추세 확인 R2 9열(변경 2026-12-09: 레거시 · 뉴 추세 모두 DB 저장) — N봉 수익률 % · ATR 정규화 z · 방향(+1/0/−1/NULL), trendOff = 0.
    #      ATR = X['atr'](common.atr 14, RMA — atr14_pct 와 같은 배열). 레거시 trend_*_pct · _bars · _state 는 위 그대로(값 불변).
    for nm, n_ in TREND_R2_LENS:
        R[nm + '_ret'], R[nm + '_z'], R[nm + '_dir'] = trend_r2(c, X['atr'], n_)
    # ---- 추세 확인 지속 봉 4열(변경 2026-12-10: 'N% | N봉' DB 동기화) — trend_{s,m,l,xl}_run, srOff(trendOff) = 0.
    #      Pine f_trR2Dir(n)(2710~2716) = 위 trend_r2 의 dir 과 같은 식 · 같은 가드(trendOff = 0) → 그 dir 배열에 f_trR2Run(2717) 카운터를 적용.
    for nm, _ in TREND_R2_LENS:
        R[nm + '_run'] = trend_run(R[nm + '_dir'])
    return R
