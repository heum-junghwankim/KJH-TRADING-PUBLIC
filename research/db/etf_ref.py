"""ETF(069500 · 229200) TradingView 거래량 기준표(research/db/ref/etf_tv_volume.csv) 로드 · 검증 · 적용.
(변경 2026-12-02: 'DB 를 TradingView 지표와 싱크' — TV 거래량을 원천으로 쓰는 예외. KRX OpenAPI ETF 승인 후 krx 값으로 교체 예정.)
열: ticker, tf(D/W), date(일봉 = 그 거래일, 주봉 = DB 주 라벨 = 그 주 마지막 세션), volume, source('tradingview'), captured.
파일이 없거나 형식이 틀리면 SourceError(조용히 건너뛰지 않음). 개별주 경로는 이 모듈을 쓰지 않는다."""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import sources as S  # noqa: E402

COLS = ['ticker', 'tf', 'date', 'volume', 'source', 'captured']


def load_ref(path=None):
    """기준표 DataFrame(ticker str, tf, date Timestamp, volume float). 형식 오류 · 파일 없음 · 키 중복 · 음수 · NaN 은 SourceError."""
    path = C.ETF_TV_REF if path is None else path
    if not os.path.exists(path):
        raise S.SourceError(f'ETF TV 기준표 없음: {path}')
    try:
        df = pd.read_csv(path, dtype={'ticker': str})
    except Exception as e:  # noqa: BLE001
        raise S.SourceError(f'ETF TV 기준표 읽기 실패 {type(e).__name__}') from e
    if list(df.columns) != COLS:
        raise S.SourceError(f'ETF TV 기준표 열 이상: {list(df.columns)} (기대 {COLS})')
    try:
        df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d')
        df['volume'] = pd.to_numeric(df['volume'], errors='raise').astype(float)
    except (ValueError, TypeError) as e:
        raise S.SourceError(f'ETF TV 기준표 날짜 · 거래량 형식 이상 {type(e).__name__}') from e
    if df.isna().any().any() or not df['tf'].isin(['D', 'W']).all() or not (df['source'] == 'tradingview').all():
        raise S.SourceError('ETF TV 기준표 값 이상(결측 · tf 가 D/W 아님 · source 가 tradingview 아님)')
    if (df['volume'] < 0).any() or df.duplicated(['ticker', 'tf', 'date']).any() or not df['ticker'].str.fullmatch(r'\d{6}').all():
        raise S.SourceError('ETF TV 기준표 값 이상(음수 거래량 · 키 중복 · 종목 코드 6자리 아님)')
    w = df[df['tf'] == 'W']
    if w.assign(p=w['date'].dt.to_period('W-SUN')).duplicated(['ticker', 'p']).any():
        raise S.SourceError('ETF TV 기준표 주봉 행이 같은 주(월~일)에 중복')
    return df


def daily(ref, code):
    """ticker 의 일봉 기준 거래량 Series(index = 날짜)."""
    g = ref[(ref['ticker'] == code) & (ref['tf'] == 'D')]
    return pd.Series(g['volume'].to_numpy(), index=pd.DatetimeIndex(g['date']), name='v').sort_index()


def apply_daily(d, vs, ref_v):
    """d(index = 날짜, v)의 거래량을 ref_v(일봉 기준)로 덮어쓰고 vol_source = 'tv_ref'. 반환 (df, vs). d 의 날짜 범위 안에 있는데 d 에 행이 없는 기준 날짜는 SourceError."""
    if not len(ref_v):
        return d, vs
    inside = ref_v.index[(ref_v.index >= d.index.min()) & (ref_v.index <= d.index.max())]
    lost = inside[~inside.isin(d.index)]
    if len(lost):
        raise S.SourceError(f'ETF TV 기준표 일봉 날짜가 DB 행에 없음: {[str(x.date()) for x in lost[:5]]}')
    use = d.index.isin(ref_v.index)
    out = d.copy(); vs = vs.copy()
    out.loc[use, 'v'] = ref_v.reindex(out.index)[use]
    vs[use] = 'tv_ref'
    return out, vs


def apply_weekly(wk, code, ref=None):
    """주봉 집계 직후 호출(ETF 경로 전용): wk(index = 주 마지막 세션, v)에서 기준표 주봉 행이 가리키는 주의 v 를 덮어쓴 사본. 같은 주(월~일) 로 매칭.
    매칭되는 주가 없는 기준 행이 있으면 SourceError."""
    ref = load_ref() if ref is None else ref
    g = ref[(ref['ticker'] == code) & (ref['tf'] == 'W')]
    if not len(g) or not len(wk):
        return wk
    per = wk.index.to_period('W-SUN')
    m = pd.Series(g['volume'].to_numpy(), index=pd.DatetimeIndex(g['date']).to_period('W-SUN'))
    lost = m.index[~m.index.isin(per)]
    if len(lost):
        raise S.SourceError(f'ETF TV 기준표 주봉이 DB 주에 없음: {[str(x) for x in lost[:5]]}')
    out = wk.copy()
    nv = pd.Series(per).map(m).to_numpy()
    use = ~pd.isna(nv)
    out.loc[use, 'v'] = nv[use].astype(float)
    return out
