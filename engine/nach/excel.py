"""Reading and writing Excel / CSV files exactly as the bank and Mantra use them."""

from __future__ import annotations

import csv
from datetime import date, datetime

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .rules import NachError

HEADER_FILL = '006668'   # Mantra Monsoon


def cell_text(v, fmt: str = '') -> str:
    """Text exactly as the file shows it (keeps '00', leading zeros and long numbers)."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, int) and fmt and set(fmt) <= set('0') and len(fmt) > len(str(v)):
            return str(v).zfill(len(fmt))  # e.g. Reason Code 0 formatted "00"
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.strftime('%d-%m-%Y')
    return str(v).strip()


def norm(v) -> str:
    """Upper-case text of a cell for comparing codes (LAN, UMRN)."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return '' if v is None else str(v).strip().upper()


def read_table(path: str):
    """Returns (headers, rows as text lists, raw values or None). The header is the first row with two filled cells."""
    if path.lower().endswith('.csv'):
        with open(path, newline='', encoding='utf-8-sig') as f:
            data = list(csv.reader(f))
        if not data:
            raise NachError('The file is empty.')
        rows = [[c.strip() for c in r] for r in data[1:] if any(x.strip() for x in r)]
        return [h.strip() for h in data[0]], rows, None
    ws = load_workbook(path, data_only=True).worksheets[0]
    rows = list(ws.iter_rows())
    if not rows:
        raise NachError('The file is empty.')
    hi = next((i for i, r in enumerate(rows[:20]) if sum(1 for c in r if c.value not in (None, '')) >= 2), 0)
    headers = [cell_text(c.value) for c in rows[hi]]
    out, raw = [], []
    for r in rows[hi + 1 :]:
        vals = [cell_text(c.value, c.number_format) for c in r]
        if any(vals):
            out.append(vals)
            raw.append([c.value for c in r])
    return headers, out, raw


def sheet_rows(path: str, sheet: str | None = None) -> dict:
    """All sheets (or one) as {name: list of row value lists}. Supports .xlsx/.xlsm and .xlsb."""
    out = {}
    if path.lower().endswith('.xlsb'):
        from pyxlsb import open_workbook

        with open_workbook(path) as wb:
            for name in wb.sheets:
                if sheet and name != sheet:
                    continue
                with wb.get_sheet(name) as sh:
                    out[name] = [[c.v for c in r] for r in sh.rows()]
        return out
    wb = load_workbook(path, data_only=True, read_only=True)
    for ws in wb.worksheets:
        if sheet and ws.title != sheet:
            continue
        out[ws.title] = [list(r) for r in ws.iter_rows(values_only=True)]
    return out


def find_col(headers: list, name: str):
    """Column index of a heading, ignoring case, spaces and underscores (None if absent)."""
    key = name.strip().lower().replace(' ', '_')
    norm_h = [h.strip().lower().replace(' ', '_') for h in headers]
    return norm_h.index(key) if key in norm_h else None


def style(ws, text: bool = False) -> None:
    """Teal header row, sensible widths, frozen header and filters."""
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor=HEADER_FILL)
        c.alignment = Alignment(vertical='center')
    for i, col in enumerate(ws.columns, 1):
        w = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[get_column_letter(i)].width = min(max(w + 2, 10), 50)
    if text:
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, str):
                    c.number_format = '@'
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
