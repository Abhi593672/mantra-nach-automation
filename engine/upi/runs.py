"""A UPI run (result): bank statements are added to the bank master every day (master.py); Operations starts a run,
which takes every credit that is still Open (new ones and exceptions carried forward), adds the Due Reports + LMS
report and the WhatsApp payments, matches, fixes the exceptions and sends it for approval; a Checker approves, sends
back or rejects; Operations downloads the AllCloud file, uploads it and marks the run as uploaded.
Only one run can be a draft at a time; several runs a day are allowed. Each run has its own ID (UR-YYYYMMDD-NNN).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections import defaultdict
from datetime import datetime, timedelta

from .. import db
from . import agents, master, matching, notify, outputs, whatsapp
from .readers import product_of_due, read_due, read_lms
from .rules import BANKS, OLD_DAYS, PRODUCTS, STATUS_TEXT, Credit, RunStatus, Status, UpiError, approval_on
from .store import folder, init, next_id

APPROVAL_OFF_USER = '(approval off)'
LMS_DAYS = 62            # LMS reports uploaded in the last two months are checked for UTRs already entered


def fingerprint(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _dmy(d: str) -> str:
    return f'{d[8:10]}-{d[5:7]}-{d[:4]}' if len(d or '') >= 10 else ''


def period_text(run: dict) -> str:
    a, b = run.get('period_from') or '', run.get('period_to') or ''
    if not a:
        return 'no bank statement yet'
    return _dmy(a) if a == b else f'{_dmy(a)} to {_dmy(b)}'


def run_label(run: dict) -> str:
    """'Credits 23-11-2026 to 24-11-2026 · 1,173 UPI credits'."""
    sm = run.get('summary') if isinstance(run.get('summary'), dict) else json.loads(run.get('summary') or '{}')
    label = 'Credits ' + period_text(run)
    if sm.get('UPI credits'):
        label += f" · {sm['UPI credits']:,} UPI credits"
    return label


def _store(path: str, sub: str, name: str) -> str:
    dst = os.path.join(folder(sub), name)
    shutil.copy(path, dst)
    db.store_file(dst)
    return dst


def _changed() -> None:
    _status_cache['rows'] = None


# ---------------------------------------------------------------- inputs
def upload_bank(path: str, original_name: str, bank: str, user: str) -> dict:
    """A bank statement (Operations or Accounts, daily). Its credits are added to the bank master; credits already
    there (an overlapping file) are skipped. The same file twice is refused. Returns the counts."""
    init()
    if bank not in BANKS:
        raise UpiError('Choose the bank account (ICICI or AU).')
    fp = fingerprint(path)
    same = db.one('SELECT file, by_user, at FROM upi.bank_files WHERE fingerprint=?', (fp,))
    if same:
        raise UpiError(f"This same statement was already uploaded ({same['file']}, {same['at'][:16]}). Nothing was added.")
    bid = next_id('BS', 'upi.bank_files')
    stored = _store(path, 'statements', f'{bid}_{bank}_{os.path.basename(original_name)}')
    got = master.add_statement(path, bank, bid, user)
    db.execute('INSERT INTO upi.bank_files(id, run_id, bank, file, stored, fingerprint, by_user, at, n_rows, n_upi, period_from, period_to) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
               (bid, '', bank, original_name, stored, fp, user, db.now(), got['in_file'], got['new_upi'], got['first'], got['last']))
    db.audit(user, '', 'UPI bank statement uploaded',
             f"{bank} · {original_name} · {_dmy(got['first'])} to {_dmy(got['last'])} · {got['in_file']} credits in the file, "
             f"{got['new']} new ({got['new_upi']} UPI), {got['already']} already in the bank master")
    _changed()
    notify.safely(notify.bank_uploaded, got, original_name, user)
    return got


def start_run(user: str) -> str:
    """Operations: a new run with every Open credit of the bank master. Only one draft run at a time."""
    init()
    draft = db.one("SELECT id FROM upi.runs WHERE status=?", (RunStatus.DRAFT,))
    if draft:
        raise UpiError(f"Run {draft['id']} is still a draft. Send it for approval (or delete it) before starting a new run.")
    if not master.open_credits():
        raise UpiError('No open credits in the bank master. Upload the latest bank statement first.')
    rid = next_id('UR', 'upi.runs')
    db.execute('INSERT INTO upi.runs(id, at, by_user, status, maker, owner) VALUES(?,?,?,?,?,?)',
               (rid, db.now(), user, RunStatus.DRAFT, user, user))
    taken = master.take(rid)
    keys = [r['ckey'] for r in taken]
    days = sorted(r['date'] for r in taken)
    carried = sum(1 for r in taken if (r['runs'] or 0) > 0 and r['status'] == Credit.OPEN)
    sm = {'Credits in this run': len(keys), 'Carried forward': carried}
    db.execute('UPDATE upi.runs SET ckeys=?, period_from=?, period_to=?, summary=? WHERE id=?',
               (json.dumps(keys), days[0], days[-1], json.dumps(sm), rid))
    db.audit(user, rid, 'UPI run started', f'{len(keys)} open credits ({carried} carried forward) · {_dmy(days[0])} to {_dmy(days[-1])}')
    _changed()
    return rid


def statements() -> list:
    """Every uploaded bank statement, newest first."""
    init()
    return db.rows('SELECT * FROM upi.bank_files ORDER BY at DESC, id DESC')


def upload_ref(path: str, original_name: str, kind: str, user: str, product: str = '') -> str:
    """Operations: a Detailed Due Report (kind 'due', product SBL/SGL) or an LMS collection report (kind 'lms').
    The newest Due Report per product is used; LMS reports of the last two months are all checked."""
    init()
    if kind == 'due':
        product = product or product_of_due(original_name)
        if product not in PRODUCTS:
            raise UpiError('Choose the product of this Due Report (SBL or SGL).')
        loans = read_due(path, product)
        n, first, last, k = len(loans), '', '', f'due_{product}'
        what = f'{product} Due Report · {n:,} loans'
    elif kind == 'lms':
        entries = read_lms(path)
        if not entries:
            raise UpiError('No entries were found in this LMS report.')
        days = sorted(e['date'] for e in entries)
        n, first, last, k = len(entries), days[0], days[-1], 'lms'
        what = f'LMS report · {n:,} entries · {_dmy(first)} to {_dmy(last)}'
    else:
        raise UpiError('Unknown file type.')
    fid = next_id('RF', 'upi.ref_files')
    stored = _store(path, 'reference', f'{fid}_{os.path.basename(original_name)}')
    db.execute('INSERT INTO upi.ref_files(id, kind, file, stored, fingerprint, by_user, at, n_rows, period_from, period_to) '
               'VALUES(?,?,?,?,?,?,?,?,?,?)', (fid, k, original_name, stored, fingerprint(path), user, db.now(), n, first, last))
    db.audit(user, '', 'UPI reference file uploaded', f'{original_name} · {what}')
    return f'{original_name}: {what}.'


def latest_refs() -> dict:
    """{'due_SBL': row, 'due_SGL': row, 'lms': [rows]} — what matching will use now."""
    init()
    out = {}
    for p in PRODUCTS:
        out[f'due_{p}'] = db.one('SELECT * FROM upi.ref_files WHERE kind=? ORDER BY at DESC, id DESC', (f'due_{p}',))
    since = (datetime.now() - timedelta(days=LMS_DAYS)).strftime('%Y-%m-%d')
    out['lms'] = db.rows("SELECT * FROM upi.ref_files WHERE kind='lms' AND at >= ? ORDER BY at DESC", (since,))
    return out


def _load_due(refs: dict) -> dict:
    due = {}
    for p in PRODUCTS:
        r = refs.get(f'due_{p}')
        if r:
            for x in read_due(db.fetch_file(r['stored']), p):
                due[x['lan']] = x
    return due


def _load_lms(refs: dict) -> list:
    out = []
    for r in refs.get('lms') or []:
        out.extend(read_lms(db.fetch_file(r['stored'])))
    return out


def _memory() -> dict:
    mem = defaultdict(dict)
    for r in db.rows('SELECT vpa, lan, COUNT(*) AS n FROM upi.payer_seen GROUP BY vpa, lan'):
        mem[r['vpa']][r['lan']] = r['n']
    return dict(mem)


def bank_files(rid: str) -> list:
    """The statements the run's credits came from."""
    ids = {r['file_id'] for r in db.rows('SELECT DISTINCT file_id FROM upi.credits WHERE run_id=?', (rid,))}
    return [r for r in statements() if r['id'] in ids]


# ---------------------------------------------------------------- matching
def match(rid: str, user: str, step=None) -> dict:
    """Operations: match every credit of the draft. Decisions already made by people are kept. Returns the summary."""
    say = step or (lambda text: None)
    run = get_run(rid)
    if not run or run['status'] != RunStatus.DRAFT:
        raise UpiError('Only a draft result can be matched.')
    credits = master.of_run(run.get('ckeys') or [])
    if not credits:
        raise UpiError('This run has no credits. Delete it and start a new run after uploading the bank statement.')
    refs = latest_refs()
    missing = [f'{p} Due Report' for p in PRODUCTS if not refs.get(f'due_{p}')]
    if missing:
        raise UpiError('Upload the ' + ' and the '.join(missing) + ' first: they tell which LANs are active.')
    if not refs['lms']:
        raise UpiError('Upload the latest LMS collection report first: it shows what is already entered in LMS.')
    say('Reading the Due Reports and LMS reports…')
    due, lms = _load_due(refs), _load_lms(refs)
    a = (datetime.strptime(run['period_from'], '%Y-%m-%d') - timedelta(days=1)).strftime('%Y-%m-%d')
    b = (datetime.strptime(run['period_to'], '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')
    say('Pairing the WhatsApp screenshots with LANs…')
    shots, msgs = _shots_for(a, b)
    uploaded = {r['utr']: r['run_id'] for r in db.rows('SELECT utr, run_id FROM upi.uploaded')}
    ag = agents.lookup()
    agent_of = {s['sender']: ag.get(agents.key(s['sender']), '') for s in shots}
    say(f'Matching {len(credits):,} credits…')
    rows, shot_rows = matching.match(credits, due, lms, shots, msgs, memory=_memory(), uploaded=uploaded,
                                     agents=agent_of, decisions=run.get('decisions') or {})
    by_n = {c['n']: c for c in credits}
    today = datetime.now().date()
    for r in rows:
        c = by_n.get(r['n'], {})
        r['ckey'], r['carried'] = c.get('ckey', ''), c.get('carried', False)
        try:
            r['age'] = (today - datetime.strptime(r['date'], '%Y-%m-%d').date()).days
        except ValueError:
            r['age'] = 0
        if r['status'] == Status.EXCEPTION and r['age'] > OLD_DAYS:
            r['old'] = True
            r['note'] = f"Old ({r['age']} days): " + r['note']
    sm = {**matching.summary(rows), **_run_counts(run, rows)}
    sm['Screenshots in the period'] = len(shot_rows)
    for s in shot_rows:
        (s.get('ocr') or {}).pop('text', None)       # the OCR text is not needed after matching
    db.execute('UPDATE upi.runs SET rows=?, shots=?, summary=?, matched_at=?, matched_by=?, maker=?, owner=? WHERE id=?',
               (json.dumps(rows), json.dumps(shot_rows), json.dumps(sm), db.now(), user, user, user, rid))
    db.audit(user, rid, 'UPI result matched', {k: v for k, v in sm.items() if '₹' not in k})
    _changed()
    return sm


LATE_DAYS = 45     # screenshots posted up to this many days after the period still count, if they show a payment in it


def _shots_for(a: str, b: str) -> tuple:
    """The screenshots for a period: posted in it, or posted later (agents sometimes post days after paying) when the
    screenshot's own date is in the period. Messages: from the period's start to the last screenshot used."""
    late = (datetime.strptime(b, '%Y-%m-%d') + timedelta(days=LATE_DAYS)).strftime('%Y-%m-%d')
    shots = [s for s in whatsapp.screenshots(a, late)
             if s['ts'][:10] <= b or a <= ((s.get('ocr') or {}).get('date') or '') <= b]
    last = max([b] + [s['ts'][:10] for s in shots])
    return shots, whatsapp.messages(a, last)


def run_screenshots(run: dict) -> list:
    """The screenshots a run will use (for the screens' counts)."""
    a = (datetime.strptime(run['period_from'], '%Y-%m-%d') - timedelta(days=1)).strftime('%Y-%m-%d')
    b = (datetime.strptime(run['period_to'], '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')
    return _shots_for(a, b)[0]


def _run_counts(run: dict, rows: list) -> dict:
    return {'Credits in this run': len(rows), 'Carried forward': sum(1 for r in rows if r.get('carried')),
            'Old exceptions': sum(1 for r in rows if r.get('old') and r['status'] == Status.EXCEPTION)}


def decide(rid: str, n: int, user: str, lan: str = '', leave: str = '') -> str:
    """Operations fixes one credit: choose its LAN (must be in the Due Report) or leave it out with a reason."""
    run = get_run(rid)
    if not run or run['status'] != RunStatus.DRAFT:
        raise UpiError('Only a draft result can be changed.')
    rows = run['rows'] or []
    r = next((x for x in rows if x['n'] == int(n)), None)
    if not r or r['status'] not in (Status.EXCEPTION, Status.READY, Status.LEFT_OUT):
        raise UpiError('This credit cannot be changed.')
    lan = (lan or '').strip().upper()
    if not lan and not (leave or '').strip():
        raise UpiError('Choose a LAN, or write why this credit is left out.')
    decisions = run.get('decisions') or {}
    if lan:
        due = _load_due(latest_refs())
        if lan not in due:
            near = matching.near_typo(lan, due)
            raise UpiError(f'{lan} is not in the Due Report.' + (f' Did you mean {near[0]}?' if near else ''))
        decisions[str(n)] = {'lan': lan, 'by': user}
        r.update(status=Status.READY, lan=lan, how=f'LAN chosen by {user}', note='', product=due[lan]['product'],
                 customer=due[lan]['name'], decided_by=user)
        msg = f'Row {n}: {lan} ({due[lan]["name"]}).'
    else:
        decisions[str(n)] = {'leave': leave.strip(), 'by': user}
        r.update(status=Status.LEFT_OUT, lan='', note=leave.strip(), decided_by=user)
        msg = f'Row {n} is left out.'
    sm = {**matching.summary(rows), **_run_counts(run, rows),
          'Screenshots in the period': (run.get('summary') or {}).get('Screenshots in the period', 0)}
    db.execute('UPDATE upi.runs SET rows=?, decisions=?, summary=? WHERE id=?', (json.dumps(rows), json.dumps(decisions), json.dumps(sm), rid))
    db.audit(user, rid, 'UPI credit decided', msg)
    return msg


# ---------------------------------------------------------------- maker / checker
def send(rid: str, user: str) -> dict:
    """Operations: create the three files and send for approval (released at once when Admin switched approval off)."""
    run = get_run(rid)
    if not run or run['status'] != RunStatus.DRAFT:
        raise UpiError('Only a draft result can be sent for approval.')
    if not run.get('rows'):
        raise UpiError('Match the result first.')
    rows = run['rows']
    files = outputs.write_all(rows, run.get('shots') or [], run['summary'], folder('runs', rid), rid)
    for p in files:
        db.store_file(p)
    db.execute('UPDATE upi.runs SET status=?, files=?, maker=?, owner=?, comment=NULL WHERE id=?',
               (RunStatus.PENDING, json.dumps(files), user, user, rid))
    db.audit(user, rid, 'UPI result sent for approval' if approval_on() else 'UPI files created',
             {k: v for k, v in run['summary'].items() if '₹' not in k})
    _changed()
    if not approval_on():
        approve(rid, APPROVAL_OFF_USER)
    else:
        notify.safely(notify.waiting, get_run(rid), user)
    return run['summary']


def approve(rid: str, user: str) -> None:
    """Checker: the maker cannot approve. Records the uploaded UTRs (never sent twice) and teaches payer memory."""
    run = get_run(rid)
    if not run or run['status'] != RunStatus.PENDING:
        raise UpiError('Only a result waiting for approval can be approved.')
    if user == run.get('maker') and user != APPROVAL_OFF_USER:
        raise UpiError('You sent this result, so you cannot approve it. Another Checker or Admin must approve.')
    ready = [r for r in run['rows'] if r['status'] == Status.READY]
    clash = {c['utr']: c['run_id'] for c in db.rows('SELECT utr, run_id FROM upi.uploaded WHERE run_id<>?', (rid,))}
    again = [r['utr'] for r in ready if r['utr'] in clash]
    if again:
        raise UpiError(f'{len(again)} UTR(s) were approved in another result meanwhile (e.g. {again[0]} in {clash[again[0]]}). '
                       'Send this result back so it is matched again.')
    with db.conn() as c:
        for r in ready:
            c.execute('INSERT INTO upi.uploaded(utr, run_id, lan, amount, date, at) VALUES(?,?,?,?,?,?)',
                      (r['utr'], rid, r['lan'], r['amount'], r['date'], db.now()))
        for r in run['rows']:
            if r.get('vpa') and r.get('lan') and r['status'] in (Status.READY, Status.IN_LMS):
                c.execute('INSERT OR IGNORE INTO upi.payer_seen(utr, vpa, lan, source, at) VALUES(?,?,?,?,?)',
                          (r['utr'], r['vpa'], r['lan'], 'LMS' if r['status'] == Status.IN_LMS else rid, db.now()))
    master.settle(rid, run['rows'])            # each credit's outcome; exceptions go back to Open for the next run
    status = RunStatus.APPROVED if ready else RunStatus.CHECKED
    db.execute('UPDATE upi.runs SET status=?, checker=?, approved_at=? WHERE id=?', (status, user, db.now(), rid))
    db.audit(user, rid, 'UPI result approved' if ready else 'UPI result checked, nothing for AllCloud', f'{len(ready)} rows for AllCloud')
    _changed()
    if user != APPROVAL_OFF_USER:
        notify.safely(notify.approved, run, user, bool(ready))
        notify.safely(notify.decided, run, user, 'approved')


def send_back(rid: str, user: str, comment: str) -> None:
    run = get_run(rid)
    if not run or run['status'] != RunStatus.PENDING:
        raise UpiError('Only a result waiting for approval can be sent back.')
    if not (comment or '').strip():
        raise UpiError('Write a comment so Operations knows what to fix.')
    db.execute('UPDATE upi.runs SET status=?, comment=?, files=NULL WHERE id=?', (RunStatus.DRAFT, comment.strip(), rid))
    db.audit(user, rid, 'UPI result sent back', comment.strip())
    _changed()
    notify.safely(notify.sent_back, run, user, comment.strip())
    notify.safely(notify.decided, run, user, 'sent back for changes')


def reject(rid: str, user: str, reason: str) -> None:
    run = get_run(rid)
    if not run or run['status'] != RunStatus.PENDING:
        raise UpiError('Only a result waiting for approval can be rejected.')
    if user == run.get('maker'):
        raise UpiError('You sent this result, so you cannot reject it.')
    if not (reason or '').strip():
        raise UpiError('Write the reason for rejecting, so Operations knows what was wrong.')
    db.execute('UPDATE upi.runs SET status=?, comment=?, checker=?, closed_by=?, closed_at=? WHERE id=?',
               (RunStatus.REJECTED, reason.strip(), user, user, db.now(), rid))
    master.release(rid)
    db.audit(user, rid, 'UPI result rejected', reason.strip())
    _changed()
    notify.safely(notify.rejected, run, user, reason.strip())
    notify.safely(notify.decided, run, user, 'rejected')


def file_downloaded(rid: str, user: str, label: str) -> None:
    if label.startswith('AllCloud'):
        db.execute('UPDATE upi.runs SET f1_dl=1 WHERE id=?', (rid,))
    db.audit(user, rid, 'UPI file downloaded', label)


def mark_uploaded(rid: str, user: str) -> None:
    run = get_run(rid)
    if not run or run['status'] != RunStatus.APPROVED:
        raise UpiError('Only an approved result can be marked as uploaded.')
    if user != run.get('owner'):
        raise UpiError(f"Only {run.get('owner')}, who made this result, can mark it as uploaded.")
    if not run.get('f1_dl'):
        raise UpiError('Download the AllCloud upload file first.')
    db.execute('UPDATE upi.runs SET status=?, uploaded_by=?, uploaded_at=? WHERE id=?', (RunStatus.UPLOADED, user, db.now(), rid))
    master.uploaded(rid)
    db.audit(user, rid, 'UPI result marked as uploaded to AllCloud', '')
    _changed()
    notify.safely(notify.done, run, user)


def discard(rid: str, user: str, is_admin: bool, reason: str) -> None:
    run = get_run(rid)
    if not run or run['status'] != RunStatus.DRAFT:
        raise UpiError('Only a draft can be deleted.')
    mine = user in (run.get('owner'), run.get('by_user'))
    if not is_admin and not mine:
        raise UpiError('Only the person who made this draft, or Admin, can delete it.')
    if not (reason or '').strip():
        raise UpiError('Write why the draft is deleted.')
    db.execute('UPDATE upi.runs SET status=?, closed_by=?, closed_at=?, comment=? WHERE id=?',
               (RunStatus.DISCARDED, user, db.now(), reason.strip(), rid))
    master.release(rid)
    db.audit(user, rid, 'UPI draft deleted', reason.strip())
    _changed()


# ---------------------------------------------------------------- reading
def get_run(rid: str):
    init()
    r = db.one('SELECT * FROM upi.runs WHERE id=?', (rid,))
    if r:
        for k in ('rows', 'shots', 'summary', 'decisions', 'files', 'ckeys'):
            r[k] = json.loads(r[k]) if r.get(k) else None
    return r


def history(statuses=None) -> list:
    init()
    out = []
    for r in db.rows('SELECT id, at, by_user, maker, checker, status, period_from, period_to, summary FROM upi.runs ORDER BY at DESC, id DESC'):
        if statuses and r['status'] not in statuses:
            continue
        sm = json.loads(r['summary']) if r['summary'] else {}
        out.append({'Result ID': r['id'], 'Credits': period_text(r), 'Started': r['at'], 'Maker': r.get('maker') or '',
                    'Checker': r.get('checker') or '', 'UPI credits': sm.get('UPI credits', ''),
                    'Ready': sm.get('Ready to upload', ''), 'Amount ₹': sm.get('Amount ready (₹)', ''),
                    'In LMS': sm.get('Already in LMS', ''), 'Exceptions': sm.get('Exceptions', ''),
                    'Status': STATUS_TEXT.get(r['status'], r['status'])})
    return out


def timeline(rid: str) -> list:
    return db.rows('SELECT at, username, action, detail FROM audit WHERE session_id=? ORDER BY at' + ('' if db.PG else ', rowid'), (rid,))


def find(text: str) -> list:
    """Credits of any result whose UTR, LAN or payer UPI ID contains the text (newest first, at most 50)."""
    t = (text or '').strip().lower()
    if len(t) < 4:
        return []
    out = []
    for run in db.rows('SELECT id, status, rows FROM upi.runs WHERE rows IS NOT NULL ORDER BY at DESC'):
        for r in json.loads(run['rows']):
            if r['status'] != Status.NOT_UPI and any(t in str(r.get(k) or '').lower() for k in ('utr', 'lan', 'vpa', 'ops_lan')):
                out.append({'Result': run['id'], 'Credit date': _dmy(r['date']), 'Amount': r['amount'], 'UTR': r['utr'],
                            'LAN': r['lan'], 'Result of the credit': r['status'], 'Note': r['note'] or r['how'],
                            'Result status': STATUS_TEXT.get(run['status'], run['status'])})
                if len(out) >= 50:
                    return out
    return out


_status_cache = {'at': 0.0, 'rows': None}


def _statuses() -> list:
    init()
    if _status_cache['rows'] is None or time.time() - _status_cache['at'] > 3:
        _status_cache['rows'] = db.rows('SELECT id, status, owner, by_user, comment FROM upi.runs ORDER BY at DESC, id DESC')
        _status_cache['at'] = time.time()
    return _status_cache['rows']


def runs_with_status(*statuses: str) -> list:
    return [r['id'] for r in _statuses() if r['status'] in statuses]


def drafts() -> list:
    return [r for r in _statuses() if r['status'] == RunStatus.DRAFT]


def status_signature() -> tuple:
    return tuple(sorted((r['id'], r['status']) for r in _statuses()))
