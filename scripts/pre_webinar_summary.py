"""Before each Will Roundtree LIVE Masterclass: post who registered and who RSVP'd YES to Slack.

Runs in GitHub Actions on masterclass Thursdays (biweekly from WEBINAR_ANCHOR), around 4:15 PM PT:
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
    if ((day - WEBINAR_ANCHOR).days % 14 != 0 or day < WEBINAR_ANCHOR) and not P.FORCE:
        P.log(f'{day} is not a masterclass date (biweekly from {WEBINAR_ANCHOR}). Nothing to do.')
        return
    state = P.load_state()
    sent = state.setdefault('presummary_sent', [])
    if day.isoformat() in sent and not (P.FORCE or TEST):
        P.log(f'Pre-webinar summary for {day} already sent. Nothing to do.')
        return

    webinar_date = f'{day:%B} {day.day} {day:%Y} 17:00:00'
    reg = P.registrant_ids(webinar_date)
    # New lead = contact created since the previous masterclass (14 days); older contacts re-registered.
    cutoff = dt.datetime.combine(day - dt.timedelta(days=14), dt.time(17, 0), P.PT)
    n = {'reg': 0, 'new': 0, 'old': 0, 'yes': 0, 'no': 0}
    for cid in reg:
        c = P.contact(cid)
        name = f"{c.get('firstName', '')} {c.get('lastName', '')}".strip()
        if P.STAFF.search(c.get('email') or '') or P.SKIP_NAMES.search(name):
            continue
        tags = set(c.get('tags', []))
        added = c.get('dateAdded')
        is_new = bool(added) and dt.datetime.fromisoformat(added.replace('Z', '+00:00')) >= cutoff
        n['reg'] += 1
        n['new' if is_new else 'old'] += 1
        if P.RSVP_TAG in tags:          # YES wins if both
            n['yes'] += 1
        elif P.RSVP_NO_TAG in tags:
            n['no'] += 1
    no_reply = n['reg'] - n['yes'] - n['no']
    P.log(f"{day}: {n['reg']} registered ({n['new']} new, {n['old']} old); RSVP yes {n['yes']}, no {n['no']}, no reply {no_reply}.")
    if P.DRY:
        P.log('DRY RUN: nothing written or sent.')
        return

    label = f'{day:%a} {day:%b} {day.day}'
    text = (('🧪 *TEST (only you see this)*\n' if TEST else '')
            + f"📋 *Tonight's Live Masterclass ({label}, 5:00 PM PT / 8:00 PM ET)*\n\n"
            f"*Registered: {n['reg']}*\n"
            f"• 🆕 New leads: {n['new']}\n"
            f"• 🔁 Old contacts: {n['old']}\n\n"
            f"*RSVP:*\n"
            f"• ✅ Coming (replied YES): {n['yes']}\n"
            f"• ❌ Can't attend (replied NO): {n['no']}\n"
            f"• 💤 No reply yet: {no_reply}")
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
