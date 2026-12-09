"""DuckDB 테이블 DDL + 적재 · meta. 승인된 표만: bars_daily · bars_weekly · symbols · price_events · meta · status_daily · universe_monthly · ind_daily · ind_weekly.
feat_* · sig_* · market_* 스펙 · VIEW · 매크로는 2026-11-30 제거(변경: 정리)."""
import json

import pandas as pd

import config as C
import ind_num as IN   # 지표 수치 표 ind_daily · ind_weekly (변경 2026-11-30)

BARS = [('date', 'DATE'), ('ticker', 'VARCHAR'), ('o', 'DOUBLE'), ('h', 'DOUBLE'), ('l', 'DOUBLE'), ('c', 'DOUBLE'), ('v', 'DOUBLE'),
        ('trdval', 'DOUBLE'), ('c_raw', 'DOUBLE')]
BARS_D_EXTRA = [('adj_f', 'DOUBLE'), ('mktcap', 'DOUBLE'), ('source', 'VARCHAR')]
SYMBOLS = [('이름', 'VARCHAR'), ('티커', 'VARCHAR'), ('코스피/코스닥', 'VARCHAR'), ('섹터', 'VARCHAR'), ('KIND업종', 'VARCHAR'),
           ('시가총액 구분_2026', 'VARCHAR'), ('종목유형', 'VARCHAR'), ('상태', 'VARCHAR'), ('상장일', 'VARCHAR'), ('상장폐지일', 'VARCHAR'),
           ('섹터출처', 'VARCHAR')]
UNIV = [('ym', 'VARCHAR'), ('ticker', 'VARCHAR'), ('asof', 'DATE'), ('market', 'VARCHAR'), ('type', 'VARCHAR'), ('trdval_avg20', 'DOUBLE'),
        ('mktcap', 'DOUBLE'), ('mkt_rank', 'INTEGER'), ('시가총액 구분', 'VARCHAR'), ('is_halted', 'TINYINT'), ('is_admin', 'TINYINT'),
        ('is_liquidation', 'TINYINT'), ('type_ok', 'TINYINT'), ('in_universe', 'TINYINT')]
STATUS = [('ticker', 'VARCHAR'), ('date', 'DATE'), ('is_halted', 'TINYINT'), ('is_admin', 'TINYINT'), ('is_liquidation', 'TINYINT')]
EVENTS = [('ticker', 'VARCHAR'), ('date', 'DATE'), ('factor', 'DOUBLE'), ('factor_raw', 'DOUBLE'), ('snapped', 'TINYINT'), ('base', 'DOUBLE'),
          ('prev_c', 'DOUBLE')]


def _q(n):
    return '"' + n + '"'


def spec():
    return {'symbols': SYMBOLS, 'bars_daily': BARS + BARS_D_EXTRA, 'bars_weekly': BARS, 'universe_monthly': UNIV, 'status_daily': STATUS,
            'price_events': EVENTS, **IN.spec(), 'meta': [('key', 'VARCHAR'), ('value', 'VARCHAR')]}


ORDER = {'bars_daily': 'ticker,date', 'bars_weekly': 'ticker,date', 'status_daily': 'ticker,date', 'universe_monthly': 'ym,ticker',
         'price_events': 'ticker,date', 'symbols': '"티커"', 'ind_daily': IN.ORDER, 'ind_weekly': IN.ORDER}
SRC_NAME = {'price_events': 'events'}


def create_all(con):
    for t, cols in spec().items():
        con.execute(f"CREATE TABLE {t} ({', '.join(_q(n) + ' ' + ty for n, ty in cols)})")


def _conv(df, cols):
    df = df.copy()
    for n, ty in cols:
        if n not in df.columns:
            df[n] = None
    return df[[n for n, _ in cols]]


def load_all(con, T):
    """적재. TRY_CAST 로 새로 생긴 NULL(형 변환 실패) 수를 열별로 세어 반환({table: {col: n}}, 0 이면 생략). 0 이 아니면 경고 출력."""
    sp = spec()
    newnull = {}
    for t, cols in sp.items():
        if t == 'meta':
            continue
        src = T.get(SRC_NAME.get(t, t))
        if src is None or not len(src):
            continue
        df = _conv(src, cols)
        sel = ', '.join(f'TRY_CAST({_q(n)} AS {ty}) AS {_q(n)}' if ty not in ('VARCHAR', 'DATE') else (f'CAST({_q(n)} AS DATE) AS {_q(n)}' if ty == 'DATE' else f'CAST({_q(n)} AS VARCHAR) AS {_q(n)}') for n, ty in cols)
        con.register('_src', df)
        nn = ', '.join(f'COUNT(*) FILTER (WHERE {_q(n)} IS NULL' + (f' OR isnan(TRY_CAST({_q(n)} AS DOUBLE))' if ty not in ('VARCHAR', 'DATE') else '') + ')' for n, ty in cols)
        before = con.execute(f'SELECT {nn} FROM _src').fetchone()
        order = ORDER.get(t)
        con.execute(f"INSERT INTO {t} SELECT {sel} FROM _src" + (f" ORDER BY {order}" if order else ''))
        con.unregister('_src')
        nn2 = ', '.join(f'COUNT(*) FILTER (WHERE {_q(n)} IS NULL)' for n, _ in cols)
        after = con.execute(f'SELECT {nn2} FROM {t}').fetchone()
        diff = {n: int(a - b) for (n, _), a, b in zip(cols, after, before) if a != b}
        if diff:
            newnull[t] = diff
            print(f'  경고: {t} TRY_CAST 로 NULL 변동 {diff}', flush=True)
        print(f'  {t}: {con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]:,}행', flush=True)
    return newnull


def write_meta(con, meta):
    con.execute('DELETE FROM meta')
    for k, v in meta.items():
        con.execute('INSERT INTO meta VALUES (?, ?)', [k, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v])
