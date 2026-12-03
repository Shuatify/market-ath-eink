"""Reusable Pillow views. All geometry is in native Scribe pixels."""
from datetime import datetime, timedelta
from math import ceil, floor
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont
from .layout import blocks, validate
from .metrics import ATH_LABELS, CATALOG, format_value, format_change


class Canvas:
    def __init__(self, config):
        self.config = config
        self.theme = config['theme']
        self.image = Image.new('L', (1860, 2480), 255)
        self.d = ImageDraw.Draw(self.image)
        self.fonts = {}

    def font(self, size, bold=False):
        key = (int(size), bold)
        if key not in self.fonts:
            custom = self.theme['bold_font' if bold else 'regular_font']
            suffix = '-Bold' if bold else ''
            candidates = [custom] if custom else [f'DejaVuSans{suffix}.ttf', f'/usr/share/fonts/truetype/dejavu/DejaVuSans{suffix}.ttf', '/System/Library/Fonts/Supplemental/Arial Bold.ttf' if bold else '/System/Library/Fonts/Supplemental/Arial.ttf']
            for path in candidates:
                try:
                    self.fonts[key] = ImageFont.truetype(path, key[0])
                    break
                except OSError:
                    continue
            else:
                raise RuntimeError('Install DejaVu Sans or configure theme font paths')
        return self.fonts[key]

    def text(self, x, y, text, size, bold=False, gray=17, width=None, right=False, min_size=27):
        font = self.font(size, bold)
        if width is not None:
            while self.d.textlength(text, font=font) > width and size > min_size:
                size -= 1
                font = self.font(size, bold)
            if self.d.textlength(text, font=font) > width:
                raise ValueError(f'Text does not fit: {text!r}; widen block or shorten label')
        self.d.text((x, y), text, font=font, fill=gray, anchor='rt' if right else 'lt')

    def line(self, x1, y1, x2, y2, gray=190, width=3):
        self.d.line((x1, y1, x2, y2), fill=gray, width=width)

    def header(self, box, title, meta=''):
        x,y,w,h = box
        self.line(x,y,x+w,y,17,4)
        meta_size = self.theme['meta_size']
        meta_width = self.d.textlength(meta, font=self.font(meta_size)) if meta else 0
        # Reserve a separate right-aligned date area; never overlap the title.
        if meta:
            while meta_width > w * .47 and meta_size > 27:
                meta_size -= 1
                meta_width = self.d.textlength(meta, font=self.font(meta_size))
            self.text(x+w,y+19,meta,meta_size,gray=70,width=w*.48,right=True)
        self.text(x,y+16,title,self.theme['title_size'],True,
                  width=w-meta_width-24 if meta else w)
        return x,y+79,w,h-79

    def label(self, b, k, spec, series):
        label = b.get('labels', {}).get(k, spec.label)
        if series.points and series.warning:
            label += ' [C]' if 'CACHED' in series.warning else ' [S]'
        return label

    def metric(self, k, data):
        s = data[k]
        d, v = s.last
        return s, d, v, CATALOG[k]

    def stamp(self, s, d):
        if not d:
            return s.warning or 'NO DATA'
        # Compact status fits chart summaries; full reason is logged by providers.
        status = 'CACHED' if 'CACHED' in s.warning else ('STALE' if s.warning else '')
        return d.isoformat()[5:] + (' / ' + status if status else '')

    def drawdown(self, b, box, data, ath):
        x,y,w,h=box
        cols=b.get('columns',2); ids=b['symbols']; rows=ceil(len(ids)/cols)
        gap=42; cw=(w-gap*(cols-1))//cols; ch=(h-20*(rows-1))//rows
        if ch < 180: raise ValueError('Drawdown row too short')
        for i,k in enumerate(ids):
            xx=x+(i%cols)*(cw+gap); yy=y+(i//cols)*(ch+20)
            c=ath.get(k)
            self.text(xx,yy,ATH_LABELS[k],42,True,width=cw)
            if not c:
                self.text(xx,yy+60,'N/A',100,True,width=cw); continue
            value=c['change_pct']; days=c['days_since_prior_ath']
            pct=f'{value:+.1f}%' if value>0 else f'{value:.1f}%'
            style=b.get('style','bar')
            if style == 'split':
                # Two useful, independently aligned values instead of a decorative bar.
                left_width=int(cw*.55)
                right_width=cw-left_width-20
                self.text(xx,yy+55,pct,min(119,ch-100),True,width=left_width)
                self.text(xx+cw,yy+63,f'{days}d',min(91,ch-105),True,
                          width=right_width,right=True)
                self.text(xx+cw,yy+ch-45,'SINCE PRIOR ATH' if c['breakout'] else 'SINCE ATH',
                          30,gray=70,width=right_width,right=True)
                self.text(xx,yy+ch-45,c['quote_type'],29,gray=70,width=left_width)
                continue
            self.text(xx,yy+53,pct,min(119,ch-100),True,width=cw)
            label=f'{days}d since prior ATH' if c['breakout'] else f'{days}d since ATH'
            self.text(xx,yy+ch-64,label,34,width=cw)
            self.text(xx,yy+ch-30,c['quote_type'],29,gray=70,width=cw)
            if style=='bar':
                bar_y=yy+ch-85
                self.d.rectangle((xx,bar_y,xx+cw,bar_y+9),fill=220)
                fill=int(cw*min(1,max(0,-value/b.get('bar_max',50))))
                if fill: self.d.rectangle((xx,bar_y,xx+fill,bar_y+9),fill=30)

        # Keep the central gutter white; draw only between occupied cards.
        if b.get('row_dividers', True):
            for row in range(1, rows):
                divider_y = y + row * (ch + 20) - 10
                for col in range(cols):
                    if row * cols + col >= len(ids):
                        continue
                    xx = x + col * (cw + gap)
                    self.line(xx, divider_y, xx + cw - 1, divider_y, gray=215, width=2)

    def table(self,b,box,data,ath):
        x,y,w,h=box; ids=b['metrics']; step=h//len(ids)
        if step<77: raise ValueError('Table row too short')
        for i,k in enumerate(ids):
            s,d,v,spec=self.metric(k,data); row_y=y+i*step
            yy=row_y+max(0,(step-self.theme['value_size']-10)//2)
            self.text(x,yy+10,self.label(b,k,spec,s),self.theme['label_size'],width=w*.43)
            self.text(x+w*.72,yy,format_value(v,spec.unit),self.theme['value_size'],True,width=w*.28,right=True)
            change=format_change(s,spec,self.config['change_days'])
            self.text(x+w,yy+12,change,34,gray=60,width=w*.26,right=True)
            if i<len(ids)-1: self.line(x,row_y+step-3,x+w,row_y+step-3,215,2)

    def number(self,b,box,data,ath):
        x,y,w,h=box; step=h//len(b['metrics'])
        if step<155: raise ValueError('Number block too short')
        for i,k in enumerate(b['metrics']):
            s,d,v,spec=self.metric(k,data); yy=y+i*step
            self.text(x,yy,self.label(b,k,spec,s),39,width=w)
            self.text(x,yy+54,format_value(v,spec.unit),min(128,step-100),True,width=w)
            self.text(x,yy+step-68,f"{self.config['change_days']}D {format_change(s,spec,self.config['change_days'])}",34,width=w)

    def bar(self,b,box,data,ath):
        x,y,w,h=box; step=h//len(b['metrics'])
        if step<120: raise ValueError('Bar block too short')
        for i,k in enumerate(b['metrics']):
            s,d,v,spec=self.metric(k,data); yy=y+i*step
            self.text(x,yy,self.label(b,k,spec,s),39,width=w*.68)
            self.text(x+w,yy,format_value(v,spec.unit),55,True,width=w*.31,right=True)
            by=yy+65; self.d.rectangle((x,by,x+w,by+15),fill=220)
            if v is not None:
                self.d.rectangle((x,by,x+int(w*max(0,min(1,v/b.get('max',100)))),by+15),fill=30)

    def chart(self,b,box,data,ath):
        x,y,w,h=box; ids=b['metrics']; summary=b.get('summary',[]); unit=CATALOG[ids[0]].unit
        percentile_years=b.get('percentile_years')
        n=len(ids)+len(summary)+int(percentile_years is not None); cell=w//n
        compact=b.get('compact',False)
        if compact:
            k=ids[0]
            s,d,v,spec=self.metric(k,data)
            self.text(x,y,format_value(v,spec.unit),87,True,width=w*.55)
            status=' [C]' if 'CACHED' in s.warning else (' [S]' if s.warning and s.points else '')
            if percentile_years is not None:
                rank=s.percentile(percentile_years)
                rank_text='N/A' if rank is None else f'{rank:.0f}%'
                annotation=f'{percentile_years}Y PCTL {rank_text}'
            else:
                change=format_change(s,spec,self.config['change_days'])
                annotation=f"{self.config['change_days']}D {change}"
            self.text(x+w,y+25,annotation+status,
                      34,gray=60,width=w*.42,right=True)
        else:
            for i,k in enumerate(ids+summary):
                s,d,v,spec=self.metric(k,data); xx=x+i*cell
                self.text(xx,y,self.label(b,k,spec,s),34,width=cell-10)
                self.text(xx,y+43,format_value(v,spec.unit),65,True,width=cell-10)
                if i<len(ids):
                    if i==0: self.line(xx,y+124,xx+65,y+124,20,6)
                    else:
                        for j in range(0,65,23): self.line(xx+j,y+124,xx+j+12,y+124,90,5)
        if percentile_years is not None and not compact:
            rank=data[ids[0]].percentile(percentile_years)
            self.text(x+w,y,f'{percentile_years}Y PERCENTILE',34,
                      width=cell-10,right=True)
            self.text(x+w,y+43,'N/A' if rank is None else f'{rank:.0f}%',
                      65,True,width=cell-10,right=True)
        all_dates=[d for k in ids for d in data[k].points]
        if not all_dates:
            self.text(x,y+(115 if compact else 155),'NO OBSERVATIONS',40,True,width=w); return
        end=max(all_dates); start=end-timedelta(days=b.get('days',365))
        histories=[[(d,v) for d,v in sorted(data[k].points.items()) if start<=d<=end] for k in ids]
        values=[v for series in histories for _,v in series]
        if not values: return
        lo,hi=min(values),max(values); span=max(hi-lo,1 if unit=='bp' else .25)
        lo-=span*.12; hi+=span*.12
        left=x+106; right=x+w-10; top=y+(118 if compact else 154); bottom=y+h-62
        if bottom-top<120 or right-left<160: raise ValueError('Chart plot too small')
        def point(d,v): return (left+(d-start).days/(end-start).days*(right-left),bottom-(v-lo)/(hi-lo)*(bottom-top))
        for j in range(4):
            v=lo+(hi-lo)*j/3; yy=point(start,v)[1]
            self.line(left,yy,right,yy,210,2)
            self.text(left-9,yy-12,format_value(v,unit),28,gray=70,width=96,right=True,min_size=22)
        if b.get('shade_between') and len(histories)==2:
            a,c=map(dict,histories); common=sorted(a.keys()&c.keys())
            # Fill between matched observations only; avoid bridging long missing spans.
            for d1,d2 in zip(common,common[1:]):
                if (d2-d1).days<=7:
                    self.d.polygon([point(d1,a[d1]),point(d2,a[d2]),point(d2,c[d2]),point(d1,c[d1])],fill=231)
        for i,series in enumerate(histories):
            for j,((d1,v1),(d2,v2)) in enumerate(zip(series,series[1:])):
                if (d2-d1).days>14: continue
                if i==0 or j%3!=2: self.d.line((point(d1,v1),point(d2,v2)),fill=20 if i==0 else 100,width=6 if i==0 else 5)
            if series:
                xx,yy=point(*series[-1]); self.d.ellipse((xx-6,yy-6,xx+6,yy+6),fill=20 if i==0 else 100)
        for j in range(3):
            d=start+timedelta(days=(end-start).days*j//2)
            xx=left+(right-left)*j/2
            label=d.strftime('%b %y'); tw=self.d.textlength(label,font=self.font(29))
            self.text(max(left,min(right-tw,xx-tw/2)),bottom+17,label,29,gray=70)


def header_meta(b, data, ath):
    """Show observation dates once per block; mixed dates are explicitly a range."""
    if b['view'] == 'drawdown':
        stamps = [datetime.fromisoformat(ath[k]['price_time']).astimezone(
            ZoneInfo('America/New_York')) for k in b['symbols'] if k in ath]
        if not stamps:
            return 'NO DATA'
        prefix = 'EARLIEST ' if len(set(stamps)) > 1 else ''
        return prefix + min(stamps).strftime('%Y-%m-%d %H:%M ET')
    ids = b['metrics'] + b.get('summary', [])
    dates = sorted({data[k].last[0] for k in ids if data[k].last[0] is not None})
    if not dates:
        return 'NO DATA'
    if len(dates) == 1:
        return dates[0].strftime('%Y-%m-%d')
    if dates[0].year != dates[-1].year:
        return f'{dates[0]:%y-%m-%d}–{dates[-1]:%y-%m-%d}'
    return f'{dates[0]:%m-%d}–{dates[-1]:%m-%d}'


def render(config, data, ath, demo=False):
    validate(config); c=Canvas(config)
    for b,box in blocks(config):
        title=b['title']
        if b['view']=='table': title+=f" / {config['change_days']}D Δ"
        if demo and b['view']=='drawdown': title+=' / DEMO'
        getattr(c,b['view'])(b,c.header(box,title,header_meta(b,data,ath)),data,ath)
    if demo:
        # Dedicated mark even for layouts without an ATH block.
        c.text(1794,20,'DEMO / SYNTHETIC DATA',30,True,right=True,width=1100)
    return c.image
