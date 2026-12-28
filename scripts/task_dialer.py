"""Setter task dialer (WE Management GHL), run hourly.

Each setter has a "DIAL | <Name> - My Tasks" workflow (no trigger; contacts are enrolled by this script).
Its steps are: stop if the contact is tagged owner-ron-no-marketing, otherwise a Manual Call.
The setter dials it from Conversations > Manual Actions, filtered by that workflow, with Let's Start.

Every run, for each setter:
  - read the setter's open (not completed) GHL tasks
  - for each task whose due date has come (dueDate <= now) and that was not queued before for that
    same due date: enroll the contact in the setter's workflow (one call per contact per run)
  - skip contacts with DND on (all or Calls), no phone, or the Ron tag

State: dialer-state.json holds sha256(taskId|dueDate) hashes only, so a rescheduled task queues
again at its new due date. Public repo: logs counts only, never names, IDs or phone numbers.

Env: GHL_TOKEN (Private Integration: locations/tasks.readonly, contacts.readonly, contacts.write),
     GHL_LOCATION_ID, DRY_RUN=1 (count only, change nothing),
     SEED=1 (mark every task that is already due as queued, enroll nobody; used once at go-live
     because those contacts are already in the lists).
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time

import requests

API = 'https://services.leadconnectorhq.com'
LOC = os.environ.get('GHL_LOCATION_ID', 'pcY7ioQLTs15S0hJiOdG')
DRY = os.environ.get('DRY_RUN') == '1'
SEED = os.environ.get('SEED') == '1'
STATE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'dialer-state.json')
RON_TAG = 'owner-ron-no-marketing'

SETTERS = {
    'Bryan': ('dFuNrLRBXKs3nUdZv9r3', 'ba0f6e32-6bdf-418f-8144-9a89d5b1ba3c'),
    'Jeremiah': ('Af2WeEEtiy7Z5U7yKyMc', 'ff0c46ac-049f-405e-84bf-20ccbbd3dd4c'),
    'Phillip': ('zsqykvPCJS05iKCe94rC', 'ec47e112-d4b0-47d7-a5fc-9e4faa685d62'),
}


def log(*a):
    print(*a, flush=True)


def ghl(method, path, body=None, params=None, version='2021-07-28'):
    h = {'Authorization': 'Bearer ' + os.environ['GHL_TOKEN'].strip(), 'Version': version,
         'Content-Type': 'application/json', 'Accept': 'application/json'}
    for attempt in range(6):
        try:
            r = requests.request(method, API + path, headers=h, params=params,
                                 data=json.dumps(body) if body is not None else None, timeout=60)
        except requests.RequestException as e:
            raise RuntimeError(f'GHL {method} network error: {type(e).__name__}') from None
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 + attempt * 3)
            continue
        if r.status_code >= 400:
            msg = ''
            try:
                msg = str(r.json().get('message', ''))[:160]
            except Exception:
                pass
            raise RuntimeError(f'GHL {method} {re.sub(r"/[A-Za-z0-9-]{20,}", "/<id>", path)} -> {r.status_code} {msg}')
        return r.json() if r.text else {}
    raise RuntimeError('GHL rate limited / unavailable')


def key(task):
    return hashlib.sha256(f"{task['_id']}|{task.get('dueDate') or ''}".encode()).hexdigest()[:20]


def parse_due(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None


def open_tasks(user_id):
    out, seen, skip = [], set(), 0
    for _ in range(50):
        j = ghl('POST', f'/locations/{LOC}/tasks/search',
                {'assignedTo': [user_id], 'completed': False, 'limit': 100, 'skip': skip})
        tasks = j.get('tasks') or []
        new = [t for t in tasks if t.get('_id') not in seen]
        for t in new:
            seen.add(t['_id'])
            out.append(t)
        if len(tasks) < 100 or not new:
            break
        skip += 100
    return out


def contact_ok(cid):
    c = (ghl('GET', f'/contacts/{cid}').get('contact') or {})
    if c.get('dnd'):
        return 'dnd'
    call = ((c.get('dndSettings') or {}).get('Call') or {})
    if call.get('status') == 'active':
        return 'dnd'
    if not c.get('phone'):
        return 'no_phone'
    if RON_TAG in (c.get('tags') or []):
        return 'ron'
    return 'ok'


def save_state(done):
    json.dump({'queued': sorted(done)}, open(STATE_FILE, 'w'), indent=0)


def main():
    if not os.environ.get('GHL_TOKEN', '').strip():
        log('STOP: GHL_TOKEN is not set.')
        return 1
    try:
        state = json.load(open(STATE_FILE))
    except (OSError, ValueError):
        state = {}
    done = set(state.get('queued') or [])
    now = dt.datetime.now(dt.timezone.utc)
    mode = 'DRY RUN' if DRY else ('SEED' if SEED else 'LIVE')
    log(f'{now:%Y-%m-%d %H:%MZ} mode={mode} known={len(done)}')

    keep, failed = set(), False
    for name, (uid, wf) in SETTERS.items():
        try:
            tasks = open_tasks(uid)
        except RuntimeError as e:
            log(f'{name}: could not read tasks: {e}')
            if 'scope' in str(e).lower() or '401' in str(e) or '403' in str(e):
                log('STOP: the Private Integration token needs the locations/tasks.readonly scope.')
                return 1
            failed = True
            continue
        due, future = [], 0
        for t in tasks:
            k = key(t)
            keep.add(k)
            d = parse_due(t.get('dueDate'))
            if d is None or d > now:
                future += 1
                continue
            if k not in done:
                due.append((t, k))
        counts = {'enrolled': 0, 'dnd': 0, 'no_phone': 0, 'ron': 0, 'error': 0, 'same_contact': 0}
        contacts_this_run = set()
        for t, k in due:
            cid = t.get('contactId')
            if SEED:
                done.add(k)
                continue
            if not cid:
                done.add(k)
                continue
            if cid in contacts_this_run:
                counts['same_contact'] += 1
                done.add(k)
                continue
            try:
                why = contact_ok(cid)
                if why != 'ok':
                    counts[why] += 1
                    done.add(k)
                    continue
                if not DRY:
                    ghl('POST', f'/contacts/{cid}/workflow/{wf}', {})
                    done.add(k)
                    save_state(done)  # right away, so a crash later in the run cannot queue this call twice
                contacts_this_run.add(cid)
                counts['enrolled'] += 1
            except RuntimeError as e:
                counts['error'] += 1
                log(f'{name}: error: {e}')
        log(f'{name}: open={len(tasks)} not_due_yet={future} newly_due={len(due)} ' +
            ('(seeded as already queued)' if SEED else ' '.join(f'{a}={b}' for a, b in counts.items())))

    if DRY:
        log('DRY RUN: nothing changed, state not saved.')
        return 0
    # Forget tasks that are no longer open (completed/deleted), unless a read failed this run.
    queued = sorted(done & keep) if not failed else sorted(done)
    json.dump({'queued': queued}, open(STATE_FILE, 'w'), indent=0)
    log(f'state saved: {len(queued)} task hashes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
