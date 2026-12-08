"""Host-only tests of the runtime's shell control flow, not Kindle firmware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scribe/device/runtime.sh"

FAKE = r'''#!/usr/bin/env python3
import os
from pathlib import Path
import sys
import time

root = Path(os.environ["MOCK_ROOT"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]

def trace(value):
    with (root / "trace").open("a") as f:
        f.write(value + "\n")

def read(key):
    return (root / key).read_text()

def write(key, value):
    # Readers must never see the temporary empty file from an in-place write.
    target = root / key
    tmp = root / (key + "." + str(os.getpid()) + ".tmp")
    tmp.write_text(value)
    tmp.replace(target)

def wait_for(value, count=1):
    for _ in range(200):
        if read("trace").splitlines().count(value) >= count:
            return
        time.sleep(.025)
    raise RuntimeError("missing trace: " + value)

def wait_for_log(value):
    # Synchronize simulated firmware transitions with completed runtime work,
    # not with an intermediate mock property write.
    for _ in range(200):
        if value in read("runtime.log"):
            return
        time.sleep(.025)
    raise RuntimeError("missing runtime log: " + value)

if name == "lipc-get-prop":
    service, prop = args
    key = {"state": "state", "wirelessEnable": "cmd", "enable": "wifid"}[prop]
    value = read(key)
    trace("get " + key)
    print(value)
elif name == "lipc-set-prop":
    _, service, prop, value = args
    key = {"wirelessEnable": "cmd", "enable": "wifid", "rtcWakeup": "rtc"}[prop]
    write(key, value)
    trace("set " + key + " " + value)
elif name == "lipc-wait-event":
    assert args == ["-m", "-t", "com.lab126.powerd", "*"]
    if os.environ.get("MOCK_MARKET") == "1":
        wait_for("refresh --cached-display")
        write("state", "readyToSuspend")
        print("[01:00:00.000000] readyToSuspend 10", flush=True)
        wait_for("set rtc 3600")
        write("clock", "1800003590")
        write("state", "screenSaver")
        print("[02:00:00.000000] wakeupFromSuspend 3590", flush=True)
        wait_for_log("schedule=early-wake")
        write("clock", "1800003650")
        write("state", "readyToSuspend")
        print("[02:01:00.000000] readyToSuspend 10", flush=True)
        wait_for("set rtc 360")
        write("clock", "1800004000")
        write("state", "screenSaver")
        print("[02:07:00.000000] wakeupFromSuspend 350", flush=True)
        wait_for("refresh --force-display")
    elif os.environ.get("MOCK_READY_STATES") == "1":
        if os.environ.get("MOCK_MISSED_ENTRY") == "1":
            wait_for("get state")
        else:
            wait_for("refresh --cached-display")
        for i in range(2):
            write("state", "readyToSuspend")
            print("[01:00:00.000000] readyToSuspend 10", flush=True)
            wait_for("set rtc 525", i * 2 + 1)
            print("[01:00:05.000000] readyToSuspend 1", flush=True)
            wait_for("set rtc 525", i * 2 + 2)
            write("state", "screenSaver")
            print("[01:10:00.000000] wakeupFromSuspend 505", flush=True)
            wait_for_log(f"cycle={i + 1} end duration=")
    elif os.environ.get("MOCK_REENTRY") == "1":
        wait_for("get state")
        write("state", "screenSaver")
        print("[01:00:00.000000] goingToScreenSaver 2", flush=True)
        print("[01:01:00.000000] readyToSuspend 10", flush=True)
        wait_for("set rtc 525")
        write("state", "active")
        print("[01:02:00.000000] outOfScreenSaver 1", flush=True)
        wait_for_log("mode=active")
        write("state", "screenSaver")
        print("[01:03:00.000000] goingToScreenSaver 2", flush=True)
        print("[01:04:00.000000] readyToSuspend 10", flush=True)
        print("[01:05:00.000000] wakeupFromSuspend 505", flush=True)
    else:
        print(os.environ["MOCK_EVENTS"], flush=True)
elif name == "dmesg":
    print("PM: suspend entry")
    if os.environ.get("MOCK_RTC", "1") == "1":
        print("bd71828 RTC IRQ fired")
    print("PM: suspend exit")
elif name == "ping":
    sys.exit(int(os.environ.get("MOCK_PING_RC", "0")))
elif name == "date":
    if args == ["+%s"]:
        value = read("clock")
        trace("clock " + value)
        print(value)
    else:
        print("2027-01-15T00:00:00Z")
elif name == "curl":
    trace("schedule fetch")
    Path(args[args.index("-o") + 1]).write_text(read("server-schedule"))
elif name == "sleep":
    pass
'''

REFRESH = r'''#!/bin/sh
printf 'refresh %s\n' "$*" >> "$MOCK_ROOT/trace"
[ "$SCRIBE_REQUIRE_SCREENSAVER" = 1 ] || exit 2
if [ "$*" = "--cached-display" ]; then
    exit "${MOCK_CACHE_RC:-0}"
fi
exit "${MOCK_REFRESH_RC:-0}"
'''.replace("\\${", "${")


class DeviceRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for key, value in (("state", "screenSaver"), ("cmd", "1"),
                           ("wifid", "1"), ("trace", "")):
            (self.root / key).write_text(value)
        for name in ("lipc-get-prop", "lipc-set-prop", "lipc-wait-event",
                     "dmesg", "ping", "sleep"):
            path = self.root / name
            path.write_text(FAKE)
            path.chmod(0o755)
        refresh = self.root / "refresh.sh"
        refresh.write_text(REFRESH)
        self.env = dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"],
                        MOCK_ROOT=str(self.root),
                        SCRIBE_STATE_DIR=str(self.root / "runtime"),
                        SCRIBE_REFRESH=str(refresh),
                        MOCK_EVENTS="[01:00:00.000000] readyToSuspend 10\n"
                                    "[01:00:05.000000] readyToSuspend 1\n"
                                    "[01:10:00.000000] wakeupFromSuspend 505\n"
                                    "[01:11:00.000000] readyToSuspend 10\n"
                                    "[01:20:00.000000] wakeupFromSuspend 505")

    def run_runtime(self, *args, expected=0, **overrides):
        # The mock event producer can observe completed runtime milestones
        # without adding test hooks to the device script.
        log_path = self.root / "runtime.log"
        with log_path.open("w") as log:
            result = subprocess.run(["sh", str(SCRIPT), *args],
                                    env=dict(self.env, **overrides), text=True,
                                    stdout=log, stderr=subprocess.PIPE, timeout=20)
        result.stdout = log_path.read_text()
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def trace(self):
        return (self.root / "trace").read_text().splitlines()

    def test_two_cycles_cached_display_and_restore_wifi(self):
        result = self.run_runtime("--cycles", "2", SCRIBE_TRACE_EVENTS="1")
        trace = self.trace()
        self.assertEqual(trace.count("refresh --cached-display"), 1)
        self.assertEqual(trace.count("refresh --force-display"), 1)
        self.assertEqual(trace.count("refresh "), 1)
        self.assertEqual(trace.count("set rtc 525"), 3)
        self.assertEqual((self.root / "cmd").read_text(), "1")
        self.assertEqual((self.root / "wifid").read_text(), "1")
        self.assertIn("cycles=2 successful=2", result.stdout)
        self.assertIn("readyToSuspend 10] state=screenSaver", result.stdout)

    def test_cache_miss_forces_first_network_display(self):
        self.run_runtime("--cycles", "2", MOCK_CACHE_RC="1")
        self.assertEqual(self.trace().count("refresh --force-display"), 1)
        self.assertEqual(self.trace().count("refresh "), 1)

    def test_non_rtc_wake_does_not_refresh(self):
        result = self.run_runtime("--cycles", "2", expected=1, MOCK_RTC="0")
        self.assertIn("not a verified RTC wakeup", result.stdout)
        self.assertNotIn("refresh ", self.trace())
        self.assertEqual((self.root / "cmd").read_text(), "1")

    def test_network_failure_does_not_stop_next_cycle(self):
        result = self.run_runtime("--cycles", "2", MOCK_PING_RC="1")
        self.assertIn("cycles=2 successful=0", result.stdout)
        self.assertNotIn("refresh ", self.trace())

    def test_user_exit_then_reentry(self):
        (self.root / "state").write_text("active")
        result = self.run_runtime("--cycles", "1", MOCK_REENTRY="1")
        self.assertIn("mode=active", result.stdout)
        self.assertEqual(self.trace().count("refresh --cached-display"), 2)
        self.assertIn("cycles=1 successful=1", result.stdout)

    def test_native_ready_state_allows_shutdown_and_repeated_rtc_arm(self):
        result = self.run_runtime("--cycles", "2", MOCK_READY_STATES="1",
                                  SCRIBE_TRACE_EVENTS="1")
        self.assertIn("readyToSuspend 10] state=readyToSuspend", result.stdout)
        self.assertNotIn("readyToSuspend ignored", result.stdout)
        self.assertEqual(self.trace().count("set rtc 525"), 4)
        self.assertEqual(self.trace().count("set cmd 0"), 3)
        self.assertEqual(self.trace().count("refresh --force-display"), 1)
        self.assertEqual(self.trace().count("refresh "), 1)
        self.assertEqual((self.root / "cmd").read_text(), "1")
        self.assertIn("cycles=2 successful=2", result.stdout)

    def test_missed_entry_recovers_without_drawing_in_ready_state(self):
        (self.root / "state").write_text("active")
        result = self.run_runtime("--cycles", "2", MOCK_READY_STATES="1",
                                  MOCK_MISSED_ENTRY="1")
        self.assertNotIn("refresh --cached-display", self.trace())
        self.assertEqual(self.trace().count("set rtc 525"), 4)
        self.assertIn("cycles=2 successful=2", result.stdout)

    def test_ready_event_while_active_is_ignored(self):
        (self.root / "state").write_text("active")
        result = self.run_runtime("--cycles", "1", expected=1)
        self.assertIn("readyToSuspend ignored: state=active", result.stdout)
        self.assertFalse(any(line.startswith("set ") for line in self.trace()))

    def test_market_aware_skips_early_wake_and_refreshes_at_target(self):
        for name in ("date", "curl"):
            path = self.root / name
            path.write_text(FAKE)
            path.chmod(0o755)
        (self.root / "clock").write_text("1800000000")
        schedule = "v1 1800000000 1800086400\n1800004000 1800004600\n"
        (self.root / "server-schedule").write_text(schedule)
        state = self.root / "runtime"
        state.mkdir()
        (state / "schedule.txt").write_text(schedule)
        result = self.run_runtime("--market-aware", "--cycles", "1", MOCK_MARKET="1")
        self.assertIn("schedule=early-wake", result.stdout)
        self.assertIn("cycles=1 successful=1", result.stdout)
        self.assertEqual(self.trace().count("refresh --force-display"), 1)
        self.assertEqual(self.trace().count("schedule fetch"), 1)
        self.assertEqual(self.trace().count("set cmd 1"), 2)  # refresh and exit restore
        self.assertIn("next_refresh_epoch=1800004600", result.stdout)

    def test_market_aware_and_fixed_interval_are_exclusive(self):
        self.run_runtime("--market-aware", "--rtc-seconds", "120", expected=2)
        self.assertEqual(self.trace(), [])

    def test_invalid_arguments(self):
        self.run_runtime("--rtc-seconds", "0", expected=2)
        self.assertEqual(self.trace(), [])
