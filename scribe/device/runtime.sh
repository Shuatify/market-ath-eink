#!/bin/sh
# Event-driven Scribe Dashboard runtime. No system service or startup changes.
set -u

POWERD=com.lab126.powerd
CMD=com.lab126.cmd
WIFID=com.lab126.wifid
STATE_DIR=${SCRIBE_STATE_DIR:-/mnt/us/homelab/dashboard/runtime}
REFRESH=${SCRIBE_REFRESH:-$(dirname "$0")/refresh.sh}
GATEWAY=${SCRIBE_GATEWAY:-192.168.50.1}
INTERVAL=525
MAX_CYCLES=0
MARKET_AWARE=0
FIXED_INTERVAL_SET=0
next_refresh=0

usage() {
    echo "Usage: $0 [--cycles N] [--rtc-seconds N | --market-aware]" >&2
    exit 2
}
while [ "$#" -gt 0 ]; do
    if [ "$1" = --market-aware ]; then
        MARKET_AWARE=1
        shift
        continue
    fi
    [ "$#" -ge 2 ] || usage
    case "$2" in ''|*[!0-9]*|0*) usage ;; esac
    case "$1" in
        --cycles) [ "$2" -le 1000 ] 2>/dev/null || usage; MAX_CYCLES=$2 ;;
        --rtc-seconds) [ "$2" -ge 120 ] 2>/dev/null && [ "$2" -le 525 ] || usage; INTERVAL=$2; FIXED_INTERVAL_SET=1 ;;
        *) usage ;;
    esac
    shift 2
done

[ "$MARKET_AWARE:$FIXED_INTERVAL_SET" != 1:1 ] || usage

log() { printf '%s %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*"; }
fail() { log "ERROR $*" >&2; exit 1; }
is_screensaver() { [ "$(lipc-get-prop "$POWERD" state)" = screenSaver ]; }
is_dashboard_state() {
    case "$(lipc-get-prop "$POWERD" state)" in
        screenSaver|readyToSuspend) return 0 ;;
        *) return 1 ;;
    esac
}

[ -r "$REFRESH" ] || fail "missing refresh client: $REFRESH"
if [ "$MARKET_AWARE" -eq 1 ]; then
    helper=$(dirname "$0")/schedule.sh
    [ -r "$helper" ] || fail "missing schedule helper: $helper"
    . "$helper"
fi
mkdir -p "$STATE_DIR" || fail "cannot create state directory"
exec 8>"$STATE_DIR/runtime.lock" || fail "cannot open runtime lock"
flock -n 8 || fail "runtime already running"

session=0
wifi_owned=0
armed=0
scheduled_display_ready=0
cycles=0
successful=0
listener=
work=
saved_cmd=
saved_wifid=

wifi_state() {
    cmd_state=$(lipc-get-prop "$CMD" wirelessEnable) || return 1
    wifi_state_value=$(lipc-get-prop "$WIFID" enable) || return 1
    log "Wi-Fi state: cmd=$cmd_state wifid=$wifi_state_value"
}

wifi_off() {
    for attempt in 1 2; do
        is_dashboard_state || return 1
        lipc-set-prop -i "$WIFID" enable 0
        off_wifid=$?
        lipc-set-prop -i "$CMD" wirelessEnable 0
        off_cmd=$?
        log "Wi-Fi disable attempt=$attempt exits: wifid=$off_wifid cmd=$off_cmd"
        for elapsed in 0 1 2 3 4 5; do
            is_dashboard_state || return 1
            if wifi_state && [ "$cmd_state" = 0 ] && [ "$wifi_state_value" = 0 ]; then
                return 0
            fi
            [ "$elapsed" -eq 5 ] || sleep 1
        done
    done
    return 1
}

restore_wifi() {
    [ "$wifi_owned" -eq 1 ] || return 0
    # Restore the settings captured when entering Dashboard Mode.
    if [ "$saved_cmd" = 1 ]; then
        lipc-set-prop -i "$CMD" wirelessEnable 1 || return 1
        lipc-set-prop -i "$WIFID" enable 1 || return 1
    else
        lipc-set-prop -i "$WIFID" enable 0 || return 1
        lipc-set-prop -i "$CMD" wirelessEnable 0 || return 1
    fi
    for elapsed in 0 1 2 3 4 5; do
        if wifi_state && [ "$cmd_state" = "$saved_cmd" ] &&
           [ "$wifi_state_value" = "$saved_wifid" ]; then
            wifi_owned=0
            log "Wi-Fi settings restored"
            return 0
        fi
        [ "$elapsed" -eq 5 ] || sleep 1
    done
    return 1
}

leave_dashboard() {
    armed=0
    scheduled_display_ready=0
    session=0
    next_refresh=0
    restore_wifi || fail "could not restore Wi-Fi; use native UI"
    log "mode=active"
}

cleanup() {
    exit_status=$?
    trap - 0
    trap '' HUP INT TERM
    if [ -n "$listener" ]; then
        kill "$listener" 2>/dev/null || :
        wait "$listener" 2>/dev/null || :
    fi
    if ! restore_wifi; then
        log "ERROR could not restore Wi-Fi; use native UI"
        exit_status=1
    fi
    [ -z "$work" ] || rm -rf "$work"
    log "runtime finished: cycles=$cycles successful=$successful exit=$exit_status"
    exit "$exit_status"
}
trap cleanup 0
trap 'exit 0' INT TERM
trap 'exit 1' HUP

refresh() {
    SCRIBE_STATE_DIR="$STATE_DIR" SCRIBE_REQUIRE_SCREENSAVER=1 sh "$REFRESH" "$@"
}

plan_market_wake() {
    [ "$MARKET_AWARE" -eq 1 ] || return 0
    now=$(date +%s)
    if next_refresh=$(schedule_next "$SCHEDULE_FILE" "$((now + ${1:-0}))" 2>/dev/null); then
        log "schedule=calendar next_refresh_epoch=$next_refresh"
    else
        # Prefer recovery to silently missing market updates if the cached
        # calendar is absent or expired. A successful fetch ends fallback.
        next_refresh=$((now + 600))
        log "schedule=fallback next_refresh_epoch=$next_refresh"
    fi
}

begin_session() {
    [ "$session" -eq 0 ] || return 0
    wifi_state || fail "cannot read original Wi-Fi settings"
    case "$cmd_state:$wifi_state_value" in
        0:0|1:1) saved_cmd=$cmd_state; saved_wifid=$wifi_state_value ;;
        *) fail "inconsistent initial Wi-Fi state; use native UI" ;;
    esac
    session=1
    armed=0
    scheduled_display_ready=0
    log "mode=dashboard"
    plan_market_wake
}

enter_dashboard() {
    [ "$session" -eq 0 ] || return 0
    # RUN-001: two seconds was too early; eight is an experimental settling delay.
    sleep 8
    is_screensaver || return 0
    begin_session
    # Even successful FBInk can be overwritten by the native screensaver.
    # The first successful scheduled refresh must redraw once per session.
    if ! refresh --cached-display; then
        log "cached display unavailable; retry on scheduled refresh"
    fi
    is_dashboard_state || leave_dashboard
}

network_ready() {
    for attempt in $(seq 1 10); do
        is_screensaver || return 1
        ping -c 1 -W 1 "$GATEWAY" >/dev/null 2>&1 && return 0
        sleep 1
    done
    return 1
}

rtc_verified() {
    dmesg | awk '
        /PM: suspend entry/ {rtc=0; done=0}
        /bd71828 RTC IRQ fired/ {rtc=1}
        /PM: suspend exit/ {done=1}
        END {exit !(rtc && done)}
    '
}

scheduled_refresh() {
    [ "$armed" -eq 1 ] || return 0
    armed=0
    if ! is_screensaver; then leave_dashboard; return 0; fi
    if ! rtc_verified; then
        log "not a verified RTC wakeup; skipping refresh"
        return 0
    fi
    if [ "$MARKET_AWARE" -eq 1 ] && ! schedule_due "$next_refresh" "$(date +%s)"; then
        log "schedule=early-wake next_refresh_epoch=$next_refresh; Wi-Fi remains off"
        return 0
    fi
    cycles=$((cycles + 1))
    started=$(date +%s)
    log "cycle=$cycles start"
    if lipc-set-prop -i "$CMD" wirelessEnable 1 &&
       lipc-set-prop -i "$WIFID" enable 1 && network_ready && is_screensaver; then
        log "network ready after $(( $(date +%s) - started ))s"
        if [ "$scheduled_display_ready" -eq 1 ]; then
            refresh
            refresh_rc=$?
        else
            refresh --force-display
            refresh_rc=$?
        fi
        log "refresh exit=$refresh_rc"
        if [ "$refresh_rc" -eq 0 ]; then
            scheduled_display_ready=1
            successful=$((successful + 1))
        fi
        if [ "$MARKET_AWARE" -eq 1 ] && is_screensaver; then
            if schedule_fetch; then
                log "schedule cache updated"
            else
                log "schedule fetch failed; retaining cache"
            fi
        fi
    else
        log "network unavailable or user wakeup"
    fi
    if ! is_dashboard_state; then leave_dashboard; return 0; fi
    if ! wifi_off; then
        if ! is_dashboard_state; then leave_dashboard; return 0; fi
        fail "Wi-Fi disable failed"
    fi
    # Do not select the same slot again after a wake within the early tolerance.
    plan_market_wake 15
    log "cycle=$cycles end duration=$(( $(date +%s) - started ))s"
}

work=$(mktemp -d /tmp/scribe-runtime.XXXXXX) || fail "mktemp failed"
mkfifo "$work/events" || fail "mkfifo failed"
# The FIFO lives on Linux /tmp, not the user-visible USB storage.
# Use exactly the wildcard/timestamp multievent format observed in EVT-001.
# Close the inherited runtime lock in the listener.
lipc-wait-event -m -t "$POWERD" '*' 8>&- > "$work/events" &
listener=$!
exec 3<"$work/events" || fail "cannot open event stream"

log "runtime started: pid=$$ rtc_request=$INTERVAL max_cycles=$MAX_CYCLES market_aware=$MARKET_AWARE"
if is_screensaver; then enter_dashboard; fi

while IFS= read -r line <&3; do
    # Example: [01:03:30.218307] goingToScreenSaver 2
    event_line=$line
    case "$event_line" in \[*\]\ *) event_line=${event_line#*] } ;; esac
    event=${event_line%% *}
    if [ "${SCRIBE_TRACE_EVENTS:-0}" = 1 ]; then
        log "event=[$line] state=$(lipc-get-prop "$POWERD" state)"
    fi
    case "$event" in
        goingToScreenSaver)
            enter_dashboard
            ;;
        outOfScreenSaver|exitingScreenSaver)
            [ "$session" -eq 0 ] || leave_dashboard
            ;;
        readyToSuspend)
            state=$(lipc-get-prop "$POWERD" state) || fail "cannot read power state"
            case "$state" in
                screenSaver|readyToSuspend) ;;
                *) log "readyToSuspend ignored: state=$state"; continue ;;
            esac
            # If entry was missed, capture settings without delaying suspend or drawing.
            begin_session
            is_dashboard_state || { leave_dashboard; continue; }
            if [ "$wifi_owned" -eq 0 ]; then
                wifi_owned=1
                if ! wifi_off; then
                    if ! is_dashboard_state; then leave_dashboard; continue; fi
                    fail "initial Wi-Fi disable failed"
                fi
            fi
            is_dashboard_state || { leave_dashboard; continue; }
            request=$INTERVAL
            if [ "$MARKET_AWARE" -eq 1 ]; then
                request=$(schedule_rtc_request "$next_refresh" "$(date +%s)") || fail "RTC planning failed"
            fi
            lipc-set-prop -i "$POWERD" rtcWakeup "$request" || fail "RTC arm failed"
            armed=1
            log "RTC armed: ${request}s"
            ;;
        wakeupFromSuspend)
            scheduled_refresh
            if [ "$MAX_CYCLES" -gt 0 ] && [ "$cycles" -ge "$MAX_CYCLES" ]; then
                exit 0
            fi
            ;;
    esac
done
fail "LIPC event stream ended"
