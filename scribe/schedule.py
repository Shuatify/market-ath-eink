"""Publish a compact forward NYSE refresh schedule for the Kindle.

The publisher's gate stays unchanged. Device slots begin ten minutes after
open and end ten minutes after the existing close+30-minute publication gate.
"""
from datetime import datetime, time, timedelta
from pathlib import Path
import argparse

from build import ET, exchange_session

HORIZON_DAYS = 14
CADENCE_SECONDS = 600
PUBLICATION_GRACE = timedelta(minutes=10)


def schedule_text(now: datetime) -> str:
    if now.tzinfo is None:
        raise ValueError("schedule requires a timezone-aware timestamp")
    today = now.astimezone(ET).date()
    expires = datetime.combine(today + timedelta(days=HORIZON_DAYS), time.min, tzinfo=ET)
    lines = [f"v1 {int(now.timestamp())} {int(expires.timestamp())}"]
    for offset in range(HORIZON_DAYS):
        day = today + timedelta(days=offset)
        session = exchange_session(datetime.combine(day, time.min, tzinfo=ET))
        if session is None:
            continue
        opened, closed = session
        first = opened + PUBLICATION_GRACE
        last = closed + timedelta(minutes=30) + PUBLICATION_GRACE
        if int((last - first).total_seconds()) % CADENCE_SECONDS:
            raise ValueError("session window is not aligned to device cadence")
        lines.append(f"{int(first.timestamp())} {int(last.timestamp())}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("site"))
    args = parser.parse_args()
    text = schedule_text(datetime.now(ET))
    target = args.site / "scribe" / "schedule.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(text, encoding="ascii")
    tmp.replace(target)
    print(f"Generated {target}")


if __name__ == "__main__":
    main()
