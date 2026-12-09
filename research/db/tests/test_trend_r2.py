"""추세 확인 3행 R2 표시 (변경 2026-12-09: Pine 우선 — DB · 엔진 · 열 사전은 이후 단계).

- Pine 직역 참조(auto-vwap.pine 파일 끝 'R2 방식' 블록, trendOff = off, bar_index = t)를 스칼라 함수로 옮겨
  경계(z = ±ltFlatTol 정확히 → 상승 · 하락 포함), 횡보, 미준비('-' · 회색 50), 부호 표기(+0.0 · −0.0 방지 · 음수)를 확인.
- ATR = ltAtrTable(ta.atr(14), RMA) — DB atr14_pct 출처(엔진 common.atr)와 같은 식인지 스칼라 RMA 루프로 대조.
- 2302줄 이전 · 구 추세 블록(1185~1293) · 구 표 출력(1990~1992) 줄 무변경, R2 블록은 VRVP 블록(2676줄) 뒤.
- 엔진 · DB 열은 만들지 않는다(이번 범위 밖) — 이 테스트는 Pine 사양 고정용 참조.
  (이후 단계 2026-12-09, 변경 "우선 DB화하자": 엔진 chart_num.trend_r2 · DB 9열 trend_{s,m,l}_{ret,z,dir} — 대조는 tests/test_trend_r2_db.py, r2_cell 을 재사용)
"""
import math
import os
import re

import numpy as np
import pytest

import common as CM

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
PINE = os.path.join(REPO, 'pinescript', 'VWAP', 'auto-vwap.pine')
TOL = 0.25   # ltFlatTol 기본값(auto-vwap.pine 108줄)
UP, DN, GRAY = 'up30', 'down30', 'gray50'   # color.new(ltUpColor, 30) · color.new(ltDownColor, 30) · color.new(color.gray, 50)


def _isna(x):
    return x is None or x != x


def _pine_round(x):
    """Pine math.round(0.5 는 0 에서 먼 쪽) — 저장소 관례(chart_num._pine_round · common.pine_round)."""
    return math.copysign(math.floor(abs(x) + 0.5), x)


def r2_dir(C, A, s, n, tol=TOL):
    """auto-vwap.pine f_trR2Dir(n) 직역(2026-12-10 추가) — 봉 s 를 기준봉(오프셋 0)으로 본 R2 방향. +1 · 0 · −1, 미준비 nan."""
    if s < 0:
        return float('nan')
    c0 = C[s]
    cn = C[s - n] if s - n >= 0 else float('nan')
    a = A[s]
    if not (s >= n and not _isna(c0) and not _isna(cn) and cn > 0 and not _isna(a) and a > 0):
        return float('nan')
    z = (c0 - cn) / (a * math.sqrt(n))
    return 1.0 if z >= tol else -1.0 if z <= -tol else 0.0


def r2_run(C, A, t, off, n, tol=TOL):
    """auto-vwap.pine trR2Run{N} var 카운터(f_trR2Run)를 봉 0 ~ t 순서로 갱신한 뒤 [off] 참조 = 봉 t − off 의 값(2026-12-10 추가).
    규칙: 미준비(nan) = 0, 직전 봉과 같은 방향이고 직전 카운터 > 0 이면 +1, 아니면 1(상태가 바뀐 봉 = 1). 히스토리 밖([off] 가 봉 0 이전) = nan."""
    if t - off < 0:
        return float('nan')
    run, prev = 0, float('nan')
    for s in range(t - off + 1):
        d = r2_dir(C, A, s, n, tol)
        run = 0 if _isna(d) else (run + 1 if (not _isna(prev) and d == prev and run > 0) else 1)
        prev = d
    return run


def r2_cell(C, A, t, off, n, tol=TOL):
    """auto-vwap.pine R2 블록 직역. C = 종가 배열, A = ltAtrTable(ta.atr(14)) 배열, t = bar_index(마지막 봉), off = trendOff.
    반환 (값 문자열, 배경 코드, 제목).
    (2026-12-10 변경: 값 '상승 +5.2% (20봉)'(괄호 = 창 길이 상수) → '상승 +5.2% | 12봉'(| 뒤 = 지속 봉 r2_run), N = 200 '초장기추세' 행 추가)"""
    name = {20: '단기추세', 50: '중기추세', 100: '장기추세', 200: '초장기추세'}[n]
    title = f'{name}({n})'
    c0 = C[t - off] if t - off >= 0 else float('nan')
    cn = C[t - off - n] if t - off - n >= 0 else float('nan')    # Pine: 히스토리 밖 참조 = na
    a = A[t - off] if t - off >= 0 else float('nan')
    if not (t >= off + n and not _isna(c0) and not _isna(cn) and cn > 0 and not _isna(a) and a > 0):
        return '-', GRAY, title
    ret = c0 / cn - 1
    z = (c0 - cn) / (a * math.sqrt(n))
    up = z >= tol
    dn = (not up) and z <= -tol
    pct = _pine_round(ret * 1000) / 10.0
    ptxt = '+0.0' if pct == 0 else ('+' if pct > 0 else '') + f'{pct:.1f}'
    # (구, 2026-12-10 이전) txt = ('상승' if up else '하락' if dn else '횡보') + ' ' + ptxt + f'% ({n}봉)'
    run = r2_run(C, A, t, off, n, tol)
    txt = ('상승' if up else '하락' if dn else '횡보') + ' ' + ptxt + '%' + ('' if (_isna(run) or run < 1) else f' | {run}봉')
    return txt, (UP if up else DN if dn else GRAY), title


def _flat(n_bars, px=100.0):
    return np.full(n_bars, px, float)


# ---------------------------------------------------------------- 경계 (z = ±0.25 정확히)
def test_boundary_inclusive_n100():
    # N = 100 → √N = 10 정확. ATR = 1, 차이 2.5 → z = 0.25 정확히.
    t = 150
    C = _flat(t + 1)
    A = np.ones(t + 1)
    C[t] = 102.5
    C[t - 100] = 100.0
    txt, bg, title = r2_cell(C, A, t, 0, 100)
    assert (2.5 / (1.0 * math.sqrt(100))) == 0.25
    assert title == '장기추세(100)'
    assert bg == UP and txt == '상승 +2.5% | 1봉'     # 직전 봉 z = 0(횡보) → 상태 바뀐 봉 = 1
    C[t] = 97.5
    txt, bg, _ = r2_cell(C, A, t, 0, 100)
    assert bg == DN and txt == '하락 -2.5% | 1봉'


def test_just_inside_is_flat():
    t = 150
    C = _flat(t + 1)
    A = np.ones(t + 1)
    C[t - 100] = 100.0
    for c0 in (102.4999999, 97.5000001, 100.0, 101.0):
        C[t] = c0
        _, bg, _ = r2_cell(C, A, t, 0, 100)
        assert bg == GRAY, c0
    C[t] = 102.4
    assert r2_cell(C, A, t, 0, 100)[0] == '횡보 +2.4% | 51봉'   # 봉 100 ~ 150 내내 횡보(첫 준비 봉 100 = 1)


def test_tol_input_is_threshold():
    # 경계 값이 입력 ltFlatTol을 따른다(새 입력 없음).
    t = 150
    C = _flat(t + 1)
    A = np.ones(t + 1)
    C[t] = 102.0   # z = 0.2
    assert r2_cell(C, A, t, 0, 100, tol=0.25)[1] == GRAY
    assert r2_cell(C, A, t, 0, 100, tol=0.2)[1] == UP


# ---------------------------------------------------------------- 미준비
def test_not_ready_bar_count():
    for n in (20, 50, 100, 200):
        for off in (0, 1):
            C = _flat(n + off + 1)
            A = np.ones(n + off + 1)
            # 봉 수 = n + off + 1 → 준비(경계), 하나 적으면 미준비
            assert r2_cell(C, A, n + off, off, n)[0] != '-'
            assert r2_cell(C, A, n + off - 1, off, n) == ('-', GRAY, r2_cell(C, A, n + off, off, n)[2])


def test_not_ready_na_and_zero():
    t = 60
    C = _flat(t + 1)
    A = np.ones(t + 1)
    A2 = A.copy(); A2[t] = np.nan
    assert r2_cell(C, A2, t, 0, 20)[:2] == ('-', GRAY)
    assert r2_cell(C, A2, t, 1, 20)[0] != '-'          # trendOff = 1 이면 ATR[1] 사용
    C2 = C.copy(); C2[t - 20] = np.nan
    assert r2_cell(C2, A, t, 0, 20)[:2] == ('-', GRAY)
    C3 = C.copy(); C3[t] = np.nan
    assert r2_cell(C3, A, t, 0, 20)[:2] == ('-', GRAY)
    A3 = A.copy(); A3[t] = 0.0                          # 추가 가드: ATR ≤ 0
    assert r2_cell(C, A3, t, 0, 20)[:2] == ('-', GRAY)
    C4 = C.copy(); C4[t - 20] = 0.0                     # 추가 가드: 과거 종가 ≤ 0
    assert r2_cell(C4, A, t, 0, 20)[:2] == ('-', GRAY)


# ---------------------------------------------------------------- 부호 표기
@pytest.mark.parametrize('c0,expect', [
    (105.2, '+5.2'), (96.9, '-3.1'), (100.04, '+0.0'), (99.96, '+0.0'), (100.0, '+0.0'), (99.94, '-0.1'), (100.06, '+0.1'),
])
def test_pct_format(c0, expect):
    t = 30
    C = _flat(t + 1)
    A = np.full(t + 1, 1e9)    # z ≈ 0 → 횡보, 표기만 확인
    C[t] = c0
    txt, bg, _ = r2_cell(C, A, t, 0, 20)
    assert txt == f'횡보 {expect}% | 11봉'   # ATR 1e9 → z ≈ 0, 봉 20(첫 준비) ~ 30 내내 횡보 = 11봉
    assert '-0.0' not in txt


def test_direction_and_pct_sign_independent():
    # 방향은 z, %는 ret: 큰 ATR이면 +3%여도 횡보.
    t = 30
    C = _flat(t + 1)
    C[t] = 103.0
    assert r2_cell(C, np.full(t + 1, 10.0), t, 0, 20)[0] == '횡보 +3.0% | 11봉'   # 봉 20 ~ 30 횡보
    assert r2_cell(C, np.full(t + 1, 1.0), t, 0, 20)[0] == '상승 +3.0% | 1봉'


# ---------------------------------------------------------------- ATR 출처 = DB atr14_pct 와 같은 ta.atr(14) RMA
def test_atr_same_as_db_source():
    rng = np.random.default_rng(3)
    n = 300
    c = 1000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    h = c * (1 + np.abs(rng.normal(0, 0.01, n)))
    l = c * (1 - np.abs(rng.normal(0, 0.01, n)))
    eng = CM.atr(h, l, c, 14)    # chart_num.compute atr14_pct 의 X['atr'] 출처
    ref = np.full(n, np.nan)
    rma = float('nan')
    buf = []
    for t in range(n):
        tr = h[t] - l[t] if t == 0 else max(h[t] - l[t], abs(h[t] - c[t - 1]), abs(l[t] - c[t - 1]))
        if _isna(rma):
            buf.append(tr)
            if len(buf) == 14:
                rma = float(np.mean(buf))
        else:
            rma = (1.0 / 14) * tr + (1 - 1.0 / 14) * rma
        ref[t] = rma
    assert np.allclose(eng, ref, equal_nan=True, rtol=1e-12, atol=0)
    # 실데이터형 경로로 세 행이 모두 계산되는지(마지막 봉, 완성봉 off = 0 · 1)
    # (2026-12-10 변경: 4행(200) 추가 · 값 끝 '% (N봉)' → '% | k봉')
    for off in (0, 1):
        for N in (20, 50, 100, 200):
            txt, bg, _ = r2_cell(c, eng, n - 1, off, N)
            assert re.fullmatch(r'(상승|하락|횡보) [+-]\d+\.\d% \| [1-9]\d*봉', txt), txt
            assert bg in (UP, DN, GRAY)


# ---------------------------------------------------------------- Pine 원문 대조
def _pine_lines():
    with open(PINE, encoding='utf-8') as f:
        return f.read().split('\n')


def test_pine_old_lines_untouched():
    p = _pine_lines()
    # 구 표 출력 1990~1992줄 · 구 상태 계산 줄(DB trend_*_state 출처) 그대로
    assert 'f_tblItem(statusTable, 0, 1, "단기추세", stCellText, stCellColor[trendOff]' in p[1989]
    assert 'f_tblItem(statusTable, 0, 2, "중기추세", mtCellText, mtCellColor[trendOff]' in p[1990]
    assert 'f_tblItem(statusTable, 0, 3, "장기추세", ltCellText, ltCellColor[trendOff]' in p[1991]
    assert p[1215].startswith('stStateBase =') and p[1250].startswith('mtStateBase =') and p[1280].startswith('ltStateBase =')
    assert p[643] == 'ltAtrTable = ta.atr(14)'
    assert p[107].startswith('ltFlatTol = input.float(0.25,')
    assert p[1012].startswith('trendOff = baseTrendMode == "실시간봉" ? 0 : tblConfOff')
    # VRVP 터치 블록 끝(2676) 그대로
    assert p[2675].startswith('        f_tblItemTxt(statusTable, 3, srVpK + 1, "VRVP("')


def test_pine_r2_block_matches_reference():
    p = _pine_lines()
    idx = {k: i for i, s in enumerate(p) for k in [s.strip()]}
    need = [
        'int trR2N = trR2K == 0 ? 20 : trR2K == 1 ? 50 : trR2K == 2 ? 100 : 200   // (구: trR2K == 0 ? 20 : trR2K == 1 ? 50 : 100)',
        'float trR2C0 = close[trendOff]',
        'float trR2CN = close[trendOff + trR2N]',
        'float trR2Atr = ltAtrTable[trendOff]',
        'if bar_index >= trendOff + trR2N and not na(trR2C0) and not na(trR2CN) and trR2CN > 0 and not na(trR2Atr) and trR2Atr > 0',
        'float trR2Ret = trR2C0 / trR2CN - 1',
        'float trR2Z = (trR2C0 - trR2CN) / (trR2Atr * math.sqrt(trR2N))',
        'bool trR2Up = trR2Z >= ltFlatTol',
        'bool trR2Dn = not trR2Up and trR2Z <= -ltFlatTol',
        'float trR2Pct = math.round(trR2Ret * 1000) / 10.0',
        'string trR2PctTxt = trR2Pct == 0 ? "+0.0" : (trR2Pct > 0 ? "+" : "") + str.tostring(trR2Pct, "0.0")',
        # (구, 2026-12-10 이전) 'trR2Txt := (trR2Up ? "상승" : trR2Dn ? "하락" : "횡보") + " " + trR2PctTxt + "% (" + str.tostring(trR2N) + "봉)"',
        'int trR2Run = trR2K == 0 ? trR2RunAt20 : trR2K == 1 ? trR2RunAt50 : trR2K == 2 ? trR2RunAt100 : trR2RunAt200',
        'trR2Txt := (trR2Up ? "상승" : trR2Dn ? "하락" : "횡보") + " " + trR2PctTxt + "%" + ((na(trR2Run) or trR2Run < 1) ? "" : " | " + str.tostring(trR2Run) + "봉")',
        'trR2Bg := trR2Up ? color.new(ltUpColor, 30) : trR2Dn ? color.new(ltDownColor, 30) : color.new(color.gray, 50)',
        'color trR2Bg = color.new(color.gray, 50)',
        'f_tblItem(statusTable, 0, trR2K + 1, trR2Name + "(" + str.tostring(trR2N) + ")", trR2Txt, trR2Bg, trR2Tip)',
    ]
    for s in need:
        assert s in idx, s
        assert idx[s] > 2675, s      # VRVP 블록 뒤(2302줄 이전 줄 수 불변)
    # 표 출력이 구 표 블록(1986~) · VRVP 블록 뒤에 실행 → 같은 칸 덮어쓰기
    # (구) 파일 맨 끝 고정: assert idx['f_tblItem(statusTable, 0, trR2K + 1, trR2Name + "(" + str.tostring(trR2N) + ")", trR2Txt, trR2Bg, trR2Tip)'] == len(p) - 2
    call = idx['f_tblItem(statusTable, 0, trR2K + 1, trR2Name + "(" + str.tostring(trR2N) + ")", trR2Txt, trR2Bg, trR2Tip)']
    assert call > 1992, '덮어쓰기 호출이 구 출력(1990~1992줄) 뒤에 있어야 함'
    tail = p[call + 1:]
    assert not any('statusTable, 0,' in x for x in tail), 'R2 호출 뒤 섹션 0 쓰기 금지'



# ---------------------------------------------------------------- 지속 봉 (추가 2026-12-10)
def test_run_counts_state_change_as_one_and_na_breaks():
    # 방향 시퀀스를 직접 만들기: ATR = 1, N = 20 → z = (C[t] − C[t−20]) / √20. 큰 차이로 상승/하락, 0 이면 횡보.
    n = 20
    T = 80
    C = _flat(T + 1)
    A = np.ones(T + 1)
    # 봉 20 ~ 39: 횡보(z = 0) — 첫 준비 봉 20 = 1, 봉 39 = 20
    assert r2_run(C, A, 39, 0, n) == 20
    C[40:46] = 200.0              # 봉 40 ~ 45: C[t] = 200 vs C[t−20] = 100 → 상승
    assert r2_dir(C, A, 40, n) == 1.0 and r2_run(C, A, 40, 0, n) == 1    # 상태 바뀐 봉 = 1
    assert r2_run(C, A, 45, 0, n) == 6
    assert r2_run(C, A, 46, 0, n) == 1                                    # 봉 46 다시 횡보 → 1
    A2 = A.copy(); A2[50] = np.nan                                        # 봉 50 미준비 → 0, 봉 51 = 1(상태 끊김)
    assert r2_run(C, A2, 49, 0, n) == 4 and r2_run(C, A2, 50, 0, n) == 0 and r2_run(C, A2, 51, 0, n) == 1
    # trendOff = 1 → 봉 t − 1 의 카운터
    assert r2_run(C, A, 46, 1, n) == 6
    txt, bg, _ = r2_cell(C, A, 46, 1, n)
    assert bg == UP and txt == '상승 +100.0% | 6봉'
    # 미준비 칸은 '-' 그대로(봉 수 표기 없음)
    assert r2_cell(C, A, 19, 0, n)[0] == '-' and r2_run(C, A, 19, 0, n) == 0


def test_run_direction_equals_cell_direction():
    # 기준봉에서 카운터 방향(r2_dir) = 표 방향(r2_cell 배경) — Pine 에서 같은 식 · 같은 연산 순서
    rng = np.random.default_rng(11)
    T = 260
    C = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, T)))
    A = np.abs(rng.normal(1.5, 0.5, T)) + 0.1
    for N in (20, 50, 100, 200):
        for t in range(T):
            for off in (0, 1):
                txt, bg, _ = r2_cell(C, A, t, off, N)
                d = r2_dir(C, A, t - off, N)
                if txt == '-':
                    assert _isna(d)
                    continue
                assert {UP: 1.0, DN: -1.0, GRAY: 0.0}[bg] == d
                assert r2_run(C, A, t, off, N) >= 1


def test_pine_run_and_layout_lines():
    p = _pine_lines()
    st = [x.strip() for x in p]
    for s in [
        'f_trR2Dir(int n) =>',
        'float cN = close[n]',
        'if bar_index >= n and not na(close) and not na(cN) and cN > 0 and not na(ltAtrTable) and ltAtrTable > 0',
        'float z = (close - cN) / (ltAtrTable * math.sqrt(n))',
        'd := z >= ltFlatTol ? 1.0 : z <= -ltFlatTol ? -1.0 : 0.0',
        'f_trR2Run(float d, int prevRun, float prevD) => na(d) ? 0 : (not na(prevD) and d == prevD and prevRun > 0 ? prevRun + 1 : 1)',
        'trR2D200 = f_trR2Dir(200)',
        'var int trR2Run200 = 0',
        'trR2Run200 := f_trR2Run(trR2D200, trR2Run200, trR2D200[1])',
        'trR2RunAt200 = trR2Run200[trendOff]',
    ]:
        assert s in st, s
    # 전역(들여쓰기 없음) 카운터 · 표 블록보다 앞
    i_run = st.index('trR2RunAt200 = trR2Run200[trendOff]')
    assert p[i_run].startswith('trR2RunAt200') and p[i_run + 1] == 'if tableBar'
    # 기존 '| N봉' 규칙(f_srRun)과 같은 식
    assert any(x.startswith('f_srRun(float sgn, int prevRun, float prevSgn) => na(sgn) ? 0 : (not na(prevSgn) and sgn == prevSgn and prevRun > 0 ? prevRun + 1 : 1)') for x in p)
    # 행 이름 한 곳 · 4행 · 표 크기
    assert sum('"초장기추세"' in x for x in p) == 1
    assert any(x.startswith('f_tblSecRows(int sec) => sec == 0 ? 4 : sec == 1 ? 3 : sec == 2 ? 4 : 3') for x in p)
    assert any(x.startswith('f_tblSecStart(int sec) => sec == 0 ? 0 : sec == 1 ? 5 : sec == 2 ? 9 : 14') for x in p)
    assert any(x.startswith('var table statusTable = table.new(') and ': 18, border_width=1' in x for x in p)
    assert any(x.startswith('TBL_MAX_ROWS = 4') for x in p)
