import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
from scribe.metrics import CATALOG, Series, combine, format_change
from scribe.sources import Store, parse_fred, parse_boc
from scribe.layout import validate, blocks
from scribe.__main__ import demo_data
from scribe.ath import ath_data, validate_cards
from scribe.planning import plan
from scribe.render import Canvas, render, header_meta
from scribe import style

ROOT=Path(__file__).resolve().parent.parent
TODAY=date(2026,12,1)

class ScribeTests(unittest.TestCase):
    def config(self): return json.loads((ROOT/'scribe/config.json').read_text())

    def test_fred_csv_missing_invalid_and_units(self):
        body='observation_date,BAMLH0A0HYM2\n2026-11-27,3.82\n2026-11-28,.\n2026-11-29,nan\n'
        self.assertEqual(parse_fred(body,'BAMLH0A0HYM2'),{date(2026,11,27):3.82})
        with tempfile.TemporaryDirectory() as d, patch('scribe.sources.request',return_value=body) as fetch:
            store=Store(TODAY,d,{'hy':365})
            self.assertEqual(store.series('hy').last[1],382)
            self.assertEqual(Store(TODAY,d,{'hy':365}).series('hy').last[1],382)
            self.assertEqual(fetch.call_count,1)
            fetch.side_effect=OSError('network down')
            self.assertEqual(Store(TODAY,d,{'hy':365},refresh=True).series('hy').warning,'CACHED')

    def test_boc_and_spread_common_dates(self):
        body='{"observations":[{"d":"2026-11-30","BD.CDN.2YR.DQ.YLD":{"v":"2.65"}},{"d":"2026-12-01","BD.CDN.2YR.DQ.YLD":{"v":""}}]}'
        self.assertEqual(parse_boc(body,'BD.CDN.2YR.DQ.YLD'),{date(2026,11,30):2.65})
        d=TODAY; prev=d-timedelta(days=1)
        a=Series({d:4.3,prev:4.2}); b=Series({prev:3.2},'CACHED')
        s=combine(CATALOG['us_curve'],a,b)
        self.assertEqual(s.last[0],prev); self.assertAlmostEqual(s.last[1],100); self.assertEqual(s.warning,'CACHED')

    def test_boc_benchmark_valet_series(self):
        keys = {'ca2': 'BD.CDN.2YR.DQ.YLD',
                'ca5': 'BD.CDN.5YR.DQ.YLD',
                'ca10': 'BD.CDN.10YR.DQ.YLD'}
        def response(url):
            key = url.split('/observations/')[1].split('/json?')[0]
            self.assertIn(key, keys.values())
            return json.dumps({'observations': [{'d': TODAY.isoformat(), key: {'v': '3.25'}}]})
        with tempfile.TemporaryDirectory() as d, patch('scribe.sources.request', side_effect=response) as fetch:
            store = Store(TODAY, d, dict.fromkeys(keys,30))
            for metric, key in keys.items():
                self.assertEqual(CATALOG[metric].key, key)
                self.assertEqual(store.series(metric).last, (TODAY, 3.25))
            self.assertEqual(fetch.call_count, 3)

    def test_change_uses_asof_not_future_or_old_data(self):
        s=Series({TODAY:3.5,TODAY-timedelta(days=31):3.0,TODAY-timedelta(days=29):1.0})
        self.assertEqual(format_change(s,CATALOG['us10'],30),'+50 bp')
        self.assertIsNone(Series({TODAY:2,TODAY-timedelta(days=45):1}).change(30))

    def test_layout_rejects_unknown_and_mixed_units(self):
        c=self.config(); c['rows'][2]['blocks'][0]['metrics']=['us10','hy']
        with self.assertRaises(ValueError): validate(c)
        c=self.config(); c['rows'][1]['blocks'][0]['metrics']=['not_known']
        with self.assertRaises(ValueError): validate(c)

    def test_config_rejects_unused_options_and_invalid_geometry(self):
        c=self.config()
        c['rows'][0]['blocks'][0]['labels']={'VOO':'unused'}
        with self.assertRaises(ValueError): validate(c)
        c=self.config()
        c['rows'][0]['blocks'][0]['columns']=2.5
        with self.assertRaises(ValueError): validate(c)
        c=self.config()
        c['rows'][2]['blocks'][1]['summary']=['hy']
        with self.assertRaises(ValueError): validate(c)
        c=self.config()
        c['rows'][2]['weight']=4
        with self.assertRaises(ValueError): validate(c)

    def test_profiles_render_and_rectangles_do_not_overlap(self):
        for p in [ROOT/'scribe/config.json',ROOT/'scribe/profiles/breadth.json']:
            c=validate(json.loads(p.read_text())); ids,symbols=plan(c)
            data,ath=demo_data(TODAY,ids,symbols); im=render(c,data,ath,True)
            self.assertEqual((im.size,im.mode),((1860,2480),'L'))
            boxes=[b for _,b in blocks(c)]
            for i,(x,y,w,h) in enumerate(boxes):
                self.assertTrue(0<=x<x+w<=1860 and 0<=y<y+h<=2480)
                for xx,yy,ww,hh in boxes[i+1:]:
                    self.assertTrue(x+w<=xx or xx+ww<=x or y+h<=yy or yy+hh<=y)

    def test_default_revised_layout(self):
        c=validate(self.config())
        self.assertEqual(c['rows'][0]['blocks'][0]['style'], 'split')
        self.assertEqual(c['rows'][1]['blocks'][1]['metrics'], ['fed','us2','us10'])
        self.assertEqual(c['rows'][3]['blocks'][1]['view'], 'chart')
        self.assertFalse(c['rows'][3]['blocks'][1].get('compact',False))
        self.assertEqual(c['rows'][3]['blocks'][1]['title'],'VIX')
        self.assertEqual(c['rows'][3]['blocks'][1]['percentile_years'],5)
        geometry=list(blocks(c))
        self.assertEqual(geometry[-2][1][2],geometry[-1][1][2])

    def test_header_dates_single_range_and_earliest(self):
        d=TODAY; prev=d-timedelta(days=1)
        b={'view':'table','metrics':['ca2','ca5']}
        self.assertEqual(header_meta(b,{'ca2':Series({d:3}),'ca5':Series({d:4})},{}),'2026-12-01')
        self.assertEqual(header_meta(b,{'ca2':Series({d:3}),'ca5':Series({prev:4})},{}),'11-30–12-01')
        self.assertEqual(header_meta(b,{'ca2':Series({}),'ca5':Series({})},{}),'NO DATA')
        b={'view':'drawdown','symbols':['VOO','QQQ']}
        ath={'VOO':{'price_time':'2026-12-01T16:00:00-05:00'},
             'QQQ':{'price_time':'2026-12-01T15:55:00-05:00'}}
        self.assertEqual(header_meta(b,{},ath),'EARLIEST 2026-12-01 15:55 ET')

    def test_ath_row_dividers_leave_column_gutter_clear(self):
        c = validate(self.config())
        ids, symbols = plan(c)
        data, ath = demo_data(TODAY, ids, symbols)
        b, (x, y, w, h) = next(iter(blocks(c)))
        self.assertEqual(b['columns'], 2)
        gap=style.ATH_COLUMN_GAP
        cw=(w-gap)//2
        ch=(h-style.HEADER_HEIGHT-style.ATH_ROW_GAP)//2
        divider_y=y+style.HEADER_HEIGHT+ch+style.ATH_ROW_GAP//2
        im = render(c, data, ath)
        self.assertEqual(im.getpixel((x + cw // 2, divider_y)), 215)
        self.assertEqual(im.getpixel((x + cw + gap//2, divider_y)), 255)
        self.assertEqual(im.getpixel((x + cw + gap + cw // 2, divider_y)), 215)
        b['row_dividers'] = False
        im = render(c, data, ath)
        self.assertEqual(im.getpixel((x + cw // 2, divider_y)), 255)

    def test_historical_percentile_coverage_ties_and_window(self):
        end=date(2026,12,1)
        start=end.replace(year=2023)
        points={start+timedelta(days=i):300
                for i in range((end-start).days+1)
                if (start+timedelta(days=i)).weekday()<5}
        self.assertEqual(Series(points).percentile(3),100)
        points[end]=200
        self.assertAlmostEqual(Series(points).percentile(3),100/len(points))
        points[start-timedelta(days=1)]=100
        self.assertAlmostEqual(Series(points).percentile(3),100/(len(points)-1))
        self.assertIsNone(Series(points).percentile(10))
        short={d:v for d,v in points.items() if d>=end-timedelta(days=365)}
        self.assertIsNone(Series(short).percentile(3))
        gap={d:v for d,v in points.items()
             if not date(2024,5,1)<=d<=date(2024,6,1)}
        self.assertIsNone(Series(gap).percentile(3))

    def test_percentile_config_and_display(self):
        c=validate(self.config())
        block=c['rows'][2]['blocks'][1]
        self.assertEqual(block['percentile_years'],3)
        self.assertEqual(block['days'],365)
        ids,symbols=plan(c)
        data,ath=demo_data(TODAY,ids,symbols)
        self.assertIsNotNone(data['hy'].percentile(3))
        with patch.object(Canvas,'text',autospec=True) as draw:
            render(c,data,ath)
            labels=[call.args[3] for call in draw.call_args_list]
            self.assertIn('3Y PERCENTILE',labels)
            self.assertIn(f"{data['hy'].percentile(3):.0f}%",labels)
            call=next(call for call in draw.call_args_list if call.args[3]=='3Y PERCENTILE')
            self.assertTrue(call.kwargs['right'])
        block['compact']=True
        with self.assertRaises(ValueError): validate(c)

    def test_hy_and_vix_percentile_use_identical_summary_style(self):
        c=validate(self.config())
        hy=c['rows'][2]['blocks'][1]
        vix=c['rows'][3]['blocks'][1]
        ids,symbols=plan(c)
        data,ath=demo_data(TODAY,ids,symbols)
        box=(0,0,843,498)
        canvas=Canvas(c)

        def calls_for(block, dataset=data):
            with patch.object(canvas,'text',wraps=canvas.text) as draw:
                canvas.chart(block,box,dataset,ath)
                return draw.call_args_list

        def summary_style(block):
            calls=calls_for(block)
            years=block['percentile_years']
            metric=block['metrics'][0]
            rank=data[metric].percentile(years)
            self.assertIsNotNone(rank)
            labels=[call.args[2] for call in calls]
            self.assertFalse(any(label.startswith('30D ') or ' PCTL ' in label
                                 for label in labels))
            label=next(call for call in calls if call.args[2]==f'{years}Y PERCENTILE')
            # The shared summary draws label and value consecutively.
            value=calls[calls.index(label)+1]
            self.assertEqual(value.args[2],f'{rank:.0f}%')
            self.assertEqual(label.args[:2],(843,0))
            self.assertEqual(value.args[:2],(843,43))
            self.assertEqual(label.args[3],34)
            self.assertEqual(value.args[3:],(65,True))
            self.assertTrue(label.kwargs['right'])
            self.assertTrue(value.kwargs['right'])
            # Compare geometry, typography and color, excluding the text itself.
            return [(call.args[:2],call.args[3:],call.kwargs)
                    for call in calls[:4]]

        self.assertEqual(summary_style(hy),summary_style(vix))
        short=Series({TODAY:20})
        calls=calls_for(vix,{'vix':short})
        label=next(call for call in calls if call.args[2]=='5Y PERCENTILE')
        self.assertEqual(calls[calls.index(label)+1].args[2],'N/A')
        compact=dict(vix,compact=True)
        compact.pop('percentile_years')
        self.assertTrue(any(call.args[2].startswith('30D ')
                            for call in calls_for(compact)))

    def test_history_requirements_follow_views_and_dependencies(self):
        c=validate(self.config())
        requirements,symbols=plan(c)
        self.assertEqual(symbols,{'VOO','QQQ','SMH','QLD'})
        for k in ('boc','ca2','ca5','fed','fed_low','fed_high','us2'):
            self.assertEqual(requirements[k],30,k)
        for k in ('us10','real10','breakeven10'):
            self.assertEqual(requirements[k],365,k)
        self.assertEqual(requirements['hy'],3*366)
        self.assertEqual(requirements['vix'],5*366)
        c['rows'][3]['blocks'][1]['percentile_years']=20
        expanded,_=plan(validate(c))
        self.assertEqual(expanded['vix'],20*366)
        self.assertEqual({k:v for k,v in expanded.items() if k!='vix'},
                         {k:v for k,v in requirements.items() if k!='vix'})

    def test_cache_preserves_long_history_across_short_refresh(self):
        from urllib.parse import parse_qs, urlparse
        def response(url):
            start=date.fromisoformat(parse_qs(urlparse(url).query)['cosd'][0])
            return 'observation_date,VIXCLS\n'+''.join(
                f'{start+timedelta(days=i)},20\n'
                for i in range((TODAY-start).days+1))
        with tempfile.TemporaryDirectory() as d, patch('scribe.sources.request',side_effect=response) as fetch:
            long=Store(TODAY,d,{'vix':1830}).series('vix')
            short=Store(TODAY,d,{'vix':365},refresh=True).series('vix')
            self.assertLess(len(short.points),len(long.points))
            self.assertEqual(Store(TODAY,d,{'vix':1830}).series('vix').points,long.points)
            self.assertEqual(fetch.call_count,2)
            fetch.side_effect=OSError('network down')
            cached=Store(TODAY,d,{'vix':1830},refresh=True).series('vix')
            self.assertEqual(cached.points,long.points)
            self.assertEqual(cached.warning,'CACHED')

    def test_cache_write_failure_keeps_fresh_data(self):
        body='observation_date,VIXCLS\n2026-12-01,20\n'
        with tempfile.TemporaryDirectory() as d, patch('scribe.sources.request',return_value=body), patch('scribe.sources.atomic_write',side_effect=OSError('read only')):
            self.assertEqual(Store(TODAY,d,{'vix':30}).series('vix').last,(TODAY,20))

    def test_missing_macro_data_renders(self):
        c=self.config(); ids,symbols=plan(c); _,ath=demo_data(TODAY,ids,symbols)
        im=render(c,{k:Series({},'UNAVAILABLE') for k in ids},ath)
        self.assertEqual(im.size,(1860,2480))

    def test_live_refuses_demo_and_stale_ath(self):
        now=datetime(2026,12,1,16,tzinfo=ZoneInfo('America/New_York'))
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'data.json'; f.write_text('{"demo":true,"cards":[]}')
            with self.assertRaises(ValueError): ath_data({'VOO'},now,f)
            f.write_text(json.dumps({'demo':False,'cards':[{'ticker':'VOO','price_time':'2026-11-01T16:00:00-05:00','change_pct':-5,'days_since_prior_ath':20}]}))
            with self.assertRaises(ValueError): ath_data({'VOO'},now,f)

    def test_ath_session_freshness_and_early_close(self):
        et=ZoneInfo('America/New_York')
        def check(now, stamp, kind='DAILY CLOSE'):
            card={'price_time':stamp,'quote_type':kind,'change_pct':-5,
                  'days_since_prior_ath':20,'breakout':False}
            return validate_cards({'VOO':card},{'VOO'},datetime.fromisoformat(now).astimezone(et))
        # Thursday Thanksgiving: Wednesday close remains current.
        check('2026-11-26T12:00:00-05:00','2026-11-25T16:00:00-05:00')
        # Friday early close is 13:00, including the legacy E1001 16:00 stamp.
        result=check('2026-11-27T13:40:00-05:00','2026-11-27T16:00:00-05:00')
        self.assertEqual(result['VOO']['price_time'],'2026-11-27T13:00:00-05:00')
        check('2026-11-29T12:00:00-05:00','2026-11-27T13:00:00-05:00')
        check('2026-11-30T09:40:00-05:00','2026-11-27T13:00:00-05:00','PRIOR CLOSE')
        with self.assertRaises(ValueError):
            check('2026-11-30T11:00:00-05:00','2026-11-27T13:00:00-05:00')
        check('2026-11-30T11:00:00-05:00','2026-11-30T10:45:00-05:00','5M BAR')
        with self.assertRaises(ValueError):
            check('2026-11-30T12:00:00-05:00','2026-11-30T10:45:00-05:00','5M BAR')
        with self.assertRaises(ValueError):
            check('2026-11-30T15:00:00-05:00','2026-11-30T16:00:00-05:00')
        check('2026-11-30T17:00:00-05:00','2026-11-30T15:55:00-05:00','5M BAR')
        with self.assertRaises(ValueError):
            check('2026-11-30T17:00:00-05:00','2026-11-30T14:00:00-05:00','5M BAR')

    def test_breadth_csv_is_optional_and_validated(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(Store(TODAY,d,{'breadth_sp500':30}).series('breadth_sp500').warning,'CSV REQUIRED')
            p=Path(d)/'breadth_sp500.csv'; p.write_text('date,value\n2026-12-01,62\n')
            self.assertEqual(Store(TODAY,d,{'breadth_sp500':30},csv_dir=d).series('breadth_sp500').last[1],62)
            p.write_text('date,value\n2026-12-01,120\n')
            self.assertEqual(Store(TODAY,d,{'breadth_sp500':30},csv_dir=d).series('breadth_sp500').warning,'CSV ERROR')

if __name__=='__main__': unittest.main()
