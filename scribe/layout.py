"""Validate layout configuration and allocate exact, non-overlapping rectangles."""
from .metrics import CATALOG, ATH_LABELS

VIEWS = {'drawdown', 'table', 'chart', 'number', 'bar'}


def validate(config):
    screen = config['screen']
    if (screen['width'], screen['height']) != (1860, 2480):
        raise ValueError('Kindle Scribe portrait requires 1860 x 2480')
    if not 0 <= screen['margin'] <= 150 or not 0 <= screen['gap'] <= 100:
        raise ValueError('Invalid margin or gap')
    if not 1 <= config['change_days'] <= 365 or not 0 <= config['cache_hours'] <= 48:
        raise ValueError('Invalid change_days/cache_hours')
    rows = config['rows']
    if not rows:
        raise ValueError('At least one row is required')
    for row in rows:
        if row['weight'] <= 0 or not row['blocks']:
            raise ValueError('Each row needs positive weight and blocks')
        for b in row['blocks']:
            view = b['view']
            if view not in VIEWS or b.get('weight', 1) <= 0 or not b.get('title'):
                raise ValueError(f'Invalid block: {b}')
            ids = b.get('symbols', []) if view == 'drawdown' else b.get('metrics', [])
            catalog = ATH_LABELS if view == 'drawdown' else CATALOG
            if not ids or len(ids) != len(set(ids)) or any(k not in catalog for k in ids):
                raise ValueError(f'Invalid identifiers: {ids}')
            if any(k not in CATALOG for k in b.get('summary', [])):
                raise ValueError('Unknown summary metric')
            if view == 'drawdown' and (not 1 <= b.get('columns', 2) <= 4 or b.get('bar_max', 50) <= 0 or b.get('style', 'bar') not in ('bar', 'number', 'split')):
                raise ValueError('Invalid drawdown settings')
            labels = b.get('labels', {})
            if not isinstance(labels, dict) or any(k not in ids + b.get('summary', []) or not isinstance(v, str) or not v.strip() for k,v in labels.items()):
                raise ValueError('Invalid label overrides')
            if 'percentile_years' in b:
                years = b['percentile_years']
                if (type(years) is not int or not 1 <= years <= 30
                        or view != 'chart' or len(ids) != 1 or b.get('summary')
                        or b.get('compact') or config['history_days'] < years * 366):
                    raise ValueError('Percentile requires a single non-compact daily chart and sufficient history_days')
            if view == 'chart':
                if b.get('compact') and (len(ids) != 1 or b.get('summary')):
                    raise ValueError('Compact chart requires one series and no summary')
                if len(ids) > 2 or len({CATALOG[k].unit for k in ids}) != 1:
                    raise ValueError('Chart requires one or two series of matching units')
                if not 7 <= b.get('days', 365) <= config['history_days']:
                    raise ValueError('Chart days outside history window')
                if b.get('shade_between') and len(ids) != 2:
                    raise ValueError('Shading requires exactly two series')
            if view == 'bar' and (any(CATALOG[k].unit != '%' for k in ids) or b.get('max', 100) <= 0):
                raise ValueError('Bar requires percent metrics and positive maximum')
    if config['history_days'] < config['change_days']:
        raise ValueError('History must cover change period')
    return config


def partition(length, weights, gap):
    usable = length - gap * (len(weights) - 1)
    if usable <= 0:
        raise ValueError('No room for layout')
    total = sum(weights)
    out, offset, cumulative = [], 0, 0
    for weight in weights:
        start = round(usable * cumulative / total)
        cumulative += weight
        end = round(usable * cumulative / total)
        out.append((offset, end - start))
        offset += end - start + gap
    return out


def blocks(config):
    s = config['screen']
    m, g = s['margin'], s['gap']
    rows = config['rows']
    for row, (y, h) in zip(rows, partition(s['height'] - 2*m, [r['weight'] for r in rows], g)):
        items = row['blocks']
        for b, (x, w) in zip(items, partition(s['width'] - 2*m, [b.get('weight', 1) for b in items], g)):
            if w < 250 or h < 180:
                raise ValueError(f'Block too small: {b["title"]}')
            yield b, (x+m, y+m, w, h)
