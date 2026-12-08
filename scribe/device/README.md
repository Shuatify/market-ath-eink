# Kindle Scribe device refresh (Phase 3.2)

A manually invoked POSIX/BusyBox shell client. It does not change Wi-Fi, RTC, system services, or startup configuration. Run only when you want to replace the current screen.

Copy `scribe/device/refresh.sh` to the Kindle (for example to `/mnt/us/homelab/dashboard/refresh.sh`), then run:

```sh
sh /mnt/us/homelab/dashboard/refresh.sh
sh /mnt/us/homelab/dashboard/refresh.sh
sh /mnt/us/homelab/dashboard/refresh.sh --force-display
```

The first run fetches and displays the PNG; the second normally returns 304 (or identical bytes) and skips rendering. The third redraws after a successful HTTP response even if the image is unchanged, useful if Kindle's UI has overwritten the screen. The default cache is a new directory `/mnt/us/homelab/dashboard/runtime/`; it does not touch historical experiment files or the existing cache directory.

- Uses system curl and TLS verification, ETag, one 30-second bounded request per invocation, and a nonblocking flock.
- PNG sanity check: 32 KiB–1 MiB, signature, IHDR and 1860×2480 dimensions. No full decoding or CRC validation before FBInk.
- FBInk `-f -w` with no explicit clear; the prior local image and validator remain if rendering fails. A display-unknown marker forces a later successful request to redraw; it cannot detect native UI overwrites, and failure may still change the physical screen.
- The validator is invalidated before replacing the cached image, then saved separately using rename. This avoids a stale validator pointing at a newly replaced image during a normal process interruption. No fsync/power-loss transaction guarantees. Do not manually replace cached files or reuse the same state directory for another URL.
- A download failure does not touch the display; retries occur on subsequent invocations. Exit 0 for successful update or unchanged response; nonzero on error. Logs go to stdout/stderr.

Optional environment variables: `SCRIBE_STATE_DIR`, `SCRIBE_URL` (HTTPS), `SCRIBE_FBINK`. Use a separate state directory for test URLs. The manual on-device refresh and basic fault/locking checks have passed; RTC integration and power measurements remain separate work. Automated tests mock curl and FBInk on the host.

## Evidence

Device tests NET-001/002/003/005 confirmed native curl 8.15.0, TLS 1.3 with certificate validation, HTTP 200 with a 131481-byte 1860×2480 grayscale PNG, and HTTP 304 with zero response body. No-cache showed no demonstrated benefit; IPv4-only and CDN publication latency are deferred. IMG-001 confirmed BusyBox flock, cmp, mktemp, mv and od support, and FBInk 1.25.0 wait/flash options. The owner reported successful full-screen display without explicit clear. No timing or energy claim is made from that display test.


Manual refresh tests on the physical Scribe (2026-12-03 EST, script commit `47837a9`):

| Test | Result | Wall time |
| --- | --- | --- |
| REF-001 | HTTP 200, FBInk exit 0, cache and ETag saved | 1.05 s |
| REF-002 | HTTP 304, unchanged | 0.40 s |
| REF-003 | HTTP 304, forced redraw | 0.89 s |
| REF-004 | HTTP 404, DNS failure, simulated FBInk failure; original PNG and ETag preserved | — |
| REF-005 | Competing refresh rejected by flock | — |

These are individual end-to-end observations with Wi-Fi already connected, not isolated screen-refresh or energy measurements. REF-004 simulated a display failure with `/bin/false`; physical driver failure and sudden power loss were not tested.

## Power management runtime (Phase 3.4, fixed interval only)

Install **both** scripts from the same revision into `/mnt/us/homelab/dashboard/`. Invoke with `sh`; no executable bit or system installation is required.

```sh
cd /mnt/us/homelab/dashboard
sh -n refresh.sh && sh -n runtime.sh
LOG="/mnt/us/homelab/logs/runtime-$(date -u +%Y%m%dT%H%M%SZ).log"
nohup sh ./runtime.sh --rtc-seconds 120 --cycles 2 > "$LOG" 2>&1 < /dev/null &
echo "PID=$! LOG=$LOG"
```

Start with the native UI active, Wi-Fi enabled and a previously cached dashboard. Press the power button to enter the native screensaver. After an experimental eight-second settling delay, `refresh.sh --cached-display` draws the cache without making an HTTP request. At readyToSuspend, the runtime disables Wi-Fi, arms the RTC and repeats the alarm request for successive ready events. Verified RTC wakes enable Wi-Fi, run one bounded refresh, disable Wi-Fi, and allow native suspend. The default RTC request of 525 seconds produced a roughly 600-second wake-to-wake interval in RTC-003. The 120-second setting is for quicker testing.

The runtime uses a persistent timestamped wildcard LIPC event stream and a private FIFO in /tmp. It requires the native BusyBox shell tools including mkfifo and flock. No periodic active-mode polling, framework stop, direct kernel suspend, frontlight writes, or startup installation. It observes the screensaver state before rendering (including an optional guard inside the refresh client). There remains a small race if the user wakes the device during FBInk itself; the post-render guard retains the dirty marker on that path. RUN-001 showed that the original two-second delay allowed the native screensaver to overwrite the cache display. RUN-001B verified persistent event delivery across two native suspends. RUN-001C confirmed that the eight-second delay prevented native screensaver overwrite in the observed session.

Power-button exit returns the runtime to active-mode listening and restores the two Wi-Fi settings captured at screensaver entry, if it changed them. Entering screensaver again redraws the cache. The first successful scheduled refresh in each session forces display even when the initial cache draw succeeded, because FBInk success does not establish that the native UI has not overwritten it. While in dashboard mode the runtime temporarily enables Wi-Fi even if airplane mode was previously selected; stop it if you want uninterrupted airplane mode. An inconsistent initial pair of Wi-Fi settings causes a safe stop rather than guessing. No direct hardware radio-power guarantee is made from LIPC flags.

Omit --cycles for normal continuous fixed-interval operation. --cycles N limits attempted verified RTC cycles, not successful downloads; on completion the runtime stops and attempts to restore original Wi-Fi settings. --rtc-seconds accepts 120–525. To stop an unlimited run, wake the Kindle with the physical power button, reconnect SSH, confirm the PID against `ps`, then `kill -TERM PID`. The process handles TERM/INT, closes the listener and restores its Wi-Fi settings; commands already in flight may delay exit. If Wi-Fi restoration fails, re-enable it via the native UI. An already armed RTC alarm may fire once after exit: the cancellation interface is not established, so this version does not write a guessed cancellation value. Do not use SIGKILL for ordinary shutdown. Do not run V7/RTC experiments or manual refresh concurrently with this runtime. The runtime lock prevents another copy using the same state directory.

Optional variables: SCRIBE_STATE_DIR, SCRIBE_REFRESH (defaults to adjacent refresh.sh), SCRIBE_GATEWAY (default 192.168.50.1), plus the refresh client variables above. Set SCRIBE_TRACE_EVENTS=1 to log raw LIPC events and current power state during diagnosis; skipped readyToSuspend events also log their state. SCRIBE_REQUIRE_SCREENSAVER is an internal opt-in render guard; normal manual refresh behavior is unchanged.

### Evidence and outstanding acceptance

- RTC-001: verified one wake, 304 forced redraw; stopped on inconsistent cmd=1/wifid=0 during shutdown.
- RTC-002: 3/3 refresh cycles, 120-second request, approximately 195-second wake-to-wake intervals; HTTP 200/304/304.
- RTC-003: 3/3, 525-second request, kernel wake intervals 600.015613 and 599.999094 seconds; HTTP 304/304/304, first forced redraw.
- All eight Wi-Fi shutdowns in RTC-002/003 succeeded on first attempt; bounded retry was not exercised on physical hardware. Frontlight properties remained zero. Native screensaver touch did not wake the device in the owner's RTC-001 observation.
- EVT-001: goingToScreenSaver, outOfScreenSaver, exitingScreenSaver observed on physical device, using timestamped wildcard multievent output in an interactive terminal.
- PWR-000: kernel reported 166176.793 seconds of continuous suspend; displayed battery was 94% at both baseline endpoints. Not an energy measurement.

New integration acceptance: cached display after screensaver entry, two autonomous RTC cycles with persistent listener, physical power-button exit and Wi-Fi restoration, re-entry and cached redraw, clean manual stop. RUN-001C and RUN-002 verified these runtime paths on the physical device; normal reading and touch behavior still require owner observation rather than log-based verification. Host mock tests do not establish real firmware timing, event buffering or signal behavior during suspend. Market-aware scheduling, wall-clock alignment, quantitative battery measurements and automatic startup are deferred.

RUN-001 (2026-12-07 UTC): cached draw succeeded at 04:20:15 but was visually overwritten by native screensaver. Entry and exit events were handled; no RTC arm was logged before user exit at 04:21:31. RUN-001B subsequently established that readyToSuspend was delivered but skipped because the native state was readyToSuspend, not screenSaver. The first scheduled redraw and event tracing changes address the observed failure and help diagnose RTC event delivery; the eight-second delay is a hypothesis, not a confirmed fix.

RUN-001B (2026-12-07 UTC): timestamped persistent listener delivered all observed readyToSuspend events with state `readyToSuspend`, then wakeupFromSuspend and resuming events after two native suspends. The old guard rejected every ready event, so the runtime did not arm an RTC or own Wi-Fi in this run. Fix: allow `screenSaver` and `readyToSuspend` for Wi-Fi shutdown and RTC arming, retain the strict `screenSaver` guard for FBInk and network refresh, and recover a missed entry event without drawing or waiting during suspend preparation. New mock tests cover actual ready state, missed entry and rejection in active state. Both were subsequently verified in RUN-001C.

RUN-001C (2026-12-07 UTC, device head `5c8e312`): cached display at 04:45:43, approximately nine seconds after screensaver entry; owner confirmed no native overwrite. Two RTC refreshes 195 seconds apart, HTTP 304 forced redraw then unchanged, tasks 13s and 9s. Three successful Wi-Fi shutdowns, original Wi-Fi restored and finite-cycle exit 0.

RUN-002 (same device head): continuous runtime, two Dashboard sessions and three successful RTC cycles (12s, 13s, 10s); both entries drew cache, first scheduled refresh per session redrew and subsequent 304 skipped drawing. Both active transitions restored cmd=1/wifid=1. During the second session's initial shutdown, cmd=0/wifid=1 transitioned to cmd=0/wifid=0 on the next check without retry; original ready countdown restarted about 60s later, cause unverified. Subsequent wake interval 195s. SIGTERM in active mode exited 0 with no residual lipc-wait-event in process check and both Wi-Fi flags 1. Logs do not independently establish reading/touch UX, interrupting an in-flight render, airplane-mode entry/restore, long-duration reliability, or cancellation of an outstanding RTC alarm. Fixed interval remains approximate; no system power configuration changes are needed for this milestone.


## Market-aware scheduling (Phase 3.4B, opt-in)

The existing Pages publication gate remains unchanged (actual XNYS sessions, including early closes, through close + 30 minutes). On every enabled Kindle publication, `python -m scribe.schedule` independently stages `site/scribe/schedule.txt` using the existing `build.exchange_session` calendar. No extra Python dependency or exchange calendar on the Kindle.

The ASCII file contains a versioned header (`v1 generated_epoch expiry_epoch`) and one pair of UTC epoch timestamps per NYSE session (first and last device refresh slots, inclusive). It covers the current Eastern date and the following 13 days; expiry is midnight Eastern after the last covered day. Device slots are spaced 600 seconds apart, from open + 10 minutes through close + 40 minutes. The ten-minute offset is a publication grace period, not a guarantee that CI/CDN has finished. Regular sessions: 09:40–16:40 ET; 13:00 early closes: 09:40–13:40 ET. Weekends and holidays have no slots.

Install `runtime.sh`, `schedule.sh` and `refresh.sh` together in the same directory. Start as before, but use `sh runtime.sh --market-aware` (or add `--cycles N` for finite tests). The original no-argument fixed-interval mode and `--rtc-seconds` remain available; the latter cannot be combined with market-aware mode. The schedule cache lives in the same state directory as the PNG. Optional `SCRIBE_SCHEDULE_URL` overrides the HTTPS schedule URL; use a separate state directory and matching schedule when overriding the image URL for experiments.

The runtime selects the next strictly future slot from the cached schedule. At each ready event, it computes the relative RTC request from the absolute target, with a provisional +10s correction for observed native RTC timing, a 120s minimum and a 3600s cap. Earlier RTC wakes are offline checkpoints: no Wi-Fi enable, HTTP request or image redraw, and no cycle count increment. A due wake (15s early tolerance) runs the normal image refresh and also attempts to fetch the small schedule file (10s timeout). Valid schedule files replace the cache atomically; missing/malformed/expired downloads leave the old file untouched. Once all slots pass, the device checks again at expiry. If no valid schedule is available, the device falls back to roughly ten-minute refresh attempts until the schedule can be retrieved. This intentionally favors recovery over reproducing the NYSE calendar on the Kindle; it can poll overnight during a prolonged outage.

An already cached valid schedule permits offline operation between sessions, including weekends. There can still be native/hourly checkpoint wakes: this is **not** a guarantee of a single uninterrupted multi-day suspend. SCH-001 verified a 3600-second custom RTC request on the physical Scribe; longer requests remain untested. The actual device can wake earlier, and the runtime will re-arm at the next ready event. Normal runtime entry still draws the local cached image; it does not do a catch-up network fetch for missed market slots when the user was reading. Long publisher failures or a failed last download can leave an older image visible until the next scheduled refresh. No calendar file is required for the fixed-interval mode.

Host tests cover the existing calendar (weekends, Thanksgiving, early close, year boundary and DST), schedule parsing, RTC math, early-wake gating and the opt-in runtime path. SCH-001 verified the opt-in scheduling mode with a synthetic schedule. Live publication and valid remote schedule replacement still require post-merge verification; fixed mode remains available. Live schedule URL becomes available after enabled main-branch publication. No change to renderer, financial metrics, E1001 gating, native powerd configuration or startup installation.

### SCH-001 — Physical scheduling acceptance

2026-12-07 UTC, device code head `f49028b`, isolated state directory, synthetic first slot 1796625626 (06:40:26 UTC).

| Event | UTC | Observation |
| --- | --- | --- |
| ScreenSaver entry / cached draw | 05:30:44 / 05:30:53 | FBInk exit 0 |
| First suspend / wake | 05:32:19 / 06:31:59 | 3600s request, LIPC reported 3579s suspended |
| Early checkpoint | 06:31:59 | skipped network and render, no cycle counted |
| Final ready event | 06:33:24 | recomputed request 432s |
| Second suspend / due wake | 06:33:33 / 06:40:26 | LIPC reported 412s suspended |
| Refresh | 06:40:26–06:40:39 | Wi-Fi ready in 7s, HTTP 200, new PNG displayed and cached, schedule endpoint HTTP 404, local schedule retained |
| Stop | 06:40:40 | original Wi-Fi flags restored to 1/1, cycles=1 successful=1 exit=0 |

The local timestamped LIPC wake event was 01:40:26.228337 EST, about 0.23s after the target according to the device clock. This single observation is not a hardware timing guarantee. No kernel trace or radio-current measurement was supplied for this run; suspend durations and early-wake network behavior are supported by runtime/LIPC logs. The schedule HTTP 404 was expected because the new endpoint was not yet published. Live schedule download and replacement must be checked after deployment. Keep the tested 3600s cap until power measurements justify longer requests. Off-hours checkpoint wakes are not eliminated; only network refreshes are skipped with a valid schedule.
