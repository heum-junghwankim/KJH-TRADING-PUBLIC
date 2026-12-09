"""KRX 일봉 OHLCV 소스 (2026-11-10 변경 기반 작업).

소스 검증 결과(2026-11-10 20:4x KST, 035420·005930, TradingView 저장 원자료 research/indicators/data 기준):
- Yahoo chart API (v8): OHLC = TradingView(KRX 정규장) 최근 30봉 30/30 일치. 그러나
  거래량이 쓰레기인 날이 있고(예: 2026-06-10 165주), 종가가 틀린 날·결측·누락일도 소수 있다.
- NAVER fchart: 거래일 달력과 거래량이 3자 다수결에서 한 번도 소수가 아니었다(KRX 공식 거래량 = 시간외 포함).
  시가는 TV와 항상 같다. 그러나 2025-03-04(NXT 출범) 이후 종가·고저가에 NXT(통합) 체결이 섞인다
  (최근 30봉 종가 1/30만 TV와 일치). Daum도 같은 통합 종가다. pykrx(로그인 없이)도 NAVER 경유라 같다.
→ 합성: 거래일·거래량 = NAVER, OHLC = Yahoo. Yahoo 봉이 비었거나 깨졌으면(시가가 NAVER와 0.5% 넘게 다름,
  고저 모순, 호가 단위 밖 종가) 그 봉만 NAVER OHLC로 대체하고 fb=1 로 표시한다.
수정주가: 두 소스 모두 분할 반영(TV도 '분할만 반영'). 유상증자·배당 수정 여부는 종목별로 다를 수 있다(미검증).

KRX OpenAPI(2026-11-10 승인: 유가증권 · 코스닥 일별매매정보, KOSPI/KOSDAQ 시리즈 지수):
- 검증(2026-11-10, 09-22~11-09 29영업일): 035420·005930 OHLC = TV 29/29, 거래량 = 합성(NAVER) 29/29
  (TV는 tv_vol_exc 2일만 다름). 코스피 828종목 23,319봉: OHLC 23,284 일치. 불일치 35봉 = 수정주가 이벤트 이전 봉
  (KRX는 원주가) 27 + 합성 대체봉(fb, NXT 통합가) 7 + Yahoo 종가 오류 1 → 모두 KRX가 맞는 쪽.
- 기준일 데이터는 다음 영업일에 게시된다(11-10 21:00 KST 호출 시 11-10은 빈 응답). 그래서 당일 봉은 합성 값이고,
  다음 날 수집 때 KRX 값으로 바뀐다(krx=1).
- KRX는 원주가다. 기준가(종가 − 전일대비)가 전일 종가와 다르면 그날 권리·분할 이벤트 → 그 이전 KRX 봉은 쓰지 않는다
  (합성 수정주가 유지). 코스닥(2026-11-10 23시 승인 확인): 1,691종목 48,174봉 OHLC 47,907 일치, 불일치 267봉은
  수정주가 이벤트 이전 봉 · 합성 대체봉(fb) · Yahoo 오류. 표본 247540 · 086520 · 196170 29/29(OHLC · 거래량). 키: .secret/krx_openapi_key(값 출력 금지). 호출 1회 = 하루치 코스피 전 종목.
"""
import os
import json
import time
import threading
import re
import numpy as np
import pandas as pd
import requests

UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'}
_tls = threading.local()


def _sess():
    s = getattr(_tls, 's', None)
    if s is None:
        s = requests.Session(); s.headers.update(UA); _tls.s = s
    return s


class SourceError(Exception):
    pass


def _get(url, params=None, tries=4, timeout=20):
    """GET + 지수 백오프. 429/5xx/네트워크 오류만 재시도."""
    last = None
    for k in range(tries):
        try:
            r = _sess().get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r
            last = f'HTTP {r.status_code}'
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(1.5 * (2 ** k))
    raise SourceError(f'{url.split("?")[0]} {last}')


# ---------------------------------------------------------------- KRX 호가 단위 (2023-01-25 개편, 코스피·코스닥 공통)
def krx_tick(p):
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return t
    return 1000


TICK_RULE_FROM = pd.Timestamp('2023-01-25')


def etf_tick(p):
    """KRX ETF 호가 단위(2,000원 미만 1원 · 이상 5원). 사례 재현용 ETF 캐시(fetch.py --etf)의 종가 격자 검사에만 쓴다."""
    return 1 if p < 2000 else 5


# ---------------------------------------------------------------- NAVER fchart
def naver(code, count):
    t = _get('https://fchart.stock.naver.com/sise.nhn',
             dict(symbol=code, timeframe='day', count=count, requestType=0)).text
    rows = [r.split('|') for r in re.findall(r'data="([^"]+)"', t)]
    if not rows:
        raise SourceError(f'naver {code} empty')
    d = pd.DataFrame(rows, columns=['t', 'o', 'h', 'l', 'c', 'v'])
    d.index = pd.to_datetime(d.pop('t'), format='%Y%m%d')
    return d.astype(float)


# ---------------------------------------------------------------- Yahoo chart v8
def yahoo_symbol(code, market):
    return code + ('.KS' if market == '코스피' else '.KQ')


def yahoo(code, market, start):
    """start(Timestamp) 이후 일봉. 반환 (df, 마지막 분할일 or None)."""
    sym = yahoo_symbol(code, market)
    p1 = int((pd.Timestamp(start) - pd.Timedelta(days=3)).timestamp())
    r = _get(f'https://query1.finance.yahoo.com/v8/finance/chart/{sym}',
             dict(period1=p1, period2=int(time.time()) + 86400, interval='1d', events='split'))
    res = (r.json().get('chart') or {}).get('result')
    if not res or 'timestamp' not in res[0]:
        raise SourceError(f'yahoo {sym} empty')
    j = res[0]; q = j['indicators']['quote'][0]
    idx = (pd.to_datetime(j['timestamp'], unit='s') + pd.Timedelta(hours=9)).normalize()   # KST 날짜
    d = pd.DataFrame({k: q[n] for k, n in zip('ohlcv', ('open', 'high', 'low', 'close', 'volume'))}, index=idx).astype(float)
    d = d[~d.index.duplicated(keep='last')]
    sp = (j.get('events') or {}).get('splits') or {}
    last_split = max((pd.Timestamp(s['date'], unit='s') for s in sp.values()), default=None)
    return d, last_split


def merge(nv, yh, last_split=None, tick=krx_tick):
    """거래일·거래량 = NAVER, OHLC = Yahoo(검증 통과 봉만). 반환 df[o,h,l,c,v,fb].
    tick: 종가 격자 검사용 호가 함수(기본 주식 krx_tick, ETF는 etf_tick)."""
    y = yh.reindex(nv.index)
    ok = y[['o', 'h', 'l', 'c']].notna().all(axis=1) & (y.l > 0)
    ok &= (y.h >= y[['o', 'c']].max(axis=1)) & (y.l <= y[['o', 'c']].min(axis=1))
    ok &= (y.o / nv.o - 1).abs() <= 0.005
    tick_from = max(TICK_RULE_FROM, last_split) if last_split is not None else TICK_RULE_FROM
    tk = y.c.map(lambda p: tick(p) if p == p else np.nan)
    rem = np.mod(y.c.values, tk.values)
    on_grid = np.isclose(rem, 0) | np.isclose(rem, tk.values) | (y.index < tick_from)
    ok &= pd.Series(on_grid, index=y.index)
    out = nv[['o', 'h', 'l', 'c', 'v']].copy()
    out.loc[ok, ['o', 'h', 'l', 'c']] = y.loc[ok, ['o', 'h', 'l', 'c']].values
    out['fb'] = (~ok).astype(int)
    return out


# ---------------------------------------------------------------- KRX OpenAPI (공식, 코스피 개별 종목 · 지수)
KRX_API = 'https://data-dbg.krx.co.kr/svc/apis'
KRX_KEY_PATH = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '.secret', 'krx_openapi_key'))
KRX_EP = dict(kospi='sto/stk_bydd_trd', kosdaq='sto/ksq_bydd_trd', idx_kospi='idx/kospi_dd_trd', idx_kosdaq='idx/kosdaq_dd_trd')
KRX_CALLS = {'n': 0}           # 이 프로세스의 실제 API 호출 수(일일 한도 관리용)


def _krx_key():
    """KRX OpenAPI 인증키. 환경변수 KRX_OPENAPI_KEY 가 있으면 그것, 없으면 .secret/krx_openapi_key 파일. 값은 어디에도 출력하지 않는다."""
    k = os.environ.get('KRX_OPENAPI_KEY', '').strip()
    if k:
        return k
    if not os.path.exists(KRX_KEY_PATH):
        raise SourceError('krx key 없음 (환경변수 KRX_OPENAPI_KEY 또는 .secret/krx_openapi_key)')
    return open(KRX_KEY_PATH, encoding='utf-8').read().strip()


def krx_day(date, kind='kospi', cache_dir=None):
    """하루치 KRX 원자료(list[dict]). cache_dir가 있으면 비어 있지 않은 응답만 파일 캐시. 미게시일은 [] (캐시 안 함)."""
    ds = pd.Timestamp(date).strftime('%Y%m%d')
    fp = os.path.join(cache_dir, f'{kind}_{ds}.json') if cache_dir else None
    if fp and os.path.exists(fp):
        return json.load(open(fp, encoding='utf-8'))
    last = None
    for k in range(4):
        try:
            r = _sess().get(f'{KRX_API}/{KRX_EP[kind]}', params=dict(basDd=ds), headers={'AUTH_KEY': _krx_key()}, timeout=30)
            KRX_CALLS['n'] += 1
            if r.status_code == 200:
                rows = r.json().get('OutBlock_1') or []
                if fp and rows:
                    os.makedirs(cache_dir, exist_ok=True)
                    tmp = fp + '.tmp'; json.dump(rows, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False); os.replace(tmp, fp)
                return rows
            last = f'HTTP {r.status_code}'
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(1.5 * (2 ** k))
    raise SourceError(f'krx {kind} {ds} {last}')


def krx_frame(days):
    """{date: rows} → 종목별 DataFrame 사전 {code: df[o,h,l,c,v,base]} (원주가, 거래정지 봉(시가 0) 제외)."""
    rec = []
    for d, rows in days.items():
        t = pd.Timestamp(d)
        for x in rows:
            try:
                o, h, l, c = (float(x[k]) for k in ('TDD_OPNPRC', 'TDD_HGPRC', 'TDD_LWPRC', 'TDD_CLSPRC'))
                v = float(x['ACC_TRDVOL']); cmp = float(x['CMPPREVDD_PRC'])
            except (ValueError, KeyError):
                continue
            if o <= 0:
                continue
            rec.append((x['ISU_CD'], t, o, h, l, c, v, c - cmp))
    if not rec:
        return {}
    K = pd.DataFrame(rec, columns=['code', 't', 'o', 'h', 'l', 'c', 'v', 'base'])
    return {code: g.set_index('t').sort_index().drop(columns='code') for code, g in K.groupby('code')}


def apply_krx(df, k):
    """합성 df[o,h,l,c,v,fb]에 KRX 원자료 k를 덮는다. 마지막 권리·분할 이벤트(기준가 ≠ 전일 KRX 종가) 이후 봉만.
    반환 (df + krx 열(1 = KRX 확정 봉), info)."""
    out = df.copy()
    if 'krx' not in out:
        out['krx'] = 0
    if k is None or not len(k):
        return out, dict(krx_bars=0, krx_event=None, krx_diff=0)
    ev = k.index[1:][~np.isclose(k.base.values[1:], k.c.values[:-1])]
    cut = ev.max() if len(ev) else None
    kk = k if cut is None else k[k.index >= cut]
    idx = out.index.intersection(kk.index)
    diff = int((~np.isclose(out.loc[idx, ['o', 'h', 'l', 'c', 'v']].values, kk.loc[idx, ['o', 'h', 'l', 'c', 'v']].values)).any(axis=1).sum())
    out.loc[idx, ['o', 'h', 'l', 'c', 'v']] = kk.loc[idx, ['o', 'h', 'l', 'c', 'v']].values
    out.loc[idx, 'fb'] = 0
    out.loc[idx, 'krx'] = 1
    return out, dict(krx_bars=len(idx), krx_event=None if cut is None else str(cut.date()), krx_diff=diff)
