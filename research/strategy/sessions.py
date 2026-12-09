"""세션 달력 (변경 2026-11-11 A안).

세션 = KRX 정규장 거래일 하나(= 판정 TF 일봉 하나).
  - 날짜 d ≤ 마지막 봉 idx[-1]: d ∈ OHLCV 봉 인덱스(실제 거래가 있었던 날).
  - d > idx[-1]: 평일(월~금) ∧ d ∉ krx_holidays.csv.
휴장일 파일이 덮지 못하는 연도(미등재)는 평일로 세고 상한만 안다 → session_count가 하한 e_lo = max(1, e_wd − k_max)를
함께 돌려준다(11-4, 태그 CAL-UNVERIFIED). 엔진은 파일의 date 열만 읽는다.
"""
import os, datetime as _dt
from functools import lru_cache
import numpy as np, pandas as pd

HOLIDAYS_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'krx_holidays.csv')
K_MAX = 6          # 11-4: 미등재 구간 휴장일 수 상한(역대 최장 평일 연속 휴장 6일, 2017-10-02~10-09). 검증 전 고정


def _date(d):
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    return pd.Timestamp(d).date()


@lru_cache(maxsize=8)
def _load(path, mtime):
    df = pd.read_csv(path, usecols=['date'], dtype=str)
    days = frozenset(pd.to_datetime(df['date'].str.strip(), format='%Y-%m-%d').dt.date)
    return days, frozenset(d.year for d in days)


def load_holidays(path=HOLIDAYS_CSV):
    """(휴장일 집합, 등재 연도 집합). 파일 없음 → 빈 집합 둘(모든 미래 구간 미등재)."""
    if not path or not os.path.exists(path):
        return frozenset(), frozenset()
    return _load(os.path.abspath(path), os.path.getmtime(path))


class SessionCal:
    def __init__(self, bar_index, holidays_csv=HOLIDAYS_CSV, k_max=K_MAX):
        self.idx = pd.DatetimeIndex(bar_index).normalize()
        self._days = np.array([x.date() for x in self.idx], dtype=object)
        self._set = set(self._days)
        self.last = self._days[-1]
        self.holidays, self.coverage_years = load_holidays(holidays_csv)
        self.last_year = max(self.coverage_years) if self.coverage_years else None
        self.k_max = k_max

    # 11-1
    def is_session(self, d):
        d = _date(d)
        if d <= self.last:
            return d in self._set
        return d.weekday() < 5 and d not in self.holidays

    def covered(self, d):
        d = _date(d)
        return d <= self.last or d.year in self.coverage_years

    def sess(self, d):
        """d 이후 첫 세션(d가 세션이면 d). 미등재 연도는 평일 기준(파일에 그 해 행이 없으므로)."""
        d = _date(d)
        if d <= self.last:
            j = int(np.searchsorted(self._days, d, side='left'))
            if j < len(self._days):
                return self._days[j]
            d = self.last + _dt.timedelta(days=1)
        while not self.is_session(d):
            d += _dt.timedelta(days=1)
        return d

    def _future_sessions(self, d):
        """(last, d] 안의 달력 세션 수(평일 − 휴장일)."""
        n, x = 0, self.last + _dt.timedelta(days=1)
        while x <= d:
            n += self.is_session(x); x += _dt.timedelta(days=1)
        return n

    def pos(self, s):
        """세션 s의 세션열 순번(봉은 봉 번호, 마지막 봉 이후는 len(idx) − 1 + 세션 수)."""
        s = _date(s)
        if s <= self.last:
            return int(np.searchsorted(self._days, s, side='left'))
        return len(self._days) - 1 + self._future_sessions(s)

    def next_sessions(self, t, n):
        out = list(self._days[t + 1: t + 1 + n])
        x = self.last
        while len(out) < n:
            x += _dt.timedelta(days=1)
            if self.is_session(x):
                out.append(x)
        return out

    def session_count(self, t, d):
        """(e, e_lo, verified). e = pos(sess(d)) − t. d가 지났으면 e ≤ 0.
        미등재(마지막 봉 이후 구간에 등재 연도 밖 날짜): e = e_wd(미등재 연도는 평일로 셈), e_lo = max(1, e_wd − k_max)."""
        s = self.sess(d)
        if s <= self.last:
            e = self.pos(s) - t
            return e, e, True
        e = self.pos(s) - t
        verified = all(y in self.coverage_years for y in range((self.last + _dt.timedelta(days=1)).year, s.year + 1))
        if verified:
            return e, e, True
        # 미등재 연도 날짜는 is_session이 평일로 세므로 e가 곧 상한 e_wd(등재 연도의 휴장일은 이미 빠짐 → 상한이 더 촘촘)
        return e, max(1, e - self.k_max), False
