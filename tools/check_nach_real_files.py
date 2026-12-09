"""Check matching on real files, on this PC only (real customer data never goes to GitHub or the test site).

Usage:
    python tools/check_nach_real_files.py MASTER.xlsx ICICI_FILE.xlsx [ICICI_FILE2.xlsx ...] [--emi] [--out report.xlsx]

If an ICICI file has the client's own "Lan" column (e.g. an XLOOKUP from the EMI DUE file), every row is compared
with it: same LAN / different LAN / client #N/A but we found one / client blank.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.pop('DATABASE_URL', None)
sys.path.insert(0, ROOT)

from openpyxl import Workbook, load_workbook  # noqa: E402

from engine import db  # noqa: E402


def client_lans(path: str) -> dict:
    """Transaction ID -> value of a 'Lan' column, if the file has one."""
    ws = load_workbook(path, data_only=True).worksheets[0]
    head = [str(c.value or '').strip().lower() for c in ws[1]]
    if 'lan' not in head or 'transaction id' not in head:
        return {}
    li, ti = head.index('lan'), head.index('transaction id')
    return {str(r[ti]).strip(): (str(r[li]).strip() if r[li] is not None else '') for r in ws.iter_rows(min_row=2, values_only=True)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('master')
    ap.add_argument('icici', nargs='+')
    ap.add_argument('--emi', action='store_true', help='master is an EMI DUE file (sheet MAIN, B = LAN, R = reference)')
    ap.add_argument('--out', default='nach_matching_check.xlsx')
    a = ap.parse_args()

    work = tempfile.mkdtemp()
    db.BASE, db.DB_PATH = work, os.path.join(work, 'check.db')
    from engine import nach

    res = nach.master_add(a.master, os.path.basename(a.master), 'check', 'emi' if a.emi else 'sheet')
    print(f'Master: {res["read"]} rows · {res["repeated"]} repeated · {len(res["conflicts"])} conflicts · {res["skipped"]} skipped')

    wb = Workbook()
    wb.remove(wb.active)
    for path in a.icici:
        name = os.path.basename(path)
        rows = nach.get_run(nach.analyse(path, name, 'check'))['rows']
        sm = nach.summary(rows)
        print(f'\n{name}')
        for k, v in sm.items():
            print(f'  {k}: {v}')
        truth = client_lans(path)
        verdicts = Counter()
        ws = wb.create_sheet(name[:28])
        ws.append(['Row', 'UMRN', 'Transaction ID', 'Status', 'Reason Code', 'Our LAN', 'Matching Status', 'Client Lan', 'Verdict'])
        for r in rows:
            c = truth.get(r['txn'], None)
            if c is None:
                v = ''
            elif c in ('', 'None'):
                v = 'client blank'
            elif c.startswith('#'):
                v = 'client #N/A, we found ' + r['lan'] if r['lan'] else 'both not found'
            else:
                v = 'SAME' if c == r['lan'] else 'DIFFERENT'
            if v:
                verdicts[v.split(',')[0]] += 1
            ws.append([r['n'], r['umrn'], r['txn'], r['status'], r['code'], r['lan'], r['match'], c or '', v])
        if truth:
            print('  vs client Lan column:', dict(verdicts))
    wb.save(a.out)
    shutil.rmtree(work, ignore_errors=True)
    print(f'\nRow-by-row report: {a.out}')


if __name__ == '__main__':
    main()
