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


def r2_cell(C, A, t, off, n, tol=TOL):
    """auto-vwap.pine R2 블록 직역. C = 종가 배열, A = ltAtrTable(ta.atr(14)) 배열, t = bar_index(마지막 봉), off = trendOff.
    반환 (값 문자열, 배경 코드, 제목)."""
    name = {20: '단기추세', 50: '중기추세', 100: '장기추세'}[n]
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
    txt = ('상승' if up else '하락' if dn else '횡보') + ' ' + ptxt + f'% ({n}봉)'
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
    assert bg == UP and txt == '상승 +2.5% (100봉)'
    C[t] = 97.5
    txt, bg, _ = r2_cell(C, A, t, 0, 100)
    assert bg == DN and txt == '하락 -2.5% (100봉)'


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
    assert r2_cell(C, A, t, 0, 100)[0] == '횡보 +2.4% (100봉)'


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
    for n in (20, 50, 100):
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
    assert txt == f'횡보 {expect}% (20봉)'
    assert '-0.0' not in txt


def test_direction_and_pct_sign_independent():
    # 방향은 z, %는 ret: 큰 ATR이면 +3%여도 횡보.
    t = 30
    C = _flat(t + 1)
    C[t] = 103.0
    assert r2_cell(C, np.full(t + 1, 10.0), t, 0, 20)[0] == '횡보 +3.0% (20봉)'
    assert r2_cell(C, np.full(t + 1, 1.0), t, 0, 20)[0] == '상승 +3.0% (20봉)'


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
    for off in (0, 1):
        for N in (20, 50, 100):
            txt, bg, _ = r2_cell(c, eng, n - 1, off, N)
            assert txt.endswith(f'% ({N}봉)') and bg in (UP, DN, GRAY)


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
        'int trR2N = trR2K == 0 ? 20 : trR2K == 1 ? 50 : 100',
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
        'trR2Txt := (trR2Up ? "상승" : trR2Dn ? "하락" : "횡보") + " " + trR2PctTxt + "% (" + str.tostring(trR2N) + "봉)"',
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

