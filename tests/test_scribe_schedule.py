import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from scribe.schedule import schedule_text

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scribe/device/schedule.sh"


def local(day, hour=0, minute=0):
    return datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=ET)


def epoch(day, hour=0, minute=0):
    return int(local(day, hour, minute).timestamp())


class SchedulePublicationTest(unittest.TestCase):
    def windows(self, now):
        lines = schedule_text(now).splitlines()
        version, generated, expiry = lines[0].split()
        self.assertEqual(version, "v1")
        self.assertEqual(int(generated), int(now.timestamp()))
        self.assertEqual(datetime.fromtimestamp(int(expiry), ET).date(),
                         now.date() + timedelta(days=14))
        return dict(tuple(map(int, line.split())) for line in lines[1:])

    def test_thanksgiving_and_early_close(self):
        windows = self.windows(local("2026-11-25", 12))
        self.assertEqual(windows[epoch("2026-11-25", 9, 40)], epoch("2026-11-25", 16, 40))
        self.assertNotIn(epoch("2026-11-26", 9, 40), windows)
        self.assertEqual(windows[epoch("2026-11-27", 9, 40)], epoch("2026-11-27", 13, 40))
        self.assertNotIn(epoch("2026-11-28", 9, 40), windows)
        self.assertNotIn(epoch("2026-11-29", 9, 40), windows)

    def test_christmas_and_new_year(self):
        windows = self.windows(local("2026-12-23"))
        self.assertNotIn(epoch("2026-12-25", 9, 40), windows)
        self.assertNotIn(epoch("2027-01-01", 9, 40), windows)
        self.assertIn(epoch("2027-01-04", 9, 40), windows)

    def test_dst_uses_real_utc_epochs(self):
        windows = self.windows(local("2026-03-06"))
        friday = epoch("2026-03-06", 9, 40)
        monday = epoch("2026-03-09", 9, 40)
        self.assertIn(friday, windows)
        self.assertIn(monday, windows)
        self.assertEqual(monday - friday, 71 * 3600)


class DeviceScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "schedule.txt"
        self.path.write_text(schedule_text(local("2026-11-25", 12)))

    def shell(self, expression, *args, ok=True):
        result = subprocess.run(
            ["sh", "-c", 'STATE_DIR="$1"; . "$2"; shift 2; ' + expression,
             "sh", str(self.root), str(HELPER), *map(str, args)],
            text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout.strip()

    def next_slot(self, now, ok=True):
        return self.shell('schedule_next "$1" "$2"', self.path, now, ok=ok)

    def test_intraday_and_final_download_slot(self):
        self.assertEqual(int(self.next_slot(epoch("2026-11-25", 12, 3))),
                         epoch("2026-11-25", 12, 10))
        self.assertEqual(int(self.next_slot(epoch("2026-11-25", 16, 30))),
                         epoch("2026-11-25", 16, 40))

    def test_holiday_and_weekend_jump(self):
        self.assertEqual(int(self.next_slot(epoch("2026-11-25", 16, 40))),
                         epoch("2026-11-27", 9, 40))
        self.assertEqual(int(self.next_slot(epoch("2026-11-28", 12))),
                         epoch("2026-11-30", 9, 40))

    def test_expired_and_malformed_cache(self):
        self.next_slot(epoch("2026-12-10"), ok=False)
        self.path.write_text("v1 1800000000 1800086400\n1800000600 bad\n")
        self.next_slot(1800000000, ok=False)
        self.path.unlink()
        self.next_slot(1800000000, ok=False)

    def test_rtc_cap_and_due_tolerance(self):
        self.assertEqual(self.shell('schedule_rtc_request "$1" "$2"', 1800000600, 1800000085), "525")
        self.assertEqual(self.shell('schedule_rtc_request "$1" "$2"', 1800086400, 1800000000), "3600")
        self.assertEqual(self.shell('schedule_rtc_request "$1" "$2"', 1800000010, 1800000000), "120")
        self.shell('schedule_due "$1" "$2"', 1800000600, 1800000585)
        self.shell('schedule_due "$1" "$2"', 1800000600, 1800000584, ok=False)
