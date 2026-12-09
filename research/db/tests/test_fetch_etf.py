import numpy as np
import pandas as pd

import fetch_etf as F
import os as _os
import pytest as _pytest
# TODO(다음 단계): ETF 기준표(etf_tv_volume.csv)가 없을 때 Daum 거래량으로 대체하는 로직 구현 후 이 skip 제거.
NO_TV_REF = _pytest.mark.skipif(not _os.path.exists(__import__('config').ETF_TV_REF), reason='ETF TV 기준표 미동봉(공개 리포 제외)')


def test_scaled_fill_uses_prior_common_ratio():
    idx = pd.to_datetime(['2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05'])
    ref = pd.DataFrame({k: [100.0, 110.0, 120.0, 130.0] for k in 'ohlc'}, index=idx); ref['v'] = [10.0, 20.0, 30.0, 40.0]
    yv = ref.copy()
    for k in 'ohlc':
        yv[k] = ref[k] * 1.2
    yv['v'] = ref['v'] / 2
    yv.iloc[2] = np.nan                                   # Yahoo 결측일(01-04)
    out, miss = F._scaled_fill(yv, ref)
    assert miss.tolist() == [False, False, True, False]
    assert np.isclose(out['c'].iloc[2], 120.0 * 1.2) and np.isclose(out['v'].iloc[2], 30.0 / 2)
    assert out.loc[~miss].equals(yv.loc[~miss])           # 정상 봉은 Yahoo 원값 그대로


def test_scaled_fill_leading_gap_uses_next_ratio():
    idx = pd.to_datetime(['2024-01-02', '2024-01-03'])
    ref = pd.DataFrame({k: [100.0, 100.0] for k in 'ohlcv'}, index=idx)
    yv = ref * 2; yv.iloc[0] = np.nan
    out, miss = F._scaled_fill(yv, ref)
    assert np.isclose(out['c'].iloc[0], 200.0) and miss.tolist() == [True, False]


def test_fill_ratio_cap_raises_and_writes_nothing(tmp_path, monkeypatch):
    import pytest
    import config as C
    import sources as S
    idx = pd.bdate_range('2024-01-01', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    yh = nv.iloc[:5] * 1.0                                 # Yahoo 이력이 짧음 → 채움 비율 87%
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피'), '222222': ('B', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv)
    monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (yh, None))
    with pytest.raises(S.SourceError):
        F.fetch('2024-01-01', '2024-12-31')
    assert list(tmp_path.iterdir()) == []                  # 어느 종목도 기록되지 않음


@NO_TV_REF
def test_fetch_writes_both_when_ok(tmp_path, monkeypatch):
    import config as C
    import sources as S
    idx = pd.bdate_range('2024-01-01', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피'), '222222': ('B', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv)
    monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))
    monkeypatch.setattr(F, 'daum_volume', lambda code: pd.Series(dtype=float, index=pd.DatetimeIndex([])))   # 네트워크 차단
    F.fetch('2024-01-01', '2024-12-31')
    assert sorted(p.name for p in tmp_path.iterdir()) == ['etf_111111.parquet', 'etf_222222.parquet']


# ---- 거래량 원천 교체(변경 2026-12-02): Yahoo 거래량 → Daum(DAUM_FROM 이후), 모의 데이터 · 네트워크 없음
def _daum_payload(dates, vols):
    return {'data': [{'date': d, 'candleAccTradeVolume': v} for d, v in zip(dates, vols)]}


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status; self._p = payload

    def json(self):
        if isinstance(self._p, Exception):
            raise self._p
        return self._p


def test_apply_volume_only_after_start_and_missing_keeps_yahoo():
    idx = pd.to_datetime(['2025-04-10', '2025-04-14', '2025-04-15', '2025-04-16'])
    d = pd.DataFrame({'v': [1.0, 2.0, 3.0, 4.0]}, index=idx)
    dv = pd.Series([90.0, 20.0, 40.0], index=pd.to_datetime(['2025-04-10', '2025-04-14', '2025-04-16']))
    out, src = F.apply_volume(d, dv, '2025-04-14', miss_max=1.0)
    assert out['v'].tolist() == [1.0, 20.0, 3.0, 40.0]            # 04-10 은 시작일 이전(Yahoo 유지), 04-15 는 Daum 없음(Yahoo)
    assert src.tolist() == ['yahoo', 'daum', 'yahoo', 'daum']
    assert d['v'].tolist() == [1.0, 2.0, 3.0, 4.0]                # 입력 불변


def test_daum_volume_parses_and_sorts(monkeypatch):
    monkeypatch.setattr(F.requests, 'get', lambda *a, **k: _Resp(200, _daum_payload(['2026-11-30', '2026-11-27'], [70509291, 5])))
    s = F.daum_volume('229200')
    assert s.index.tolist() == pd.to_datetime(['2026-11-27', '2026-11-30']).tolist() and s.iloc[-1] == 70509291.0


def test_daum_volume_bad_format_raises(monkeypatch):
    import pytest
    import sources as S
    for payload in ({}, {'data': []}, {'data': [{'date': '2026-11-30'}]}, _daum_payload(['2026-11-30', '2026-11-30'], [1, 2]),
                    _daum_payload(['2026-11-30'], [-1]), _daum_payload(['2026-11-30'], ['x']), ValueError('no json')):
        monkeypatch.setattr(F.requests, 'get', lambda *a, p=payload, **k: _Resp(200, p))
        with pytest.raises(S.SourceError):
            F.daum_volume('229200')


def test_daum_volume_403_with_valid_body_raises_without_retry(monkeypatch):
    import pytest
    import sources as S
    n = {'c': 0}

    def get(*a, **k):
        n['c'] += 1
        return _Resp(403, _daum_payload(['2026-11-30'], [5]))
    monkeypatch.setattr(F.requests, 'get', get)
    with pytest.raises(S.SourceError, match='HTTP 403'):
        F.daum_volume('229200')
    assert n['c'] == 1


@NO_TV_REF
def test_fetch_uses_daum_volume_and_records_source(tmp_path, monkeypatch):
    import config as C
    import sources as S
    idx = pd.bdate_range('2025-04-07', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv)
    monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))
    monkeypatch.setattr(F, 'DAUM_FROM', '2025-04-14')
    dv = pd.Series(7.0, index=idx[idx != pd.Timestamp('2025-04-16')])     # 04-16 은 Daum 결측
    monkeypatch.setattr(F, 'daum_volume', lambda code: dv)
    F.fetch('2025-04-07', '2025-12-31')
    r = pd.read_parquet(tmp_path / 'etf_111111.parquet').set_index('date')
    assert (r.loc['2025-04-07':'2025-04-11', ['v']].v == 100.0).all() and (r.loc['2025-04-07':'2025-04-11'].vol_source == 'yahoo').all()
    assert r.loc['2025-04-14', 'v'] == 7.0 and r.loc['2025-04-14', 'vol_source'] == 'daum'
    assert r.loc['2025-04-16', 'v'] == 100.0 and r.loc['2025-04-16', 'vol_source'] == 'yahoo'
    assert (r[['o', 'h', 'l', 'c']] == 100.0).all().all()                  # OHLC 는 Yahoo 그대로


def test_fetch_daum_failure_stops_and_writes_nothing(tmp_path, monkeypatch):
    import pytest
    import config as C
    import sources as S
    idx = pd.bdate_range('2025-04-07', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv)
    monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))

    def boom(code):
        raise S.SourceError('daum down')
    monkeypatch.setattr(F, 'daum_volume', boom)
    with pytest.raises(S.SourceError):
        F.fetch('2025-04-07', '2025-12-31')
    assert list(tmp_path.iterdir()) == []


def test_krx_volume_is_unimplemented_skeleton():
    import pytest
    with pytest.raises(NotImplementedError):
        F.krx_volume('069500', '2025-01-01', '2025-12-31')


def test_default_daum_start_and_priority():
    # (구) F.VOL_PRIORITY == ('daum', 'yahoo') — 2026-12-02 TV 기준표 최우선 추가
    assert F.DAUM_FROM == '2026-09-14' and F.VOL_PRIORITY == ('tv_ref', 'daum', 'yahoo')


def _nosleep(monkeypatch):
    monkeypatch.setattr(F.time, 'sleep', lambda s: None)


def test_daum_404_valid_body_raises_http_message(monkeypatch):
    import pytest
    import sources as S
    monkeypatch.setattr(F.requests, 'get', lambda *a, **k: _Resp(404, _daum_payload(['2026-11-30'], [5])))
    with pytest.raises(S.SourceError, match='HTTP 404'):
        F.daum_volume('229200')


def test_daum_5xx_retry_then_success(monkeypatch):
    _nosleep(monkeypatch)
    seq = [_Resp(503), _Resp(500), _Resp(200, _daum_payload(['2026-11-30'], [9]))]
    monkeypatch.setattr(F.requests, 'get', lambda *a, **k: seq.pop(0))
    assert F.daum_volume('229200').iloc[0] == 9.0 and seq == []


def test_daum_5xx_exhausts_retries(monkeypatch):
    import pytest
    import sources as S
    _nosleep(monkeypatch)
    n = {'c': 0}

    def get(*a, **k):
        n['c'] += 1
        return _Resp(502)
    monkeypatch.setattr(F.requests, 'get', get)
    with pytest.raises(S.SourceError, match='HTTP 502'):
        F.daum_volume('229200', tries=3)
    assert n['c'] == 3


def test_daum_connection_error_and_timeout_retry(monkeypatch):
    import pytest
    import sources as S
    _nosleep(monkeypatch)
    seq = [F.requests.ConnectionError('x'), F.requests.Timeout('y'), _Resp(200, _daum_payload(['2026-11-30'], [1]))]

    def get(*a, **k):
        x = seq.pop(0)
        if isinstance(x, Exception):
            raise x
        return x
    monkeypatch.setattr(F.requests, 'get', get)
    assert F.daum_volume('229200').iloc[0] == 1.0

    def always(*a, **k):
        raise F.requests.Timeout('t')
    monkeypatch.setattr(F.requests, 'get', always)
    with pytest.raises(S.SourceError, match='Timeout'):
        F.daum_volume('229200', tries=2)


def _cov_frames():
    idx = pd.bdate_range('2025-04-14', periods=40)
    d = pd.DataFrame({'v': 1.0}, index=idx)
    return d, idx


def test_coverage_limits(monkeypatch):
    import pytest
    import sources as S
    d, idx = _cov_frames()
    F.apply_volume(d, pd.Series(2.0, index=idx), '2025-04-14')                                   # 전부 덮음 → 통과
    ok = pd.Series(2.0, index=idx.delete([5, 6]))                                                  # 2/40 = 5% → 통과(경계)
    out, src = F.apply_volume(d, ok, '2025-04-14'); assert (src == 'daum').sum() == 38
    with pytest.raises(S.SourceError, match='결측'):
        F.apply_volume(d, pd.Series(2.0, index=idx.delete([5, 6, 7])), '2025-04-14')              # 3/40 = 7.5%
    with pytest.raises(S.SourceError, match='커버리지'):
        F.apply_volume(d, pd.Series(2.0, index=idx[:-1]), '2025-04-14')                           # Daum 이 마지막 날 전에 끝남
    with pytest.raises(S.SourceError, match='커버리지'):
        F.apply_volume(d, pd.Series(2.0, index=idx[1:]), '2025-04-14')                            # Daum 이 start 보다 늦게 시작
    with pytest.raises(S.SourceError, match='커버리지'):
        F.apply_volume(d, pd.Series(dtype=float, index=pd.DatetimeIndex([])), '2025-04-14')       # 빈 Daum
    F.apply_volume(d, pd.Series(dtype=float, index=pd.DatetimeIndex([])), '2030-01-01')            # start 이후 날짜 없음 → 점검 생략


def test_fetch_second_ticker_daum_failure_writes_nothing(tmp_path, monkeypatch):
    import pytest
    import config as C
    import sources as S
    idx = pd.bdate_range('2025-04-07', periods=40)
    nv = pd.DataFrame({k: 100.0 for k in 'ohlcv'}, index=idx)
    monkeypatch.setattr(C, 'ETF_RAW', str(tmp_path))
    monkeypatch.setattr(C, 'INDEX_ETFS', {'111111': ('A', '코스피'), '222222': ('B', '코스피')})
    monkeypatch.setattr(S, 'naver', lambda code, n: nv)
    monkeypatch.setattr(S, 'yahoo', lambda code, mk, start: (nv * 1.0, None))
    monkeypatch.setattr(F, 'DAUM_FROM', '2025-04-14')

    def dv(code):
        if code == '222222':
            raise S.SourceError('daum down')
        return pd.Series(7.0, index=idx)
    monkeypatch.setattr(F, 'daum_volume', dv)
    with pytest.raises(S.SourceError):
        F.fetch('2025-04-07', '2025-12-31')
    assert list(tmp_path.iterdir()) == []
