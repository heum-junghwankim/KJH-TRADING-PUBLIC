"""ETF TV 거래량 기준표(etf_ref.py · fetch_etf 우선순위 · build ETF 주봉 덮어쓰기) — 모의 데이터, 네트워크 없음 (변경 2026-12-02)."""
import numpy as np
import pandas as pd
import pytest

import config as C
import etf_ref as ER
import fetch_etf as F
import sources as S
import os as _os
import pytest as _pytest
# TODO(다음 단계): ETF 기준표(etf_tv_volume.csv)가 없을 때 Daum 거래량으로 대체하는 로직 구현 후 이 skip 제거.
NO_TV_REF = _pytest.mark.skipif(not _os.path.exists(__import__('config').ETF_TV_REF), reason='ETF TV 기준표 미동봉(공개 리포 제외)')

HEAD = 'ticker,tf,date,volume,source,captured\n'


def _write(tmp_path, body, head=HEAD):
    p = tmp_path / 'ref.csv'; p.write_text(head + body); return str(p)


GOOD = ('111111,D,2025-04-15,500,tradingview,2026-12-02\n'
        '111111,W,2019-01-04,7000,tradingview,2026-12-02\n'
        '222222,D,2025-04-15,9,tradingview,2026-12-02\n')


def test_load_ref_parses(tmp_path):
    r = ER.load_ref(_write(tmp_path, GOOD))
    assert len(r) == 3 and r['ticker'].tolist() == ['111111', '111111', '222222'] and r['volume'].dtype == float
    assert ER.daily(r, '111111').to_dict() == {pd.Timestamp('2025-04-15'): 500.0}


def test_load_ref_format_errors(tmp_path):
    with pytest.raises(S.SourceError):
        ER.load_ref(str(tmp_path / 'none.csv'))                                       # 파일 없음
    bad = [(GOOD, 'ticker,tf,date,volume,source\n'),                                  # 열 이상
           ('111111,X,2025-04-15,5,tradingview,c\n', HEAD),                          # tf
           ('111111,D,2025-04-15,5,naver,c\n', HEAD),                                 # source
           ('111111,D,2025-04-15,-5,tradingview,c\n', HEAD),                          # 음수
           ('111111,D,2025-04-15,x,tradingview,c\n', HEAD),                           # 숫자 아님
           ('111111,D,2025/04/15,5,tradingview,c\n', HEAD),                           # 날짜 형식
           ('111111,D,2025-04-15,5,tradingview,c\n111111,D,2025-04-15,6,tradingview,c\n', HEAD),   # 키 중복
           ('11111,D,2025-04-15,5,tradingview,c\n', HEAD),                            # 종목 코드
           ('111111,D,2025-04-15,,tradingview,c\n', HEAD)]                            # 결측
    for body, head in bad:
        with pytest.raises(S.SourceError):
            ER.load_ref(_write(tmp_path, body, head))


def test_load_ref_weekly_same_week_duplicate_raises(tmp_path):
    body = '111111,W,2019-01-02,5,tradingview,c\n111111,W,2019-01-04,6,tradingview,c\n'   # 키는 다르나 같은 주(월~일)
    with pytest.raises(S.SourceError):
        ER.load_ref(_write(tmp_path, body))


@NO_TV_REF
def test_real_ref_file_loads():
    r = ER.load_ref()
    assert set(r['ticker']) == set(C.INDEX_ETFS) and set(r['tf']) == {'D', 'W'}


def test_apply_daily_priority_and_missing_date(tmp_path):
    idx = pd.to_datetime(['2025-04-14', '2025-04-15', '2025-04-16'])
    d = pd.DataFrame({'v': [1.0, 2.0, 3.0]}, index=idx)
    vs = pd.Series(['yahoo', 'daum', 'daum'], index=idx)
    out, vs2 = ER.apply_daily(d, vs, ER.daily(ER.load_ref(_write(tmp_path, GOOD)), '111111'))
    assert out['v'].tolist() == [1.0, 500.0, 3.0] and vs2.tolist() == ['yahoo', 'tv_ref', 'daum']     # tv_ref 가 daum 보다 우선
    assert d['v'].tolist() == [1.0, 2.0, 3.0] and vs.tolist() == ['yahoo', 'daum', 'daum']            # 입력 불변
    with pytest.raises(S.SourceError):                                                # d 범위 안인데 행이 없는 기준 날짜
        ER.apply_daily(d.drop(pd.Timestamp('2025-04-15')), vs.drop(pd.Timestamp('2025-04-15')), pd.Series([5.0], index=pd.to_datetime(['2025-04-15'])))
    assert F.VOL_PRIORITY == ('tv_ref', 'daum', 'yahoo')


def test_fetch_applies_tv_ref_first(tmp_path, monkeypatch):
    idx = pd.bdate_range('2025-04-07', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    ref = tmp_path / 'r.csv'; ref.write_text(HEAD + '111111,D,2025-04-15,777,tradingview,2026-12-02\n')
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path)); monkeypatch.setattr(C, 'ETF_TV_REF', str(ref))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv); monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))
    monkeypatch.setattr(F, 'daum_volume', lambda code: pd.Series(55.0, index=idx))
    F.fetch('2025-04-07', '2025-12-31')
    o = pd.read_parquet(tmp_path / 'etf_111111.parquet').set_index('date')
    assert o.loc['2025-04-15', 'v'] == 777.0 and o.loc['2025-04-15', 'vol_source'] == 'tv_ref'
    assert (o['vol_source'] == 'tv_ref').sum() == 1 and o.loc['2025-04-16', 'vol_source'] in ('yahoo', 'daum')
    ref.write_text('bad')                                                              # 형식 오류 → 멈춤
    with pytest.raises(S.SourceError):
        F.fetch('2025-04-07', '2025-12-31')


def _wk(dates, vols):
    return pd.DataFrame({'o': 1.0, 'h': 1.0, 'l': 1.0, 'c': 1.0, 'v': vols}, index=pd.to_datetime(dates))


def test_apply_weekly_overrides_matching_week_only(tmp_path):
    wk = _wk(['2019-01-04', '2019-01-11', '2019-01-18'], [1.0, 2.0, 3.0])
    ref = ER.load_ref(_write(tmp_path, GOOD))
    out = ER.apply_weekly(wk, '111111', ref)
    assert out['v'].tolist() == [7000.0, 2.0, 3.0] and wk['v'].tolist() == [1.0, 2.0, 3.0]
    assert ER.apply_weekly(wk, '999999', ref).equals(wk)                              # 기준 없는 종목은 불변
    ref2 = ER.load_ref(_write(tmp_path, '111111,W,2018-01-05,5,tradingview,c\n'))
    with pytest.raises(S.SourceError):                                                # DB 주가 없음
        ER.apply_weekly(wk, '111111', ref2)


def test_process_etf_applies_weekly_and_stock_path_untouched(tmp_path, monkeypatch):
    import build as B
    import pickle
    idx = pd.bdate_range('2019-01-02', periods=60)
    d = pd.DataFrame({'o': 100.0, 'h': 101.0, 'l': 99.0, 'c': 100.0, 'v': 10.0, 'source': 'yahoo', 'vol_source': 'yahoo', 'ticker': '111111', 'fb': 0}, index=idx)
    d.index.name = 'date'; d.reset_index().to_parquet(tmp_path / 'etf_111111.parquet', index=False)
    ref = tmp_path / 'r.csv'; ref.write_text(HEAD + '111111,W,2019-01-04,12345,tradingview,2026-12-02\n')
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path)); monkeypatch.setattr(C, 'ETF_TV_REF', str(ref))
    captured = {}
    orig = B.IN.frame
    monkeypatch.setattr(B.IN, 'frame', lambda bars, *a, **k: captured.setdefault(len(captured), bars.copy()) is not None and orig(bars, *a, **k))
    B.process_etf('111111')
    wkbars = captured[1]                                                               # 두 번째 호출 = 주봉
    assert wkbars['v'].iloc[0] == 12345.0 and (wkbars['v'].iloc[1:] == 50.0).all()    # 첫 주(01-02~04) 만 덮어씀, 나머지 주 합 50
    assert (captured[0]['v'] == 10.0).all()                                            # 일봉은 기준표 주봉의 영향 없음
    # 개별주 경로(process_ticker)는 etf_ref 를 호출하지 않는다
    src = open(B.__file__).read().split('def process_ticker')[1].split('def process_etf')[0]
    assert 'ER.' not in src and 'etf_ref' not in src
