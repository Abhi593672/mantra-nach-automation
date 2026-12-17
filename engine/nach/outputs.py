"""Section 5: the three output files."""

from __future__ import annotations

import os
from datetime import datetime

from openpyxl import Workbook, load_workbook

from .excel import style
from .matching import in_file1, unmatched
from .rules import (
    ASSET_TYPE,
    BANK_COLS,
    CHANNEL,
    LEDGER,
    PAYMENT_MODE,
    PAYMENT_TYPE,
    RECEIVED_DATE_FORMAT,
    UPLOAD_COLS,
    UPLOAD_STATUS,
    Match,
    voucher,
)


def file1_allcloud(rows: list, path: str) -> str:
    """File 1: successful (00) rows with a matched LAN and any duplicate decision = Include. Exact AllCloud columns."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Upload'
    ws.append(UPLOAD_COLS)
    for r in rows:
        if in_file1(r):
            received = datetime.strptime(r['date'], '%d-%m-%Y')
            ws.append(
                [
                    ASSET_TYPE,
                    r['lan'],
                    r['amount'],
                    received,
                    LEDGER,
                    None,
                    voucher(r['date']),
                    PAYMENT_TYPE,
                    None,
                    PAYMENT_MODE,
                    CHANNEL,
                    None,
                    None,
                    None,
                    None,
                    UPLOAD_STATUS,
                    None,
                ]
            )
    style(ws)
    for row in ws.iter_rows(min_row=2):
        row[1].number_format = '@'
        row[2].number_format = '#,##0.00'
        row[3].number_format = RECEIVED_DATE_FORMAT
    ws.column_dimensions['D'].width = 14
    wb.save(path)
    return path


def _why_not(r: dict) -> str:
    why = []
    if r['match'] != Match.MATCHED:
        why.append(r['match'] + (f' ({r["match_note"]})' if r.get('match_note') else ''))
    if not r['success']:
        why.append(f'Not paid: Reason Code {r.get("code") or "blank"} ({r["status"] or "blank"})')
    why += r['problems']
    if r['dup_group'] and r['ok_for_file1']:
        why.append(f'Duplicate: {r["dup_reason"]} -> {r.get("decision")}')
    return '; '.join(why)


def file2_with_lan(rows: list, path: str) -> str:
    """File 2: every original row, the nine columns unchanged, LAN ID added as the tenth column.
    A second sheet explains for every row whether it went to File 1 and why not."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'ICICI with LAN'
    ws.append(BANK_COLS + ['LAN ID'])
    for r in rows:
        ws.append(list(r['orig']) + [r['lan']])
    style(ws, text=True)
    notes = wb.create_sheet('Processing notes')
    notes.append(['Bank row', 'Transaction ID', 'Status', 'LAN ID', 'Matching Status', 'In File 1?', 'Why not / note'])
    for r in rows:
        notes.append([r['n'], r['txn'], r['status'], r['lan'], r['match'], 'Yes' if in_file1(r) else 'No', _why_not(r)])
    style(notes, text=True)
    wb.save(path)
    return path


def file3_unmatched(rows: list, path: str) -> str:
    """File 3: every row without a valid LAN, whatever the status; nine columns + LAN ID (blank) + Matching Status.
    Created even when there are no unmatched rows (headers only)."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Unmatched UMRN'
    ws.append(BANK_COLS + ['LAN ID', 'Matching Status'])
    for r in unmatched(rows):
        ws.append(list(r['orig']) + ['', r['match']])
    style(ws, text=True)
    wb.save(path)
    return path


def write_all(rows: list, folder: str, rid: str) -> list:
    return [
        file1_allcloud(rows, os.path.join(folder, f'File1_AllCloud_Collection_Upload_{rid}.xlsx')),
        file2_with_lan(rows, os.path.join(folder, f'File2_ICICI_Collection_with_LAN_{rid}.xlsx')),
        file3_unmatched(rows, os.path.join(folder, f'File3_Unmatched_UMRN_Report_{rid}.xlsx')),
    ]


def file1_for_checking(file1_path: str, path: str) -> str:
    """A copy of File 1 the Checker may download BEFORE approval. The first sheet says it is not approved, so the
    copy fails if anyone tries to upload it into AllCloud; the 17 columns are on the second sheet."""
    src = load_workbook(file1_path, read_only=True).active
    wb = Workbook()
    note = wb.active
    note.title = 'NOT APPROVED'
    for line in ('Draft for checking. NOT APPROVED.', 'Do not upload this file into AllCloud.',
                 'After approval, Operations downloads the real File 1 from the portal.'):
        note.append([line])
    note.column_dimensions['A'].width = 70
    ws = wb.create_sheet('File 1 (for checking)')
    for row in src.iter_rows(values_only=True):
        ws.append(list(row))
    style(ws)
    wb.save(path)
    return path
