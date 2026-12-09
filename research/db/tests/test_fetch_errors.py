"""fetch_krx 오류 처리: 오류 (월, 시장)만 건너뜀 · 오류 시 휴장일 기록 금지 · 재실행은 오류 월만 재수집 (모의 API)."""
import os

import fetch_krx as FK
import config as C

ROW = dict(ISU_CD='000001', ISU_NM='x', MKT_NM='KOSPI', SECT_TP_NM='', TDD_OPNPRC='100', TDD_HGPRC='110', TDD_LWPRC='90', TDD_CLSPRC='105',
           CMPPREVDD_PRC='5', ACC_TRDVOL='10', ACC_TRDVAL='1000', MKTCAP='1', LIST_SHRS='1')


def test_error_month_skipped_and_nodata_not_written(tmp_path, monkeypatch):
    monkeypatch.setattr(C, 'KRX_RAW', str(tmp_path / 'krx_daily'))
    calls = []
    fail = {'on': True}

    def fake(args):
        d, kind = args
        calls.append((d.strftime('%Y-%m'), kind))
        if fail['on'] and d.strftime('%Y-%m') == '2024-02' and kind == 'kosdaq':
            return d, kind, None, 'SourceError: boom'
        return d, kind, ([] if d.weekday() == 0 else [dict(ROW)]), None      # 월요일 = 휴장 모사

    monkeypatch.setattr(FK, '_fetch_day', fake)
    errs, mk = FK.run('2024-01-01', '2024-03-29')
    assert errs and mk is None                                      # 오류 → 휴장일 기록 생략
    assert not os.path.exists(os.path.join(C.KRX_RAW, '_nodata.csv'))
    assert os.path.exists(FK.month_path('2024-01', 'kospi')) and os.path.exists(FK.month_path('2024-02', 'kospi'))
    assert os.path.exists(FK.month_path('2024-03', 'kosdaq'))
    assert not os.path.exists(FK.month_path('2024-02', 'kosdaq'))   # 오류 월 · 시장만 없음
    # 재실행: 오류 월 · 시장만 재수집(다른 월 파일은 건너뜀)
    fail['on'] = False; calls.clear()
    errs, mk = FK.run('2024-01-01', '2024-03-29')
    assert not errs and mk is not None
    assert {c for c in calls} == {('2024-02', 'kosdaq')}
    assert os.path.exists(os.path.join(C.KRX_RAW, '_nodata.csv'))


def test_threads_validated_and_passed(monkeypatch, tmp_path):
    import argparse
    import pytest
    with pytest.raises(argparse.ArgumentTypeError):
        FK._positive_int('0')
    assert FK._positive_int('2') == 2
    # threads 가 ThreadPoolExecutor 로 전달되는지
    monkeypatch.setattr(C, 'KRX_RAW', str(tmp_path / 'krx_daily'))
    seen = []
    real = FK.ThreadPoolExecutor
    monkeypatch.setattr(FK, 'ThreadPoolExecutor', lambda n: (seen.append(n), real(n))[1])
    monkeypatch.setattr(FK, '_fetch_day', lambda a: (a[0], a[1], [dict(ROW)], None))
    FK.fetch('2024-01-02', '2024-01-05', threads=3)
    assert seen and set(seen) == {3}


def test_delay_used_in_fetch_day(monkeypatch):
    import pandas as pd
    slept = []
    monkeypatch.setattr(FK.time, 'sleep', lambda s: slept.append(s))
    monkeypatch.setattr(FK.S, 'krx_day', lambda d, k: [])
    monkeypatch.setattr(FK, 'DELAY', 0.7)
    FK._fetch_day((pd.Timestamp('2024-01-02'), 'kospi'))
    assert slept == [0.7]
    monkeypatch.setattr(FK, 'DELAY', 0.0)
    FK._fetch_day((pd.Timestamp('2024-01-02'), 'kospi'))
    assert slept == [0.7]
