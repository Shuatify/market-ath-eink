#!/bin/sh
# Sourced by runtime.sh in market-aware mode. All timestamps are UTC epoch seconds.
# No device timezone or calendar database required.
SCHEDULE_URL=${SCRIBE_SCHEDULE_URL:-https://shuatify.github.io/market-ath-eink/scribe/schedule.txt}
SCHEDULE_FILE="$STATE_DIR/schedule.txt"

schedule_next() {
    # Validate the small versioned file before using any of its timestamps.
    # If all published slots have passed, refresh the schedule at its expiry.
    awk -v now="$2" '
        NR == 1 {
            if (NF != 3 || $1 != "v1" || $2 !~ /^[0-9]+$/ ||
                $3 !~ /^[0-9]+$/ || $2 > now + 600 ||
                $3 <= now || $3 <= $2 || $3 - $2 > 15 * 86400)
                bad = 1
            generated = $2 + 0
            expiry = $3 + 0
            next
        }
        {
            if (NF != 2 || $1 !~ /^[0-9]+$/ || $2 !~ /^[0-9]+$/ ||
                $1 >= $2 || $1 <= previous || $2 >= expiry ||
                $1 < generated - 86400 || ($2 - $1) % 600 != 0 ||
                $2 - $1 > 8 * 3600)
                bad = 1
            previous = $2 + 0
            candidate = $1 + 0
            if (candidate <= now)
                candidate += 600 * (int((now - candidate) / 600) + 1)
            if (!target && candidate <= $2)
                target = candidate
        }
        END {
            if (bad || NR < 2 || NR > 15) exit 1
            printf "%.0f\n", target ? target : expiry
        }
    ' "$1"
}

schedule_rtc_request() {
    # On the observed firmware, the final ready event sets the alarm roughly
    # ten seconds earlier than its requested relative interval. Recompute at
    # every ready event rather than accumulating drift across the day.
    delay=$(( $1 - $2 + 10 ))
    # 120 seconds is the tested short request. One-hour cap is provisional.
    [ "$delay" -ge 120 ] || delay=120
    [ "$delay" -le 3600 ] || delay=3600
    printf '%s\n' "$delay"
}

schedule_due() {
    # Allow small RTC timing error, not early maintenance/checkpoint wakes.
    [ "$1" -le "$(( $2 + 15 ))" ]
}

schedule_fetch() {
    case "$SCHEDULE_URL" in https://*) ;; *) return 1 ;; esac
    candidate=$(mktemp "$STATE_DIR/.schedule.XXXXXX") || return 1
    if curl -q -fsS --connect-timeout 5 --max-time 10 --max-filesize 16384 \
            -o "$candidate" "$SCHEDULE_URL" &&
       schedule_next "$candidate" "$(date +%s)" >/dev/null &&
       mv -f "$candidate" "$SCHEDULE_FILE"; then
        return 0
    fi
    rm -f "$candidate"
    return 1
}
