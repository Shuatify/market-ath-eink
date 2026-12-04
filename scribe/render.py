"""Reusable Pillow views. All geometry is in native Scribe pixels."""
from datetime import datetime, timedelta
from math import ceil
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont
from .layout import blocks, validate
from .metrics import ATH_LABELS, CATALOG, format_value, format_change
from . import style


class Canvas:
    def __init__(self, config):
        self.config = config
        self.theme = config['theme']
        self.image = Image.new('L', (config['screen']['width'], config['screen']['height']), style.BACKGROUND)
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

    def text(self, x, y, text, size, bold=False, gray=style.INK, width=None, right=False, min_size=27):
        font = self.font(size, bold)
        if width is not None:
            while self.d.textlength(text, font=font) > width and size > min_size:
                size -= 1
                font = self.font(size, bold)
            if self.d.textlength(text, font=font) > width:
                raise ValueError(f'Text does not fit: {text!r}; widen block or shorten label')
        self.d.text((x, y), text, font=font, fill=gray, anchor='rt' if right else 'lt')

    def line(self, x1, y1, x2, y2, gray=style.RULE, width=3):
        self.d.line((x1, y1, x2, y2), fill=gray, width=width)

    def header(self, box, title, meta=''):
        x,y,w,h = box
        self.line(x,y,x+w,y,style.INK,4)
        meta_size = self.theme['meta_size']
        meta_width = self.d.textlength(meta, font=self.font(meta_size)) if meta else 0
        # Reserve a separate right-aligned date area; never overlap the title.
        if meta:
            while meta_width > w * .47 and meta_size > 27:
                meta_size -= 1
                meta_width = self.d.textlength(meta, font=self.font(meta_size))
            self.text(x+w,y+19,meta,meta_size,gray=style.MUTED_INK,width=w*.48,right=True)
        self.text(x,y+16,title,self.theme['title_size'],True,
                  width=w-meta_width-24 if meta else w)
        return x,y+style.HEADER_HEIGHT,w,h-style.HEADER_HEIGHT

    def label(self, b, k, spec, series):
        label = b.get('labels', {}).get(k, spec.label)
        return label + (style.status_suffix(series) if series.points else '')

    def metric(self, k, data):
        series = data[k]
        return series, series.last[1], CATALOG[k]

    def drawdown(self, b, box, data, ath):
        x,y,w,h=box
        cols=b.get('columns',2); ids=b['symbols']; rows=ceil(len(ids)/cols)
        gap=style.ATH_COLUMN_GAP; row_gap=style.ATH_ROW_GAP
        cw=(w-gap*(cols-1))//cols; ch=(h-row_gap*(rows-1))//rows
        if ch < 180: raise ValueError('Drawdown row too short')
        view_style=b.get('style','bar')
        for i,k in enumerate(ids):
            xx=x+(i%cols)*(cw+gap); yy=y+(i//cols)*(ch+row_gap)
            c=ath.get(k)
            self.text(xx,yy,ATH_LABELS[k],self.theme['label_size'],True,width=cw)
            if not c:
                self.text(xx,yy+60,'N/A',100,True,width=cw); continue
            value=c['change_pct']; days=c['days_since_prior_ath']
            pct=f'{value:+.1f}%' if value>0 else f'{value:.1f}%'
            if view_style == 'split':
                # Two useful, independently aligned values instead of a decorative bar.
                left_width=int(cw*.55)
                right_width=cw-left_width-20
                self.text(xx,yy+55,pct,min(119,ch-100),True,width=left_width)
                self.text(xx+cw,yy+63,f'{days}d',min(91,ch-105),True,
                          width=right_width,right=True)
                self.text(xx+cw,yy+ch-45,'SINCE PRIOR ATH' if c['breakout'] else 'SINCE ATH',
                          30,gray=style.MUTED_INK,width=right_width,right=True)
                self.text(xx,yy+ch-45,c['quote_type'],29,gray=style.MUTED_INK,width=left_width)
                continue
            self.text(xx,yy+53,pct,min(119,ch-100),True,width=cw)
            label=f'{days}d since prior ATH' if c['breakout'] else f'{days}d since ATH'
            self.text(xx,yy+ch-64,label,self.theme['meta_size'],width=cw)
            self.text(xx,yy+ch-30,c['quote_type'],29,gray=style.MUTED_INK,width=cw)
            if view_style=='bar':
                bar_y=yy+ch-85
                self.d.rectangle((xx,bar_y,xx+cw,bar_y+9),fill=style.TRACK)
                fill=int(cw*min(1,max(0,-value/b.get('bar_max',50))))
                if fill: self.d.rectangle((xx,bar_y,xx+fill,bar_y+9),fill=style.TRACK_FILL)

        # Keep the central gutter white; draw only between occupied cards.
        if b.get('row_dividers', True):
            for row in range(1, rows):
                divider_y = y + row * (ch + row_gap) - row_gap // 2
                for col in range(cols):
                    if row * cols + col >= len(ids):
                        continue
                    xx = x + col * (cw + gap)
                    self.line(xx, divider_y, xx + cw - 1, divider_y, gray=style.DIVIDER, width=2)

    def table(self,b,box,data,ath):
        x,y,w,h=box; ids=b['metrics']; step=h//len(ids)
        if step<77: raise ValueError('Table row too short')
        for i,k in enumerate(ids):
            s,v,spec=self.metric(k,data); row_y=y+i*step
            yy=row_y+max(0,(step-self.theme['value_size']-10)//2)
            self.text(x,yy+10,self.label(b,k,spec,s),self.theme['label_size'],width=w*.43)
            self.text(x+w*.72,yy,format_value(v,spec.unit),self.theme['value_size'],True,width=w*.28,right=True)
            change=format_change(s,spec,self.config['change_days'])
            self.text(x+w,yy+12,change,self.theme['meta_size'],gray=style.CHANGE_INK,width=w*.26,right=True)
            if i<len(ids)-1: self.line(x,row_y+step-3,x+w,row_y+step-3,style.DIVIDER,2)

    def number(self,b,box,data,ath):
        x,y,w,h=box; step=h//len(b['metrics'])
        if step<155: raise ValueError('Number block too short')
        for i,k in enumerate(b['metrics']):
            s,v,spec=self.metric(k,data); yy=y+i*step
            self.text(x,yy,self.label(b,k,spec,s),self.theme['title_size'],width=w)
            self.text(x,yy+54,format_value(v,spec.unit),min(128,step-100),True,width=w)
            self.text(x,yy+step-68,f"{self.config['change_days']}D {format_change(s,spec,self.config['change_days'])}",self.theme['meta_size'],width=w)

    def bar(self,b,box,data,ath):
        x,y,w,h=box; step=h//len(b['metrics'])
        if step<120: raise ValueError('Bar block too short')
        for i,k in enumerate(b['metrics']):
            s,v,spec=self.metric(k,data); yy=y+i*step
            self.text(x,yy,self.label(b,k,spec,s),self.theme['title_size'],width=w*.68)
            self.text(x+w,yy,format_value(v,spec.unit),55,True,width=w*.31,right=True)
            by=yy+65; self.d.rectangle((x,by,x+w,by+15),fill=style.TRACK)
            if v is not None:
                self.d.rectangle((x,by,x+int(w*max(0,min(1,v/b.get('max',100)))),by+15),fill=style.TRACK_FILL)

    def chart(self, b, box, data, ath):
        compact = b.get('compact', False)
        self._chart_summary(b, box, data, compact)
        self._chart_plot(b, box, data, compact)

    def _chart_summary(self, b, box, data, compact):
        x,y,w,h=box
        ids=b['metrics']; summary=b.get('summary',[])
        years=b.get('percentile_years')
        cell=w//(len(ids)+len(summary)+int(years is not None))
        if compact:
            s,v,spec=self.metric(ids[0],data)
            self.text(x,y,format_value(v,spec.unit),87,True,width=w*.55)
            change=format_change(s,spec,self.config['change_days'])
            self.text(x+w,y+25,f"{self.config['change_days']}D {change}{style.status_suffix(s)}",
                      self.theme['meta_size'],gray=style.CHANGE_INK,width=w*.42,right=True)
            return

        for i,k in enumerate(ids+summary):
            s,v,spec=self.metric(k,data)
            xx=x+i*cell
            self._summary_value(xx,y,self.label(b,k,spec,s),
                                format_value(v,spec.unit),cell)
            if i<len(ids):
                if i==0:
                    self.line(xx,y+124,xx+65,y+124,style.SERIES_INK[0],6)
                else:
                    for j in range(0,65,23):
                        self.line(xx+j,y+124,xx+j+12,y+124,style.SECONDARY_LEGEND,5)
        if years is not None:
            rank=data[ids[0]].percentile(years)
            self._summary_value(x+w,y,f'{years}Y PERCENTILE',
                                'N/A' if rank is None else f'{rank:.0f}%',cell,right=True)

    def _summary_value(self, x, y, label, value, cell, right=False):
        self.text(x,y,label,self.theme['meta_size'],width=cell-10,right=right)
        self.text(x,y+43,value,self.theme['value_size'],True,width=cell-10,right=right)

    def _chart_plot(self, b, box, data, compact):
        x,y,w,h=box
        ids=b['metrics']; unit=CATALOG[ids[0]].unit
        all_dates=[d for k in ids for d in data[k].points]
        if not all_dates:
            self.text(x,y+(115 if compact else 155),'NO OBSERVATIONS',40,True,width=w); return
        end=max(all_dates); start=end-timedelta(days=b.get('days',365))
        histories=[[(d,v) for d,v in sorted(data[k].points.items()) if start<=d<=end] for k in ids]
        values=[v for series in histories for _,v in series]
        if not values: return
        lo,hi=min(values),max(values); span=max(hi-lo,1 if unit=='bp' else .25)
        lo-=span*.12; hi+=span*.12
        left=x+style.CHART_LEFT; right=x+w-style.CHART_RIGHT
        top=y+(style.COMPACT_CHART_TOP if compact else style.CHART_TOP)
        bottom=y+h-style.CHART_BOTTOM
        if bottom-top<style.MIN_PLOT_HEIGHT or right-left<style.MIN_PLOT_WIDTH: raise ValueError('Chart plot too small')
        def point(d,v): return (left+(d-start).days/(end-start).days*(right-left),bottom-(v-lo)/(hi-lo)*(bottom-top))
        for j in range(4):
            v=lo+(hi-lo)*j/3; yy=point(start,v)[1]
            self.line(left,yy,right,yy,style.GRID,2)
            self.text(left-9,yy-12,format_value(v,unit),28,gray=style.MUTED_INK,width=96,right=True,min_size=22)
        if b.get('shade_between') and len(histories)==2:
            a,c=map(dict,histories); common=sorted(a.keys()&c.keys())
            # Fill between matched observations only; avoid bridging long missing spans.
            for d1,d2 in zip(common,common[1:]):
                if (d2-d1).days<=7:
                    self.d.polygon([point(d1,a[d1]),point(d2,a[d2]),point(d2,c[d2]),point(d1,c[d1])],fill=style.CHART_SHADE)
        for i,series in enumerate(histories):
            for j,((d1,v1),(d2,v2)) in enumerate(zip(series,series[1:])):
                if (d2-d1).days>14: continue
                if i==0 or j%3!=2: self.d.line((point(d1,v1),point(d2,v2)),fill=style.SERIES_INK[i],width=6 if i==0 else 5)
            if series:
                xx,yy=point(*series[-1]); self.d.ellipse((xx-6,yy-6,xx+6,yy+6),fill=style.SERIES_INK[i])
        for j in range(3):
            d=start+timedelta(days=(end-start).days*j//2)
            xx=left+(right-left)*j/2
            label=d.strftime('%b %y'); tw=self.d.textlength(label,font=self.font(29))
            self.text(max(left,min(right-tw,xx-tw/2)),bottom+17,label,29,gray=style.MUTED_INK)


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
