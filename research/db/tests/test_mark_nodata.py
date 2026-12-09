import os

import pandas as pd

import config as C
import fetch_krx as F


def _mk_raw(root, days):
    d = os.path.join(root, 'year=2026')
    os.makedirs(d)
    pd.DataFrame({'date': pd.to_datetime(days), 'x': 1}).to_parquet(os.path.join(d, 'm.parquet'), index=False)


def test_mark_nodata_partial_range_keeps_outside_rows(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(C, 'KRX_RAW', root)
    _mk_raw(root, ['2026-11-02', '2026-11-03', '2026-11-04', '2026-11-05', '2026-11-06'])
    fp = os.path.join(root, '_nodata.csv')
    pd.DataFrame({'date': ['2020-01-01', '2026-10-09', '2026-11-04']}).to_csv(fp, index=False)  # 11-04 는 이제 거래일
    F.mark_nodata('2026-11-01', '2026-11-13')
    got = pd.read_csv(fp, dtype=str)['date'].tolist()
    assert '2020-01-01' in got and '2026-10-09' in got      # 범위 밖 보존
    assert '2026-11-04' not in got                           # 범위 안은 갱신
    assert '2026-11-09' in got and '2026-11-13' in got       # 범위 안 신규 휴장
    assert got == sorted(set(got))


def test_mark_nodata_idempotent(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(C, 'KRX_RAW', root)
    _mk_raw(root, ['2026-11-02'])
    F.mark_nodata('2026-11-01', '2026-11-06')
    a = open(os.path.join(root, '_nodata.csv')).read()
    F.mark_nodata('2026-11-01', '2026-11-06')
    assert open(os.path.join(root, '_nodata.csv')).read() == a


def test_mark_nodata_boundary_days(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(C, 'KRX_RAW', root)
    _mk_raw(root, ['2026-11-02'])
    fp = os.path.join(root, '_nodata.csv')
    pd.DataFrame({'date': ['2026-10-30', '2026-11-03', '2026-11-06', '2026-11-09']}).to_csv(fp, index=False)
    F.mark_nodata('2026-11-03', '2026-11-06')              # lo · hi 당일은 범위 안 → 갱신, 그 밖은 보존
    got = pd.read_csv(fp, dtype=str)['date'].tolist()
    assert '2026-10-30' in got and '2026-11-09' in got
    assert '2026-11-03' in got and '2026-11-06' in got     # 두 날 모두 월 파일에 없으므로 휴장 재기록


def test_mark_nodata_zero_byte_and_header_only(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(C, 'KRX_RAW', root)
    _mk_raw(root, ['2026-11-02'])
    fp = os.path.join(root, '_nodata.csv')
    open(fp, 'w').close()                                  # 0바이트
    F.mark_nodata('2026-11-02', '2026-11-04')
    assert pd.read_csv(fp, dtype=str)['date'].tolist() == ['2026-11-03', '2026-11-04']
    open(fp, 'w').write('date\n')                          # 헤더만
    F.mark_nodata('2026-11-02', '2026-11-04')
    assert pd.read_csv(fp, dtype=str)['date'].tolist() == ['2026-11-03', '2026-11-04']
    assert not os.path.exists(fp + '.tmp')
