"""A NACH run: upload and check (maker), send for approval, approve or send back (checker), mark as uploaded."""

from __future__ import annotations

import json
import os
import shutil
import time
from collections import defaultdict

from .. import db
from . import outputs
from .excel import find_col, read_table
from .master import current_map
from .matching import classify, in_file1, mark_duplicates, summary, unmatched
from .rules import BANK_COLS, STATUS_TEXT, TEXT_COLS, NachError, RunStatus, approval_on
from .store import folder, init, next_id

APPROVAL_OFF_USER = '(approval off)'


def _product(file_name: str) -> str:
    up = file_name.upper()
    return 'SBL' if 'SBL' in up else 'SGL' if 'SGL' in up else ''


def _keep_original(raw, idx: dict, v: dict) -> list:
    """Original values for Files 2/3: numbers stay numbers, codes such as '00' stay exactly as shown."""
    out = []
    for c in BANK_COLS:
        rv = raw[idx[c]] if raw is not None and idx[c] < len(raw) else None
        is_number = isinstance(rv, (int, float)) and not isinstance(rv, bool)
        out.append(rv if is_number and c not in TEXT_COLS else v[c])
    return out


def analyse(path: str, original_name: str, user: str) -> str:
    """Steps 3-5: read the ICICI file, check the nine columns, match every row, flag duplicates. Returns the run id."""
    init()
    headers, rows, raws = read_table(path)
    raws = raws or [None] * len(rows)
    idx = {c: find_col(headers, c) for c in BANK_COLS}
    missing = [c for c, i in idx.items() if i is None]
    if missing:
        raise NachError('Upload stopped. Missing column(s) in the ICICI file: ' + ', '.join(missing))
    _, umrn_lans, all_umrn = current_map()
    out = []
    for n, (r, raw) in enumerate(zip(rows, raws, strict=True), start=1):
        v = {c: (r[idx[c]] if idx[c] < len(r) else '') for c in BANK_COLS}
        out.append(classify(v, n, _keep_original(raw, idx, v), umrn_lans, all_umrn))
    earlier = defaultdict(list)
    for p in db.rows('SELECT txn_id, run_id FROM nach_uploaded'):
        earlier[p['txn_id']].append(p['run_id'])
    mark_duplicates(out, earlier)
    rid = next_id('NR', 'nach_runs')
    dst = os.path.join(folder('runs', rid), os.path.basename(original_name))
    shutil.copy(path, dst)
    db.store_file(dst)
    db.execute(
        'INSERT INTO nach_runs(id,at,by_user,bank_file,stored,status,rows,product,maker) VALUES(?,?,?,?,?,?,?,?,?)',
        (rid, db.now(), user, original_name, dst, RunStatus.REVIEW, json.dumps(out), _product(original_name), user),
    )
    db.audit(user, rid, 'NACH file uploaded and checked', f'{original_name}: {len(out)} rows')
    _changed()
    return rid


def get_run(rid: str):
    r = db.one('SELECT * FROM nach_runs WHERE id=?', (rid,))
    if r:
        r['rows'] = json.loads(r['rows'] or '[]')
        for k in ('summary', 'decisions', 'files'):
            r[k] = json.loads(r[k]) if r[k] else None
    return r


def pending_duplicates(rid: str) -> list:
    return [r for r in get_run(rid)['rows'] if r['dup_group'] and r['ok_for_file1']]


def generate(rid: str, decisions: dict, user: str):
    """Maker step: apply the duplicate decisions, create the three files and send the run for approval.
    With approval switched off by Admin, File 1 is released straight away."""
    run = get_run(rid)
    if run['status'] != RunStatus.REVIEW:
        raise NachError('This run was already sent for approval. Upload the ICICI file again to create a new run.')
    rows = run['rows']
    for r in rows:
        if r['dup_group'] and r['ok_for_file1']:
            r['decision'] = decisions.get(str(r['n']), decisions.get(r['n'], r.get('decision', 'Exclude')))
            r['decided'] = True
    files = outputs.write_all(rows, folder('runs', rid), rid)
    for p in files:
        db.store_file(p)
    sm = summary(rows)
    dec = {str(r['n']): dict(txn=r['txn'], decision=r['decision'], reason=r['dup_reason']) for r in rows if r.get('decided')}
    db.execute(
        'UPDATE nach_runs SET status=?, rows=?, summary=?, decisions=?, files=?, done_at=?, maker=?, owner=?, comment=NULL WHERE id=?',
        (RunStatus.PENDING, json.dumps(rows), json.dumps(sm), json.dumps(dec), json.dumps(files), db.now(), user, user, rid),
    )
    db.audit(user, rid, 'NACH run sent for approval' if approval_on() else 'NACH files created', sm)
    _changed()
    if not approval_on():
        approve(rid, APPROVAL_OFF_USER)
    return sm, files


def approve(rid: str, user: str) -> None:
    """Checker step. The maker cannot approve. Records File 1 transactions so later runs flag them as duplicates."""
    run = get_run(rid)
    if run['status'] != RunStatus.PENDING:
        raise NachError('Only a run waiting for approval can be approved.')
    if user == (run.get('maker') or run['by_user']) and user != APPROVAL_OFF_USER:
        raise NachError('You sent this run, so you cannot approve it. Another Checker or Admin must approve.')
    f1 = [r for r in run['rows'] if in_file1(r)]
    clash = {c['txn_id']: c['run_id'] for c in db.rows('SELECT txn_id, run_id FROM nach_uploaded WHERE run_id<>?', (rid,))}
    again = [r['txn'] for r in f1 if r['txn'] in clash]
    if again:
        raise NachError(
            f'{len(again)} transaction(s) were approved in another run meanwhile '
            f'(e.g. {again[0]} in {clash[again[0]]}). Send this run back.'
        )
    db.executemany(
        'INSERT INTO nach_uploaded VALUES(?,?,?,?,?,?)',
        [(r['txn'], rid, r['lan'], r['amount'], r['date'], db.now()) for r in f1 if r['txn']],
    )
    db.execute('UPDATE nach_runs SET status=?, checker=?, approved_at=? WHERE id=?', (RunStatus.APPROVED, user, db.now(), rid))
    db.audit(user, rid, 'NACH run approved', f'{len(f1)} rows for AllCloud')
    _changed()


def send_back(rid: str, user: str, comment: str) -> None:
    run = get_run(rid)
    if run['status'] != RunStatus.PENDING:
        raise NachError('Only a run waiting for approval can be sent back.')
    if not (comment or '').strip():
        raise NachError('Write a comment so Operations knows what to fix.')
    rows = run['rows']
    for r in rows:
        r.pop('decided', None)
    db.execute(
        'UPDATE nach_runs SET status=?, rows=?, comment=?, files=NULL WHERE id=?',
        (RunStatus.REVIEW, json.dumps(rows), comment.strip(), rid),
    )
    db.audit(user, rid, 'NACH run sent back', comment.strip())
    _changed()


def file1_downloaded(rid: str, user: str) -> None:
    db.execute('UPDATE nach_runs SET f1_dl=1 WHERE id=?', (rid,))
    db.audit(user, rid, 'File 1 downloaded', '')
    _changed()


def file_downloaded(rid: str, user: str, label: str) -> None:
    """Every download of File 1, 2, 3 or the original is logged with the person and time."""
    if label.startswith('File 1'):
        file1_downloaded(rid, user)
    else:
        db.audit(user, rid, 'NACH file downloaded', label)


def owner(run: dict) -> str:
    """The one person who may mark this run as uploaded: whoever sent it, unless Admin handed it over."""
    return run.get('owner') or run.get('maker') or run.get('by_user') or ''


def mark_uploaded(rid: str, user: str) -> None:
    run = get_run(rid)
    if run['status'] not in (RunStatus.APPROVED, RunStatus.DONE):
        raise NachError('Only an approved run can be marked as uploaded.')
    who = owner(run)
    if user != who:
        raise NachError(f'Only {who}, who made this run, can mark it as uploaded. If they are away, Admin can hand the run over.')
    if not run.get('f1_dl'):
        raise NachError('Download File 1 first.')
    db.execute(
        'UPDATE nach_runs SET status=?, uploaded_by=?, uploaded_at=? WHERE id=?', (RunStatus.UPLOADED, user, db.now(), rid)
    )
    db.audit(user, rid, 'Marked as uploaded to AllCloud', '')
    _changed()


def hand_over(rid: str, to_user: str, admin: str, reason: str) -> None:
    """Admin only (checked by the screen): give an unfinished run to another Operations user, e.g. the maker is on leave."""
    run = get_run(rid)
    if not run or run['status'] not in (RunStatus.REVIEW, RunStatus.PENDING, RunStatus.APPROVED, RunStatus.DONE):
        raise NachError('Only an unfinished run can be handed over.')
    if not (reason or '').strip():
        raise NachError('Write the reason (e.g. on leave).')
    u = db.one('SELECT username, role, active FROM users WHERE username=?', (to_user,))
    if not u or not u['active'] or u['role'] not in ('Operations', 'Admin'):
        raise NachError('Hand the run to an active Operations user.')
    frm = owner(run)
    if to_user == frm:
        raise NachError(f'{to_user} already owns this run.')
    if to_user == run.get('checker'):
        raise NachError('The person who approved the run cannot also finish it.')
    db.execute('UPDATE nach_runs SET owner=? WHERE id=?', (to_user, rid))
    db.audit(admin, rid, 'NACH run handed over', f'from {frm} to {to_user}: {reason.strip()}')
    _changed()


def discard(rid: str, user: str, is_admin: bool, reason: str) -> None:
    """Throw away a draft (e.g. the wrong file was uploaded). It stays in the history as Discarded."""
    run = get_run(rid)
    if not run or run['status'] != RunStatus.REVIEW:
        raise NachError('Only a draft can be discarded.')
    if not is_admin and user != owner(run):
        raise NachError(f'Only {owner(run)}, who uploaded this draft, or Admin can discard it.')
    if not (reason or '').strip():
        raise NachError('Write why the draft is discarded.')
    db.execute('UPDATE nach_runs SET status=?, closed_by=?, closed_at=? WHERE id=?', (RunStatus.DISCARDED, user, db.now(), rid))
    db.audit(user, rid, 'NACH draft discarded', reason.strip())
    _changed()


def timeline(rid: str) -> list:
    """Every logged step of one run, oldest first: who did it and when."""
    return db.rows('SELECT at, username, action, detail FROM audit WHERE session_id=? ORDER BY at, rowid' if not db.PG
                   else 'SELECT at, username, action, detail FROM audit WHERE session_id=? ORDER BY at', (rid,))


def unmatched_count(rows: list) -> int:
    return len(unmatched(rows))


def export_not_found(rid: str, path: str) -> str:
    """The Review screen's 'Download unmatched list' (same content as File 3, available before approval)."""
    return outputs.file3_unmatched(get_run(rid)['rows'], path)


def history() -> list:
    init()
    out = []
    # only the columns the table shows: 'rows' holds every line of every run and made this page slow
    for r in db.rows('SELECT id, product, at, maker, by_user, checker, bank_file, summary, status FROM nach_runs ORDER BY at DESC'):
        sm = json.loads(r['summary']) if r['summary'] else {}
        out.append(
            {
                'Run': r['id'],
                'Product': r.get('product') or '',
                'Uploaded': r['at'],
                'Maker': r.get('maker') or r['by_user'],
                'Checker': r.get('checker') or '',
                'File': r['bank_file'],
                'Rows': sm.get('Total bank rows', ''),
                'Paid (00)': sm.get('Paid rows (code 00)', ''),
                'To AllCloud': sm.get('Rows ready for AllCloud', ''),
                'Amount ₹': sm.get('Amount ready for AllCloud (₹)', ''),
                'LAN not found': sm.get('Paid, LAN not found', ''),
                'Status': STATUS_TEXT.get(r['status'], r['status']),
            }
        )
    return out


_status_cache = {'at': 0.0, 'rows': None}
_STATUS_TTL = 3.0   # seconds; one screen asks several times, the database is asked once


def _statuses() -> list:
    """(id, status) of every run, newest first, shared by the sidebar, home page and live updates."""
    init()
    now = time.time()
    if _status_cache['rows'] is None or now - _status_cache['at'] > _STATUS_TTL:
        _status_cache['rows'] = db.rows('SELECT id, status FROM nach_runs ORDER BY at DESC')
        _status_cache['at'] = now
    return _status_cache['rows']


def _changed() -> None:
    """Call after any change to nach_runs so the next screen reads fresh statuses."""
    _status_cache['rows'] = None


def runs_with_status(*statuses: str) -> list:
    return [r['id'] for r in _statuses() if r['status'] in statuses]


def status_signature() -> tuple:
    """Cheap fingerprint of every run's status; changes when any run is created, sent, approved, sent back or uploaded."""
    return tuple(sorted((r['id'], r['status']) for r in _statuses()))
