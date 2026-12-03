"""CLI: build independent private PNG, or deterministic offline preview."""
import argparse
import io
import json
import logging
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .layout import validate
from .metrics import CATALOG, Series, combine
from .render import render
from .sources import Store, atomic_write

ROOT=Path(__file__).resolve().parent.parent
ET=ZoneInfo('America/New_York')


def selected(config):
    metrics=set(); symbols=set()
    for row in config['rows']:
        for b in row['blocks']:
            metrics.update(b.get('metrics',[])); metrics.update(b.get('summary',[])); symbols.update(b.get('symbols',[]))
    return metrics,symbols


def demo_data(today, ids, symbols, history_days=1098):
    bases={'boc':2.25,'ca2':2.65,'ca5':3.1,'ca10':3.4,'fed_low':3.5,'fed_high':3.75,'us2':3.62,'us10':4.28,'real10':1.94,'hy':382,'vix':22.4,'breadth_sp500':62,'breadth_ndx':45,'nfci':-.4,'ig':90}
    data={}
    def get(k):
        if k not in data:
            spec=CATALOG[k]
            if spec.provider=='derived': data[k]=combine(spec,*(get(i) for i in spec.inputs))
            else:
                base=bases.get(k,3.0); amplitude=55 if spec.unit=='bp' else (5 if k=='vix' else .25)
                if k.startswith('breadth'): amplitude=10
                if k in ('boc','fed_low','fed_high'): amplitude=0
                data[k]=Series({today-timedelta(days=i):base+amplitude*(math.sin(i/23)+.4*math.sin(i/7)) for i in range(history_days+40) if (today-timedelta(days=i)).weekday()<5 or i==0})
        return data[k]
    for k in ids: get(k)
    ath={k:{'change_pct':v,'days_since_prior_ath':n,'breakout':v>0,'price_time':today.isoformat()+'T14:15:00-05:00','quote_type':'5M BAR'} for k,v,n in [('VOO',-3.2,18),('QQQ',-7.8,42),('SMH',-12.6,56),('QLD',-15.4,42)] if k in symbols}
    return data,ath


def ath_data(symbols, now, file=None):
    if not symbols: return {}
    if file:
        payload=json.loads(Path(file).read_text())
        if payload.get('demo') is not False: raise ValueError('Live render refuses demo ATH JSON')
        cards={c['ticker']:c for c in payload['cards'] if c['ticker'] in symbols}
        if not symbols<=cards.keys(): raise ValueError('ATH JSON missing configured symbols')
        for c in cards.values():
            dt=datetime.fromisoformat(c['price_time'])
            if dt.tzinfo is None or dt>now or (now.date()-dt.astimezone(ET).date()).days>7:
                raise ValueError('ATH source timestamp invalid or stale')
            if not math.isfinite(c['change_pct']) or c['days_since_prior_ath']<0:
                raise ValueError('Invalid ATH values')
        return cards
    # Import existing implementation only for live direct market fetches.
    from build import get_data, SYMBOLS
    cards={}
    for k,label in SYMBOLS:
        if k not in symbols: continue
        c=get_data(k,label,now)
        cards[k]={'change_pct':c.change,'days_since_prior_ath':c.days,'breakout':c.is_breakout,'price_time':c.price_time.isoformat(),'quote_type':c.kind}
    return cards


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,default=ROOT/'scribe/config.json')
    p.add_argument('--output',type=Path,default=ROOT/'scribe-output/dashboard.png')
    p.add_argument('--cache',type=Path,default=ROOT/'scribe-output/cache')
    p.add_argument('--ath-json',type=Path,help='Reuse a fresh live E1001 data.json; otherwise call existing get_data')
    p.add_argument('--csv-dir',type=Path,help='Optional externally computed breadth CSVs')
    p.add_argument('--refresh',action='store_true',help='Bypass macro cache TTL')
    p.add_argument('--demo',action='store_true',help='Offline synthetic preview')
    args=p.parse_args(); logging.basicConfig(level=logging.INFO)
    config=validate(json.loads(args.config.read_text())); ids,symbols=selected(config)
    now=datetime.now(ET)
    if args.demo: data,ath=demo_data(date(2026,12,1),ids,symbols,config['history_days'])
    else:
        ath=ath_data(symbols,now,args.ath_json)
        store=Store(now.date(),args.cache,config['history_days'],config['cache_hours'],args.csv_dir,args.refresh)
        data={k:store.series(k) for k in sorted(ids)}
    image=render(config,data,ath,args.demo); buf=io.BytesIO(); image.save(buf,format='PNG',optimize=True)
    content=buf.getvalue()
    if not args.output.exists() or args.output.read_bytes()!=content: atomic_write(args.output,content)
    print(f'{args.output} ({image.width}x{image.height}, {image.mode})')


if __name__=='__main__': main()
