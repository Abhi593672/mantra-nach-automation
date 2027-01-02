"""Bank master: every credit of every uploaded bank statement, once.

Operations uploads the statement every day (and may upload overlapping files); each credit is kept once, keyed by its
UTR (other credits: bank + date + reference + amount + remark). A run takes every credit that is still Open; while the
run is open its credits belong to it. When the run is approved each credit gets its outcome: Uploaded to AllCloud,
Already in LMS, Left out, or back to Open (an exception carries forward to the next run). A rejected or deleted run
gives its credits back as Open.
"""

from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook

from .. import db
from ..nach.excel import style
from .readers import read_bank
from .rules import MATCHED_KINDS, OLD_DAYS, Credit, Status, UpiError
from .store import init

COLS = ('ckey', 'bank', 'date', 'time', 'amount', 'remark', 'ref', 'kind', 'utr', 'vpa', 'payer', 'last4', 'ops_lan')


def ckey(c: dict, nth: int = 1) -> str:
    """One credit's key. UPI credits: the UTR. Other credits (NACH, YESF, PayU...) can look exactly alike on one day, so:
    - with the account balance after the line (raw bank downloads): bank + date + amount + remark + balance, which is
      different on every line and the same in every download, however the statements overlap;
    - without a balance column: bank + date + time + reference + amount + remark + which repeat it is (1st, 2nd...)."""
    if c.get('kind') in MATCHED_KINDS and c.get('utr'):
        return 'UTR:' + c['utr']
    base = f"{c['bank']}|{c['date']}|{c['amount']:.2f}|{(c.get('remark') or '')[:60]}"
    if c.get('balance') is not None:
        return f"{base}|bal {c['balance']:.2f}"
    return f"{base}|{c.get('time') or ''}|{c.get('ref') or ''}|#{nth}"


def keys_of(credits: list) -> list:
    """The keys of a statement's credits in order (the repeat number counts only lines that look exactly alike)."""
    seen, out = {}, []
    for c in credits:
        base = ckey(c, 0)
        seen[base] = seen.get(base, 0) + 1
        out.append(ckey(c, seen[base]))
    return out


def add_statement(path: str, bank: str, file_id: str, user: str) -> dict:
    """Add a statement's credits to the master; credits already there are skipped. Returns the counts.
    Two checks keep the master right: every line of the file must have its own key, and the master must grow by
    exactly the number of new credits. If either fails, nothing is saved."""
    init()
    credits = read_bank(path, bank)
    keys = keys_of(credits)
    upi_seen, clash = set(), []
    for k, c in zip(keys, credits, strict=True):
        if k.startswith('UTR:'):
            if k in upi_seen:
                clash.append(f"UTR {c['utr']} appears twice")
            upi_seen.add(k)
    if len(set(keys)) != len(keys) and not clash:
        clash.append('two lines could not be told apart')
    if clash:
        raise UpiError(f"This statement was not added: {clash[0]}. Upload the statement exactly as downloaded from the bank. "
                       'Nothing was saved.')
    have = {r['ckey'] for r in db.rows('SELECT ckey FROM upi.credits')}
    new = [(k, c) for k, c in zip(keys, credits, strict=True) if k not in have]
    with db.conn() as cx:
        before = cx.execute('SELECT COUNT(*) AS n FROM upi.credits').fetchone()['n']
        for k, c in new:
            status = Credit.OPEN if c['kind'] in MATCHED_KINDS else Credit.NOT_UPI
            cx.execute('INSERT INTO upi.credits(ckey, bank, date, time, amount, remark, ref, kind, utr, vpa, payer, last4, ops_lan, '
                       'file_id, added_by, added_at, status, run_id, runs, result, lan, note, updated_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (k, c['bank'], c['date'], c['time'], c['amount'], c['remark'], c['ref'], c['kind'], c['utr'], c['vpa'],
                        c['payer'], c['last4'], c['ops_lan'], file_id, user, db.now(), status, '', 0, '', '', '', db.now()))
        after = cx.execute('SELECT COUNT(*) AS n FROM upi.credits').fetchone()['n']
        if after - before != len(new):
            raise UpiError('This statement was not added: the credit count did not add up. Nothing was saved.')
    days = sorted(c['date'] for c in credits)
    return {'in_file': len(credits), 'new': len(new), 'already': len(credits) - len(new),
            'new_upi': sum(1 for _, c in new if c['kind'] in MATCHED_KINDS), 'first': days[0], 'last': days[-1]}


def _as_credit(r: dict) -> dict:
    return {k: r[k] for k in COLS if k != 'ckey'} | {'ckey': r['ckey'], 'amount': float(r['amount'] or 0)}


def open_credits() -> list:
    init()
    return db.rows("SELECT * FROM upi.credits WHERE status=? ORDER BY date, time, ckey", (Credit.OPEN,))


def counts() -> dict:
    """For the banners: how many credits, how many open, carried forward and old."""
    init()
    today = datetime.now().date()
    rows = db.rows('SELECT status, date, runs FROM upi.credits')
    open_ = [r for r in rows if r['status'] == Credit.OPEN]
    last = max((r['date'] for r in rows), default='')

    def age(d):
        try:
            return (today - datetime.strptime(d, '%Y-%m-%d').date()).days
        except ValueError:
            return 0
    return {'total': len(rows), 'last_date': last, 'open': len(open_),
            'carried': sum(1 for r in open_ if (r['runs'] or 0) > 0), 'old': sum(1 for r in open_ if age(r['date']) > OLD_DAYS)}


def take(run_id: str) -> list:
    """Give every Open credit to a new run, with the non-UPI credits not listed in a run yet (they are only listed)."""
    rows = open_credits()
    listed = db.rows("SELECT * FROM upi.credits WHERE status=? AND COALESCE(run_id,'')='' ORDER BY date, time, ckey", (Credit.NOT_UPI,))
    with db.conn() as cx:
        for r in rows:
            cx.execute('UPDATE upi.credits SET status=?, run_id=?, runs=?, updated_at=? WHERE ckey=? AND status=?',
                       (Credit.IN_RUN, run_id, (r['runs'] or 0) + 1, db.now(), r['ckey'], Credit.OPEN))
        for r in listed:
            cx.execute('UPDATE upi.credits SET run_id=?, runs=1, updated_at=? WHERE ckey=?', (run_id, db.now(), r['ckey']))
    return sorted(rows + listed, key=lambda r: (r['date'] or '', r['time'] or '', r['ckey']))


def of_run(keys: list) -> list:
    """The run's credits, in the order they were taken, numbered 1, 2, ... for the screens and files."""
    if not keys:
        return []
    found = {}
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        for r in db.rows(f"SELECT * FROM upi.credits WHERE ckey IN ({','.join('?' * len(part))})", tuple(part)):
            found[r['ckey']] = r
    out = []
    for k in keys:
        if k in found:
            c = _as_credit(found[k])
            c['n'] = len(out) + 1
            c['carried'] = (found[k]['runs'] or 0) > 1
            out.append(c)
    return out


OUTCOME = {Status.READY: Credit.APPROVED, Status.UPLOADED: Credit.UPLOADED, Status.IN_LMS: Credit.IN_LMS,
           Status.LEFT_OUT: Credit.LEFT_OUT}


def settle(run_id: str, rows: list) -> None:
    """After approval: each credit gets its outcome; exceptions (and anything not decided) go back to Open."""
    with db.conn() as cx:
        for r in rows:
            k = r.get('ckey')
            if not k or r['status'] == Status.NOT_UPI:
                continue
            st = OUTCOME.get(r['status'], Credit.OPEN)
            why = r.get('how') if r['status'] in (Status.READY, Status.IN_LMS, Status.UPLOADED) else r.get('note')
            cx.execute('UPDATE upi.credits SET status=?, run_id=?, result=?, lan=?, note=?, updated_at=? WHERE ckey=?',
                       (st, run_id, r['status'], r.get('lan') or '', (why or r.get('note') or r.get('how') or '')[:300], db.now(), k))


def uploaded(run_id: str) -> None:
    """Operations marked the run as uploaded into AllCloud: its approved credits are now uploaded."""
    db.execute('UPDATE upi.credits SET status=?, updated_at=? WHERE run_id=? AND status=?',
               (Credit.UPLOADED, db.now(), run_id, Credit.APPROVED))


def release(run_id: str) -> None:
    """A rejected or deleted run: its credits are Open again for the next run."""
    db.execute('UPDATE upi.credits SET status=?, updated_at=? WHERE run_id=? AND status=?',
               (Credit.OPEN, db.now(), run_id, Credit.IN_RUN))
    db.execute("UPDATE upi.credits SET run_id='', runs=0, updated_at=? WHERE run_id=? AND status=?", (db.now(), run_id, Credit.NOT_UPI))


def rows_for_screen(status: list | None = None, date_from: str = '', date_to: str = '', text: str = '') -> list:
    init()
    sql, args = 'SELECT * FROM upi.credits WHERE 1=1', []
    if status:
        sql += f" AND status IN ({','.join('?' * len(status))})"
        args += list(status)
    if date_from:
        sql += ' AND date >= ?'
        args.append(date_from)
    if date_to:
        sql += ' AND date <= ?'
        args.append(date_to)
    rows = db.rows(sql + ' ORDER BY date DESC, time DESC, ckey', tuple(args))
    t = (text or '').strip().lower()
    if t:
        rows = [r for r in rows if any(t in str(r.get(k) or '').lower() for k in ('utr', 'lan', 'vpa', 'remark', 'run_id', 'ref'))]
    return rows


HEAD = ['Bank', 'Credit date', 'Time', 'Amount', 'UTR', 'Payer UPI ID', 'Kind', 'Status', 'LAN', 'Last run', 'Runs', 'Note',
        'Bank remark', 'Added on']


def as_row(r: dict) -> list:
    d = r['date'] or ''
    return [r['bank'], f'{d[8:10]}-{d[5:7]}-{d[:4]}', r['time'], float(r['amount'] or 0), r['utr'], r['vpa'], r['kind'], r['status'],
            r['lan'], r['run_id'], r['runs'] or 0, r['note'], r['remark'], (r['added_at'] or '')[:16]]


def excel(rows: list) -> bytes:
    """The master (or the filtered part of it) as an Excel file."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Bank master'
    ws.append(HEAD)
    for r in rows:
        ws.append(as_row(r))
    style(ws, text=True)
    for row in ws.iter_rows(min_row=2):
        row[3].number_format = '#,##0.00'
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
