"""스키마 정의 한 곳 (열 사전 · 차트 행 라벨 · 파서 종류). README 열 사전은 `python research/db/schema.py --readme` 로 생성하고
tests/test_schema.py 가 README 와 일치하는지 검사한다. DB 빌드는 여기서 열 이름을 읽는다."""
import sys

# ---------------------------------------------------------------- 차트 행(Pine 라벨) → (열 접두, 파서 종류, 설명)
# 순서 = 열 순서. 라벨은 pine_get_tables 출력의 '행' 이름과 동일(공백 포함).
ROWS = [
    ('단기추세', 'trend_s', 'trend', '단기 추세 (VWMA20 vs 50) 상태어 (±%|N봉)'),
    ('중기추세', 'trend_m', 'trend', '중기 추세 (VWMA50 vs 100)'),
    ('장기추세', 'trend_l', 'trend', '장기 추세 (VWMA100 vs 200)'),
    ('TEMA 전환', 'tema_x', 'slope', '기울기 전환 TEMA(20): 골든/데드 전환가 % | 현재 기울기 지속 봉'),
    ('DEMA 전환', 'dema_x', 'slope', '기울기 전환 DEMA(20)'),
    ('EMA 전환', 'ema_x', 'slope', '기울기 전환 EMA(20)'),
    ('Sonar 교차', 'sonar_x', 'slope', 'Sonar 모멘텀 교차 전환가 % | 현 상태 지속 봉'),
    ('T/D 교차', 'td_x', 'slope', 'TEMA/DEMA 교차 전환가 % | 지속 봉'),
    ('ATR(7)', 'atr7', 'atr7', 'ATR(7)% (7봉 고점 대비 | 저점 대비 %) — 신설 행(변경 2026-11-29: ATR(7) 행 추가, ATR(14) 행 바로 위). 형식은 ATR(14) 구 형식 `x.x% (-a.a% | +b.b%)`와 같음'),
    ('ATR(14)', 'atr', 'atr', 'ATR(14)% (14봉 고점 대비 | 저점 대비 %) — 현행 형식(변경 2026-11-29: ATR(14) 복귀, 같은 날 구 ATR(5|10|15) "a% | b% | c%"도 같은 열 그룹으로 파싱 · 이력 호환 유지)'),
    ('변동성 위치(20)', 'volq', 'volq', '변동성 위치 Q% (최근 20봉 평균 Q%)'),
    ('밴드워킹(20)', 'bw', 'bandwalk', '밴드워킹(20): 횡보 시 "워킹 ↑% | ↓%", 워킹 중 "횡보전환 : ±%"'),
    ('이격도(20|50)', 'disp', 'disp', '이격도 20 | 50 (종가 / SMA × 100)'),
    ('50선', 'ma50', 'maline', 'VWMA50 선의 종가 대비 % | 선 위/아래 같은 쪽 연속 봉'),
    ('100선', 'ma100', 'maline', 'VWMA100'),
    ('200선', 'ma200', 'maline', 'VWMA200'),
    ('Stoch EMA(20)', 'stoch_ema', 'pct', '종가의 EMA(20) 이격 %'),
    ('Stoch 과매수', 'stoch_ob', 'zones', '과매수(K ≥ 80) 선: "5선, 10선, 20선"'),
    ('Stoch 과매도', 'stoch_os', 'zones', '과매도(K ≤ 20) 선'),
    ('OBV ADX', 'obvadx', 'obvadx', 'OBV-ADX-DISP(구: OBV-ADX, 2026-11-24 이름 변경) 라벨 (롱/숏 유리 · 강화/약화 · 중립(휩쏘))'),
    ('ADX', 'adx', 'adx', 'ADX 값 · 충분/약함 · (과열)'),
    ('DI 방향', 'di', 'di', '+DI / -DI 우위'),
]
ROW_BY_LABEL = {r[0]: r for r in ROWS}
# 행 라벨 별칭(차트 표 개편 호환): 새 행 이름 → 기존 행 정의. 순회는 ROWS 로 한다(별칭 제외).
ROW_ALIASES = {'ATR(5|10|15)': 'ATR(14)'}   # 변경 2026-11-29: Auto VWAP 표 ATR(14) 행 → ATR(5|10|15)
for _a, _o in ROW_ALIASES.items():
    ROW_BY_LABEL[_a] = ROW_BY_LABEL[_o]
ROW_BY_PREFIX = {r[1]: r for r in ROWS}

# 파서 종류별 파싱 열(접미사, DuckDB 형, 설명). raw 열은 `{prefix}_raw` VARCHAR 공통.
KINDS = {
    'trend': [('state', 'VARCHAR', '상태어(강상승·상승·약상승·약하락·하락·강하락·골든 크로스·데드 크로스)'),
              ('code', 'TINYINT', '강상승 3·상승 2·약상승 1·약하락 -1·하락 -2·강하락 -3·골든크로스 9·데드크로스 -9'),
              ('dir', 'TINYINT', '상승 계열 +1 / 하락 계열 -1'),
              ('pct', 'DOUBLE', '이동 %'), ('bars', 'SMALLINT', '지속 봉 수')],
    'slope': [('dir', 'TINYINT', '골든 +1 / 데드 -1'), ('pct', 'DOUBLE', '전환 가격의 종가 대비 %'),
              ('bars', 'SMALLINT', '지속 봉 수'), ('na', 'TINYINT', '"불가" 표기 1')],
    'atr': [('pct', 'DOUBLE', 'ATR(14)/종가 % (구 형식 행 ATR(14), 신 형식 행에서는 NULL)'), ('hi_pct', 'DOUBLE', '14봉 고점 대비 % (구 형식만)'),
            ('lo_pct', 'DOUBLE', '14봉 저점 대비 % (구 형식만)'),
            ('5_pct', 'DOUBLE', 'ATR(5)/종가 % (신 형식 행 ATR(5|10|15), 변경 2026-11-29)'), ('10_pct', 'DOUBLE', 'ATR(10)/종가 % (신 형식)'),
            ('15_pct', 'DOUBLE', 'ATR(15)/종가 % (신 형식)')],
    'atr7': [('pct', 'DOUBLE', 'ATR(7)/종가 %'), ('hi_pct', 'DOUBLE', '7봉 고점 대비 %'), ('lo_pct', 'DOUBLE', '7봉 저점 대비 %')],
    'volq': [('pct', 'DOUBLE', '변동성 위치 Q %'), ('avg', 'DOUBLE', '최근 20봉 평균 Q %')],
    'bandwalk': [('kind', 'TINYINT', '0 = 횡보(워킹 없음, "워킹 a | b" 표기) / 1 = 워킹 중("횡보전환 : x" 표기, 방향은 bw_state)'),
                 ('up_pct', 'DOUBLE', '횡보 시 상승 워킹 진입 경계 %'), ('dn_pct', 'DOUBLE', '횡보 시 하락 워킹 진입 경계 %'),
                 ('flat_pct', 'DOUBLE', '워킹 중 횡보 전환 경계 %')],
    'disp': [('20', 'DOUBLE', '이격도 20'), ('50', 'DOUBLE', '이격도 50')],
    'maline': [('pct', 'DOUBLE', '선 값의 종가 대비 %'), ('bars', 'SMALLINT', '같은 쪽 연속 봉')],
    'pct': [('pct', 'DOUBLE', '%')],
    'zones': [('n', 'TINYINT', '해당 선 개수'), ('s5', 'TINYINT', '5선 해당'), ('s10', 'TINYINT', '10선 해당'), ('s20', 'TINYINT', '20선 해당')],
    'obvadx': [('side', 'TINYINT', '롱 유리 +1 / 숏 유리 -1 / 중립 0'), ('str', 'TINYINT', '강화 +1 / 약화 -1 / 휩쏘 0')],
    'adx': [('val', 'DOUBLE', 'ADX 값'), ('ok', 'TINYINT', '충분 1 / 약함 0'), ('hot', 'TINYINT', '(과열) 표기 1')],
    'di': [('dir', 'TINYINT', '+DI 우위 +1 / -DI 우위 -1')],
}


def kind_cols(prefix, kind):
    """파서 종류 → [(열 이름, 형, 설명)] (raw 포함)."""
    desc = ROW_BY_PREFIX[prefix][3]
    cols = [(f'{prefix}_raw', 'VARCHAR', f'차트 원문: {desc}')]
    for suf, typ, d in KINDS[kind]:
        cols.append((f'{prefix}_{suf}', typ, d))
    return cols


# ---------------------------------------------------------------- 지표 외 구조화 열(엔진 값 직접, 문자열 아님)
# 일·주 공통. (열, 형, 설명)
STRUCT = [
    ('atr14', 'DOUBLE', 'ATR(14) 가격(수정주가)'),
    ('bw_state', 'TINYINT', '밴드워킹(20) 상태: +1 상승 워킹 / -1 하락 워킹 / 0 횡보 (엔진 값)'),
    ('bw_bars', 'SMALLINT', '밴드워킹(20) 현 상태 연속 봉'),
    ('v20_up2', 'DOUBLE', 'VWAP(20) 밴드2 상단 가격'), ('v20_lo2', 'DOUBLE', 'VWAP(20) 밴드2 하단 가격'),
    ('v50_up2', 'DOUBLE', 'VWAP(50) 밴드2 상단 가격'), ('v50_lo2', 'DOUBLE', 'VWAP(50) 밴드2 하단 가격'),
    ('v20_up2_pct', 'DOUBLE', '밴드2 상단(20)의 종가 대비 % = (상단/종가-1)×100'),
    ('v20_lo2_pct', 'DOUBLE', '밴드2 하단(20)의 종가 대비 %'),
    ('v20_pos', 'DOUBLE', '밴드 내 위치(20) = (종가-하단)/(상단-하단), 0 하단 · 1 상단'),
    ('v50_up2_pct', 'DOUBLE', '밴드2 상단(50)의 종가 대비 %'), ('v50_lo2_pct', 'DOUBLE', '밴드2 하단(50)의 종가 대비 %'),
    ('v50_pos', 'DOUBLE', '밴드 내 위치(50)'),
    ('vol', 'DOUBLE', '거래량(수정)'), ('vol_sma', 'DOUBLE', '거래량 SMA(기간 = meta.vol_sma_len, 기본 20)'),
    ('vol_ratio', 'DOUBLE', '거래량 / 거래량 SMA'), ('trdval', 'DOUBLE', '거래대금(원, KRX 원자료 합)'),
    ('trdval_avg20', 'DOUBLE', '직전 20 세션 평균 거래대금(t 포함, 일봉 기준; 주봉 행은 마지막 일봉 값)'),
    ('stoch_k_fast', 'DOUBLE', '삼중 스토캐스틱 K(5/3/3)'), ('stoch_k_mid', 'DOUBLE', 'K(10/6/6)'), ('stoch_k_slow', 'DOUBLE', 'K(20/9/9)'),
    ('stoch_order', 'TINYINT', 'K선 위치: 정배열(fast>mid>slow) +1 / 역배열 -1 / 중립 0'),
    ('stoch_wave', 'TINYINT', 'wave 배경: 정배열 ∧ 종가>EMA20 = +1 / 역배열 ∧ 종가<EMA20 = -1 / 0 — 폐지 표 feat_* 의 구 정의(값 보존). 현행 ind_* `stoch_wave` = 종가 vs EMA20 · DEMA20(변경 2026-12-09, 지표 수치 표 열 사전)'),
    ('obv_hist', 'DOUBLE', 'OBV-ADX-DISP 히스토그램 = +DI − (−DI) (DI Difference)'),
    ('obv_plus', 'DOUBLE', '+DI'), ('obv_minus', 'DOUBLE', '-DI'), ('obv_z', 'DOUBLE', 'DI 차이 Z'),
    ('close_adj', 'DOUBLE', '종가(수정주가, bars 테이블 close와 동일 — 조인 편의용)'),
    # RSI · 다이버전스 (변경 2026-11-22: RSI 다이버전스 열). 규칙 원본 pinescript/RSI-DIV/rsi-divergence-lines.pine (A안 켜짐 기본값), 계산 research/db/rsi_div.py
    ('rsi14', 'DOUBLE', 'RSI(14), 소스 hlc3=(고+저+종)/3, TradingView ta.rsi(RMA) 동일. 봉 수 < 15 인 앞부분 NULL (변경 2026-11-22: RSI 다이버전스 열)'),
    ('rsi_div_bull', 'TINYINT', 'RSI 상승 다이버전스 신호 1/0 — 확정 봉 행(= 저점 피벗 봉 + 1봉, lbL 5 · lbR 1)에만 1, 피벗 봉 행이 아님(시점 누수 없음). 조건: 피벗 간 5~60봉 · RSI 상승 · 저가 하락 · 첫 피벗 RSI <= 30 (A안). 주봉은 다음 마감 주봉 라벨 행'),
    ('rsi_div_bull_p1_rsi', 'DOUBLE', '상승 다이버전스 신호 행의 첫(직전) 저점 피벗 RSI. 신호 없으면 NULL'),
    ('rsi_div_bull_gap', 'SMALLINT', '상승 다이버전스 신호 행의 두 피벗 사이 봉 수(5~60). 신호 없으면 NULL'),
    ('rsi_div_bear', 'TINYINT', 'RSI 하락 다이버전스 신호 1/0 — 확정 봉 행(고점 피벗 봉 + 1봉). 조건: 피벗 간 5~60봉 · RSI 하락 · 고가 상승 · 첫 피벗 RSI >= 70 (A안)'),
    ('rsi_div_bear_p1_rsi', 'DOUBLE', '하락 다이버전스 신호 행의 첫(직전) 고점 피벗 RSI. 신호 없으면 NULL'),
    ('rsi_div_bear_gap', 'SMALLINT', '하락 다이버전스 신호 행의 두 피벗 사이 봉 수(5~60). 신호 없으면 NULL'),
]
# 봉당 1행 신호 테이블(sig_*): 최근 5봉 항목의 원본. v_recent5_* VIEW 가 LAG 0~4 를 만든다.
SIG = [
    ('wpr', 'DOUBLE', '윌리엄스 %R(20) 값 (-100~0)'),
    ('wpr_bull', 'TINYINT', '%R 강세 반전 원(봉 색 원 — 양봉 #089981 · 음봉 #F23645, 매수; 구: 하늘색, 변경 2026-12-03) 1/0'), ('wpr_bear', 'TINYINT', '%R 약세 반전 원(봉 색 원 — 양봉 #089981 · 음봉 #F23645, 매도; 구: 분홍, 변경 2026-12-03) 1/0'),
    ('pierce_line', 'VARCHAR', '선 관통 장대봉이 뚫은 최우선 선(200>100>50>ema, 없으면 NULL)'),
    ('pierce_dir', 'TINYINT', '관통 방향 +1 위로 / -1 아래로'),
    ('candle_color', 'VARCHAR', '차트 캔들 오버라이드 색(Pine barcolor 기본 설정): 200선 보라 · 100선 파랑 · 50선 주황 · EMA 노랑 · 없음 NULL'),
    ('abn_candle', 'TINYINT', '비정상 캔들 래치: 매도(파랑) +1 / 매수(붉은) -1 / 0 (Pine abnShowBg 기본 OFF라 기본 차트엔 미표시)'),
]

BAR_COLS = [('o', 'DOUBLE'), ('h', 'DOUBLE'), ('l', 'DOUBLE'), ('c', 'DOUBLE'), ('v', 'DOUBLE')]


def feat_columns():
    """feat_daily / feat_weekly 열 목록 [(name, type, desc)] — 키 ticker, date 제외."""
    cols = []
    for label, prefix, kind, _ in ROWS:
        cols += kind_cols(prefix, kind)
    cols += STRUCT
    return cols


def sig_columns():
    return list(SIG)


def readme_dictionary():
    """README 열 사전 마크다운(생성물)."""
    L = ['| 열 | 형 | 설명 |', '| --- | --- | --- |']
    for n, t, d in feat_columns():
        L.append(f'| `{n}` | {t} | {d} |')
    L += ['', '`sig_daily` / `sig_weekly` 열:', '', '| 열 | 형 | 설명 |', '| --- | --- | --- |']
    for n, t, d in sig_columns():
        L.append(f'| `{n}` | {t} | {d} |')
    return '\n'.join(L)


def sync_readme(path):
    import re
    txt = open(path, encoding='utf-8').read()
    new = re.sub(r'(<!-- BEGIN DICT -->\n).*?(\n<!-- END DICT -->)', lambda m: m.group(1) + readme_dictionary() + m.group(2), txt, flags=re.S)
    open(path, 'w', encoding='utf-8').write(new)


if __name__ == '__main__':
    if '--sync-readme' in sys.argv:
        import os
        sync_readme(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'README.md'))
    elif '--readme' in sys.argv:
        print(readme_dictionary())
    else:
        print(len(feat_columns()), 'feat cols')
