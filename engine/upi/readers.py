"""Reading the input files exactly as the teams download them: bank statements (ICICI, AU), the Detailed Due
Reports (SBL = _BL, SGL = _VL) and the LMS collection reports.

Each reader finds its header row itself (the files start with title rows) and returns plain dicts, so matching
never depends on a file's layout.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from ..nach.excel import sheet_rows as _nach_sheet_rows
from .rules import DUE_PRODUCT, KIND_RULES, UTR_RE, Kind, UpiError


def _h(v) -> str:
    """A heading compared without case, spaces or dots: 'Customer  Contact No' -> 'customercontactno'."""
    return re.sub(r'[^a-z0-9]', '', str(v or '').lower())


def _find(headers: list, *names: str):
    keys = [_h(n) for n in names]
    hs = [_h(h) for h in headers]
    for k in keys:                       # exact heading first, then a heading that starts with it
        if k in hs:
            return hs.index(k)
    for k in keys:
        for i, h in enumerate(hs):
            if h and h.startswith(k):
                return i
    return None


def sheet_rows(path: str) -> dict:
    """All sheets as {name: rows}. Bank downloads (ICICI "DetailedStatement") often say in the file that the sheet is
    one cell big; the size written in the file is ignored so every row is read."""
    if path.lower().endswith('.xlsb'):
        return _nach_sheet_rows(path)
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=True)
    out = {}
    for ws in wb.worksheets:
        ws.reset_dimensions()
        out[ws.title] = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return out


def _sheet_with(path: str, must: tuple, scan: int = 30):
    """(headers, data rows) of the first sheet whose header row (in its first rows) has all the `must` headings."""
    try:
        books = sheet_rows(path)
    except Exception as e:
        raise UpiError('This file could not be opened. Upload the Excel file exactly as downloaded.') from e
    for rows in books.values():
        for i, r in enumerate(rows[:scan]):
            if r and all(_find(list(r), *alts) is not None for alts in must):
                data = [list(x) for x in rows[i + 1:] if x and any(v not in (None, '') for v in x)]
                return list(r), data
    return None, None


def _text(v) -> str:
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _num(v) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    t = re.sub(r'[^\d.\-]', '', str(v or ''))
    try:
        return float(t) if t not in ('', '-', '.') else None
    except ValueError:
        return None


_FORMATS = ('%d/%m/%Y %I:%M:%S %p', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y', '%d/%b/%Y', '%d-%m-%Y', '%d-%b-%Y', '%Y-%m-%d',
            '%Y-%m-%d %H:%M:%S', '%d-%m-%Y %H:%M:%S', '%d.%m.%Y', '%d/%m/%y', '%d-%b-%y', '%d %b %Y')


def parse_dt(v):
    """A date (and time) cell in any of the bank's formats -> datetime, or None."""
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    t = re.sub(r'\s+', ' ', _text(v))
    for f in _FORMATS:
        try:
            return datetime.strptime(t, f)
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- the bank remark of a UPI credit
def parse_remark(remark: str) -> dict:
    """UPI/<UTR>/<note>/<payer UPI ID>/<bank>/<ref>  or  UPI/<PAYER NAME>/<UPI ID>/<note>/<bank>/<UTR>/<ref>
    -> {utr, vpa, payer, last4}. last4: the last 4 digits of the payer's mobile when the UPI ID shows it."""
    parts = [p.strip() for p in (remark or '').split('/')]
    utr = next((p for p in parts[1:] if re.fullmatch(r'\d{12}', p)), '')
    if not utr:
        m = UTR_RE.search(remark or '')
        utr = m.group(1) if m else ''
    vpa = next((p for p in parts[1:] if '@' in p), '')
    payer = parts[1] if len(parts) > 1 and re.fullmatch(r'[A-Za-z][A-Za-z .]{2,}', parts[1] or '') and parts[1].upper() != 'UPI' else ''
    local = vpa.split('@')[0] if vpa else (parts[2] if len(parts) > 2 else '')
    m = re.search(r'(?:^|\D)(?:\d{6}|XX|xx)(\d{4})(?:-\d)?$', local) or re.fullmatch(r'(\d{10})(?:-\d)?', local)
    last4 = (m.group(1)[-4:] if m else '')
    return {'utr': utr, 'vpa': vpa.lower(), 'payer': payer.strip(), 'last4': last4}


def kind_of(remark: str) -> str:
    r = (remark or '').upper().strip()
    for kind, rx in KIND_RULES:
        if rx.search(r):
            return kind
    return Kind.OTHER


# ---------------------------------------------------------------- bank statement
REMARK = ('Transaction Remarks', 'Remarks', 'Narration', 'Description', 'Particulars', 'Transaction Particulars')
DEPOSIT = ('Deposit Amt (INR)', 'Deposit Amt', 'Deposit Amount', 'Deposit', 'Credit Amount', 'Credit', 'Cr Amount')
WITHDRAWAL = ('Withdrawal Amt (INR)', 'Withdrawal Amt', 'Withdrawal Amount', 'Withdrawal', 'Debit Amount', 'Debit')
DATE = ('Transaction Date', 'Txn Date', 'Tran Date', 'Value Date', 'Date')
POSTED = ('Transaction Posted Date', 'Posted Date', 'Transaction Posted Date & Time')
REF = ('Cheque. No./Ref. No.', 'Cheque No/Ref No', 'Ref No', 'Reference No', 'Cheque No', 'Chq/Ref No')
BALANCE = ('Balance (INR )', 'Balance (INR)', 'Balance Amt', 'Balance Amount', 'Closing Balance', 'Balance')
OPS_LAN = ('Loan', 'LAN')            # a statement Ops already worked on: their LAN (used only to measure accuracy)


def read_bank(path: str, bank: str = 'ICICI') -> list:
    """Every credit of a bank statement: [{n, bank, date, time, remark, ref, amount, kind, balance, utr, vpa, payer, last4,
    ops_lan}]. `balance` is the account balance after the line (raw downloads have it; None when the file has no balance).
    A raw download has Withdrawal and Deposit columns (only deposits are read). A worked sheet that has one amount
    column (often still headed 'Withdrawal Amt') holds credits only."""
    headers, data = _sheet_with(path, (REMARK, DATE))
    if headers is None:
        raise UpiError('This does not look like a bank statement: no "Transaction Remarks" and "Transaction Date" '
                       'columns were found. Upload the statement as downloaded from the bank.')
    i_rem, i_date, i_post, i_ref = _find(headers, *REMARK), _find(headers, *DATE), _find(headers, *POSTED), _find(headers, *REF)
    i_dep, i_wd, i_bal = _find(headers, *DEPOSIT), _find(headers, *WITHDRAWAL), _find(headers, *BALANCE)
    i_amt = i_dep if i_dep is not None else (i_wd if i_wd is not None else _find(headers, 'Amount', 'Amount (INR)'))
    if i_amt is None:
        raise UpiError('No amount column was found in the bank statement (Deposit / Credit amount).')
    i_lan = next((i for i, h in enumerate(headers) if _h(h) in ('loan', 'lan')), None)
    out = []
    for r in data:
        def cell(i, row=r):
            return row[i] if i is not None and i < len(row) else None
        amount = _num(cell(i_amt))
        when = parse_dt(cell(i_date))
        posted = parse_dt(cell(i_post))
        remark = _text(cell(i_rem))
        if not amount or amount <= 0 or not when or not remark:
            continue                       # a debit, a blank line, or the statement's closing lines
        if posted and abs((posted.date() - when.date()).days) <= 3:
            when = datetime(when.year, when.month, when.day, posted.hour, posted.minute)
        p = parse_remark(remark) if remark.upper().startswith('UPI') else {'utr': '', 'vpa': '', 'payer': '', 'last4': ''}
        lan = _text(cell(i_lan)).upper()
        out.append({'n': len(out) + 1, 'bank': bank, 'date': when.strftime('%Y-%m-%d'),
                    'time': when.strftime('%H:%M') if (when.hour or when.minute) else '',
                    'remark': remark, 'ref': _text(cell(i_ref)), 'amount': round(amount, 2), 'kind': kind_of(remark),
                    'balance': round(_num(cell(i_bal)), 2) if i_bal is not None and _num(cell(i_bal)) is not None else None,
                    **p, 'ops_lan': lan if re.fullmatch(r'[A-Z]{2,4}\d{6,}', lan) else ''})
    if not out:
        raise UpiError('No credits were found in this bank statement.')
    return out


# ---------------------------------------------------------------- Detailed Due Report
def product_of_due(file_name: str) -> str:
    m = re.search(r'_(BL|VL)(?:\.|_|$)', file_name.upper())
    return DUE_PRODUCT[m.group(1)] if m else ''


def _digits(v) -> str:
    d = re.sub(r'\D', '', _text(v))
    return d[-10:] if len(d) >= 10 else ''


def read_due(path: str, product: str) -> list:
    """Active loans: [{lan, product, name, mobile, alt_mobile, emi, overdue, executive, dpd}]."""
    headers, data = _sheet_with(path, (('Loan Number',), ('Customer Name',)))
    if headers is None:
        raise UpiError('This does not look like a Detailed Due Report: no "Loan Number" and "Customer Name" columns.')
    col = {k: _find(headers, *v) for k, v in {
        'lan': ('Loan Number',), 'name': ('Customer Name',), 'mobile': ('Customer Contact No', 'Contact No'),
        'alt_mobile': ('Alternate Contact No',), 'emi': ('Installment Amount',), 'overdue': ('Arrears In Amount',),
        'executive': ('Collection Executive',), 'dpd': ('DPD',)}.items()}
    out = []
    for r in data:
        def cell(k, row=r):
            i = col[k]
            return row[i] if i is not None and i < len(row) else None
        lan = _text(cell('lan')).upper()
        if not re.fullmatch(r'[A-Z]{2,4}\d{6,}', lan):
            continue
        out.append({'lan': lan, 'product': product, 'name': re.sub(r'\s+', ' ', _text(cell('name'))).strip(' .'),
                    'mobile': _digits(cell('mobile')), 'alt_mobile': _digits(cell('alt_mobile')),
                    'emi': _num(cell('emi')) or 0.0, 'overdue': _num(cell('overdue')) or 0.0,
                    'executive': _text(cell('executive')), 'dpd': int(_num(cell('dpd')) or 0)})
    if not out:
        raise UpiError('No loans were found in this Due Report.')
    return out


# ---------------------------------------------------------------- LMS collection report
def read_lms(path: str) -> list:
    """Entries already in LMS: [{lan, date, amount, utr, ref, ledger, channel, name}]. utr: a 12-digit UTR found in
    VoucherNo or InstrumentNo (UPI entries carry 'UPI/<UTR>/')."""
    headers, data = _sheet_with(path, (('AgreementNo',), ('TransactionDate',)))
    if headers is None:
        raise UpiError('This does not look like an LMS collection report: no "AgreementNo" and "TransactionDate" columns.')
    col = {k: _find(headers, *v) for k, v in {
        'lan': ('AgreementNo',), 'date': ('TransactionDate',), 'amount': ('AmountPaid',), 'voucher': ('VoucherNo',),
        'instrument': ('InstrumentNo',), 'ledger': ('LedgerName',), 'channel': ('Channel',), 'name': ('CustomerName',),
        'mobile': ('MobileNumber',)}.items()}
    out = []
    for r in data:
        def cell(k, row=r):
            i = col[k]
            return row[i] if i is not None and i < len(row) else None
        lan = _text(cell('lan')).upper()
        when = parse_dt(cell('date'))
        if not lan or not when:
            continue
        refs = f"{_text(cell('voucher'))} {_text(cell('instrument'))}"
        m = UTR_RE.search(refs)
        out.append({'lan': lan, 'date': when.strftime('%Y-%m-%d'), 'amount': _num(cell('amount')) or 0.0,
                    'utr': m.group(1) if m else '', 'ref': refs.strip(), 'ledger': _text(cell('ledger')),
                    'channel': _text(cell('channel')).upper(), 'name': _text(cell('name')), 'mobile': _digits(cell('mobile'))})
    return out
