"""The three output files of a UPI result.

  Matching File      every bank credit with its result, LAN, customer, screenshot and the reason; a second sheet
                     with every screenshot and what became of it; a summary sheet
  AllCloud Upload    'Ready to upload' rows only, in AllCloud's FinancePayments layout (as Ops upload it today)
  Exception File     the credits a person must still look at, with the possible LANs, and the unused screenshots
"""

from __future__ import annotations

import os
from datetime import datetime

from openpyxl import Workbook

from ..nach.excel import style
from .rules import ASSET_TYPE, CHANNEL, LEDGER, PAYMENT_MODE, PAYMENT_TYPE, UPLOAD_COLS, UPLOAD_SHEET, Shot, Status, voucher

MATCH_COLS = ['Row', 'Bank', 'Credit date', 'Time', 'Amount', 'UTR', 'Payer UPI ID', 'Result', 'LAN', 'Product',
              'Customer (Due Report)', 'How the LAN was found', 'Note', 'Screenshot', 'Chosen by', 'Bank remark']
SHOT_COLS = ['Screenshot', 'Group', 'Sent at', 'Sent by', 'UTR', 'Amount', 'Paid on', 'What happened', 'Bank row', 'Caption']


def _dmy(d: str) -> str:
    return f'{d[8:10]}-{d[5:7]}-{d[:4]}' if len(d or '') >= 10 else ''


def matching_file(rows: list, shots: list, summary: dict, path: str) -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Matching'
    ws.append(MATCH_COLS)
    for r in rows:
        ws.append([r['n'], r['bank'], _dmy(r['date']), r['time'], r['amount'], r['utr'], r['vpa'], r['status'], r['lan'],
                   r['product'], r['customer'], r['how'], r['note'], r['shot'], r.get('decided_by', ''), r['remark']])
    style(ws, text=True)
    for row in ws.iter_rows(min_row=2):
        row[4].number_format = '#,##0.00'
    _shots_sheet(wb.create_sheet('Screenshots'), shots)
    s = wb.create_sheet('Summary')
    s.append(['Item', 'Value'])
    for k, v in summary.items():
        s.append([k, v])
    style(s)
    wb.save(path)
    return path


def _shots_sheet(ws, shots: list) -> None:
    ws.append(SHOT_COLS)
    for s in shots:
        o = s.get('ocr') or {}
        what = s.get('state', '') + (f" (first: {s['dup_of']})" if s.get('dup_of') else '')
        ws.append([s.get('img_id', ''), s.get('grp', ''), s.get('ts', ''), s.get('sender', ''),
                   o.get('utr') or ('cut off' if o.get('utr_cut') else ''), o.get('amount'), _dmy(o.get('date', '')), what,
                   s.get('credit', ''), (s.get('caption') or '')[:200]])
    style(ws, text=True)


def upload_file(rows: list, path: str) -> str:
    """AllCloud FinancePayments: AssetNo as text, amount as a number (#,##0.00), Received Date as a real date."""
    wb = Workbook()
    ws = wb.active
    ws.title = UPLOAD_SHEET
    ws.append(UPLOAD_COLS)
    for r in rows:
        if r['status'] != Status.READY:
            continue
        ref = voucher(r['utr'])
        ws.append([ASSET_TYPE, r['lan'], r['amount'], datetime.strptime(r['date'], '%Y-%m-%d'), LEDGER.get(r['bank'], r['bank']),
                   None, ref, PAYMENT_TYPE, ref, PAYMENT_MODE, CHANNEL, None, None, None, None, None, None])
    style(ws)
    for row in ws.iter_rows(min_row=2):
        row[1].number_format = '@'
        row[2].number_format = '#,##0.00'
        row[3].number_format = 'dd/mm/yyyy'
    ws.column_dimensions['D'].width = 14
    wb.save(path)
    return path


def exception_file(rows: list, shots: list, path: str) -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Exceptions'
    ws.append(['Row', 'Credit date', 'Amount', 'UTR', 'Payer UPI ID', 'Why', 'Possible LAN 1', 'Possible LAN 2',
               'Possible LAN 3', 'Screenshot', 'Bank remark'])
    for r in rows:
        if r['status'] not in (Status.EXCEPTION, Status.LEFT_OUT):
            continue
        sug = [f"{s['lan']} {s['name']}".strip() for s in r.get('suggestions') or []][:3]
        ws.append([r['n'], _dmy(r['date']), r['amount'], r['utr'], r['vpa'],
                   (r['note'] if r['status'] == Status.EXCEPTION else f"Left out: {r['note']}"), *(sug + [''] * 3)[:3],
                   r['shot'], r['remark']])
    style(ws, text=True)
    _shots_sheet(wb.create_sheet('Unused screenshots'), [s for s in shots if s.get('state') != Shot.USED])
    wb.save(path)
    return path


def write_all(rows: list, shots: list, summary: dict, folder: str, rid: str) -> list:
    """[matching, upload, exceptions] paths; the result id is in every name."""
    return [
        matching_file(rows, shots, summary, os.path.join(folder, f'Matching_File_{rid}.xlsx')),
        upload_file(rows, os.path.join(folder, f'AllCloud_Upload_{rid}.xlsx')),
        exception_file(rows, shots, os.path.join(folder, f'Exception_File_{rid}.xlsx')),
    ]
