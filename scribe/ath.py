"""Reuse E1001 quotes with session-aware validation for the Kindle."""
import json
import math
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
OPENING_GRACE = timedelta(minutes=50)
INTRADAY_MAX_AGE = timedelta(minutes=60)
CLOSE_GRACE = timedelta(minutes=30)
CLOSING_BAR_TOLERANCE = timedelta(minutes=15)


def validate_cards(cards, symbols, now):
    """Reject stale/future/provisional quotes without changing the ATH calculation."""
    import pandas as pd
    import exchange_calendars as xcals
    from build import exchange_session

    if now.tzinfo is None:
        raise ValueError('ATH validation requires an aware timestamp')
    now = now.astimezone(ET)
    if not symbols <= cards.keys():
        raise ValueError('ATH data missing configured symbols')
    cal = xcals.get_calendar('XNYS')
    session = exchange_session(now)
    active = bool(session and session[0] <= now <= session[1] + CLOSE_GRACE)
    # Most recent fully closed session, excluding the current unfinished one.
    last_day = now.date()
    if session and now < session[1] + timedelta(minutes=20):
        last_day -= timedelta(days=1)
    last_session = cal.date_to_session(pd.Timestamp(last_day), direction='previous')
    last_close = cal.session_close(last_session).to_pydatetime().astimezone(ET)

    result = {}
    for k in symbols:
        card = dict(cards[k])
        try:
            dt = datetime.fromisoformat(card['price_time'])
            kind = card['quote_type']
            value, days = card['change_pct'], card['days_since_prior_ath']
            if (dt.tzinfo is None or kind not in ('5M BAR', 'DAILY CLOSE', 'PRIOR CLOSE')
                    or not math.isfinite(value) or type(days) is not int or days < 0
                    or type(card['breakout']) is not bool):
                raise ValueError('invalid ATH values')
            dt = dt.astimezone(ET)
            window = exchange_session(dt)
            if window is None:
                raise ValueError('quote date is not a trading session')
            opened, closed = window
            if kind in ('DAILY CLOSE', 'PRIOR CLOSE'):
                # E1001's existing builder stamps daily closes at 16:00 even
                # on early-close days. Correct that known convention locally.
                if dt.time() == time(16) and closed.time() < time(16):
                    dt = closed
                if dt != closed:
                    raise ValueError('invalid closing quote time')
            elif not opened <= dt < closed:
                raise ValueError('bar outside regular session')
            if dt > now:
                raise ValueError('future quote')

            if active:
                today_bar = (kind == '5M BAR' and dt.date() == now.date()
                             and now - dt <= INTRADAY_MAX_AGE)
                today_close = (kind == 'DAILY CLOSE' and dt == session[1]
                               and now >= session[1] + timedelta(minutes=20))
                opening_prior = (now < session[0] + OPENING_GRACE
                                 and dt == last_close
                                 and kind in ('DAILY CLOSE', 'PRIOR CLOSE'))
                if not (today_bar or today_close or opening_prior):
                    raise ValueError('stale quote during trading session')
            else:
                completed_close = (kind in ('DAILY CLOSE', 'PRIOR CLOSE')
                                   and dt == last_close)
                closing_bar = (kind == '5M BAR' and dt.date() == last_close.date()
                               and timedelta(0) < last_close - dt <= CLOSING_BAR_TOLERANCE)
                if not (completed_close or closing_bar):
                    raise ValueError('quote is not from the latest completed session')
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'{k}: {exc}') from exc
        card['price_time'] = dt.isoformat()
        result[k] = card
    return result


def ath_data(symbols, now, file=None):
    if not symbols:
        return {}
    if file:
        payload = json.loads(Path(file).read_text())
        if payload.get('demo') is not False:
            raise ValueError('Live render refuses demo ATH JSON')
        cards = {}
        for card in payload['cards']:
            ticker = card['ticker']
            if ticker in symbols:
                if ticker in cards:
                    raise ValueError(f'{ticker}: duplicate ATH card')
                cards[ticker] = card
    else:
        from build import get_data, SYMBOLS
        cards = {}
        for ticker, label in SYMBOLS:
            if ticker not in symbols:
                continue
            c = get_data(ticker, label, now)
            cards[ticker] = {
                'change_pct': c.change,
                'days_since_prior_ath': c.days,
                'breakout': c.is_breakout,
                'price_time': c.price_time.isoformat(),
                'quote_type': c.kind,
            }
    return validate_cards(cards, symbols, now)
