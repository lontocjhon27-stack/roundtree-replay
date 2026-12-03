"""Before each Will Roundtree LIVE Masterclass: post who registered and who RSVP'd YES to Slack.

Runs in GitHub Actions on masterclass Wednesdays (biweekly from WEBINAR_ANCHOR), around 4:15 PM PT:
  1. Registrants = contacts with a Live Webinars opportunity whose Webinar Date is today 5:00 PM PT.
  2. RSVP'd = registrants tagged "webinar-rsvp-yes" (GHL workflow 11e02069 adds it when someone
     replies YES to a reminder text from 521d7ad7). post_webinar_leads.py clears the tag after the webinar.
  3. Writes the Slack text into the GHL custom value "Webinar PreSummary Slack" and re-adds the tag
     "webinar-presummary-send" on the report trigger contact. GHL workflow 51593bbf posts it to
     #lead-distribution as the connected Slack user.

The repo is PUBLIC: logs print counts only, never names or phone numbers.

Environment: GHL_TOKEN, GHL_LOCATION_ID (as post_webinar_leads.py)
  SUMMARY_DATE=YYYY-MM-DD   use this webinar date instead of today (tests)
  DRY_RUN=1                 counts only, nothing written or sent
  FORCE=1                   send even if this date was already sent
  TEST_SEND=1               send to the TEST Slack workflow (tag webinar-presummary-test) instead
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import post_webinar_leads as P  # noqa: E402
from masterclass_date import WEBINAR_ANCHOR  # noqa: E402

CV_NAME = 'Webinar PreSummary Slack'
TEST = os.environ.get('TEST_SEND') == '1'   # post to the test workflow (Jhon's Slack DM), don't record as sent
SEND_TAG = 'webinar-presummary-test' if TEST else 'webinar-presummary-send'


def main():
    override = os.environ.get('SUMMARY_DATE', '').strip()
    day = dt.date.fromisoformat(override) if override else dt.datetime.now(P.PT).date()
    if (day - WEBINAR_ANCHOR).days % 14 != 0 and not P.FORCE:
        P.log(f'{day} is not a masterclass date (biweekly from {WEBINAR_ANCHOR}). Nothing to do.')
        return
    state = P.load_state()
    sent = state.setdefault('presummary_sent', [])
    if day.isoformat() in sent and not (P.FORCE or TEST):
        P.log(f'Pre-webinar summary for {day} already sent. Nothing to do.')
        return

    webinar_date = f'{day:%B} {day.day} {day:%Y} 17:00:00'
    reg = P.registrant_ids(webinar_date)
    people = []
    for cid in reg:
        c = P.contact(cid)
        name = f"{c.get('firstName', '')} {c.get('lastName', '')}".strip()
        if P.STAFF.search(c.get('email') or '') or P.SKIP_NAMES.search(name):
            continue
        tz_tag = next((t for t in c.get('tags', []) if t in P.TZ_TAGS), None)
        people.append({'name': name.title() or '(no name)', 'phone': c.get('phone'),
                       'rsvp': P.RSVP_TAG in c.get('tags', []),
                       'tz': P.TZ_TAGS.get(tz_tag, ('', ''))[0],
                       'setter': P.SETTERS.get(c.get('assignedTo'), '')})
    people.sort(key=lambda p: p['name'])
    yes = [p for p in people if p['rsvp']]
    rest = [p for p in people if not p['rsvp']]
    P.log(f'{day}: {len(people)} registered, {len(yes)} RSVP YES, {len(rest)} no reply.')
    if P.DRY:
        P.log('DRY RUN: nothing written or sent.')
        return

    label = f'{day:%a} {day:%b} {day.day}'
    extra = lambda p: ' · '.join(x for x in [P.fmt_phone(p['phone']) if p['phone'] else '', p['tz'], p['setter']] if x)
    text = (('🧪 *TEST (only you see this)*\n' if TEST else '') + f"📋 *Tonight's Live Masterclass ({label}, 5:00 PM PT / 8:00 PM ET)*\n"
            f"*{len(people)} registered*  ·  ✅ *{len(yes)} RSVP'd YES*  ·  {len(rest)} no reply yet\n\n"
            f"*✅ RSVP'd YES ({len(yes)}):*\n"
            + ('\n'.join(f"{i}. {p['name']}" + (f" ({extra(p)})" if extra(p) else '') for i, p in enumerate(yes, 1))
               or '_No YES replies yet._')
            + f"\n\n*📝 Registered, no RSVP yet ({len(rest)}):*\n"
            + (', '.join(p['name'] for p in rest) or '_None._')
            + "\n\n_RSVP = replied YES to a reminder text. Full post-webinar report comes after the class._")
    P.set_custom_values({CV_NAME: text})
    P.ghl('DELETE', f'/contacts/{P.SEND_CONTACT}/tags', {'tags': [SEND_TAG]})
    time.sleep(3)
    P.ghl('POST', f'/contacts/{P.SEND_CONTACT}/tags', {'tags': [SEND_TAG]})
    P.log('Pre-webinar summary send triggered (Slack workflow).')
    if TEST:
        return
    sent.append(day.isoformat())
    json.dump(state, open(P.STATE_PATH, 'w'), indent=2)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        P.log('ERROR:', str(e)[:300])
        sys.exit(1)
