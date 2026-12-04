"""Stage a validated Kindle PNG without blocking the E1001 publisher."""
import argparse
import io
import logging
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from PIL import Image
from .sources import atomic_write

ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger(__name__)
MAX_PNG_BYTES = 8 * 1024 * 1024


def validate_png(content):
    if not 0 < len(content) <= MAX_PNG_BYTES:
        raise ValueError('invalid PNG byte length')
    with Image.open(io.BytesIO(content)) as image:
        if (image.format, image.size, image.mode) != ('PNG', (1860, 2480), 'L'):
            raise ValueError('expected native 1860 x 2480 grayscale PNG')
        image.verify()
    with Image.open(io.BytesIO(content)) as image:
        image.load()
    return content


def fetch_previous(base_url):
    if not base_url.startswith('https://'):
        raise ValueError('Pages base URL must use HTTPS')
    req = Request(base_url.rstrip('/') + '/scribe/dashboard.png',
                  headers={'Cache-Control': 'no-cache',
                           'User-Agent': 'Personal-Scribe-Dashboard/1.0'})
    with urlopen(req, timeout=20) as response:
        return validate_png(response.read(MAX_PNG_BYTES + 1))


def stage(site, state, base_url, build=None):
    """Return fresh, cached, published or unavailable. Never stage invalid bytes."""
    site, state = Path(site).resolve(), Path(state).resolve()
    target = site / 'scribe' / 'dashboard.png'
    backup = state / 'last-good.png'
    content, source = None, 'unavailable'
    try:
        with TemporaryDirectory() as tmp:
            candidate = Path(tmp) / 'dashboard.png'
            if build is None:
                subprocess.run(
                    [sys.executable, '-m', 'scribe', '--ath-json',
                     str(site / 'data.json'), '--output', str(candidate),
                     '--cache', str(state / 'cache')],
                    cwd=ROOT, check=True, timeout=240)
            else:
                build(candidate)
            content = validate_png(candidate.read_bytes())
            source = 'fresh'
    except Exception as exc:
        LOG.warning('Kindle render failed: %s', exc)
    if content is None:
        try:
            content = validate_png(backup.read_bytes())
            source = 'cached'
        except Exception as exc:
            LOG.warning('Last-good cache unavailable: %s', exc)
    if content is None and base_url:
        try:
            content = validate_png(fetch_previous(base_url))
            source = 'published'
        except Exception as exc:
            LOG.warning('Previous Pages PNG unavailable: %s', exc)
    if content is None:
        target.unlink(missing_ok=True)
        return source
    atomic_write(target, content)
    try:
        atomic_write(backup, content)
    except OSError as exc:
        LOG.warning('Could not save last-good PNG: %s', exc)
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, default=ROOT / 'site')
    parser.add_argument('--state', type=Path, default=ROOT / 'scribe-output')
    parser.add_argument('--base-url', default='')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    result = stage(args.site, args.state, args.base_url)
    print('Kindle publication:', result)
    if result == 'unavailable':
        print('::warning::No valid Kindle PNG available; publishing E1001 only.')
    elif result != 'fresh':
        print('::warning::Kindle render failed; preserving last-good PNG.')


if __name__ == '__main__':
    main()
