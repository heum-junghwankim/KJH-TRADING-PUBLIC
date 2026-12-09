"""ETF TV 거래량 기준표(etf_ref.py · fetch_etf 우선순위 · build ETF 주봉 덮어쓰기) — 모의 데이터, 네트워크 없음 (변경 2026-12-02)."""
import numpy as np
import pandas as pd
import pytest

import config as C
import etf_ref as ER
import fetch_etf as F
import sources as S
import os as _os

# 실제 기준표 파일 내용을 확인하는 테스트만 skip 한다(제3자 데이터라 배포본에 동봉하지 않음). 부재 시 대체 동작은 아래 합성 데이터 테스트가 검증한다.
NEEDS_REAL_TV_REF = pytest.mark.skipif(not _os.path.exists(C.ETF_TV_REF),
                                       reason='실제 ETF TV 거래량 기준표(research/db/ref/etf_tv_volume.csv) 미동봉 — 파일 내용 검증 전용')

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


@NEEDS_REAL_TV_REF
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


# ---- 기준표 미동봉 대체(변경 2026-12-09): 파일이 없으면 덮어쓰기 생략 + 경고 1줄, 있으면 기존 동작 그대로 — 합성 데이터 · 네트워크 없음
def _missing(tmp_path, monkeypatch):
    p = str(tmp_path / 'absent.csv')
    monkeypatch.setattr(C, 'ETF_TV_REF', p); monkeypatch.setattr(ER, '_WARNED_MISSING', False)
    return p


def test_load_ref_optional_missing_returns_none_and_warns_once(tmp_path, monkeypatch, capsys):
    p = _missing(tmp_path, monkeypatch)
    assert ER.load_ref_optional() is None and ER.load_ref_optional(p) is None
    err = capsys.readouterr().err
    assert err.count('\n') == 1 and '기준표 없음' in err and 'absent.csv' in err and str(tmp_path) not in err   # 1줄 · 파일 이름만
    with pytest.raises(S.SourceError):                                                # load_ref 자체는 여전히 엄격
        ER.load_ref(p)


def test_load_ref_optional_present_equals_load_ref_and_keeps_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ER, '_WARNED_MISSING', False)
    p = _write(tmp_path, GOOD)
    monkeypatch.setattr(C, 'ETF_TV_REF', p)
    assert ER.load_ref_optional().equals(ER.load_ref(p)) and ER.load_ref_optional(p).equals(ER.load_ref())
    assert capsys.readouterr().err == ''                                              # 파일이 있으면 경고 없음
    _write(tmp_path, 'bad')                                                           # 있는데 형식 오류 → 대체하지 않고 멈춤
    with pytest.raises(S.SourceError):
        ER.load_ref_optional()


def test_apply_weekly_without_ref_file_keeps_aggregated(tmp_path, monkeypatch):
    _missing(tmp_path, monkeypatch)
    wk = _wk(['2019-01-04', '2019-01-11'], [1.0, 2.0])
    assert ER.apply_weekly(wk, '111111').equals(wk)
    ref = ER.load_ref(_write(tmp_path, GOOD))                                         # ref 를 직접 주면 파일 유무와 무관하게 기존 동작
    assert ER.apply_weekly(wk, '111111', ref)['v'].tolist() == [7000.0, 2.0]


def _fetch_one(tmp_path, monkeypatch, ref_path):
    idx = pd.bdate_range('2025-04-07', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    out = tmp_path / ('out_' + _os.path.basename(ref_path)); out.mkdir()
    monkeypatch.setattr(C, 'ETF_RAW', str(out)); monkeypatch.setattr(C, 'ETF_TV_REF', ref_path)
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv); monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))
    monkeypatch.setattr(F, 'DAUM_FROM', '2025-04-14')
    monkeypatch.setattr(F, 'daum_volume', lambda code: pd.Series(55.0, index=idx[idx != pd.Timestamp('2025-04-16')]))
    F.fetch('2025-04-07', '2025-12-31')
    return pd.read_parquet(out / 'etf_111111.parquet').set_index('date')


def test_fetch_without_ref_falls_back_to_daum_yahoo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ER, '_WARNED_MISSING', False)
    no = _fetch_one(tmp_path, monkeypatch, str(tmp_path / 'absent.csv'))
    assert 'tv_ref' not in set(no['vol_source']) and set(no['vol_source']) == {'daum', 'yahoo'}
    assert (no.loc[:'2025-04-11', 'vol_source'] == 'yahoo').all() and (no.loc[:'2025-04-11', 'v'] == 100.0).all()   # DAUM_FROM 이전 = Yahoo
    assert no.loc['2025-04-15', 'v'] == 55.0 and no.loc['2025-04-15', 'vol_source'] == 'daum'                       # 기준표 날짜도 Daum
    assert no.loc['2025-04-16', 'v'] == 100.0 and no.loc['2025-04-16', 'vol_source'] == 'yahoo'                     # Daum 결측일 = Yahoo
    assert capsys.readouterr().err.count('기준표 없음') == 1
    ref = tmp_path / 'r.csv'; ref.write_text(HEAD + '111111,D,2025-04-15,777,tradingview,2026-12-02\n')
    yes = _fetch_one(tmp_path, monkeypatch, str(ref))
    assert yes.loc['2025-04-15', 'v'] == 777.0 and yes.loc['2025-04-15', 'vol_source'] == 'tv_ref'
    diff = (yes['v'] != no['v']) | (yes['vol_source'] != no['vol_source'])
    assert diff.sum() == 1 and diff.loc['2025-04-15']                                 # 차이는 기준표 날짜의 거래량 · 출처뿐
    cols = [c for c in yes.columns if c not in ('v', 'vol_source')]
    assert yes[cols].equals(no[cols])                                                 # OHLC · source · fb 는 기준표 유무와 무관


def test_process_etf_without_ref_runs_and_trend_unchanged(tmp_path, monkeypatch):
    import build as B
    n = 700                                                                            # 2022-06 ~ : 저장 구간(IND_START 이후)에 주봉 추세가 준비되도록
    idx = pd.bdate_range('2022-06-01', periods=n)
    c = 100.0 + np.cumsum(np.sin(np.arange(n) / 7.0))
    d = pd.DataFrame({'o': c, 'h': c + 1.0, 'l': c - 1.0, 'c': c, 'v': 10.0 + np.arange(n) % 5, 'source': 'yahoo', 'vol_source': 'yahoo', 'ticker': '111111', 'fb': 0}, index=idx)
    d.index.name = 'date'; d.reset_index().to_parquet(tmp_path / 'etf_111111.parquet', index=False)
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path)); monkeypatch.setattr(ER, '_WARNED_MISSING', False)
    monkeypatch.setattr(C, 'ETF_TV_REF', str(tmp_path / 'absent.csv'))
    no = B.process_etf('111111')                                                       # 파일 없음 → 멈추지 않음
    ref = tmp_path / 'r.csv'; ref.write_text(HEAD + '111111,W,2024-03-08,99999,tradingview,2026-12-02\n')
    monkeypatch.setattr(C, 'ETF_TV_REF', str(ref))
    yes = B.process_etf('111111')
    assert no['ind_daily'].equals(yes['ind_daily'])                                  # 일봉은 기준표 주봉의 영향 없음
    tr = [k for k in yes['ind_weekly'].columns if k.startswith('trend_') and k.endswith(('_ret', '_z', '_dir'))]
    # (구) len(tr) == 9 — 변경 2026-12-10: 초장기추세(200) R2 3열 추가로 12열
    assert len(tr) == 12 and no['ind_weekly'][tr].equals(yes['ind_weekly'][tr])     # 추세 R2(가격 · ATR 만 사용)는 거래량과 무관
    assert no['ind_weekly']['trend_s_dir'].notna().any()                             # 비어 있는 열끼리의 비교가 아님
    assert not no['ind_weekly'].equals(yes['ind_weekly'])                             # 기준표 주봉은 실제로 거래량 계열 열을 바꾼다(대조군)
