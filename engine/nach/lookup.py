"""Find any NACH transaction: by LAN, Transaction ID, Reference ID (UMRN), customer name or collection date.

Answers "which run was it in, which collection, and did it go to AllCloud?" for every match.
"""

from __future__ import annotations

import json

from .. import db
from .matching import in_file1, not_going, parse_date
from .rules import STATUS_TEXT, RunStatus
from .runs import run_label
from .store import init

MAX_RESULTS = 300


def _result(r: dict, status: str) -> str:
    """What happened to one row of a run, in plain words."""
    if in_file1(r):
        if status == RunStatus.UPLOADED:
            return 'In AllCloud'
        if status in RunStatus.APPROVED_STATES:
            return 'In File 1, approved (not yet marked uploaded)'
        if status == RunStatus.PENDING:
            return 'In File 1, waiting for approval'
        if status == RunStatus.DISCARDED:
            return 'Draft was discarded'
        return 'Will go to File 1 (draft)'
    return not_going([r])[0]['reason']


def find(q: str) -> list:
    """Every row of every run (newest first) whose LAN, Transaction ID, Reference ID or customer name contains q,
    or every row of the runs whose collection date is q (DD-MM-YYYY)."""
    init()
    q = (q or '').strip()
    if len(q) < 3:
        return []
    day = parse_date(q)
    if day:
        iso = day.strftime('%Y-%m-%d')
        runs = db.rows('SELECT id, product, status, coll_from, coll_to, n_rows, rows FROM nach_runs '
                       'WHERE coll_from <= ? AND coll_to >= ? ORDER BY at DESC', (iso, iso))
        match = lambda r: r.get('date') == day.strftime('%d-%m-%Y')  # noqa: E731
    else:
        ql = q.lower()
        runs = db.rows('SELECT id, product, status, coll_from, coll_to, n_rows, rows FROM nach_runs '
                       'WHERE lower(rows) LIKE ? ORDER BY at DESC', (f'%{ql}%',))

        def match(r):
            name = (r['orig'][3] if len(r['orig']) > 3 else '') or ''
            return any(ql in str(v).lower() for v in (r['lan'], r['txn'], r['umrn'], name))
    out = []
    for run in runs:
        label = run_label(run)
        for r in json.loads(run['rows'] or '[]'):
            if match(r):
                out.append({'Result ID': run['id'], 'Collection': label, 'Result status': STATUS_TEXT.get(run['status'], run['status']),
                            'Transaction ID': r['txn'], 'Reference ID': r['umrn'], 'LAN ID': r['lan'],
                            'Customer': r['orig'][3] if len(r['orig']) > 3 else '', 'Amount': r['amount'],
                            'Date': r['date'], 'Result': _result(r, run['status'])})
                if len(out) >= MAX_RESULTS:
                    return out
    return out
