#!/bin/sh
# One manual refresh. No Wi-Fi, RTC, or powerd changes.
set -u

STATE_DIR=${SCRIBE_STATE_DIR:-/mnt/us/homelab/dashboard/runtime}
URL=${SCRIBE_URL:-https://shuatify.github.io/market-ath-eink/scribe/dashboard.png}
FBINK=${SCRIBE_FBINK:-/mnt/us/libkh/bin/fbink}

force=0
cached=0
case "$#" in
    0) ;;
    1) case "$1" in
           --force-display) force=1 ;;
           --cached-display) cached=1 ;;
           *) echo "Usage: $0 [--force-display|--cached-display]" >&2; exit 2 ;;
       esac ;;
    *) echo "Usage: $0 [--force-display|--cached-display]" >&2; exit 2 ;;
esac

log() {
    printf '%s %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*"
}
fail() {
    log "ERROR $*" >&2
    exit 1
}
valid_png() {
    [ -f "$1" ] || return 1
    size=$(wc -c < "$1") || return 1
    [ "$size" -ge 32768 ] && [ "$size" -le 1048576 ] || return 1
    header=$(od -An -tx1 -N24 "$1" | tr -d ' \r\n\t')
    [ "$header" = "89504e470d0a1a0a0000000d4948445200000744000009b0" ]
}

case "$URL" in https://*) ;; *) fail "HTTPS URL required" ;; esac
mkdir -p "$STATE_DIR" || fail "cannot create state directory"
exec 9>"$STATE_DIR/refresh.lock" || fail "cannot open lock"
flock -n 9 || fail "refresh already running"
WORK=$(mktemp -d "$STATE_DIR/.refresh.XXXXXX") || fail "mktemp failed"
trap 'rm -rf "$WORK"' 0
trap 'exit 1' HUP INT TERM

IMAGE="$STATE_DIR/dashboard.png"
ETAG_FILE="$STATE_DIR/etag"
DIRTY="$STATE_DIR/display-unknown"
CANDIDATE="$WORK/dashboard.png"

render() {
    if [ "${SCRIBE_REQUIRE_SCREENSAVER:-0}" = 1 ]; then
        [ "$(lipc-get-prop com.lab126.powerd state)" = screenSaver ] || fail "not in ScreenSaver"
    fi
    # A failed or interrupted display is not considered current.
    : > "$DIRTY" || fail "cannot mark display unknown"
    "$FBINK" -f -w -g "file=$1,halign=CENTER,valign=CENTER"
    rc=$?
    [ "$rc" -eq 0 ] || fail "fbink_exit=$rc; previous cache retained"
    if [ "${SCRIBE_REQUIRE_SCREENSAVER:-0}" = 1 ]; then
        [ "$(lipc-get-prop com.lab126.powerd state)" = screenSaver ] || fail "left ScreenSaver during render"
    fi
    log "fbink_exit=0"
}


if [ "$cached" -eq 1 ]; then
    valid_png "$IMAGE" || fail "no valid cached PNG"
    render "$IMAGE"
    rm -f "$DIRTY" || fail "cannot clear display marker"
    log "result=cached-display"
    exit 0
fi

# Only send a validator when the cached file passes the lightweight checks.
etag=
if valid_png "$IMAGE" && [ -s "$ETAG_FILE" ]; then
    IFS= read -r etag < "$ETAG_FILE" || etag=
fi
set --
if [ -n "$etag" ]; then
    set -- --header "If-None-Match: $etag"
fi

# One bounded request; the next scheduled cycle is the retry.
status=$(curl -q --silent --show-error --connect-timeout 10 --max-time 30 \
    --dump-header "$WORK/headers" --output "$CANDIDATE" \
    --write-out '%{http_code}' "$@" "$URL")
rc=$?
[ "$rc" -eq 0 ] || fail "curl_exit=$rc http_status=$status"
log "http_status=$status"


case "$status" in
    304)
        [ -n "$etag" ] && valid_png "$IMAGE" || fail "304 without valid local cache"
        if [ "$force" -eq 1 ] || [ -e "$DIRTY" ]; then
            render "$IMAGE"
            rm -f "$DIRTY" || fail "cannot clear display marker"
            log "result=redrawn"
        else
            log "result=unchanged"
        fi
        ;;
    200)
        valid_png "$CANDIDATE" || fail "unexpected PNG size or header"
        # Extract the validator from the final response header block.
        new_etag=$(awk '
            /^HTTP\// { value="" }
            tolower($1) == "etag:" {
                sub(/^[^:]*:[ \t]*/, "")
                sub(/\r$/, "")
                value=$0
            }
            END { print value }
        ' "$WORK/headers") || fail "cannot parse headers"
        if cmp -s "$IMAGE" "$CANDIDATE"; then
            result=identical
            if [ "$force" -eq 1 ] || [ -e "$DIRTY" ]; then
                render "$IMAGE"
                result=redrawn
            fi
        else
            render "$CANDIDATE"
            # Invalidate the old validator BEFORE replacing its associated image.
            # If interrupted here, the next run makes an unconditional GET.
            rm -f "$ETAG_FILE" || fail "cannot invalidate old ETag"
            mv -f "$CANDIDATE" "$IMAGE" || fail "cannot replace cached PNG"
            result=updated
        fi
        if [ -n "$new_etag" ]; then
            printf '%s\n' "$new_etag" > "$WORK/etag" || fail "cannot write ETag"
            mv -f "$WORK/etag" "$ETAG_FILE" || fail "cannot commit ETag"
        else
            rm -f "$ETAG_FILE" || fail "cannot remove ETag"
        fi
        rm -f "$DIRTY" || fail "cannot clear display marker"
        log "result=$result"
        ;;
    *) fail "unexpected HTTP status=$status" ;;
esac
