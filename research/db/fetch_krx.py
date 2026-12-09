"""KRX OpenAPI 일별 전 종목 시세 → 월별 Parquet (원주가, 출처 열 포함). 멱등: 이미 있는 월 파일은 건너뜀(--force 로 재수집).
`.data/db/raw/krx_daily/year=YYYY/YYYY-MM.parquet`. 빈 응답(휴장일)은 `krx_daily/_nodata.csv` 에 기록.
키 값은 sources.py 가 파일에서 읽을 뿐 여기서 접근 · 출력하지 않는다.

실행: .venv/bin/python research/db/fetch_krx.py [--start 2019-01-02] [--end 2025-01-31]
"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import sources as S  # noqa: E402

COLS = dict(ISU_CD='ticker', ISU_NM='name', MKT_NM='mkt', SECT_TP_NM='sect_tp', TDD_OPNPRC='o', TDD_HGPRC='h', TDD_LWPRC='l',
            TDD_CLSPRC='c', CMPPREVDD_PRC='cmp', ACC_TRDVOL='vol', ACC_TRDVAL='trdval', MKTCAP='mktcap', LIST_SHRS='shares')
NUM = ['o', 'h', 'l', 'c', 'cmp', 'vol', 'trdval', 'mktcap', 'shares']
SOURCE = 'krx_openapi'


def _positive_int(s):
    v = int(s)
    if v < 1:
        raise argparse.ArgumentTypeError('--threads 는 1 이상')
    return v


DELAY = 0.0      # 호출 사이 대기(초) — KRX 접속 차단('Access Denied' HTTP 403) 방지용, --delay 로 조정


def _fetch_day(args):
    d, kind = args
    if DELAY:
        time.sleep(DELAY)
    try:
        return d, kind, S.krx_day(d, kind), None
    except Exception as e:  # noqa: BLE001
        return d, kind, None, f'{type(e).__name__}: {e}'


def month_path(ym, kind):
    return os.path.join(C.KRX_RAW, f'year={ym[:4]}', f'{kind}_{ym}.parquet')


def fetch(start, end, force=False, threads=C.FETCH_THREADS):
    """월 · 시장 단위로 수집. 오류가 난 (월, 시장)만 건너뛰고(월 파일 미생성 → 재실행 시 그것만 재수집) 나머지는 계속한다.
    반환 errs = [(날짜, 시장, 오류)]. 휴장일 판정(_nodata.csv)은 호출자가 errs 가 비었을 때만 한다(run)."""
    days = pd.bdate_range(start, end)
    os.makedirs(C.KRX_RAW, exist_ok=True)
    nodata_fp = os.path.join(C.KRX_RAW, '_nodata.csv')
    nodata = set(pd.read_csv(nodata_fp, dtype=str)['date']) if os.path.exists(nodata_fp) else set()
    months = sorted({d.strftime('%Y-%m') for d in days})
    errs = []
    for ym in months:
        mdays = [d for d in days if d.strftime('%Y-%m') == ym]
        for kind in ('kospi', 'kosdaq'):
            fp = month_path(ym, kind)
            if os.path.exists(fp) and not force:
                continue
            todo = [(d, kind) for d in mdays if not (d.strftime('%Y-%m-%d') in nodata and not force)]
            with ThreadPoolExecutor(threads) as ex:
                res = list(ex.map(_fetch_day, todo))
            unit_errs = [(str(d.date()), k, err) for d, k, rows, err in res if err]
            if unit_errs:                      # 이 (월, 시장)만 건너뜀 — 다른 월 · 시장은 계속
                errs += unit_errs
                print(f'  {ym} {kind} 오류 {len(unit_errs)}건 — 월 파일 미생성(재실행 시 이 월만 재수집)', file=sys.stderr)
                continue
            frames = []
            for d, k, rows, err in res:
                if not rows:
                    continue                   # 휴장일(빈 응답)
                df = pd.DataFrame(rows).rename(columns=COLS)[list(COLS.values())]
                df.insert(0, 'date', d)
                frames.append(df)
            if frames:
                m = pd.concat(frames, ignore_index=True)
                for c in NUM:
                    m[c] = pd.to_numeric(m[c], errors='coerce')
                m['source'] = SOURCE
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                m.to_parquet(fp + '.tmp', index=False); os.replace(fp + '.tmp', fp)
            print(f'{ym} {kind}: {sum(len(f) for f in frames)}행, {len(frames)}거래일', flush=True)
    return errs


def mark_nodata(start=C.RAW_START, end=C.RAW_END):
    """월 파일에 없는 평일 = 휴장일로 기록(두 시장 합집합 기준). **수집 오류가 없을 때만** 호출한다(오류 월의 평일이 휴장일로 오기록되는 것을 막음)."""
    import glob
    ds = set()
    for fp in glob.glob(os.path.join(C.KRX_RAW, 'year=*', '*.parquet')):
        ds |= set(pd.read_parquet(fp, columns=['date'])['date'].dt.strftime('%Y-%m-%d'))
    all_days = pd.bdate_range(start, end).strftime('%Y-%m-%d')
    miss = [d for d in all_days if d not in ds]
    fp = os.path.join(C.KRX_RAW, '_nodata.csv')
    keep = []                                  # 호출 범위 밖 기존 행은 보존, 범위 안만 갱신(부분 기간 호출이 기존 기록을 지우지 않게)
    if os.path.exists(fp) and os.path.getsize(fp) > 0:     # 0바이트 파일은 기존 행 없음으로 처리
        lo, hi = pd.Timestamp(start).strftime('%Y-%m-%d'), pd.Timestamp(end).strftime('%Y-%m-%d')
        try:
            old = pd.read_csv(fp, dtype=str)['date'].dropna().tolist()
        except (pd.errors.EmptyDataError, KeyError):
            old = []
        keep = [d for d in old if d < lo or d > hi]
    out = sorted(set(keep) | set(miss))
    pd.DataFrame({'date': out}).to_csv(fp + '.tmp', index=False)
    os.replace(fp + '.tmp', fp)                # 임시 파일 작성 후 원자적 교체
    return len(ds), len(miss)


def run(start, end, force=False, threads=C.FETCH_THREADS):
    """수집 + (오류 없을 때만) 휴장일 기록. 반환 (errs, mark 결과 또는 None)."""
    e = fetch(start, end, force, threads)
    return e, (None if e else mark_nodata(start, end))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default=C.RAW_START); ap.add_argument('--end', default=C.RAW_END)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--threads', type=_positive_int, default=C.FETCH_THREADS); ap.add_argument('--delay', type=float, default=0.0)
    a = ap.parse_args()
    DELAY = a.delay
    e, mk = run(a.start, a.end, a.force, a.threads)
    print('trading days / nodata', mk, 'errors', len(e))
    if e:
        print(e[:5], '— 휴장일 기록(_nodata.csv) 생략, 재실행하면 오류 월만 재수집'); sys.exit(1)
