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
