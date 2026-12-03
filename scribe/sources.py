"""Provider adapters, disk cache and dependency resolution; no rendering here."""
import csv
import io
import json
import logging
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .metrics import CATALOG, Series, clean, combine
from .planning import HISTORY_BUFFER_DAYS

LOG = logging.getLogger(__name__)


def atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def request(url):
    with urlopen(Request(url, headers={'User-Agent': 'Personal-Scribe-Dashboard/1.0'}), timeout=20) as response:
        return response.read().decode('utf-8-sig')


def parse_fred(body, key):
    reader = csv.DictReader(io.StringIO(body))
    if not reader.fieldnames or key not in reader.fieldnames:
        raise ValueError(f'FRED missing column {key}')
    field = reader.fieldnames[0]
    if field.lower() not in ('date', 'observation_date'):
        raise ValueError('FRED missing date column')
    return clean((r.get(field), r.get(key)) for r in reader)


def parse_boc(body, key):
    rows = json.loads(body)['observations']
    return clean((row['d'], row.get(key, {}).get('v')) for row in rows)


class Store:
    def __init__(self, today, cache, requirements, ttl_hours=6, csv_dir=None, refresh=False):
        self.today = today
        self.cache = Path(cache)
        self.requirements = requirements
        self.ttl = timedelta(hours=ttl_hours)
        self.csv_dir = Path(csv_dir) if csv_dir else None
        self.refresh = refresh
        self.memo = {}
        self.now = datetime.now(timezone.utc)

    def series(self, metric):
        if metric in self.memo:
            return self.memo[metric]
        spec = CATALOG[metric]
        start = self.today - timedelta(days=self.requirements[metric] + HISTORY_BUFFER_DAYS)
        if spec.provider == 'derived':
            series = combine(spec, *(self.series(k) for k in spec.inputs))
        else:
            series = self._load(spec, start)
        points = {d: v for d, v in series.points.items() if start <= d <= self.today}
        warning = series.warning
        if not points:
            warning = warning or 'NO DATA'
        elif (self.today - max(points)).days > spec.max_age_days:
            warning = warning or 'STALE'
        self.memo[metric] = Series(points, warning)
        return self.memo[metric]

    def _load(self, spec, start):
        if spec.provider == 'csv':
            if self.csv_dir is None:
                return Series({}, 'CSV REQUIRED')
            try:
                with (self.csv_dir / (spec.key + '.csv')).open() as f:
                    points = clean((r['date'], r['value']) for r in csv.DictReader(f))
                if any(not 0 <= v <= 100 for v in points.values()):
                    raise ValueError('breadth must be between 0 and 100')
                return Series(points)
            except (OSError, ValueError, KeyError) as e:
                LOG.warning('%s: %s', spec.key, e)
                return Series({}, 'CSV ERROR')
        path = self.cache / f'{spec.provider}-{spec.key}.json'
        cached, cached_start, cached_end = {}, None, None
        try:
            payload = json.loads(path.read_text())
            cached = clean(payload['points'].items())
            fetched = datetime.fromisoformat(payload['fetched'])
            cached_start = date.fromisoformat(payload['start'])
            # Legacy cache records lacked the request end; force one refresh.
            cached_end = date.fromisoformat(payload['end']) if 'end' in payload else None
            if (cached and not self.refresh and timedelta(0) <= self.now - fetched < self.ttl
                    and cached_end is not None and cached_start <= start
                    and cached_end >= self.today):
                return self._scaled(spec, cached)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        try:
            if spec.provider == 'fred':
                url = 'https://fred.stlouisfed.org/graph/fredgraph.csv?' + urlencode({'id': spec.key, 'cosd': start.isoformat(), 'coed': self.today.isoformat()})
                points = parse_fred(request(url), spec.key)
            elif spec.provider == 'boc':
                url = f'https://www.bankofcanada.ca/valet/observations/{spec.key}/json?' + urlencode({'start_date': start.isoformat(), 'end_date': self.today.isoformat()})
                points = parse_boc(request(url), spec.key)
            else:
                raise ValueError(f'Unknown provider {spec.provider}')
            points = {d: v for d, v in points.items() if start <= d <= self.today}
            if not points:
                raise ValueError('empty observations')
            previous = [d for d in cached if start <= d <= self.today]
            if previous and max(points) < max(previous):
                raise ValueError('provider response older than cached observations')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            LOG.warning('%s: %s', spec.key, e)
            return self._scaled(spec, cached, 'CACHED' if cached else 'UNAVAILABLE')

        # Replace the requested interval (including provider revisions/deletions),
        # preserve older observations when another profile asks for less history.
        merged = {d: v for d, v in cached.items() if d < start}
        merged.update(points)
        coverage_start = start
        if (cached_start is not None and cached_end is not None
                and cached_end >= start - timedelta(days=1)):
            coverage_start = min(start, cached_start)
        try:
            atomic_write(path, json.dumps({
                'fetched': self.now.isoformat(),
                'start': coverage_start.isoformat(),
                'end': self.today.isoformat(),
                'points': {d.isoformat(): v for d, v in merged.items()},
            }).encode())
        except OSError as e:
            # A cache write failure must not discard successfully fetched data.
            LOG.warning('%s: cache write failed: %s', spec.key, e)
        return self._scaled(spec, merged)

    @staticmethod
    def _scaled(spec, points, warning=''):
        return Series({d: v * spec.scale for d, v in points.items()}, warning)
