"""Metric catalog and pure calculations. Values use the declared display unit."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite


@dataclass(frozen=True)
class Metric:
    label: str
    unit: str
    provider: str
    key: str = ''
    scale: float = 1
    inputs: tuple = ()
    operation: str = ''
    max_age_days: int = 7


def fred(label, key, unit='%', scale=1, age=7):
    return Metric(label, unit, 'fred', key, scale, max_age_days=age)


def boc(label, key, unit='%'):
    return Metric(label, unit, 'boc', key)


def derived(label, inputs, operation='difference', unit='bp', scale=100):
    return Metric(label, unit, 'derived', scale=scale, inputs=inputs, operation=operation)


CATALOG = {
    'boc': boc('BoC policy', 'V39079'),
    'ca2': boc('CA 2Y', 'BD.CDN.2YR.DQ.YLD'),
    'ca5': boc('CA 5Y', 'BD.CDN.5YR.DQ.YLD'),
    'ca10': boc('CA 10Y', 'BD.CDN.10YR.DQ.YLD'),
    'fed_low': fred('Fed lower', 'DFEDTARL'),
    'fed_high': fred('Fed upper', 'DFEDTARU'),
    'fed': derived('Fed midpoint', ('fed_low', 'fed_high'), 'mean', '%', 1),
    'us2': fred('US 2Y', 'DGS2'),
    'us5': fred('US 5Y', 'DGS5'),
    'us10': fred('Nominal 10Y', 'DGS10'),
    'us30': fred('US 30Y', 'DGS30'),
    'real5': fred('Real 5Y', 'DFII5'),
    'real10': fred('Real 10Y', 'DFII10'),
    'breakeven10': derived('10Y breakeven', ('us10', 'real10'), unit='%', scale=1),
    'hy': fred('HY credit spread', 'BAMLH0A0HYM2', 'bp', 100),
    'vix': fred('VIX (close)', 'VIXCLS', 'index'),
    'nfci': fred('Chicago Fed NFCI', 'NFCI', 'index', age=14),
    'ig': fred('IG credit spread', 'BAMLC0A0CM', 'bp', 100),
    'us_curve': derived('US 10Y - 2Y', ('us10', 'us2')),
    'ca_curve': derived('CA 5Y - 2Y', ('ca5', 'ca2')),
    'cross_curve': derived('CA 2Y - US 2Y', ('ca2', 'us2')),
    'ca_policy_gap': derived('CA 2Y - BoC', ('ca2', 'boc')),
    'us_policy_gap': derived('US 2Y - Fed', ('us2', 'fed')),
    'breadth_sp500': Metric('S&P 500 > 200 DMA', '%', 'csv', 'breadth_sp500'),
    'breadth_ndx': Metric('Nasdaq 100 > 200 DMA', '%', 'csv', 'breadth_ndx'),
}
ATH_LABELS = {'VOO': 'S&P 500 / VOO', 'QQQ': 'Nasdaq 100 / QQQ', 'SMH': 'SMH', 'QLD': 'QLD'}


@dataclass(frozen=True)
class Series:
    points: dict[date, float]
    warning: str = ''

    @property
    def last(self):
        if not self.points:
            return None, None
        d = max(self.points)
        return d, self.points[d]

    def percentile(self, years):
        """Empirical CDF over calendar years ending at the latest observation.

        Include ties and the latest observation. Require near-full coverage
        for a daily series; holidays and a small boundary gap are allowed.
        """
        end, value = self.last
        if end is None:
            return None
        try:
            start = end.replace(year=end.year-years)
        except ValueError:  # Feb 29 in a non-leap year
            start = end.replace(year=end.year-years, day=28)
        dates = sorted(d for d in self.points if start <= d <= end)
        if not dates or (dates[0]-start).days > 14:
            return None
        if any((b-a).days > 14 for a,b in zip(dates,dates[1:])):
            return None
        weekdays = sum((start+timedelta(days=i)).weekday() < 5
                       for i in range((end-start).days+1))
        if len(dates) < weekdays * .85:
            return None
        return 100 * sum(self.points[d] <= value for d in dates) / len(dates)

    def change(self, days, tolerance=7):
        d, v = self.last
        if d is None:
            return None
        target = d - timedelta(days=days)
        prior = [p for p in self.points if p <= target]
        if not prior or (target - max(prior)).days > tolerance:
            return None
        return v - self.points[max(prior)]


def clean(rows, scale=1):
    result = {}
    for d, v in rows:
        try:
            d = date.fromisoformat(d)
            v = float(v) * scale
        except (ValueError, TypeError):
            continue
        if isfinite(v):
            result[d] = v
    return result


def combine(spec, left, right):
    # Never silently subtract observations from different dates.
    common = left.points.keys() & right.points.keys()
    fn = (lambda a, b: (a + b) / 2) if spec.operation == 'mean' else (lambda a, b: a - b)
    return Series({d: fn(left.points[d], right.points[d]) * spec.scale for d in common},
                  '; '.join(dict.fromkeys(x for x in (left.warning, right.warning) if x)))


def format_value(value, unit, signed=False):
    if value is None:
        return 'N/A'
    precision = 0 if unit == 'bp' else (1 if unit == 'index' else 2)
    return format(value, ('+' if signed else '') + f'.{precision}f') + ('%' if unit == '%' else (' bp' if unit == 'bp' else ''))


def format_change(series, spec, days):
    change = series.change(days, tolerance=14 if spec.max_age_days > 7 else 7)
    if spec.unit == '%' and change is not None:
        return format_value(change * 100, 'bp', True)
    return format_value(change, spec.unit, True)
