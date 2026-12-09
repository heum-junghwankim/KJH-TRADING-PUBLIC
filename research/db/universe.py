"""종목 유형 · 월별 유니버스 · 시가총액 구분 · 섹터 (시점 기준: 월 m 플래그 = m−1 마지막 세션까지 정보).

종목 메타 열 이름·표기는 .data/krx/stocks.csv 와 동일: 이름 · 티커 · 코스피/코스닥 · 섹터 · 시가총액 구분 · KIND업종.
"""
import os
import re

import numpy as np
import pandas as pd

import config as C

LIQ_SESSIONS = 7     # 정리매매 근사: 상장폐지일 직전 7거래일 (태그 LIQ-APPROX)


def classify(ticker, name, listing_type=None, sect_tp=None):
    """종목 유형. listing.csv(공공 수집, 사명 기반 추정)가 있으면 그것, 없으면 코드 · 사명 규칙. 유형 ∈ 보통주 · 우선주 · SPAC · 리츠 · 기타."""
    n = name or ''
    if isinstance(sect_tp, str) and sect_tp.startswith('SPAC'):
        t = 'SPAC'
    elif listing_type and isinstance(listing_type, str):
        t = listing_type
    elif '스팩' in n or '기업인수목적' in n:
        t = 'SPAC'
    elif '리츠' in n or '리얼티' in n or '인프라투융자' in n:
        t = '리츠'
    elif re.search(r'제\d+호', n):
        t = '기타'
    else:
        t = '보통주'
    # 우선주는 **코드 끝자리(≠'0')로만** 판정한다(KRX 코드 체계). listing 의 '우선주'는 사명 끝 '우' 추정이라
    # 보통주(예: 159910 에코글로우 · 294090 이오플로우 · 458650 성우 · 115960 연우)를 잘못 걸렀다 → 끝자리 0 이면 보통주로 되돌린다.
    if t == '우선주' and ticker[-1] == '0':
        t = '보통주'
    elif t == '보통주' and ticker[-1] != '0':
        t = '우선주'
    return t


# 시가총액 순위 대상 = 마스터와 같은 범위(보통주 + 리츠; 스팩 · 우선주 · 기타 제외)
CAP_TYPES = {'보통주', '리츠'}
# 지표 유니버스 = 보통주 한정(ETF · ETN · SPAC · 우선주 · 리츠 제외)
UNIV_TYPES = {'보통주'}


def load_master():
    m = pd.read_csv(C.STOCK_MASTER, dtype=str)
    return m


def load_listing():
    p = os.path.join(C.REF_DIR, 'listing.csv')
    return pd.read_csv(p, dtype=str) if os.path.exists(p) else pd.DataFrame()


def load_sector_map():
    s = pd.read_csv(C.SECTOR_MAP, dtype=str)
    # 표기: master 는 '농업·임업 및 어업', sector_map 은 '농업, 임업 및 어업'
    s['KRX지수업종'] = s['KRX지수업종'].str.replace('농업, 임업 및 어업', '농업·임업 및 어업', regex=False)
    return {(a, b): c for a, b, c in zip(s['KIND업종'], s['시장'], s['KRX지수업종'])}


def cap_bucket(rank, market):
    b1, b2 = C.CAP_BREAKS[market]
    return '대형' if rank <= b1 else ('중형' if rank <= b2 else '소형')


def symbols_table(tickers, names, markets, listing, master, secmap, sect_tp=None):
    sect_tp = sect_tp or {}
    """종목 메타 DataFrame (열: 이름 · 티커 · 코스피/코스닥 · 섹터 · 시가총액 구분(현재, 참고) · KIND업종 + 유형 · 상태 · 상장폐지일 · 섹터출처).
    섹터: 마스터에 있으면 그대로 / 없으면 listing KIND업종 → sector_map(KIND업종, 시장) / 매핑 안 되면 빈칸(추정 채움 금지)."""
    lst = listing.set_index('티커') if len(listing) else pd.DataFrame()
    mst = master.set_index('티커')
    rows = []
    for t, nm, mk in zip(tickers, names, markets):
        L = lst.loc[t] if (len(lst) and t in lst.index) else None
        M = mst.loc[t] if t in mst.index else None
        typ = classify(t, nm, None if L is None else L['종목유형'], sect_tp.get(t))
        kind = None if M is None else M['KIND업종']
        if (kind is None or pd.isna(kind)) and L is not None and isinstance(L['KIND업종'], str):
            kind = L['KIND업종']
        if M is not None and isinstance(M['섹터'], str):
            sec, src = M['섹터'], 'master'
        elif isinstance(kind, str) and (kind, mk) in secmap:
            sec, src = secmap[(kind, mk)], 'listing_kind+sector_map'
        else:
            sec, src = None, None
        rows.append({'이름': nm, '티커': t, '코스피/코스닥': mk, '섹터': sec, '시가총액 구분_2026': None if M is None else (M['시가총액 구분'] if isinstance(M['시가총액 구분'], str) else None),
                     'KIND업종': kind if isinstance(kind, str) else None, '종목유형': typ,
                     '상태': None if L is None else L['상태'], '상장폐지일': None if (L is None or not isinstance(L['상장폐지일'], str)) else L['상장폐지일'],
                     '상장일': None if (L is None or not isinstance(L['상장일'], str)) else L['상장일'], '섹터출처': src})
    return pd.DataFrame(rows)


def monthly_universe(raw, symbols, months, liq_floor=C.LIQ_FLOOR, liq_window=C.LIQ_WINDOW):
    """월별 시점 테이블. raw = load_raw_krx() 전체. months = ['2024-01', …].
    기준일 = m−1 마지막 세션(raw 에 있는 마지막 날). 열: ym · ticker · asof · trdval_avg20 · mktcap · mkt_rank · cap_class · is_halted ·
    is_admin · is_liquidation · type_ok · in_universe."""
    days = np.sort(raw['date'].unique())
    typ = symbols.set_index('티커')['종목유형'].to_dict()
    dly = symbols.set_index('티커')['상장폐지일'].to_dict()
    out = []
    for ym in months:
        first = pd.Timestamp(ym + '-01')
        prev_days = days[days < np.datetime64(first)]
        asof = prev_days[-1]
        win = prev_days[-liq_window:]
        sub = raw[raw['date'].isin(win)]
        g = sub.groupby('ticker')
        avg = g['trdval'].mean()
        cnt = g['trdval'].count()
        last = raw[raw['date'] == asof].set_index('ticker')
        df = pd.DataFrame({'ticker': last.index, 'mkt': last['mkt'].values, 'mktcap': last['mktcap'].values, 'vol': last['vol'].values,
                           'o': last['o'].values, 'sect_tp': last['sect_tp'].values}).reset_index(drop=True)
        df['trdval_avg20'] = df['ticker'].map(avg).where(df['ticker'].map(cnt) >= max(5, liq_window // 2))
        df['type'] = df['ticker'].map(typ).fillna('보통주')
        df['market'] = df['mkt'].map({'KOSPI': '코스피', 'KOSDAQ': '코스닥'})
        # 시가총액 순위 · 구분: 시장별, CAP_TYPES 안에서
        df['mkt_rank'] = np.nan
        for mk in ('코스피', '코스닥'):
            sel = (df['market'] == mk) & df['type'].isin(CAP_TYPES) & (df['mktcap'] > 0)
            df.loc[sel, 'mkt_rank'] = df.loc[sel, 'mktcap'].rank(ascending=False, method='first')
        df['cap_class'] = [None if np.isnan(r) else cap_bucket(r, mk) for r, mk in zip(df['mkt_rank'], df['market'])]
        df['is_halted'] = ((df['vol'] == 0) | (df['o'] <= 0)).astype(int)
        df['asof'] = pd.Timestamp(asof)
        df['ym'] = ym
        out.append(df)
    return pd.concat(out, ignore_index=True)


def finalize_universe(uni, symbols, admin_snap, days):
    """monthly_universe 결과에 is_admin · is_liquidation · type_ok · in_universe 와 stocks.csv 표기 열을 채운다.
    is_admin: 코스닥은 일별 시세 소속부 '관리종목'(1) 아니면 0, 코스피는 admin.csv 스냅샷(지정일 ≤ 기준일)만 1 · 나머지 NULL(미확인, 0으로 채우지 않음).
    in_universe: 보통주 ∧ 거래정지 아님 ∧ 관리종목 아님(NULL 은 제외하지 않음) ∧ 정리매매 아님 ∧ 직전 20일 평균 거래대금 ≥ LIQ_FLOOR."""
    snap = {t: pd.Timestamp(d) for t, d in zip(admin_snap['티커'], admin_snap['지정일'])} if len(admin_snap) else {}
    dly = symbols.set_index('티커')['상장폐지일'].to_dict()
    adm, liq = [], []
    for t, mk, st, asof in zip(uni['ticker'], uni['market'], uni['sect_tp'], uni['asof']):
        a = np.nan
        if mk == '코스닥':
            a = float('관리종목' in (st or ''))
        if t in snap and asof >= snap[t]:
            a = 1.0
        adm.append(a)
        D = dly.get(t)
        q = 0
        if isinstance(D, str):
            j = int(np.searchsorted(days, pd.Timestamp(D).to_datetime64(), side='left'))
            lo, hi = days[max(j - C.LIQ_SESSIONS, 0)], days[min(j, len(days) - 1)]
            q = int(lo <= asof.to_datetime64() < hi)
        liq.append(q)
    uni = uni.copy()
    uni['is_admin'] = adm; uni['is_liquidation'] = liq
    uni['type_ok'] = uni['type'].isin(UNIV_TYPES).astype(int)
    uni['in_universe'] = ((uni['type_ok'] == 1) & (uni['is_halted'] == 0) & (uni['is_admin'].fillna(0) != 1) & (uni['is_liquidation'] == 0)
                          & (uni['trdval_avg20'] >= C.LIQ_FLOOR)).astype(int)
    uni = uni.rename(columns={'cap_class': '시가총액 구분'})
    return uni[['ym', 'ticker', 'asof', 'market', 'type', 'trdval_avg20', 'mktcap', 'mkt_rank', '시가총액 구분', 'is_halted', 'is_admin',
                'is_liquidation', 'type_ok', 'in_universe']]
