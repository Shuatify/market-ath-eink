"""Offline tests for the device shell script; no Kindle or network required."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "scribe/device/refresh.sh"

FAKE_CURL = """#!/bin/sh
while [ "$#" -gt 0 ]; do
    case "$1" in
        --dump-header) headers=$2; shift ;;
        --output) body=$2; shift ;;
        --header) printf '%s\\n' "$2" >> "$REQUESTS"; shift ;;
    esac
    shift
done
printf 'HTTP/1.1 %s\\r\\nETag: %s\\r\\n\\r\\n' "$STATUS" "$TAG" > "$headers"
if [ "$STATUS" = 200 ]; then cp "$SOURCE" "$body"; fi
printf '%s' "$STATUS"
exit "$CURL_RC"
"""

FAKE_FBINK = """#!/bin/sh
printf '%s\\n' "$*" >> "$RENDERS"
exit "$FBINK_RC"
"""


class DeviceRefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.requests = self.root / "requests"
        self.renders = self.root / "renders"
        self.source = self.root / "source.png"
        self.make_image(255)
        for name, content in (("curl", FAKE_CURL), ("fbink", FAKE_FBINK)):
            path = self.root / name
            path.write_text(content)
            path.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"],
                        SCRIBE_STATE_DIR=str(self.state),
                        SCRIBE_FBINK=str(self.root / "fbink"),
                        SCRIBE_URL="https://example.invalid/dashboard.png",
                        REQUESTS=str(self.requests), RENDERS=str(self.renders),
                        SOURCE=str(self.source), STATUS="200", TAG='"v1"',
                        CURL_RC="0", FBINK_RC="0")

    def make_image(self, value):
        import random
        rng = random.Random(value)
        image = Image.new("L", (1860, 2480), value)
        noise = bytes(rng.randrange(256) for _ in range(1860 * 80))
        image.paste(Image.frombytes("L", (1860, 80), noise), (0, 0))
        image.save(self.source)

    def run_refresh(self, *args, ok=True, **overrides):
        result = subprocess.run(["sh", str(SCRIPT), *args],
                                env=dict(self.env, **overrides),
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def rendered(self):
        return len(self.renders.read_text().splitlines()) if self.renders.exists() else 0

    def cached(self):
        return (self.state / "dashboard.png").read_bytes()

    def test_first_download_and_304(self):
        self.run_refresh()
        self.assertEqual(self.cached(), self.source.read_bytes())
        self.assertEqual((self.state / "etag").read_text(), '"v1"\n')
        self.run_refresh(STATUS="304")
        self.assertIn('If-None-Match: "v1"', self.requests.read_text())
        self.assertEqual(self.rendered(), 1)
        self.run_refresh("--force-display", STATUS="304")
        self.assertEqual(self.rendered(), 2)

    def test_identical_body_with_new_etag(self):
        self.run_refresh()
        self.run_refresh(TAG='"v2"')
        self.assertEqual(self.rendered(), 1)
        self.assertEqual((self.state / "etag").read_text(), '"v2"\n')

    def test_changed_image(self):
        self.run_refresh()
        self.make_image(0)
        self.run_refresh(TAG='"v2"')
        self.assertEqual(self.cached(), self.source.read_bytes())
        self.assertEqual(self.rendered(), 2)

    def test_network_http_and_bad_image_preserve_cache(self):
        self.run_refresh()
        previous = self.cached()
        self.run_refresh(ok=False, CURL_RC="7")
        self.run_refresh(ok=False, STATUS="404")
        self.source.write_bytes(b"not a png" * 10000)
        self.run_refresh(ok=False, TAG='"v2"')
        self.assertEqual(self.cached(), previous)
        self.assertEqual((self.state / "etag").read_text(), '"v1"\n')
        self.assertEqual(self.rendered(), 1)

    def test_display_failure_keeps_previous_image_and_validator(self):
        self.run_refresh()
        previous = self.cached()
        self.make_image(0)
        self.run_refresh(ok=False, TAG='"v2"', FBINK_RC="1")
        self.assertEqual(self.cached(), previous)
        self.assertEqual((self.state / "etag").read_text(), '"v1"\n')
        self.assertTrue((self.state / "display-unknown").exists())
        self.run_refresh(TAG='"v2"')
        self.assertEqual(self.cached(), self.source.read_bytes())
        self.assertFalse((self.state / "display-unknown").exists())

    def test_missing_etag_falls_back_to_full_get(self):
        self.run_refresh(TAG="")
        self.assertFalse((self.state / "etag").exists())
        self.run_refresh()
        self.assertFalse(self.requests.exists())
        self.assertEqual(self.rendered(), 1)

    def test_304_without_cache_is_rejected(self):
        self.run_refresh(ok=False, STATUS="304")
        self.assertEqual(self.rendered(), 0)

    def test_cached_display_does_not_request_network(self):
        self.run_refresh()
        self.requests.unlink(missing_ok=True)
        self.run_refresh("--cached-display", CURL_RC="7")
        self.assertFalse(self.requests.exists())
        self.assertEqual(self.rendered(), 2)
        self.assertEqual(self.cached(), self.source.read_bytes())

    def test_missing_cache_is_rejected_offline(self):
        self.run_refresh("--cached-display", ok=False)
        self.assertEqual(self.rendered(), 0)
        self.assertFalse(self.requests.exists())

    def test_screensaver_guard_blocks_render_in_active_mode(self):
        self.run_refresh()
        probe = self.root / "lipc-get-prop"
        probe.write_text("#!/bin/sh\nprintf 'active\\n'\n")
        probe.chmod(0o755)
        self.run_refresh("--cached-display", ok=False, SCRIBE_REQUIRE_SCREENSAVER="1")
        self.make_image(0)
        self.run_refresh(ok=False, TAG='"v2"', SCRIBE_REQUIRE_SCREENSAVER="1")
        self.assertEqual(self.rendered(), 1)
        self.assertEqual((self.state / "etag").read_text(), '"v1"\n')
        probe.write_text("#!/bin/sh\nprintf 'screenSaver\\n'\n")
        self.run_refresh("--cached-display", SCRIBE_REQUIRE_SCREENSAVER="1")
        self.assertEqual(self.rendered(), 2)
