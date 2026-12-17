"""Print the masterclass date (YYYY-MM-DD, Pacific time) that a scheduled run should handle, or nothing.

The masterclass is every other Thursday at 5:00 PM PT, counted from WEBINAR_ANCHOR. A scheduled run
handles the most recent masterclass date if it was today or yesterday (PT); otherwise this prints
nothing and the workflow exits right away (off-week).

    python scripts/masterclass_date.py            -> e.g. 2026-12-16 (or empty)
    python scripts/masterclass_date.py --label    -> e.g. "Wednesday, December 16, 2026"
"""
import datetime as dt
import sys
from zoneinfo import ZoneInfo

WEBINAR_ANCHOR = dt.date(2027, 1, 7)


def target(today=None):
    today = today or dt.datetime.now(ZoneInfo('America/Los_Angeles')).date()
    last = today - dt.timedelta(days=(today - WEBINAR_ANCHOR).days % 14)
    # No masterclass before the anchor (Dec 24/Dec 10 etc. are not sessions; first Thursday is Jan 7 2027).
    return last if last >= WEBINAR_ANCHOR and (today - last).days <= 1 else None


if __name__ == '__main__':
    d = target()
    if d:
        print(d.strftime('%A, %B ') + str(d.day) + d.strftime(', %Y') if '--label' in sys.argv else d.isoformat())
