"""Processing history: find past runs by date / product / status and download their files.

One run's files, or every file of the filtered runs as one ZIP:
    Summary.xlsx                         one row per run
    Combined_File1_AllCloud_Upload.xlsx  every approved File 1 row of the period (for checks and audit)
    <date>/<run> (<product>)/            File 1 (approved runs only), File 2, File 3, the original ICICI file
"""

from __future__ import annotations

import json
import os
import zipfile
from datetime import date, timedelta

from openpyxl import Workbook

from .. import db
from .excel import style
from .outputs import file1_allcloud
from .rules import STATUS_TEXT, RunStatus
from .store import init

COLS = ('id, product, at, maker, by_user, checker, bank_file, stored, summary, status, files, approved_at, uploaded_by, uploaded_at, '
        'done_at, comment, f1_dl, owner, closed_by, closed_at')


def find_runs(date_from: date | None = None, date_to: date | None = None, product: str = 'All',
              statuses: list | None = None, q: str = '') -> list:
    """Runs uploaded between date_from and date_to (both days included), newest first."""
    init()
    sql, args = f'SELECT {COLS} FROM nach_runs WHERE 1=1', []
    if date_from:
        sql += ' AND at >= ?'
        args.append(date_from.strftime('%Y-%m-%d'))
    if date_to:
        sql += ' AND at < ?'
        args.append((date_to + timedelta(days=1)).strftime('%Y-%m-%d'))
    if product and product != 'All':
        sql += ' AND product = ?'
        args.append(product)
    if statuses:
        sql += ' AND status IN (' + ','.join('?' * len(statuses)) + ')'
        args.extend(statuses)
    runs = []
    for r in db.rows(sql + ' ORDER BY at DESC, id DESC', args):
        r['summary'] = json.loads(r['summary']) if r['summary'] else {}
        r['files'] = json.loads(r['files']) if r['files'] else []
        runs.append(r)
    if q:
        ql = q.strip().lower()
        runs = [r for r in runs if ql in r['id'].lower() or ql in (r['bank_file'] or '').lower()]
    return runs


def totals(runs: list) -> dict:
    s = [r['summary'] for r in runs]
    return {
        'Runs': len(runs),
        'Paid rows (code 00)': sum(x.get('Paid rows (code 00)', 0) for x in s),
        'Rows to AllCloud': sum(x.get('Rows ready for AllCloud', 0) for x in s),
        'Amount to AllCloud (₹)': round(sum(x.get('Amount ready for AllCloud (₹)', 0) or 0 for x in s), 2),
        'Paid, LAN not found': sum(x.get('Paid, LAN not found', 0) for x in s),
    }


def run_files(run: dict) -> list:
    """(label, path) of every file of a run that may be downloaded now. File 1 only after approval."""
    out = []
    files = run.get('files') or []
    approved = run['status'] in RunStatus.APPROVED_STATES
    for i, label in enumerate(('File 1 · AllCloud upload', 'File 2 · ICICI with LAN', 'File 3 · Unmatched UMRN')):
        if i < len(files) and (i > 0 or approved):
            p = db.fetch_file(files[i])
            if p and os.path.exists(p):
                out.append((label, p))
    if run.get('stored'):
        p = db.fetch_file(run['stored'])
        if p and os.path.exists(p):
            out.append(('Original ICICI file', p))
    return out


def _summary_xlsx(runs: list, path: str) -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Runs'
    head = ['Date', 'Time', 'Run', 'Product', 'ICICI file', 'Maker', 'Checker', 'Status', 'Total rows', 'Paid (00)',
            'To AllCloud', 'Amount to AllCloud', 'Paid, LAN not found', 'Approved at', 'Uploaded to AllCloud by', 'Uploaded at']
    ws.append(head)
    for r in runs:
        s = r['summary']
        ws.append([r['at'][:10], r['at'][11:19], r['id'], r.get('product') or '', r['bank_file'], r.get('maker') or r['by_user'],
                   r.get('checker') or '', STATUS_TEXT.get(r['status'], r['status']), s.get('Total bank rows', ''),
                   s.get('Paid rows (code 00)', ''), s.get('Rows ready for AllCloud', ''), s.get('Amount ready for AllCloud (₹)', ''),
                   s.get('Paid, LAN not found', ''), r.get('approved_at') or '', r.get('uploaded_by') or '', r.get('uploaded_at') or ''])
    t = totals(runs)
    ws.append([])
    ws.append(['Total', '', f"{t['Runs']} runs", '', '', '', '', '', '', t['Paid rows (code 00)'], t['Rows to AllCloud'],
               t['Amount to AllCloud (₹)'], t['Paid, LAN not found']])
    style(ws)
    wb.save(path)
    return path


def build_zip(runs: list, path: str) -> tuple:
    """Every file of the given runs in one ZIP. Returns (path, number of files)."""
    work = os.path.dirname(path)
    n = 0
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(_summary_xlsx(runs, os.path.join(work, 'Summary.xlsx')), 'Summary.xlsx')
        n += 1
        approved = [r['id'] for r in runs if r['status'] in RunStatus.APPROVED_STATES]
        if approved:
            rows = []
            for rid in sorted(approved):        # oldest first, like the AllCloud uploads were done
                one = db.one('SELECT rows FROM nach_runs WHERE id=?', (rid,))
                rows.extend(json.loads(one['rows'] or '[]'))
            z.write(file1_allcloud(rows, os.path.join(work, 'Combined_File1_AllCloud_Upload.xlsx')),
                    'Combined_File1_AllCloud_Upload.xlsx')
            n += 1
        for r in runs:
            folder = f"{r['at'][:10]}/{r['id']}" + (f" ({r['product']})" if r.get('product') else '')
            for label, p in run_files(r):
                name = ('Original_' + os.path.basename(p)) if label == 'Original ICICI file' else os.path.basename(p)
                z.write(p, f'{folder}/{name}')
                n += 1
    return path, n
