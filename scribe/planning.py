"""Resolve history requirements from views, including derived dependencies."""
from .metrics import CATALOG

HISTORY_BUFFER_DAYS = 40
MAX_HISTORY_DAYS = 30 * 366


def plan(config):
    """Return per-metric lookback days and requested ATH symbols.

    All dependencies inherit the largest lookback of their consumers.
    The provider adds a buffer for publication delays and holiday gaps.
    """
    requirements = {}
    symbols = set()

    def require(key, days):
        if requirements.get(key, -1) >= days:
            return
        requirements[key] = days
        for dependency in CATALOG[key].inputs:
            require(dependency, days)

    for row in config['rows']:
        for block in row['blocks']:
            symbols.update(block.get('symbols', []))
            days = config['change_days']
            if block['view'] == 'chart':
                days = max(days, block.get('days', 365),
                           block.get('percentile_years', 0) * 366)
            for key in block.get('metrics', []) + block.get('summary', []):
                require(key, days)
    return requirements, symbols
