"""Offline publication tests; no provider requests or Pages deployment."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from scribe.publish import stage, validate_png


def png(gray=255, size=(1860, 2480), mode='L'):
    out = io.BytesIO()
    Image.new(mode, size, gray).save(out, format='PNG')
    return out.getvalue()


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.site, self.state = root / 'site', root / 'state'
        self.site.mkdir()
        self.state.mkdir()
        self.html = self.site / 'index.html'
        self.html.write_text('E1001 unchanged')
        self.target = self.site / 'scribe' / 'dashboard.png'
        self.backup = self.state / 'last-good.png'

    def tearDown(self):
        self.assertEqual(self.html.read_text(), 'E1001 unchanged')

    @staticmethod
    def fail(candidate):
        candidate.write_bytes(b'partial PNG')
        raise RuntimeError('simulated render failure')

    def test_fresh_png_staged_and_saved(self):
        content = png()
        self.assertEqual(stage(self.site, self.state, '',
                               build=lambda p: p.write_bytes(content)), 'fresh')
        self.assertEqual(self.target.read_bytes(), content)
        self.assertEqual(self.backup.read_bytes(), content)

    def test_render_failure_preserves_last_good(self):
        content = png(180)
        self.backup.write_bytes(content)
        with patch('scribe.publish.fetch_previous') as fetch:
            self.assertEqual(stage(self.site, self.state, 'https://example.com',
                                   build=self.fail), 'cached')
            fetch.assert_not_called()
        self.assertEqual(self.target.read_bytes(), content)

    def test_pages_recovery_on_invalid_cache(self):
        content = png(120)
        self.backup.write_bytes(b'corrupt')
        with patch('scribe.publish.fetch_previous', return_value=content):
            self.assertEqual(stage(self.site, self.state, 'https://example.com',
                                   build=self.fail), 'published')
        self.assertEqual(self.target.read_bytes(), content)
        self.assertEqual(self.backup.read_bytes(), content)

    def test_total_failure_keeps_e1001_publishable(self):
        with patch('scribe.publish.fetch_previous', side_effect=OSError('offline')):
            self.assertEqual(stage(self.site, self.state, 'https://example.com',
                                   build=self.fail), 'unavailable')
        self.assertFalse(self.target.exists())

    def test_invalid_candidate_is_not_published(self):
        for content in (b'HTML', png(size=(10, 10)), png(mode='RGB'), png()[:-50]):
            with self.subTest(length=len(content)):
                with self.assertRaises(Exception):
                    validate_png(content)
                self.assertEqual(stage(self.site, self.state, '',
                                       build=lambda p: p.write_bytes(content)), 'unavailable')
                self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main()
