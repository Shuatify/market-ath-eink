"""Validate layout configuration and allocate exact, non-overlapping rectangles."""
from math import ceil, isfinite
from .metrics import CATALOG, ATH_LABELS
from .planning import MAX_HISTORY_DAYS
from . import style

COMMON = {'view', 'title', 'weight'}
VIEW_OPTIONS = {
    'drawdown': {'symbols','columns','style','bar_max','row_dividers'},
    'table': {'metrics','labels'},
    'number': {'metrics','labels'},
    'bar': {'metrics','labels','max'},
    'chart': {'metrics','labels','summary','days','compact','shade_between','percentile_years'},
}


def positive(value):
    return type(value) in (int,float) and isfinite(value) and value > 0


def integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def check_keys(value, allowed, context):
    if not isinstance(value, dict):
        raise ValueError(f'{context} must be an object')
    unknown = value.keys() - allowed
    if unknown:
        raise ValueError(f'Unknown {context} options: {sorted(unknown)}')


def identifiers(ids, catalog):
    return (isinstance(ids,list) and all(isinstance(k,str) and k in catalog for k in ids)
            and len(ids)==len(set(ids)))


def validate(config):
    check_keys(config, {'screen','theme','change_days','cache_hours','rows'}, 'config')
    screen=config['screen']
    check_keys(screen, {'width','height','margin','gap'}, 'screen')
    if (screen['width'],screen['height'])!=(1860,2480):
        raise ValueError('Kindle Scribe portrait requires 1860 x 2480')
    if not integer(screen['margin'],0,150) or not integer(screen['gap'],0,100):
        raise ValueError('Invalid margin or gap')
    theme=config['theme']
    fonts={'regular_font','bold_font'}
    sizes={'title_size','label_size','value_size','meta_size'}
    check_keys(theme,fonts|sizes,'theme')
    if any(not isinstance(theme[k],str) for k in fonts) or any(
            not integer(theme[k],27,200) for k in sizes):
        raise ValueError('Invalid theme fonts or sizes')
    ttl=config['cache_hours']
    if (not integer(config['change_days'],1,365)
            or type(ttl) not in (int,float) or not 0 <= ttl <= 48):
        raise ValueError('Invalid change_days/cache_hours')
    rows=config['rows']
    if not isinstance(rows,list) or not rows:
        raise ValueError('At least one row is required')
    for row in rows:
        check_keys(row,{'weight','blocks'},'row')
        if not positive(row['weight']) or not isinstance(row['blocks'],list) or not row['blocks']:
            raise ValueError('Each row needs positive weight and blocks')
        for b in row['blocks']:
            view=b.get('view')
            if view not in VIEW_OPTIONS or not positive(b.get('weight',1)) or not isinstance(b.get('title'),str) or not b['title'].strip():
                raise ValueError(f'Invalid block: {b}')
            check_keys(b,COMMON|VIEW_OPTIONS[view],view)
            ids=b.get('symbols',[]) if view=='drawdown' else b.get('metrics',[])
            if not ids or not identifiers(ids,ATH_LABELS if view=='drawdown' else CATALOG):
                raise ValueError(f'Invalid identifiers: {ids}')
            summary=b.get('summary',[])
            if not identifiers(summary,CATALOG) or set(ids)&set(summary):
                raise ValueError('Invalid or duplicate summary metric')
            for flag in ('row_dividers','compact','shade_between'):
                if flag in b and type(b[flag]) is not bool:
                    raise ValueError(f'{flag} must be boolean')
            labels=b.get('labels',{})
            if not isinstance(labels,dict) or any(
                    k not in ids+summary or not isinstance(v,str) or not v.strip()
                    for k,v in labels.items()):
                raise ValueError('Invalid label overrides')
            if view=='drawdown':
                mode=b.get('style','bar')
                if (not integer(b.get('columns',2),1,4)
                        or mode not in ('bar','number','split')
                        or not positive(b.get('bar_max',50))
                        or ('bar_max' in b and mode!='bar')):
                    raise ValueError('Invalid drawdown settings')
            if view=='chart':
                if b.get('compact') and (len(ids)!=1 or summary or labels):
                    raise ValueError('Compact chart requires one series, no summary or label overrides')
                if len(ids)>2 or len({CATALOG[k].unit for k in ids})!=1:
                    raise ValueError('Chart requires one or two series of matching units')
                if not integer(b.get('days',365),7,MAX_HISTORY_DAYS):
                    raise ValueError('Chart days outside history window')
                if b.get('shade_between') and len(ids)!=2:
                    raise ValueError('Shading requires exactly two series')
                if 'percentile_years' in b and (
                        not integer(b['percentile_years'],1,30)
                        or len(ids)!=1 or summary or b.get('compact')):
                    raise ValueError('Percentile requires a single non-compact daily chart')
            if view=='bar' and (any(CATALOG[k].unit!='%' for k in ids) or not positive(b.get('max',100))):
                raise ValueError('Bar requires percent metrics and positive maximum')
    # Validate actual available content space before making network requests.
    for b,(_,_,w,h) in blocks(config):
        body=h-style.HEADER_HEIGHT
        view=b['view']
        if view=='drawdown':
            cols=b.get('columns',2)
            rows=ceil(len(b['symbols'])/cols)
            if (body-style.ATH_ROW_GAP*(rows-1))//rows < 180 or w-style.ATH_COLUMN_GAP*(cols-1)<=0:
                raise ValueError('Drawdown row too short or narrow')
        elif view=='chart':
            top=style.COMPACT_CHART_TOP if b.get('compact') else style.CHART_TOP
            if body-top-style.CHART_BOTTOM<style.MIN_PLOT_HEIGHT or w-style.CHART_LEFT-style.CHART_RIGHT<style.MIN_PLOT_WIDTH:
                raise ValueError('Chart plot too small')
        elif body//len(b['metrics']) < {'table':77,'number':155,'bar':120}[view]:
            raise ValueError(f'{view} row too short')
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
