"""Readers for the ICICI bank statement and the AllCloud collection report."""
import re
from datetime import datetime
import pandas as pd


class InputError(Exception):
    pass


def _read_any(path):
    p = path.lower()
    if p.endswith('.csv'):
        return pd.read_csv(path, header=None, dtype=str, keep_default_na=False)
    if p.endswith('.xls'):
        return pd.read_excel(path, header=None, dtype=str, keep_default_na=False, engine=None)
    return pd.read_excel(path, header=None, dtype=str, keep_default_na=False)


def _find_col(headers, names):
    norm = [str(h).strip().lower() for h in headers]
    for n in names:
        n = n.strip().lower()
        if n in norm:
            return norm.index(n)
    for n in names:  # loose match
        n = n.strip().lower()
        for i, h in enumerate(norm):
            if n and n in h:
                return i
    return None


def parse_date(v, formats):
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    s = s.split(' 00:00:00')[0]
    for f in formats + ['%Y-%m-%d %H:%M:%S']:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def parse_amount(v):
    if v is None:
        return None
    s = str(v).replace(',', '').replace('₹', '').replace('INR', '').strip()
    if s in ('', '-', 'nan', 'None'):
        return None
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def read_bank(path, cfg):
    """Returns (rows, problems, period). Every row is kept and classified."""
    bc = cfg['bank']
    df = _read_any(path)
    hdr_idx = None
    for i in range(min(len(df), 60)):
        line = ' | '.join(str(x) for x in df.iloc[i].tolist())
        if all(k.lower() in line.lower() for k in bc['header_must_contain']):
            hdr_idx = i
            break
    if hdr_idx is None:
        raise InputError('Bank statement: could not find the header row (expected columns: ' + ', '.join(bc['header_must_contain']) + ').')
    headers = df.iloc[hdr_idx].tolist()
    col = {k: _find_col(headers, v) for k, v in bc['columns'].items()}
    missing = [k for k in ('txn_date', 'remarks', 'debit', 'credit') if col[k] is None]
    if missing:
        raise InputError('Bank statement: required columns not found: ' + ', '.join(missing))
    utr_re = re.compile(cfg['utr_regex'])
    out, problems = [], []
    for i in range(hdr_idx + 1, len(df)):
        r = df.iloc[i].tolist()
        if not any(str(x).strip() for x in r):
            continue
        get = lambda k: r[col[k]] if col[k] is not None else ''
        txn = parse_date(get('txn_date'), bc['date_formats'])
        val = parse_date(get('value_date'), bc['date_formats']) if col['value_date'] is not None else txn
        remarks = str(get('remarks')).strip()
        dr, cr = parse_amount(get('debit')), parse_amount(get('credit'))
        if txn is None and not remarks:
            continue  # footer / blank
        if txn is None:
            problems.append(f'Row {i + 1}: transaction date not readable ("{get("txn_date")}")')
        if dr and dr > 0:
            cls, utr, mode = 'Debit', None, None
        elif cr and cr > 0:
            up = remarks.upper()
            if any(up.startswith(p.upper()) for p in bc['collection_remark_prefixes']):
                m = utr_re.search(remarks)
                cls, utr, mode = ('Eligible collection credit' if m else 'Non-collection credit'), (m.group(0) if m else None), 'UPI'
            else:
                cls, utr, mode = 'Non-collection credit', None, None
        else:
            cls, utr, mode = 'Non-collection credit', None, None
        out.append(dict(row_no=len(out) + 1, value_date=str(val) if val else '', txn_date=str(txn) if txn else '', remarks=remarks,
                        debit=dr or 0.0, credit=cr or 0.0, classification=cls, utr=utr, mode=mode))
    if not out:
        raise InputError('Bank statement: no transaction rows found under the header.')
    dates = sorted(r['txn_date'] for r in out if r['txn_date'])
    period = f'{dates[0]} to {dates[-1]}' if dates else ''
    return out, problems, period


def read_allcloud(path, cfg):
    ac = cfg['allcloud']
    df = _read_any(path)
    hdr_idx = None
    for i in range(min(len(df), 30)):
        heads = df.iloc[i].tolist()
        if _find_col(heads, ac['columns']['lan']) is not None and _find_col(heads, ac['columns']['amount']) is not None:
            hdr_idx = i
            break
    if hdr_idx is None:
        raise InputError('AllCloud report: could not find the header row (needs LAN/AgreementNo and Received Amount columns).')
    headers = df.iloc[hdr_idx].tolist()
    col = {k: _find_col(headers, v) for k, v in ac['columns'].items()}
    missing = [k for k in ('lan', 'date', 'amount', 'utr') if col[k] is None]
    if missing:
        raise InputError('AllCloud report: required columns not found: ' + ', '.join(missing))
    out, problems = [], []
    for i in range(hdr_idx + 1, len(df)):
        r = df.iloc[i].tolist()
        if not any(str(x).strip() for x in r):
            continue
        d = parse_date(r[col['date']], ac['date_formats'])
        if d is None:
            problems.append(f'Row {i + 1}: date not readable ("{r[col["date"]]}")')
        out.append(dict(row_no=len(out) + 1, lan=str(r[col['lan']]).strip().upper(), date=str(d) if d else '',
                        amount=parse_amount(r[col['amount']]), utr=re.sub(r'\s+', '', str(r[col['utr']])),
                        mode=str(r[col['mode']]).strip() if col['mode'] is not None else '',
                        raw={str(h): str(v) for h, v in zip(headers, r)}))
    return out, problems
