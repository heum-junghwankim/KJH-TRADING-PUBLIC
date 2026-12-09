"""DB 빌드 (멱등: 같은 원천 → 같은 결과, DB 파일은 매번 새로 만든다. 연도 · 종목 증분은 --years / --tickers 로 부분 재계산 후 병합).

실행:
  .venv/bin/python research/db/build.py                      # 전체 (config 의 기간)
  .venv/bin/python research/db/build.py --tickers 005930,035420 --out /tmp/x.duckdb   # 부분(테스트)
순서: ① 원천 Parquet 로드 ② 종목 메타 · 월별 유니버스 ③ 후보 종목(지표 기간 중 직전 20일 평균 거래대금 ≥ 1억 월이 하나라도) ④ 종목별 수정주가 ·
일봉/주봉 지표 수치(ind_daily · ind_weekly, 병렬) ⑤ 지수 ETF(ind_* 만) ⑥ DuckDB 적재 · meta.
전체 모드가 만드는 표 = bars_daily · bars_weekly · symbols · price_events · meta · status_daily · universe_monthly · ind_daily · ind_weekly 만
(변경 2026-11-30: 정리. feat_* · sig_* · market_* · VIEW 생성 경로는 제거).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import prep as PR  # noqa: E402
import universe as UN  # noqa: E402
import dbschema as DS  # noqa: E402
import etf_ref as ER  # noqa: E402  (ETF 전용 TV 거래량 기준표, 변경 2026-12-02)
import ind_num as IN  # noqa: E402  (변경 2026-11-30: 지표 수치 DB 동기화 — ind_daily · ind_weekly)


def ind_frames(bars, wk, mt_d, mt_w):
    """지표 수치 표 ind_daily · ind_weekly 행(변경 2026-11-30: 지표 수치 DB 동기화). 계산은 원천 전 구간, 저장은 IND_START ~ IND_END."""
    out = {'ind_daily': IN.frame(bars[['o', 'h', 'l', 'c', 'v']], mt_d, C.IND_START, C.IND_END)}
    if wk is not None and len(wk):
        out['ind_weekly'] = IN.frame(wk[['o', 'h', 'l', 'c', 'v']], mt_w, C.IND_START, C.IND_END)
    return out


def process_ticker(args):
    """종목 1개: raw 원자료 → (bars_daily, bars_weekly, events, ind_daily, ind_weekly).
    feat_* · sig_* 계산은 2026-11-30 제거(제거됨). args[2](ind_only)는 호환용으로 받기만 한다(전체 모드 = ind_only 와 같은 계산)."""
    ticker, g = args[0], args[1]
    bars, ev = PR.adjust(g)
    if len(bars) < C.MIN_BARS + 1:
        return ticker, None
    f0, f1 = pd.Timestamp(C.FEAT_START), pd.Timestamp(C.FEAT_END)
    mt = PR.tick_of(bars['c_raw'].to_numpy())
    pos = [i for i, d in enumerate(bars.index) if f0 <= d <= f1]
    if not pos:
        return ticker, None
    wk = PR.weekly(bars)
    out = dict(events=ev.assign(ticker=ticker))
    out['bars_daily'] = bars[bars.index >= f0].reset_index().assign(ticker=ticker)
    if len(wk):
        wmt = PR.tick_of(wk['c_raw'].to_numpy())
        out['bars_weekly'] = wk[wk.index >= f0][['o', 'h', 'l', 'c', 'v', 'trdval', 'c_raw']].reset_index().rename(columns={'index': 'date'}).assign(ticker=ticker)
    # 지표 수치 표: mintick = 마지막 봉 원주가 호가(값에는 Stoch 범위 하한 · 비정상 캔들에만 쓰임)
    for k, df in ind_frames(bars, wk, float(mt[-1]), float(wmt[-1]) if len(wk) else 1.0).items():
        out[k] = df.assign(ticker=ticker)
    return ticker, out


def process_etf(code):
    """지수 ETF 1개 → {ind_daily, ind_weekly}(market_* 는 2026-11-30 제거)."""
    d = pd.read_parquet(os.path.join(C.ETF_RAW, f'etf_{code}.parquet')).set_index('date').sort_index()
    d = d[['o', 'h', 'l', 'c', 'v', 'source']].copy(); d['trdval'] = np.nan; d['c_raw'] = d['c']
    mt = np.array([1 if p < 2000 else 5 for p in d['c']], float)
    wk = PR.weekly(d)
    wk = ER.apply_weekly(wk, code)   # ETF 전용: 2020-10 이전 주 거래량을 TV 주봉 값으로(변경 2026-12-02). 개별주 경로(process_ticker)는 불변. 기준표 파일이 없으면 집계 거래량 유지(변경 2026-12-09)
    wmt = np.array([1.0] * len(wk)) * mt[wk['last'].to_numpy()]
    return {k: v.assign(ticker=code) for k, v in ind_frames(d, wk, float(mt[-1]), float(wmt[-1]) if len(wk) else 1.0).items()}


def git_rev():
    try:
        r = subprocess.run(['git', '-C', C.REPO, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(['git', '-C', C.REPO, 'status', '--porcelain', '--', 'research/indicators', 'research/strategy/bars.py',  # 구 engine.py → bars.py (D31 aggregate 이동, 리뷰 지적 2026-11-30)
                                'research/db/ind_num.py',  # 지표 수치 표 열 사전 · DDL (코드 리뷰 지적 2026-11-30)
                                'research/strategy/sessions.py', 'research/strategy/sources.py'], capture_output=True, text=True).stdout.strip()
        return r, bool(dirty)
    except Exception:  # noqa: BLE001
        return None, None


def status_tables(raw, symbols, cand, listing, admin_snap):
    """일 단위 상태: is_halted(거래량 0 · 시가 0 · 시세 없음) · is_admin(코스닥 소속부 '관리종목' / 스냅샷 지정일 ≤ 날짜 → 1, 코스닥 그 외 0, 코스피 그 외 NULL) ·
    is_liquidation(상장폐지일 직전 LIQ_SESSIONS 거래일 근사)."""
    f0 = pd.Timestamp(C.FEAT_START)
    days = np.sort(raw['date'].unique())
    dly = symbols.set_index('티커')['상장폐지일'].to_dict()
    r = raw[(raw['ticker'].isin(cand)) & (raw['date'] >= f0)]
    snap = {}
    if len(admin_snap):
        for t, d in zip(admin_snap['티커'], admin_snap['지정일']):
            snap[t] = pd.Timestamp(d)
    out = []
    for t, g in r.groupby('ticker'):
        g = g.set_index('date').sort_index()
        idx = days[(days >= g.index[0].to_datetime64()) & (days <= g.index[-1].to_datetime64())]
        idx = pd.DatetimeIndex(idx)
        gg = g.reindex(idx)
        halted = ((gg['vol'].fillna(0) == 0) | (gg['o'].fillna(0) <= 0)).astype(int)
        mk = g['mkt'].iloc[-1]
        sec = gg['sect_tp'].fillna('')
        adm = pd.Series(np.nan, index=idx)
        if mk == 'KOSDAQ':
            adm = pd.Series(np.where(gg['sect_tp'].isna(), np.nan, sec.str.contains('관리종목').astype(float)), index=idx)
        if t in snap:
            adm = adm.where(~(idx >= snap[t]), 1.0)
        liq = pd.Series(0, index=idx)
        D = dly.get(t)
        if isinstance(D, str):
            dd = pd.Timestamp(D).to_datetime64()
            j = int(np.searchsorted(days, dd, side='left'))          # D 이상 첫 세션 위치
            lo, hi = days[max(j - C.LIQ_SESSIONS, 0)], days[min(j, len(days) - 1)]
            liq = pd.Series(((idx.values >= lo) & (idx.values < hi)).astype(int), index=idx)
        out.append(pd.DataFrame({'ticker': t, 'date': idx, 'is_halted': halted.values, 'is_admin': adm.values, 'is_liquidation': liq.values}))
    st = pd.concat(out, ignore_index=True)
    return st[(st['date'] >= f0) & (st['date'] <= pd.Timestamp(C.DAILY_BARS_END))]


def _precheck_inplace(a):
    """--ind-inplace 사전 검사(계산 전): --tickers 금지 · 대상 DB 존재 · meta 표 존재 · ind_* 미존재."""
    if a.tickers:
        raise SystemExit('--ind-inplace 는 --tickers 와 함께 쓸 수 없습니다(부분 적재 방지).')
    if not os.path.exists(a.out):
        raise SystemExit(f'--ind-inplace: DB 파일 없음 {a.out}')
    con = duckdb.connect(a.out, read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    finally:
        con.close()
    if 'meta' not in have:
        raise SystemExit('--ind-inplace: meta 표가 없는 DB — 본 DB 가 아닙니다. 중단.')
    if have & set(IN.TABLES):
        raise SystemExit(f'--ind-inplace: 이미 존재하는 표 {sorted(have & set(IN.TABLES))} — 중단(덮어쓰기 금지)')


def _load_ind_inplace(a, T, cand, t0, cpu0):
    """기존 DB 에 ind_* 만 추가(다른 표 · 뷰 불변). 표 생성 · 적재 · meta 갱신은 한 트랜잭션, 실패 시 ROLLBACK. meta 는 ind_* 키만 추가."""
    con = duckdb.connect(a.out)
    try:
        con.execute('BEGIN')
        sp = DS.spec()
        for t in IN.TABLES:
            con.execute(f"CREATE TABLE {t} ({', '.join(DS._q(n) + ' ' + ty for n, ty in sp[t])})")
        newnull = _load_only(con, T, sp)
        rev, dirty = git_rev()
        for k, v in dict(ind_start=C.IND_START, ind_end=C.IND_END, ind_columns=len(IN.COLUMNS), ind_built_at=time.strftime('%Y-%m-%d %H:%M:%S'),
                         ind_git_rev=rev, ind_candidates=len(cand), ind_trycast_new_nulls=newnull,
                         ind_source='research/indicators/chart_num.compute (차트 5종 표 수치 + plot, 엔진 원값) — 변경 2026-11-30').items():
            con.execute('DELETE FROM meta WHERE key = ?', [k])
            con.execute('INSERT INTO meta VALUES (?, ?)', [k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v])
        con.execute('COMMIT')
    except BaseException:
        try:
            con.execute('ROLLBACK')
        except Exception:
            pass
        con.close()
        raise
    con.execute('CHECKPOINT')
    con.close()
    print('done(inplace)', f'{time.time() - t0:.0f}s wall, cpu(main) {time.process_time() - cpu0:.0f}s', flush=True)


ADDCOLS = ('bbw_squeeze', 'bbw_color')   # 변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가 — 기존 ind_* 표에 열만 붙이는 경로(--ind-addcols)


def _addcols_names():
    """--ind-addcols(2026-12-03 BBW) 기준 열 목록 = 열 사전에서 ADDCOLS 마지막 열까지(그 뒤에 붙은 열 — 2026-12-04 MACD 6열 등 — 은 그 시점 DB 에 없었다).
    (구) 기준 = IN.names() 전체 — 2026-12-04 MACD 6열이 열 사전 끝에 추가되며 prefix 로 바꿈(BBW 경로 동작 불변)."""
    n = IN.names()
    return n[:n.index(ADDCOLS[-1]) + 1]


def _ind_cols(con, t):
    return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position", [t]).fetchall()]


def _precheck_addcols(a):
    """--ind-addcols 사전 검사(계산 전): --tickers 금지 · DB · meta · ind_* 존재 · 기존 열 = 열 사전에서 ADDCOLS 뺀 것(순서까지) · ADDCOLS 미존재."""
    if a.tickers:
        raise SystemExit('--ind-addcols 는 --tickers 와 함께 쓸 수 없습니다(부분 적재 방지).')
    if not os.path.exists(a.out):
        raise SystemExit(f'--ind-addcols: DB 파일 없음 {a.out}')
    con = duckdb.connect(a.out, read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        if 'meta' not in have:
            raise SystemExit('--ind-addcols: meta 표가 없는 DB — 본 DB 가 아닙니다. 중단.')
        exp = ['ticker', 'date'] + [n for n in _addcols_names() if n not in ADDCOLS]   # (구) IN.names()
        for t in IN.TABLES:
            if t not in have:
                raise SystemExit(f'--ind-addcols: 표 {t} 없음 — 중단')
            cols = _ind_cols(con, t)
            if set(ADDCOLS) & set(cols):
                raise SystemExit(f'--ind-addcols: {t} 에 이미 {sorted(set(ADDCOLS) & set(cols))} 열이 있음 — 중단(덮어쓰기 금지)')
            if cols != exp:
                raise SystemExit(f'--ind-addcols: {t} 기존 열이 열 사전과 다름 — 중단')
    finally:
        con.close()


def _old_hash(con, src, cols, where=''):
    cl = ', '.join(DS._q(c) for c in cols)
    return con.execute(f'SELECT COUNT(*), BIT_XOR(HASH({cl})) FROM {src} {where}').fetchone()


def _load_addcols(a, T, cand, t0, cpu0):
    """기존 ind_daily · ind_weekly 에 ADDCOLS 열만 추가 · 채움(기존 열 · 행 불변). 순서:
    ① 새로 계산한 전 열을 임시 표에 TRY_CAST 적재(적재 경로와 같은 형 변환) ② 키 일치 · 기존 열 재계산값 = DB 값(해시 · 열별 불일치 수) 확인 —
    다르면 원천이 DB 빌드 때와 달라진 것이라 중단(--allow-drift 로만 통과) ③ 한 트랜잭션: ALTER TABLE ADD COLUMN → UPDATE … FROM 임시 표(키 조인) →
    기존 열 해시 재확인(전 종목 · ETF 제외 둘 다) → meta → COMMIT. 실패 시 ROLLBACK."""
    con = duckdb.connect(a.out)
    sp = DS.spec()
    etf = "WHERE ticker NOT IN (" + ', '.join("'" + k + "'" for k in C.INDEX_ETFS) + ")"
    try:
        report = {}
        for t in IN.TABLES:
            old = [c for c in _ind_cols(con, t)]
            df = DS._conv(T[t], sp[t])
            sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                            (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in sp[t])
            con.register('_src', df)
            con.execute(f'CREATE TEMP TABLE _new_{t} AS SELECT {sel} FROM _src')
            con.unregister('_src')
            n_db = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            n_new = con.execute(f'SELECT COUNT(*) FROM _new_{t}').fetchone()[0]
            only_db = con.execute(f'SELECT COUNT(*) FROM {t} d ANTI JOIN _new_{t} n USING (ticker, date)').fetchone()[0]
            only_new = con.execute(f'SELECT COUNT(*) FROM _new_{t} n ANTI JOIN {t} d USING (ticker, date)').fetchone()[0]
            h_db = _old_hash(con, t, old); h_new = _old_hash(con, f'_new_{t}', old)
            hx_db = _old_hash(con, t, old, etf); hx_new = _old_hash(con, f'_new_{t}', old, etf)
            mis = {}
            if h_db != h_new:
                body = ', '.join(f'COUNT(*) FILTER (WHERE d.{DS._q(c)} IS DISTINCT FROM n.{DS._q(c)})' for c in old[2:])
                cnt = con.execute(f'SELECT {body} FROM {t} d JOIN _new_{t} n USING (ticker, date)').fetchone()
                mis = {c: int(k) for c, k in zip(old[2:], cnt) if k}
            report[t] = dict(rows_db=n_db, rows_new=n_new, only_db=only_db, only_new=only_new, hash_db=h_db, hash_new=h_new,
                             hash_db_ex_etf=hx_db, hash_new_ex_etf=hx_new, mismatch=mis)
            print(f'  {t}: DB {n_db:,}행 · 재계산 {n_new:,}행 · DB 에만 {only_db} · 재계산에만 {only_new} · 기존 열 해시 {h_db} / {h_new} · 불일치 {mis}', flush=True)
        # 키 불일치(DB 에만 · 재계산에만 있는 행)는 --allow-drift 로도 통과하지 않는다(코드 리뷰 권고 1, 2026-12-03): DB 에만 있는 행은 새 열이 NULL 로 남는다
        keybad = [t for t, r in report.items() if r['only_db'] or r['only_new']]
        if keybad:
            raise SystemExit(f'--ind-addcols: 키 불일치 {keybad} — 중단(DB 변경 없음, --allow-drift 로도 통과 불가).')
        bad = [t for t, r in report.items() if r['mismatch'] or r['hash_db'] != r['hash_new']]
        if bad and not a.allow_drift:
            raise SystemExit(f'--ind-addcols: 재계산 기존 열이 DB 와 다름 {bad} — 원천이 빌드 때와 다릅니다. 중단(DB 변경 없음).')
        backup = getattr(a, 'backup', None)
        if backup:   # 코드 리뷰 권고 4: 쓰기 전 본 DB 백업(기존 파일 덮어쓰기 금지, 크기 확인)
            if os.path.exists(backup):
                raise SystemExit(f'--backup: 이미 있는 파일 {backup} — 중단(DB 변경 없음)')
            con.execute('CHECKPOINT')
            shutil.copy2(a.out, backup)
            if os.path.getsize(backup) != os.path.getsize(a.out):
                raise SystemExit('--backup: 백업 크기가 원본과 다름 — 중단(DB 변경 없음)')
            print(f'  백업 {backup} ({os.path.getsize(backup):,} B)', flush=True)
        con.execute('BEGIN')
        for t in IN.TABLES:
            old = _ind_cols(con, t)
            ty = dict(sp[t])
            for c in ADDCOLS:
                con.execute(f'ALTER TABLE {t} ADD COLUMN {DS._q(c)} {ty[c]}')
            sets = ', '.join(f'{DS._q(c)} = n.{DS._q(c)}' for c in ADDCOLS)
            con.execute(f'UPDATE {t} SET {sets} FROM _new_{t} n WHERE {t}.ticker = n.ticker AND {t}.date = n.date')
            if _old_hash(con, t, old) != report[t]['hash_db'] or _old_hash(con, t, old, etf) != report[t]['hash_db_ex_etf']:
                raise RuntimeError(f'{t}: 기존 열 해시가 바뀜 — ROLLBACK')
            if _ind_cols(con, t) != ['ticker', 'date'] + _addcols_names():   # (구) IN.names()
                raise RuntimeError(f'{t}: 열 순서가 열 사전과 다름 — ROLLBACK')
            unmatched = con.execute(f'SELECT COUNT(*) FROM {t} d ANTI JOIN _new_{t} n USING (ticker, date)').fetchone()[0]
            if unmatched:
                raise RuntimeError(f'{t}: 새 열을 받지 못한 DB 행 {unmatched} — ROLLBACK')
            for c in ADDCOLS:
                a1 = con.execute(f'SELECT COUNT(*) FILTER (WHERE {DS._q(c)} IS NULL) FROM {t}').fetchone()[0]
                # 기대 NULL 수 = 재계산값 NULL 인 조인 행. DB 에만 있는 행(새 열이 NULL 로 남음)은 바로 위 unmatched 검사가 먼저 막는다(코드 리뷰 권고 1)
                a2 = con.execute(f'SELECT COUNT(*) FILTER (WHERE n.{DS._q(c)} IS NULL) FROM {t} d JOIN _new_{t} n ON d.ticker = n.ticker AND d.date = n.date').fetchone()[0]
                if a1 != a2:
                    raise RuntimeError(f'{t}.{c}: NULL 수 {a1} ≠ 재계산 {a2} — ROLLBACK')
        rev, dirty = git_rev()
        # (구) ind_columns=len(IN.COLUMNS) — 2026-12-04 MACD 6열 추가로 BBW 경로 기준 열 수(_addcols_names)로 고정
        mv = dict(ind_columns=len(_addcols_names()), ind_addcols=list(ADDCOLS), ind_addcols_at=time.strftime('%Y-%m-%d %H:%M:%S'),
                  ind_addcols_git_rev=rev, ind_addcols_source='변경 2026-12-03: BBW 스퀴즈 · 색 상태 열 추가 (build.py --ind-addcols)')
        if a.allow_drift:   # 코드 리뷰 권고 1: 허용 사실과 불일치 요약을 meta 에 남긴다
            mv['ind_addcols_allow_drift'] = True
            mv['ind_addcols_drift'] = {t: dict(hash_db=str(r['hash_db'][1]), hash_new=str(r['hash_new'][1]), mismatch=r['mismatch']) for t, r in report.items()}
        if backup:
            mv['ind_addcols_backup'] = backup
        for k, v in mv.items():
            con.execute('DELETE FROM meta WHERE key = ?', [k])
            con.execute('INSERT INTO meta VALUES (?, ?)', [k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v])
        con.execute('COMMIT')
    except BaseException:
        try:
            con.execute('ROLLBACK')
        except Exception:
            pass
        con.close()
        raise
    con.execute('CHECKPOINT')
    con.close()
    print('done(addcols)', f'{time.time() - t0:.0f}s wall, cpu(main) {time.process_time() - cpu0:.0f}s', flush=True)


# ---------------------------------------------------------------- --ind-updcols (변경 2026-12-04: RSI · MACD DB 동기화)
# 기존 열 값 교체(upd)와 열 추가(add)를 한 번에 처리한다. 2026-12-04 대상 = RSI 골드/데드 2열 의미 교체 + MACD 6열 추가:
UPDCOLS_20261204 = ('rsi_gold_pct', 'rsi_dead_pct', 'macd', 'macd_signal', 'macd_hist', 'macd_hist_color', 'macd_gold_pct', 'macd_dead_pct')


# --allow-drift 에서도 drift 가 있으면 중단하는 보호 열(코드 리뷰 권고 2, 2026-12-04): 대상 열(RSI 골드/데드 · MACD 6열)은 OHLC(hlc3 · 종가 · 고가 · 저가)와
# rsi · rsi_signal 로 계산된다. 거래량을 쓰지 않고 OHLC 만으로 계산되는 보호 열에 drift 가 있으면 OHLC 원천이 바뀐 것이라 대상 열의 입력과 겹친다 → 중단.
# 거래량만 쓰는 열 등 그 밖의 drift 는 --allow-drift 로 통과(대상 열 입력과 무관, 단 행 안에서 열마다 원천 시점이 달라질 수 있음 — README 한계).
UPDCOLS_PRICE_INPUT_COLS = ('rsi', 'rsi_signal', 'stoch_slow', 'stoch_mid', 'stoch_fast', 'stoch_ema_pct', 'bbw', 'bbw_ma', 'bbw_squeeze',
                            'atr14_pct', 'hlrng_hi_pct', 'hlrng_lo_pct', 'hlpos_hi_pct', 'hlpos_lo_pct', 'rib_ema', 'rib_dema', 'rib_tema')


# ---------------------------------------------------------------- --ind-dropcols (변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환, ma 6열 삭제)
# 열 사전에서 폐지된 열을 본 DB 에서 DROP 한다. 단독(--ind-dropcols, 재계산 없음) 또는 --ind-updcols 와 함께(백업 1회 · 한 트랜잭션) 쓴다.
DROPCOLS_20261209 = ('ma50_pct', 'ma50_bars', 'ma100_pct', 'ma100_bars', 'ma200_pct', 'ma200_bars')
DROPCOLS_20261209_TYPES = {'ma50_pct': 'DOUBLE', 'ma50_bars': 'SMALLINT', 'ma100_pct': 'DOUBLE', 'ma100_bars': 'SMALLINT',
                           'ma200_pct': 'DOUBLE', 'ma200_bars': 'SMALLINT'}   # 폐지 전 열 사전 형(테스트 픽스처 · 기록용)
# 2026-12-09 본 DB 적재 대상(--ind-updcols): stoch_wave(커밋 33321db) + VRVP 6열 — 모두 표 끝 추가
UPDCOLS_20261209 = ('stoch_wave', 'vrvp50_pos', 'vrvp50_poc_pct', 'vrvp100_pos', 'vrvp100_poc_pct', 'vrvp200_pos', 'vrvp200_poc_pct')
# 2026-12-09 둘째 적재 대상(--ind-updcols, 변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화): VRVP 값 칸 배경 3열 — 표 끝 추가(새 경로 없음)
UPDCOLS_20261209_TOUCH = ('vrvp50_touch', 'vrvp100_touch', 'vrvp200_touch')
# 2026-12-09 셋째 적재 대상(--ind-updcols, 변경 2026-12-09: "우선 DB화하자. 레거시 추세와 뉴 추세 모두 저장"): 추세 확인 R2 9열 — 표 끝 추가(새 경로 없음).
#   레거시 trend_*_pct · _bars · _state 9열은 보호 열(값 불변 — 해시 대조).
UPDCOLS_20261209_TRENDR2 = ('trend_s_ret', 'trend_s_z', 'trend_s_dir', 'trend_m_ret', 'trend_m_z', 'trend_m_dir', 'trend_l_ret', 'trend_l_z', 'trend_l_dir')
# 2026-12-10 적재 대상(--ind-updcols, 변경 2026-12-10: 추세 확인 지속 봉 · 초장기추세(200) DB 동기화): 초장기 R2 3열 + 지속 봉 4열 — 표 끝 추가(새 경로 없음).
#   기존 87열(R2 9열 · 레거시 추세 9열 포함)은 보호 열(값 불변 — 해시 대조).
UPDCOLS_20261210_TRENDRUN = ('trend_xl_ret', 'trend_xl_z', 'trend_xl_dir', 'trend_s_run', 'trend_m_run', 'trend_l_run', 'trend_xl_run')


def _parse_dropcols(spec_str):
    """--ind-dropcols 열 목록: 비어 있지 않음 · 중복 없음 · 열 사전(IN.names())에 없는 열만(살아 있는 열은 삭제 금지)."""
    cols = [x.strip() for x in (spec_str or '').split(',') if x.strip()]
    if not cols:
        raise SystemExit('--ind-dropcols: 열 목록이 비었습니다(쉼표 구분 열 이름).')
    if len(cols) != len(set(cols)):
        raise SystemExit(f'--ind-dropcols: 열 이름 중복 {cols}')
    live = [c for c in cols if c in IN.names() or c in ('ticker', 'date')]
    if live:
        raise SystemExit(f'--ind-dropcols: 열 사전에 있는 열 {live} 은 삭제할 수 없습니다(폐지된 열만 삭제).')
    return cols


def _check_drop_present(con, drop, flag):
    for t in IN.TABLES:
        miss = [c for c in drop if c not in _ind_cols(con, t)]
        if miss:
            raise SystemExit(f'{flag}: {t} 에 DB 에 없는 열 {miss} — 중단(이미 삭제됐거나 이름 오류)')


def _precheck_dropcols(a):
    """--ind-dropcols 단독 사전 검사: --backup 필수 · 백업 파일 미존재 · DB · meta · ind_* 존재 · 삭제 열이 두 표에 모두 있음 ·
    삭제 후 열 = ['ticker', 'date'] + 열 사전(순서까지). 반환 = 삭제 열 목록."""
    drop = _parse_dropcols(a.ind_dropcols)
    if not getattr(a, 'backup', ''):
        raise SystemExit('--ind-dropcols 는 --backup <경로> 가 필수입니다(열 삭제 — 쓰기 전 백업).')
    if os.path.exists(a.backup):
        raise SystemExit(f'--backup: 이미 있는 파일 {a.backup} — 중단(DB 변경 없음)')
    if not os.path.exists(a.out):
        raise SystemExit(f'--ind-dropcols: DB 파일 없음 {a.out}')
    con = duckdb.connect(a.out, read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        if 'meta' not in have:
            raise SystemExit('--ind-dropcols: meta 표가 없는 DB — 본 DB 가 아닙니다. 중단.')
        for t in IN.TABLES:
            if t not in have:
                raise SystemExit(f'--ind-dropcols: 표 {t} 없음 — 중단')
        _check_drop_present(con, drop, '--ind-dropcols')
        for t in IN.TABLES:
            if [c for c in _ind_cols(con, t) if c not in drop] != ['ticker', 'date'] + IN.names():
                raise SystemExit(f'--ind-dropcols: {t} 삭제 후 열이 열 사전과 다름 — 중단(추가할 열이 있으면 --ind-updcols 와 함께 실행)')
    finally:
        con.close()
    print(f'  dropcols 계획: 열 삭제 {drop}', flush=True)
    return drop


def _backup_copy(con, a, report, etf):
    """쓰기 직전 백업(공통): CHECKPOINT → 복사 → 크기 · 행 수 · 보호 열 해시 검증, 실패하면 부분 파일 삭제 후 중단(DB 변경 없음)."""
    backup = a.backup
    if not backup:
        raise SystemExit('--backup 이 필수입니다 — 중단(DB 변경 없음)')
    if os.path.exists(backup):
        raise SystemExit(f'--backup: 이미 있는 파일 {backup} — 중단(DB 변경 없음)')
    con.execute('CHECKPOINT')
    try:
        shutil.copy2(a.out, backup)
        if os.path.getsize(backup) != os.path.getsize(a.out):
            raise RuntimeError('백업 크기가 원본과 다름')
        _verify_backup(backup, report, etf)
    except Exception as e:  # noqa: BLE001
        msg = f'--backup: 백업 실패({e}) — 중단(DB 변경 없음)'
        if os.path.exists(backup):
            try:
                os.remove(backup)
                msg += ', 부분 백업 파일 삭제함'
            except OSError:
                msg += f'. 부분 백업 파일을 지우지 못했습니다 — {backup} 를 수동으로 지운 뒤 다시 실행하세요'
        raise SystemExit(msg)
    print(f'  백업 {backup} ({os.path.getsize(backup):,} B, 행 수 · 보호 열 해시 확인)', flush=True)
    return backup


def _run_dropcols(a, t0, cpu0):
    """--ind-dropcols 단독(재계산 없음): 보호 열(삭제 열 밖 전부) 해시 기록 → 백업(필수, 검증) → 한 트랜잭션: ALTER TABLE DROP COLUMN →
    보호 열 해시 재확인(전 종목 · ETF 제외) · 행 수 불변 · 열 순서 = ['ticker', 'date'] + 열 사전 → meta → COMMIT. 실패 시 ROLLBACK."""
    drop = _parse_dropcols(a.ind_dropcols)
    con = duckdb.connect(a.out)
    etf = "WHERE ticker NOT IN (" + ', '.join("'" + k + "'" for k in C.INDEX_ETFS) + ")"
    try:
        _check_drop_present(con, drop, '--ind-dropcols')
        report = {}
        for t in IN.TABLES:
            keep = [c for c in _ind_cols(con, t) if c not in drop]
            report[t] = dict(keep=keep, hash_db=_old_hash(con, t, keep), hash_db_ex_etf=_old_hash(con, t, keep, etf))
            print(f'  {t}: {report[t]["hash_db"][0]:,}행 · 보호 열 {len(keep) - 2}개 해시 {report[t]["hash_db"]}', flush=True)
        backup = _backup_copy(con, a, report, etf)
        con.execute('BEGIN')
        for t in IN.TABLES:
            for c in drop:
                con.execute(f'ALTER TABLE {t} DROP COLUMN {DS._q(c)}')
            keep = report[t]['keep']
            if _old_hash(con, t, keep) != report[t]['hash_db'] or _old_hash(con, t, keep, etf) != report[t]['hash_db_ex_etf']:
                raise RuntimeError(f'{t}: 보호 열 해시 · 행 수가 바뀜 — ROLLBACK')
            if _ind_cols(con, t) != ['ticker', 'date'] + IN.names():
                raise RuntimeError(f'{t}: 열 순서가 열 사전과 다름 — ROLLBACK')
        rev, dirty = git_rev()
        mv = dict(ind_columns=len(IN.COLUMNS), ind_dropcols=drop, ind_dropcols_at=time.strftime('%Y-%m-%d %H:%M:%S'),
                  ind_dropcols_git_rev=rev, ind_dropcols_git_dirty=dirty, ind_dropcols_backup=backup,
                  ind_dropcols_keep_hash={t: dict(all=str(r['hash_db'][1]), ex_etf=str(r['hash_db_ex_etf'][1]), keep_cols=len(r['keep']) - 2) for t, r in report.items()},
                  ind_dropcols_source='변경 2026-12-09: 지지·저항 임계가 VRVP 기준 전환 — ma50/100/200_pct · _bars 열 삭제 (build.py --ind-dropcols)')
        for k, v in mv.items():
            con.execute('DELETE FROM meta WHERE key = ?', [k])
            con.execute('INSERT INTO meta VALUES (?, ?)', [k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v])
        con.execute('COMMIT')
    except BaseException:
        try:
            con.execute('ROLLBACK')
        except Exception:
            pass
        con.close()
        raise
    con.execute('CHECKPOINT')
    con.close()
    print('done(dropcols)', f'{time.time() - t0:.0f}s wall, cpu(main) {time.process_time() - cpu0:.0f}s', flush=True)


def _same_db(p, q):
    """본 DB 판정(코드 리뷰 참고, 2026-12-04): 심볼릭 링크 · 상대 경로를 풀어 비교(realpath). (구) os.path.abspath 비교."""
    return os.path.realpath(p) == os.path.realpath(q)


def _verify_backup(backup, report, etf):
    """백업 검증(코드 리뷰 권고 4): 크기 · read_only 로 열어 표별 행 수와 보호 열 해시(전 종목 · ETF 제외)가 원본 사전 검사 값과 같은지."""
    if not os.path.exists(backup):
        raise RuntimeError('백업 파일이 없음')
    bcon = duckdb.connect(backup, read_only=True)
    try:
        for t, r in report.items():
            if _old_hash(bcon, t, r['keep']) != r['hash_db'] or _old_hash(bcon, t, r['keep'], etf) != r['hash_db_ex_etf']:
                raise RuntimeError(f'백업 {t} 행 수 · 보호 열 해시가 원본과 다름')
    finally:
        bcon.close()


def _parse_updcols(spec_str):
    cols = [x.strip() for x in (spec_str or '').split(',') if x.strip()]
    if not cols:
        raise SystemExit('--ind-updcols: 열 목록이 비었습니다(쉼표 구분 열 이름).')
    if len(cols) != len(set(cols)):
        raise SystemExit(f'--ind-updcols: 열 이름 중복 {cols}')
    bad = [c for c in cols if c not in IN.names()]
    if bad:
        raise SystemExit(f'--ind-updcols: 열 사전에 없는 열 {bad}')
    return cols


def _plan_updcols(con, cols, drop=()):
    """대상 열을 표별로 (upd = DB 에 이미 있는 열 → 값 교체, add = 없는 열 → ALTER ADD) 로 나눈다. 둘 다 열 사전 순서.
    조건: DB 열 = ['ticker', 'date'] + 열 사전 − add (순서까지), add = 열 사전 맨 끝 연속 구간(ADD COLUMN 은 표 끝에 붙으므로), 두 표의 계획이 같다.
    drop(--ind-dropcols, 변경 2026-12-09): 삭제할 폐지 열 — 두 표에 모두 있어야 하고, 위 'DB 열' 비교는 drop 을 뺀 열로 한다."""
    names = IN.names()
    plans = {}
    if drop:
        _check_drop_present(con, drop, '--ind-dropcols')
    for t in IN.TABLES:
        have = [c for c in _ind_cols(con, t) if c not in drop]   # (구) have = _ind_cols(con, t)
        add = [c for c in names if c in cols and c not in have]
        upd = [c for c in names if c in cols and c in have]
        if have != ['ticker', 'date'] + [n for n in names if n not in add]:
            raise SystemExit(f'--ind-updcols: {t} 기존 열이 (열 사전 − 추가 열) 과 다름 — 중단')
        if add and names[-len(add):] != add:
            raise SystemExit(f'--ind-updcols: 추가 열 {add} 이 열 사전 맨 끝 연속 구간이 아님 — 중단(열 순서가 새 표와 달라짐)')
        plans[t] = (upd, add)
    if len({(tuple(u), tuple(d)) for u, d in plans.values()}) != 1:
        raise SystemExit(f'--ind-updcols: 표마다 교체 · 추가 열이 다름 {plans} — 중단')
    return plans[IN.TABLES[0]]


def _precheck_updcols(a):
    """--ind-updcols 사전 검사(계산 전): --tickers 금지 · --backup 필수(값 교체는 되돌릴 수 없으므로) · DB · meta · ind_* 존재 · 열 계획 유효."""
    cols = _parse_updcols(a.ind_updcols)
    if a.tickers and _same_db(a.out, C.DB_PATH):   # (구) os.path.abspath(a.out) == os.path.abspath(C.DB_PATH)
        # 본 DB 는 전 종목 재계산만 허용(부분 적재 방지). 별도 파일(부분 빌드 DB 의 복사본 등)은 --tickers 허용 — 키 일치 검사가 종목 집합이 같은지 확인한다.
        raise SystemExit('--ind-updcols 는 본 DB 에 --tickers 와 함께 쓸 수 없습니다(부분 적재 방지).')
    if not getattr(a, 'backup', ''):
        raise SystemExit('--ind-updcols 는 --backup <경로> 가 필수입니다(기존 열 값 교체 — 쓰기 전 백업).')
    if os.path.exists(a.backup):
        raise SystemExit(f'--backup: 이미 있는 파일 {a.backup} — 중단(DB 변경 없음)')
    if not os.path.exists(a.out):
        raise SystemExit(f'--ind-updcols: DB 파일 없음 {a.out}')
    con = duckdb.connect(a.out, read_only=True)
    try:
        have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        if 'meta' not in have:
            raise SystemExit('--ind-updcols: meta 표가 없는 DB — 본 DB 가 아닙니다. 중단.')
        for t in IN.TABLES:
            if t not in have:
                raise SystemExit(f'--ind-updcols: 표 {t} 없음 — 중단')
        upd, add = _plan_updcols(con, cols, _drop_of(a))
    finally:
        con.close()
    print(f'  updcols 계획: 값 교체 {upd} · 열 추가 {add} · 열 삭제 {_drop_of(a)}', flush=True)
    return upd, add


def _drop_of(a):
    """--ind-updcols 와 함께 준 --ind-dropcols 열 목록(없으면 [])."""
    return _parse_dropcols(a.ind_dropcols) if getattr(a, 'ind_dropcols', '') else []


def _load_updcols(a, T, cand, t0, cpu0):
    """기존 ind_daily · ind_weekly 에서 대상 열만 바꾼다: upd 열은 값 교체, add 열은 표 끝에 추가 후 채움. 대상 밖 열 · 행은 불변. 순서:
    ① 새로 계산한 전 열을 임시 표에 TRY_CAST 적재(적재 경로와 같은 형 변환) ② 키 일치 · 대상 밖 기존 열(보호 열)의 재계산 해시 = DB 해시(전 종목 · ETF 제외)
       확인 — 다르면 중단(--allow-drift 로만 통과, 키 불일치는 항상 중단) ③ --backup 경로로 복사(필수) ④ 한 트랜잭션: ALTER TABLE ADD COLUMN(add) →
       UPDATE … FROM 임시 표(키 조인, upd + add) → 보호 열 해시 재확인 · 대상 열 해시 = 재계산 해시 · 열 순서 = 열 사전 · 미매칭 행 0 → meta → COMMIT.
       실패 시 ROLLBACK. 보호 열 값은 어느 경우에도 바꾸지 않는다."""
    cols = _parse_updcols(a.ind_updcols)
    drop = _drop_of(a)   # 변경 2026-12-09: --ind-dropcols 와 함께면 같은 백업 · 같은 트랜잭션에서 폐지 열 DROP
    con = duckdb.connect(a.out)
    sp = DS.spec()
    etf = "WHERE ticker NOT IN (" + ', '.join("'" + k + "'" for k in C.INDEX_ETFS) + ")"
    try:
        upd, add = _plan_updcols(con, cols, drop)
        tgt = upd + add
        report = {}
        for t in IN.TABLES:
            old = _ind_cols(con, t)
            keep = [c for c in old if c not in upd and c not in drop]          # 보호 열(키 포함). (구) c not in upd — 삭제 열은 재계산에 없으므로 제외
            df = DS._conv(T[t], sp[t])
            sel = ', '.join(f'TRY_CAST({DS._q(n)} AS {ty}) AS {DS._q(n)}' if ty not in ('VARCHAR', 'DATE') else
                            (f'CAST({DS._q(n)} AS DATE) AS {DS._q(n)}' if ty == 'DATE' else f'CAST({DS._q(n)} AS VARCHAR) AS {DS._q(n)}') for n, ty in sp[t])
            con.register('_src', df)
            con.execute(f'CREATE TEMP TABLE _new_{t} AS SELECT {sel} FROM _src')
            con.unregister('_src')
            n_db = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            n_new = con.execute(f'SELECT COUNT(*) FROM _new_{t}').fetchone()[0]
            only_db = con.execute(f'SELECT COUNT(*) FROM {t} d ANTI JOIN _new_{t} n USING (ticker, date)').fetchone()[0]
            only_new = con.execute(f'SELECT COUNT(*) FROM _new_{t} n ANTI JOIN {t} d USING (ticker, date)').fetchone()[0]
            h_db = _old_hash(con, t, keep); h_new = _old_hash(con, f'_new_{t}', keep)
            hx_db = _old_hash(con, t, keep, etf); hx_new = _old_hash(con, f'_new_{t}', keep, etf)
            mis = {}
            if h_db != h_new or hx_db != hx_new:
                body = ', '.join(f'COUNT(*) FILTER (WHERE d.{DS._q(c)} IS DISTINCT FROM n.{DS._q(c)})' for c in keep[2:])
                cnt = con.execute(f'SELECT {body} FROM {t} d JOIN _new_{t} n USING (ticker, date)').fetchone()
                mis = {c: int(k) for c, k in zip(keep[2:], cnt) if k}
            chg = {}
            if upd:   # 교체 열: 바뀌는 셀 수 · NULL 수(전 → 후) — meta · 보고용
                body = ', '.join(f'COUNT(*) FILTER (WHERE d.{DS._q(c)} IS DISTINCT FROM n.{DS._q(c)}), '
                                 f'COUNT(*) FILTER (WHERE d.{DS._q(c)} IS NULL), COUNT(*) FILTER (WHERE n.{DS._q(c)} IS NULL)' for c in upd)
                r = con.execute(f'SELECT {body} FROM {t} d JOIN _new_{t} n USING (ticker, date)').fetchone()
                chg = {c: dict(changed=int(r[3 * i]), null_before=int(r[3 * i + 1]), null_after=int(r[3 * i + 2])) for i, c in enumerate(upd)}
            report[t] = dict(rows_db=n_db, rows_new=n_new, only_db=only_db, only_new=only_new, keep=keep, hash_db=h_db, hash_new=h_new,
                             hash_db_ex_etf=hx_db, hash_new_ex_etf=hx_new, mismatch=mis, changed=chg)
            print(f'  {t}: DB {n_db:,}행 · 재계산 {n_new:,}행 · DB 에만 {only_db} · 재계산에만 {only_new} · 보호 열 {len(keep) - 2}개 해시 {h_db} / {h_new}'
                  f' · 불일치 {mis} · 교체 {chg}', flush=True)
        keybad = [t for t, r in report.items() if r['only_db'] or r['only_new']]
        if keybad:
            raise SystemExit(f'--ind-updcols: 키 불일치 {keybad} — 중단(DB 변경 없음, --allow-drift 로도 통과 불가).')
        bad = [t for t, r in report.items() if r['mismatch'] or r['hash_db'] != r['hash_new'] or r['hash_db_ex_etf'] != r['hash_new_ex_etf']]
        if bad and not a.allow_drift:
            raise SystemExit(f'--ind-updcols: 재계산 보호 열이 DB 와 다름 {bad} — 원천이 빌드 때와 다릅니다. 중단(DB 변경 없음).')
        if bad:   # --allow-drift: 대상 열 입력(OHLC 만 쓰는 열 · rsi · rsi_signal)과 겹치는 drift 는 통과시키지 않는다(코드 리뷰 권고 2)
            hit = {t: sorted(set(r['mismatch']) & set(UPDCOLS_PRICE_INPUT_COLS)) for t, r in report.items()}
            hit = {t: v for t, v in hit.items() if v}
            if hit or any(not report[t]['mismatch'] for t in bad):
                raise SystemExit(f'--ind-updcols: drift 가 대상 열의 입력(OHLC · RSI)과 겹침 {hit or bad} — --allow-drift 로도 중단(DB 변경 없음).')
        if not a.backup:
            raise SystemExit('--ind-updcols 는 --backup 이 필수입니다 — 중단(DB 변경 없음)')
        # 코드 리뷰 권고 4: 복사 → 크기 · 행 수 · 보호 열 해시 검증, 실패하면 부분 파일 삭제(못 지우면 안내) — 2026-12-09 _backup_copy 로 공통화(동작 불변)
        backup = _backup_copy(con, a, report, etf)
        con.execute('BEGIN')
        for t in IN.TABLES:
            ty = dict(sp[t])
            keep = report[t]['keep']
            for c in drop:   # 변경 2026-12-09: 폐지 열 DROP(ADD 보다 먼저 — 최종 열 순서 = 열 사전)
                con.execute(f'ALTER TABLE {t} DROP COLUMN {DS._q(c)}')
            for c in add:
                con.execute(f'ALTER TABLE {t} ADD COLUMN {DS._q(c)} {ty[c]}')
            sets = ', '.join(f'{DS._q(c)} = n.{DS._q(c)}' for c in tgt)
            con.execute(f'UPDATE {t} SET {sets} FROM _new_{t} n WHERE {t}.ticker = n.ticker AND {t}.date = n.date')
            if _old_hash(con, t, keep) != report[t]['hash_db'] or _old_hash(con, t, keep, etf) != report[t]['hash_db_ex_etf']:
                raise RuntimeError(f'{t}: 보호 열 해시가 바뀜 — ROLLBACK')
            if _ind_cols(con, t) != ['ticker', 'date'] + IN.names():
                raise RuntimeError(f'{t}: 열 순서가 열 사전과 다름 — ROLLBACK')
            unmatched = con.execute(f'SELECT COUNT(*) FROM {t} d ANTI JOIN _new_{t} n USING (ticker, date)').fetchone()[0]
            if unmatched:
                raise RuntimeError(f'{t}: 대상 열을 받지 못한 DB 행 {unmatched} — ROLLBACK')
            kt = ['ticker', 'date'] + tgt
            if _old_hash(con, t, kt) != _old_hash(con, f'_new_{t}', kt):
                raise RuntimeError(f'{t}: 대상 열 해시가 재계산과 다름 — ROLLBACK')
        rev, dirty = git_rev()
        mv = dict(ind_columns=len(IN.COLUMNS), ind_updcols=tgt, ind_updcols_updated=upd, ind_updcols_added=add, ind_updcols_dropped=drop,
                  ind_updcols_at=time.strftime('%Y-%m-%d %H:%M:%S'), ind_updcols_git_rev=rev, ind_updcols_git_dirty=dirty,
                  ind_updcols_changed={t: r['changed'] for t, r in report.items()},
                  ind_updcols_keep_hash={t: dict(all=str(r['hash_db'][1]), ex_etf=str(r['hash_db_ex_etf'][1]), keep_cols=len(r['keep']) - 2) for t, r in report.items()},
                  ind_updcols_backup=backup,
                  ind_updcols_source='변경 2026-12-04: RSI · MACD DB 동기화 (build.py --ind-updcols) — RSI 골드/데드 의미 교체 · MACD 6열 추가'
                  if not drop and set(tgt) == set(UPDCOLS_20261204) else
                  'build.py --ind-updcols' + (' --ind-dropcols' if drop else '') + f' — 교체 {upd} · 추가 {add} · 삭제 {drop}'
                  + (' (변경 2026-12-09: stoch_wave · 지지·저항 임계가 VRVP 기준 전환)' if set(add) & set(UPDCOLS_20261209) or drop else '')
                  + (' (변경 2026-12-09: 지지/저항 임계가 행 배경색 DB화 — VRVP 값 칸 배경 3열)' if set(tgt) & set(UPDCOLS_20261209_TOUCH) else '')
                  + (' (변경 2026-12-09: 레거시 · 뉴 추세 모두 저장 — 추세 확인 R2 9열)' if set(tgt) & set(UPDCOLS_20261209_TRENDR2) else '')
                  + (' (변경 2026-12-10: 추세 확인 지속 봉 · 초장기추세(200) — R2 7열)' if set(tgt) & set(UPDCOLS_20261210_TRENDRUN) else ''))
        # (구) ind_updcols_source 는 항상 2026-12-04 문구 — 2026-12-09 부터 실행 내용에 맞춰 기록
        if a.allow_drift:
            mv['ind_updcols_allow_drift'] = True
            mv['ind_updcols_drift'] = {t: dict(hash_db=str(r['hash_db'][1]), hash_new=str(r['hash_new'][1]), mismatch=r['mismatch']) for t, r in report.items()}
        else:   # 마지막 실행값 원칙: 이전 실행의 drift 기록이 남아 이번 실행으로 오해되지 않게 지운다(이력은 ind_updcols_history 에 남음)
            for k in ('ind_updcols_allow_drift', 'ind_updcols_drift'):
                con.execute('DELETE FROM meta WHERE key = ?', [k])
        # 실행 이력(코드 리뷰 권고 1): 기존 키는 마지막 실행값, ind_updcols_history 에 실행마다 한 항목씩 누적
        prev = con.execute("SELECT value FROM meta WHERE key = 'ind_updcols_history'").fetchone()
        hist = json.loads(prev[0]) if prev else []
        hist.append(dict(at=mv['ind_updcols_at'], cols=tgt, updated=upd, added=add, dropped=drop, backup=backup, changed=mv['ind_updcols_changed'],
                         keep_hash=mv['ind_updcols_keep_hash'], git_rev=rev, git_dirty=dirty, allow_drift=bool(a.allow_drift),
                         drift=mv.get('ind_updcols_drift')))
        mv['ind_updcols_history'] = hist
        for k, v in mv.items():
            con.execute('DELETE FROM meta WHERE key = ?', [k])
            con.execute('INSERT INTO meta VALUES (?, ?)', [k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v])
        con.execute('COMMIT')
    except BaseException:
        try:
            con.execute('ROLLBACK')
        except Exception:
            pass
        con.close()
        raise
    con.execute('CHECKPOINT')
    con.close()
    print('done(updcols)', f'{time.time() - t0:.0f}s wall, cpu(main) {time.process_time() - cpu0:.0f}s', flush=True)


def _load_only(con, T, sp):
    """DS.load_all 을 ind_* 표에만 적용(spec 일부만 넘김)."""
    orig = DS.spec
    try:
        DS.spec = lambda: {t: sp[t] for t in IN.TABLES}
        return DS.load_all(con, T)
    finally:
        DS.spec = orig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=C.DB_PATH)
    ap.add_argument('--tickers', default='', help='쉼표 구분 부분 빌드(테스트)')
    ap.add_argument('--workers', type=int, default=C.WORKERS)
    ap.add_argument('--ind-only', action='store_true', help='호환용(2026-11-30 이후 전체 모드가 이미 ind_* 만 계산 — feat_* · sig_* · market_* 제거). --ind-inplace 는 이 값을 켠다')
    ap.add_argument('--ind-inplace', action='store_true', help='본 DB 를 다시 만들지 않고 기존 파일에 ind_daily · ind_weekly 만 생성 · 적재(--ind-only 포함, 다른 표 불변; 변경 2026-11-30)')
    ap.add_argument('--ind-addcols', action='store_true', help='본 DB 의 기존 ind_daily · ind_weekly 에 ADDCOLS 열만 추가 · 채움(기존 열 · 행 불변, 재계산 기존 열 = DB 확인 후; 변경 2026-12-03)')
    ap.add_argument('--ind-updcols', default='', metavar='COLS',
                    help='본 DB 의 ind_* 에서 쉼표 구분 열만 교체(이미 있는 열 = 값 교체, 없는 열 = 표 끝 추가). 그 밖의 열 · 행 불변, 보호 열 해시 확인 후 한 트랜잭션. '
                         '--backup 필수(변경 2026-12-04: RSI · MACD DB 동기화). 2026-12-04 대상: ' + ','.join(UPDCOLS_20261204)
                         + ' · 2026-12-09 VRVP 배경 대상: ' + ','.join(UPDCOLS_20261209_TOUCH)
                         + ' · 2026-12-10 추세 지속 봉 · 초장기 대상: ' + ','.join(UPDCOLS_20261210_TRENDRUN))
    ap.add_argument('--ind-dropcols', default='', metavar='COLS',
                    help='본 DB 의 ind_* 에서 열 사전에서 폐지된 열(쉼표 구분)을 DROP. --backup 필수, 남은 열 해시 · 열 순서(= 열 사전) 확인 후 한 트랜잭션. '
                         '단독이면 재계산 없음, --ind-updcols 와 함께면 같은 백업 · 같은 트랜잭션(변경 2026-12-09). 2026-12-09 대상: ' + ','.join(DROPCOLS_20261209))
    ap.add_argument('--allow-drift', action='store_true', help='--ind-addcols · --ind-updcols 에서 재계산 기존(보호) 열이 DB 와 달라도 진행(기본 중단)')
    ap.add_argument('--backup', default='', help='--ind-addcols · --ind-updcols 에서 쓰기 직전에 대상 DB 를 이 경로로 복사(이미 있으면 중단, --ind-updcols 는 필수)')
    a = ap.parse_args()
    # (구) if (a.allow_drift or a.backup) and not a.ind_addcols: raise SystemExit('--allow-drift · --backup 은 --ind-addcols 와 함께만 쓸 수 있습니다.')
    if a.ind_dropcols and (a.ind_addcols or a.ind_inplace):   # 변경 2026-12-09
        raise SystemExit('--ind-dropcols 는 --ind-addcols · --ind-inplace 와 함께 쓸 수 없습니다(--ind-updcols 와만 결합).')
    if a.ind_dropcols and not a.ind_updcols:   # 단독 삭제: 재계산 없이 바로 처리
        if a.allow_drift:
            raise SystemExit('--allow-drift 는 --ind-dropcols 단독에서 쓸 수 없습니다(재계산 없음).')
        if a.tickers:
            raise SystemExit('--ind-dropcols 는 --tickers 와 함께 쓸 수 없습니다.')
        t0 = time.time(); cpu0 = time.process_time()
        _precheck_dropcols(a)
        _run_dropcols(a, t0, cpu0)
        return
    # (구) if (a.allow_drift or a.backup) and not (a.ind_addcols or a.ind_updcols):
    if (a.allow_drift or a.backup) and not (a.ind_addcols or a.ind_updcols):
        raise SystemExit('--allow-drift · --backup 은 --ind-addcols 또는 --ind-updcols 와 함께만 쓸 수 있습니다.')
    if sum(bool(x) for x in (a.ind_addcols, a.ind_updcols, a.ind_inplace)) > 1:
        raise SystemExit('--ind-addcols · --ind-updcols · --ind-inplace 는 하나만 쓸 수 있습니다.')
    if a.ind_updcols:
        a.ind_only = True
        _precheck_updcols(a)
    if a.ind_addcols:
        a.ind_only = True
        _precheck_addcols(a)
    if a.ind_inplace:
        a.ind_only = True
        _precheck_inplace(a)
    if a.ind_only and not a.ind_inplace and not a.ind_addcols and not a.ind_updcols and os.path.abspath(a.out) == os.path.abspath(C.DB_PATH):
        # 본 DB 덮어쓰기 방지(코드 리뷰 지적 2026-11-30): --ind-only 는 ind_* 만 담은 DB 를 만들므로 별도 --out 필수
        raise SystemExit('--ind-only 는 본 DB(C.DB_PATH) 에 쓸 수 없습니다. --out 으로 별도 파일을 지정하세요.')
    t0 = time.time(); cpu0 = time.process_time()
    raw = PR.load_raw_krx()
    print('raw rows', len(raw), 'tickers', raw['ticker'].nunique(), flush=True)
    last = raw.sort_values('date').groupby('ticker').tail(1).set_index('ticker')
    listing = UN.load_listing(); master = UN.load_master(); secmap = UN.load_sector_map()
    tickers = sorted(raw['ticker'].unique())
    names = [last.loc[t, 'name'] for t in tickers]
    markets = [{'KOSPI': '코스피', 'KOSDAQ': '코스닥'}[last.loc[t, 'mkt']] for t in tickers]
    symbols = UN.symbols_table(tickers, names, markets, listing, master, secmap, last['sect_tp'].to_dict())
    months = [str(p) for p in pd.period_range(C.FEAT_START, C.FEAT_END, freq='M')]
    uni = UN.monthly_universe(raw, symbols, months)
    pass_any = set(uni.loc[uni['trdval_avg20'] >= C.LIQ_FLOOR, 'ticker'])
    cand = sorted(pass_any if not a.tickers else set(a.tickers.split(',')))
    print('candidates', len(cand), flush=True)
    admin_snap = pd.read_csv(os.path.join(C.REF_DIR, 'admin.csv'), dtype=str) if os.path.exists(os.path.join(C.REF_DIR, 'admin.csv')) else pd.DataFrame()
    status = status_tables(raw, symbols, cand, listing, admin_snap)
    uni = UN.finalize_universe(uni, symbols, admin_snap, np.sort(raw['date'].unique()))
    # ---- 종목별 계산(병렬)
    sub = raw[raw['ticker'].isin(cand)]
    jobs = [(t, g, a.ind_only) for t, g in sub.groupby('ticker')]
    res = {}
    with ProcessPoolExecutor(a.workers) as ex:
        for i, (t, out) in enumerate(ex.map(process_ticker, jobs, chunksize=8)):
            res[t] = out
            if i % 200 == 0:
                print(f'  {i}/{len(jobs)} {time.time() - t0:.0f}s', flush=True)
    skipped = [t for t, o in res.items() if o is None]
    parts = {k: [o[k] for o in res.values() if o is not None and k in o] for k in
             ('bars_daily', 'bars_weekly', 'events', 'ind_daily', 'ind_weekly')}
    for code in C.INDEX_ETFS:
        for k, v in process_etf(code).items():
            parts[k].append(v)
    T = {k: pd.concat(v, ignore_index=True) for k, v in parts.items() if v}
    T['symbols'] = symbols[symbols['티커'].isin(set(cand) | set(uni['ticker']))] if not a.tickers else symbols[symbols['티커'].isin(cand)]
    T['universe_monthly'] = uni if not a.tickers else uni[uni['ticker'].isin(cand)]
    T['status_daily'] = status
    # ---- 적재
    if a.ind_inplace:
        _load_ind_inplace(a, T, cand, t0, cpu0)
        return
    if a.ind_addcols:
        _load_addcols(a, T, cand, t0, cpu0)
        return
    if a.ind_updcols:
        _load_updcols(a, T, cand, t0, cpu0)
        return
    if os.path.exists(a.out):
        os.remove(a.out)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    con = duckdb.connect(a.out)
    DS.create_all(con)
    newnull = DS.load_all(con, T)
    rev, dirty = git_rev()
    meta = dict(schema_version=C.SCHEMA_VERSION, built_at=time.strftime('%Y-%m-%d %H:%M:%S'), git_rev=rev, indicator_modules_dirty=dirty,
                raw_start=C.RAW_START, raw_end=C.RAW_END, feat_start=C.FEAT_START, feat_end=C.FEAT_END, liq_window=C.LIQ_WINDOW,
                liq_floor=C.LIQ_FLOOR, min_bars=C.MIN_BARS,
                liq_sessions=C.LIQ_SESSIONS, cap_breaks=json.dumps(C.CAP_BREAKS, ensure_ascii=False), candidates=len(cand), skipped_short=len(skipped),
                adjust_method='KRX 기준가(종가−전일대비) 이벤트 계수 역누적 (prep.py)',
                fallbacks='halt=거래량0|시가0|시세없음; admin=코스닥 소속부 관리종목+admin.csv 스냅샷(지정일<=날짜), 코스피 미지정=NULL; liquidation=폐지일 직전7거래일 근사(LIQ-APPROX)',
                trycast_new_nulls=newnull, partial_build=bool(a.tickers), ind_only=bool(a.ind_only),
                ind_start=C.IND_START, ind_end=C.IND_END, ind_columns=len(IN.COLUMNS),
                ind_source='research/indicators/chart_num.compute (차트 5종 표 수치 + plot, 엔진 원값) — 변경 2026-11-30')
    DS.write_meta(con, meta)
    con.close()
    print('done', f'{time.time() - t0:.0f}s wall, cpu(main) {time.process_time() - cpu0:.0f}s', 'skipped', len(skipped), flush=True)


if __name__ == '__main__':
    main()
