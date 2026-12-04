"""ICICI NACH Collection Upload Automation (PRD Section C).

Master: LAN ID + Unique regi number (the reference number ICICI sends in Unique_Registration_Number).
        Rows are appended in Excel order and never deleted. For each LAN the number in its LAST row is used.
Run:    read the ICICI file (9 columns; extra columns such as a manual "Lan" are ignored), find the LAN,
        a row is PAID only when Reason Code = 00 and Status = "Bill Payment Successful",
        flag duplicate Transaction IDs for an Include/Exclude decision, then create the three files.
"""
import json, os, re, shutil
from collections import defaultdict
from datetime import datetime, date
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from . import db

BANK_COLS = ['Unique_Registration_Number', 'Transaction ID', 'Presentment Mode', 'Customer Name', 'Amount', 'Date', 'Status',
             'Reason Code', 'Reason description']
LEDGER = 'ICICI Bank'
def approval_on():
    """Maker-checker approval before File 1 (Admin setting, on by default)."""
    return db.get_setting('nach_approval', 'on') == 'on'


def voucher_bank():
    """Voucher ending, set by Admin (ICIC as in the AllCloud template, or ICICI)."""
    return db.get_setting('nach_voucher_bank', os.environ.get('NACH_VOUCHER_BANK', 'ICIC'))


def voucher(date_text):
    return f'TPSL-{date_text}-NACH5287-{voucher_bank()}'
SUCCESS_STATUS = 'bill payment successful'
REF_HEADERS = ('unique regi number', 'unique registration number', 'unique reg number', 'reference number', 'ref no',
               'umrn number', 'umrn', 'umrn no')
UPLOAD_COLS = ['AssetType', 'AssetNo', 'Received Amount', 'Received Date', 'Ledger Name', 'Late Payment', 'Voucher Number',
               'Payment Type', 'Cheque No', 'Mode of Payment', 'Channel', 'Comments', 'Interest Amount', 'LPI Discount',
               'Collection Charges', 'Upload Status', 'Error Message']
DATE_FORMATS = ['%d-%m-%Y %H:%M:%S', '%d/%m/%Y %H:%M:%S', '%d-%m-%Y', '%d/%m/%Y', '%Y-%m-%d', '%d-%b-%Y', '%d %b %Y', '%d.%m.%Y', '%d-%m-%y', '%d/%m/%y', '%Y-%m-%d %H:%M:%S']

SCHEMA = """
CREATE TABLE IF NOT EXISTS nach_master(seq INTEGER PRIMARY KEY AUTOINCREMENT, lan TEXT, umrn TEXT, batch TEXT, file TEXT, by_user TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS nach_batches(id TEXT PRIMARY KEY, file TEXT, by_user TEXT, at TEXT, added INTEGER, skipped INTEGER, notes TEXT);
CREATE TABLE IF NOT EXISTS nach_runs(id TEXT PRIMARY KEY, at TEXT, by_user TEXT, bank_file TEXT, stored TEXT, status TEXT,
  rows TEXT, summary TEXT, decisions TEXT, files TEXT, done_at TEXT);
CREATE TABLE IF NOT EXISTS nach_uploaded(txn_id TEXT, run_id TEXT, lan TEXT, amount REAL, date TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS nach_conflicts(batch TEXT, ref TEXT, lan_master TEXT, lan_file TEXT, at TEXT);
"""
LAN_RE = re.compile(r'^[A-Z]{2,12}[0-9][A-Z0-9]{4,}$')   # MCL…, BHN…, WCARPLUNS… (letters then digits)
EMI_SHEET, EMI_LAN_COL, EMI_REF_COL = 'MAIN', 1, 17          # EMI DUE file: sheet MAIN, column B = LAN, column R = reference number
STATUS_TEXT = {'REVIEW': 'Draft', 'PENDING': 'Waiting for approval', 'APPROVED': 'Approved', 'DONE': 'Approved', 'UPLOADED': 'Uploaded to AllCloud'}


class NeedColumns(Exception):
    """The EMI DUE layout was not recognised: the user must pick the sheet and the two columns once."""
    def __init__(self, msg, sheets):
        super().__init__(msg)
        self.sheets = sheets   # {sheet name: [(column index, header text / sample)]}


class NachError(Exception):
    pass


_ready = False


def init():
    global _ready
    if _ready:
        return
    db.init()
    with db.conn() as c:
        c.executescript(SCHEMA)
    db.add_columns('nach_runs', [('product', 'TEXT'), ('maker', 'TEXT'), ('checker', 'TEXT'), ('approved_at', 'TEXT'), ('comment', 'TEXT'),
                                 ('uploaded_by', 'TEXT'), ('uploaded_at', 'TEXT'), ('f1_dl', 'INTEGER DEFAULT 0')])
    db.add_columns('nach_batches', [('source', 'TEXT'), ('rows_read', 'INTEGER'), ('known', 'INTEGER'), ('conflicts', 'INTEGER')])
    _ready = True


def _dir(*p):
    d = os.path.join(db.BASE, 'nach', *p)
    os.makedirs(d, exist_ok=True)
    return d


def _cell_text(v, fmt=''):
    """Text exactly as the bank file shows it (keeps '00', leading zeros and long numbers)."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, int) and fmt and set(fmt) <= set('0') and len(fmt) > len(str(v)):
            return str(v).zfill(len(fmt))  # e.g. Status 0 formatted "00"
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.strftime('%d-%m-%Y')
    return str(v).strip()


def _read_table(path):
    """Returns (headers, rows as list of text lists, raw values). Supports .xlsx and .csv."""
    if path.lower().endswith('.csv'):
        import csv
        with open(path, newline='', encoding='utf-8-sig') as f:
            data = [r for r in csv.reader(f)]
        if not data:
            raise NachError('The file is empty.')
        return [h.strip() for h in data[0]], [[c.strip() for c in r] for r in data[1:] if any(x.strip() for x in r)], None
    wb = load_workbook(path, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows())
    if not rows:
        raise NachError('The file is empty.')
    # header = first row that has at least two non-empty cells
    hi = next((i for i, r in enumerate(rows[:20]) if sum(1 for c in r if c.value not in (None, '')) >= 2), 0)
    headers = [_cell_text(c.value) for c in rows[hi]]
    out, raw = [], []
    for r in rows[hi + 1:]:
        vals = [_cell_text(c.value, c.number_format) for c in r]
        if any(vals):
            out.append(vals); raw.append([c.value for c in r])
    return headers, out, raw


def _find(headers, name):
    norm = [h.strip().lower().replace(' ', '_') for h in headers]
    key = name.strip().lower().replace(' ', '_')
    return norm.index(key) if key in norm else None


def _next_id(prefix, table):
    day = datetime.now().strftime('%Y%m%d')
    n = len(db.rows(f"SELECT id FROM {table} WHERE id LIKE ?", (f'{prefix}-{day}-%',))) + 1
    return f'{prefix}-{day}-{n:03d}'


# ------------------------------------------------------------------ master
def master_template(path):
    wb = Workbook(); ws = wb.active; ws.title = 'Master'
    ws.append(['LAN ID', 'Unique regi number'])
    for c in ws[1]: c.font = Font(bold=True)
    ws.column_dimensions['A'].width = 18; ws.column_dimensions['B'].width = 28
    wb.save(path); return path


def _sheet_rows(path, sheet=None):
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


def _txt(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return '' if v is None else str(v).strip().upper()


def _pairs_from(rows, li, ri):
    """Returns (pairs, skipped). skipped = rows with a LAN but no reference number: (Excel row, LAN, reference, reason)."""
    pairs, skipped = [], []
    for n, r in enumerate(rows, start=1):
        lan = _txt(r[li]) if li < len(r) else ''
        ref = _txt(r[ri]) if ri < len(r) else ''
        if LAN_RE.match(lan) and ref:
            pairs.append((lan, ref))
        elif LAN_RE.match(lan):
            skipped.append((n, lan, ref, 'Reference number blank'))
    return pairs, skipped


def _column_choices(sheets):
    """For the 'pick the columns' fallback: header text or a sample value for each column of each sheet."""
    out = {}
    for name, rows in sheets.items():
        width = max((len(r) for r in rows[:30]), default=0)
        cols = []
        for i in range(width):
            vals = [_txt(r[i]) for r in rows[:30] if i < len(r) and _txt(r[i])]
            from openpyxl.utils import get_column_letter as L
            cols.append((i, f'{L(i + 1)} · ' + (vals[0][:30] if vals else '(empty)') + (f'  e.g. {vals[1][:20]}' if len(vals) > 1 else '')))
        out[name] = cols
    return out


def read_master_file(path, mode, cols=None):
    """Returns (pairs, description, skipped rows). mode 'emi' = EMI DUE file, 'sheet' = two-column master.
    cols = (sheet name, LAN column index, reference column index) when the user picked them."""
    if cols:
        sheet, li, ri = cols
        rows = _sheet_rows(path, sheet).get(sheet, [])
        pairs, skipped = _pairs_from(rows, li, ri)
        if not pairs:
            raise NachError('No LAN values (e.g. MCL…, BHN…) found in the chosen column.')
        return pairs, f'Sheet {sheet} · chosen columns', skipped
    if mode == 'emi':
        sheets = _sheet_rows(path)
        main = next((n for n in sheets if n.strip().upper() == EMI_SHEET), None)
        if main:
            rows = sheets[main]
            filled = [r for r in rows if EMI_LAN_COL < len(r) and _txt(r[EMI_LAN_COL])]
            pairs, skipped = _pairs_from(rows, EMI_LAN_COL, EMI_REF_COL)
            if pairs and len(pairs) >= 0.5 * max(len(filled) - 1, 1):
                return pairs, f'Sheet {main} found · column B = LAN · column R = reference number', skipped
        raise NeedColumns('The EMI DUE layout was not recognised (sheet MAIN, column B = LAN, column R = reference number). '
                          'Pick the sheet and the two columns once.', _column_choices(sheets))
    headers, rows, _ = _read_table(path)
    li = next((i for i, h in enumerate(headers) if h.strip().lower() in ('lan id', 'lan', 'lan_id', 'agreementno', 'agreement no')), None)
    ui = next((i for i, h in enumerate(headers) if ' '.join(h.strip().lower().replace('_', ' ').split()) in REF_HEADERS), None)
    if li is None or ui is None:
        raise NachError('Master sheet must have two columns: "LAN ID" and "Unique regi number". Found: ' + ', '.join(h for h in headers if h))
    pairs, skipped = [], []
    for n, r in enumerate(rows, start=2):   # row 1 = headings
        l = (r[li] if li < len(r) else '').strip().upper()
        u = (r[ui] if ui < len(r) else '').strip().upper()
        if l and u:
            pairs.append((l, u))
        elif l or u:
            skipped.append((n, l, u, 'Reference number blank' if l else 'LAN ID blank'))
    return pairs, 'Columns LAN ID and Unique regi number found', skipped


def master_add(path, original_name, user, mode='sheet', cols=None):
    """Adds LAN <-> reference number rows. Exact pairs already current are not added again ('already known');
    a reference number that another LAN currently has is added but reported as a conflict (it is then not used for matching)."""
    init()
    pairs, desc, skipped = read_master_file(path, mode, cols)
    if not pairs:
        raise NachError('No valid rows found in the file.' + (f' {len(skipped)} row(s) had a LAN or a reference number missing.' if skipped else ''))
    lan_cur, umrn_lans, _ = current_map()
    seen, new, known, conflicts = set(), [], 0, []
    in_file = defaultdict(set)
    for lan, ref in pairs:
        in_file[ref].add(lan)
    for lan, ref in pairs:
        if (lan, ref) in seen:
            continue
        seen.add((lan, ref))
        if lan_cur.get(lan) == ref:
            known += 1
            continue
        others = [l for l in umrn_lans.get(ref, []) if l != lan] + [l for l in in_file[ref] if l != lan]
        if others and ref not in {c[0] for c in conflicts}:
            conflicts.append((ref, ', '.join(sorted(set(others))), lan))
        new.append((lan, ref))
    bid = _next_id('MB', 'nach_batches')
    dst = os.path.join(_dir('master'), f'{bid}_{os.path.basename(original_name)}')
    shutil.copy(path, dst); db.store_file(dst)
    at = db.now()
    source = 'EMI DUE file' if mode == 'emi' else 'Master sheet'
    with db.conn() as c:  # one transaction: all rows of the batch or none
        c.execute('INSERT INTO nach_batches(id,file,by_user,at,added,skipped,notes,source,rows_read,known,conflicts) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  (bid, original_name, user, at, len(new), len(skipped), desc, source, len(pairs), known, len(conflicts)))
        c.executemany('INSERT INTO nach_master(lan,umrn,batch,file,by_user,at) VALUES(?,?,?,?,?,?)', [(l, u, bid, original_name, user, at) for l, u in new])
        c.executemany('INSERT INTO nach_conflicts VALUES(?,?,?,?,?)', [(bid, r, a, b, at) for r, a, b in conflicts])
    db.audit(user, bid, 'NACH master rows added', f'{source} {original_name}: {len(pairs)} read, {len(new)} new, {known} known, {len(conflicts)} conflicts, {len(skipped)} skipped')
    return dict(batch=bid, read=len(pairs), added=len(new), known=known, conflicts=conflicts, detected=desc, source=source,
                skipped=len(skipped), problems=skipped)


def conflicts():
    """Reference numbers currently on more than one LAN (not used for matching until fixed)."""
    _, umrn_lans, _ = current_map()
    return [(u, ls) for u, ls in umrn_lans.items() if len(ls) > 1]


def lookup(q):
    q = (q or '').strip().upper()
    return [r for r in master_rows() if q and q in (r['lan'], r['umrn'])]


def batches():
    init()
    return db.rows('SELECT id, source, file, by_user, at, rows_read, added, known, conflicts, skipped FROM nach_batches ORDER BY at DESC')


def master_rows():
    init()
    return db.rows('SELECT seq, lan, umrn, batch, file, by_user, at FROM nach_master ORDER BY seq')


def current_map():
    """Returns (lan -> current umrn, umrn -> [lans whose CURRENT umrn it is], set of every umrn ever stored)."""
    lan_cur = {}
    all_umrn = set()
    for r in master_rows():
        lan_cur[r['lan']] = r['umrn']   # later rows overwrite earlier -> last row wins
        all_umrn.add(r['umrn'])
    umrn_lans = defaultdict(list)
    for lan, u in lan_cur.items():
        umrn_lans[u].append(lan)
    return lan_cur, umrn_lans, all_umrn


def master_export(path):
    lan_cur, _, _ = current_map()
    wb = Workbook(); ws = wb.active; ws.title = 'All rows'
    ws.append(['Row', 'LAN ID', 'Unique regi number', 'Used for matching?', 'Batch', 'File', 'Uploaded by', 'Uploaded at'])
    last = {}
    rows = master_rows()
    for r in rows: last[r['lan']] = r['seq']
    for r in rows:
        ws.append([r['seq'], r['lan'], r['umrn'], 'Yes (last row)' if last[r['lan']] == r['seq'] else 'No', r['batch'], r['file'], r['by_user'], r['at']])
    _style(ws)
    ws2 = wb.create_sheet('Current number per LAN')
    ws2.append(['LAN ID', 'Unique regi number used'])
    for l, u in lan_cur.items(): ws2.append([l, u])
    _style(ws2)
    wb.save(path); return path


# ------------------------------------------------------------------ run
def _parse_date(s):
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), f).date()
        except (ValueError, AttributeError):
            pass
    return None


def _parse_amount(s):
    try:
        v = float(str(s).replace(',', '').replace('₹', '').strip())
        return round(v, 2) if v > 0 else None
    except ValueError:
        return None


def analyse(path, original_name, user):
    """Step 3-5: read the ICICI file, match, check status, find duplicates. Creates a run waiting for decisions."""
    init()
    headers, rows, raws = _read_table(path)
    raws = raws or [None] * len(rows)
    idx = {c: _find(headers, c) for c in BANK_COLS}
    missing = [c for c, i in idx.items() if i is None]
    if missing:
        raise NachError('Upload stopped. Missing column(s) in the ICICI file: ' + ', '.join(missing))
    lan_cur, umrn_lans, all_umrn = current_map()
    prev = defaultdict(list)
    for p in db.rows('SELECT txn_id, run_id FROM nach_uploaded'):
        prev[p['txn_id']].append(p['run_id'])
    out = []
    for n, (r, raw) in enumerate(zip(rows, raws), start=1):
        v = {c: (r[idx[c]] if idx[c] < len(r) else '') for c in BANK_COLS}
        # original cell values for File 2/3: numbers stay numbers, codes like Status '00' stay as shown
        keep = []
        for c in BANK_COLS:
            rv = raw[idx[c]] if raw is not None and idx[c] < len(raw) else None
            keep.append(rv if isinstance(rv, (int, float)) and not isinstance(rv, bool) and c not in ('Status', 'Reason Code', 'Unique_Registration_Number', 'Transaction ID')
                        else v[c])
        umrn = v['Unique_Registration_Number'].strip().upper()
        rec = dict(n=n, orig=keep, umrn=umrn, txn=v['Transaction ID'].strip(), status=v['Status'].strip(), code=v['Reason Code'].strip(),
                   lan='', match='', ok_for_file1=False, problems=[], dup_group='', dup_reason='')
        if not umrn:
            rec['match'] = 'Reference number missing'
        elif len(umrn_lans.get(umrn, [])) == 1:
            rec['lan'], rec['match'] = umrn_lans[umrn][0], 'Matched'
        elif len(umrn_lans.get(umrn, [])) > 1:
            rec['match'] = 'More Than One LAN Found (' + ', '.join(umrn_lans[umrn]) + ')'
        elif umrn in all_umrn:
            rec['match'] = 'LAN Not Found (number is only on an older row of the master)'
        else:
            rec['match'] = 'LAN Not Found'
        code00 = rec['code'] in ('00', '0')
        ok_text = rec['status'].lower() == SUCCESS_STATUS
        rec['success'] = code00 and ok_text
        if code00 != ok_text:   # the two columns disagree -> never upload, show for a manual check
            rec['problems'].append(f'Check manually: Reason Code "{rec["code"]}" but Status "{rec["status"]}"')
        rec['amount'] = _parse_amount(v['Amount'])
        d = _parse_date(v['Date'])
        rec['date'] = d.strftime('%d-%m-%Y') if d else ''
        if rec['success'] or rec['problems']:
            if rec['amount'] is None: rec['problems'].append(f'Invalid amount "{v["Amount"]}"')
            if d is None: rec['problems'].append(f'Invalid date "{v["Date"]}"')
        rec['ok_for_file1'] = rec['success'] and rec['match'] == 'Matched' and not rec['problems']
        out.append(rec)
    # duplicates: Transaction ID repeated in this file, or already put in File 1 of an earlier run
    by_txn = defaultdict(list)
    for r in out:
        if r['txn']: by_txn[r['txn']].append(r)
    for t, grp in by_txn.items():
        if len(grp) > 1:
            for k, r in enumerate(grp):
                r['dup_group'], r['dup_reason'] = t, f'Transaction ID appears {len(grp)} times in this file (copy {k + 1})'
    for r in out:
        if r['txn'] in prev:
            r['dup_group'] = r['txn']
            r['dup_reason'] = (r['dup_reason'] + '; ' if r['dup_reason'] else '') + 'Already in File 1 of run ' + ', '.join(sorted(set(prev[r['txn']])))
    # default decision: first copy in this file Include, other copies and earlier-uploaded ones Exclude (Operations confirms)
    seen = set()
    for r in out:
        if r['dup_group'] and r['ok_for_file1']:
            if 'Already in File 1' in r['dup_reason'] or r['txn'] in seen:
                r['decision'] = 'Exclude'
            else:
                r['decision'] = 'Include'
            seen.add(r['txn'])
    rid = _next_id('NR', 'nach_runs')
    dst = os.path.join(_dir('runs', rid), os.path.basename(original_name))
    shutil.copy(path, dst); db.store_file(dst)
    up = original_name.upper()
    product = 'SBL' if 'SBL' in up else 'SGL' if 'SGL' in up else ''
    db.execute('INSERT INTO nach_runs(id,at,by_user,bank_file,stored,status,rows,product,maker) VALUES(?,?,?,?,?,?,?,?,?)',
               (rid, db.now(), user, original_name, dst, 'REVIEW', json.dumps(out), product, user))
    db.audit(user, rid, 'NACH file uploaded and checked', f'{original_name}: {len(out)} rows')
    return rid


def get_run(rid):
    r = db.one('SELECT * FROM nach_runs WHERE id=?', (rid,))
    if r:
        r['rows'] = json.loads(r['rows'] or '[]')
        for k in ('summary', 'decisions', 'files'):
            r[k] = json.loads(r[k]) if r[k] else None
    return r


def pending_duplicates(rid):
    return [r for r in get_run(rid)['rows'] if r['dup_group'] and r['ok_for_file1']]


def summary(rows):
    f1 = [r for r in rows if r['ok_for_file1'] and r.get('decision', 'Include') == 'Include']
    s00 = [r for r in rows if r['success']]
    unmatched = [r for r in s00 if r['match'] != 'Matched']
    return {
        'Total bank rows': len(rows),
        'Paid rows (code 00)': len(s00),
        'Rows ready for AllCloud': len(f1),
        'Failed rows (not paid)': len(rows) - len(s00),
        'Paid, LAN not found': len(unmatched),
        'Check manually': len([r for r in rows if any(p.startswith('Check manually') for p in r['problems'])]),
        'Duplicates to decide': len([r for r in rows if r['dup_group'] and r['ok_for_file1'] and not r.get('decided')]),
        'Duplicates excluded': len([r for r in rows if r['dup_group'] and r['ok_for_file1'] and r.get('decision') == 'Exclude']),
        'Paid with bad amount/date': len([r for r in s00 if r['problems']]),
        'Amount ready for AllCloud (₹)': round(sum(r['amount'] for r in f1), 2),
        'Amount held, LAN missing (₹)': round(sum((r['amount'] or 0) for r in s00 if r['match'] != 'Matched'), 2),
    }


def generate(rid, decisions, user):
    """Maker step. decisions: {row number: 'Include'|'Exclude'} for duplicate rows.
    Creates the three files and sends the run for approval (File 1 is released only after a Checker approves)."""
    run = get_run(rid)
    if run['status'] != 'REVIEW':
        raise NachError('This run was already sent for approval. Upload the ICICI file again to create a new run.')
    rows = run['rows']
    for r in rows:
        if r['dup_group'] and r['ok_for_file1']:
            r['decision'] = decisions.get(str(r['n']), decisions.get(r['n'], r.get('decision', 'Exclude')))
            r['decided'] = True
    f1 = [r for r in rows if r['ok_for_file1'] and r.get('decision', 'Include') == 'Include']
    d = _dir('runs', rid)
    base = os.path.splitext(os.path.basename(run['bank_file']))[0]
    # File 1
    wb = Workbook(); ws = wb.active; ws.title = 'Upload'
    ws.append(UPLOAD_COLS)
    for r in f1:
        ws.append(['AgreementNo', r['lan'], r['amount'], datetime.strptime(r['date'], '%d-%m-%Y'), LEDGER, None,
                   voucher(r['date']), 'EMI', None, 'Bank', 'NACH', None, None, None, None, 'ToDo', None])
    _style(ws)
    for row in ws.iter_rows(min_row=2):
        row[1].number_format = '@'; row[2].number_format = '#,##0.00'; row[3].number_format = 'dd/mm/yyyy'
    ws.column_dimensions['D'].width = 14
    p1 = os.path.join(d, f'File1_AllCloud_Collection_Upload_{rid}.xlsx'); wb.save(p1)
    # File 2: all original rows, 9 columns unchanged + LAN ID
    wb = Workbook(); ws = wb.active; ws.title = 'ICICI with LAN'
    ws.append(BANK_COLS + ['LAN ID'])
    for r in rows:
        ws.append(list(r['orig']) + [r['lan']])
    _style(ws, text=True)
    notes = wb.create_sheet('Processing notes')
    notes.append(['Bank row', 'Transaction ID', 'Status', 'LAN ID', 'Matching', 'In File 1?', 'Why not / note'])
    for r in rows:
        why = []
        if r['match'] != 'Matched': why.append(r['match'])
        if not r['success']: why.append(f"Not paid: Reason Code {r.get('code') or 'blank'} ({r['status'] or 'blank'})")
        why += r['problems']
        if r['dup_group'] and r['ok_for_file1']: why.append(f"Duplicate: {r['dup_reason']} -> {r.get('decision')}")
        notes.append([r['n'], r['txn'], r['status'], r['lan'], r['match'], 'Yes' if r in f1 else 'No', '; '.join(why)])
    _style(notes, text=True)
    p2 = os.path.join(d, f'File2_ICICI_Collection_with_LAN_{rid}.xlsx'); wb.save(p2)
    # File 3 (PRD): Unmatched UMRN Report - every row without a LAN, whatever its status (+ rows needing a manual check)
    wb = Workbook(); ws = wb.active; ws.title = 'Unmatched UMRN'
    ws.append(BANK_COLS + ['LAN ID', 'Matching Status'])
    for r in _unmatched(rows):
        chk = [p for p in r['problems'] if p.startswith('Check manually')]
        ws.append(list(r['orig']) + [r['lan'] if r['match'] == 'Matched' else '', '; '.join(([r['match']] if r['match'] != 'Matched' else []) + chk)])
    _style(ws, text=True)
    p3 = os.path.join(d, f'File3_Unmatched_UMRN_Report_{rid}.xlsx'); wb.save(p3)
    for p in (p1, p2, p3): db.store_file(p)
    sm = summary(rows)
    dec = {str(r['n']): dict(txn=r['txn'], decision=r['decision'], reason=r['dup_reason']) for r in rows if r.get('decided')}
    db.execute("UPDATE nach_runs SET status='PENDING', rows=?, summary=?, decisions=?, files=?, done_at=?, maker=?, comment=NULL WHERE id=?",
               (json.dumps(rows), json.dumps(sm), json.dumps(dec), json.dumps([p1, p2, p3]), db.now(), user, rid))
    db.audit(user, rid, 'NACH run sent for approval' if approval_on() else 'NACH files created', sm)
    if not approval_on():   # Admin switched approval off: release File 1 straight away
        approve(rid, '(approval off)')
    return sm, [p1, p2, p3]


def _unmatched(rows):
    return [r for r in rows if r['match'] != 'Matched' or any(p.startswith('Check manually') for p in r['problems'])]


def unmatched_count(rows):
    return len(_unmatched(rows))


def approve(rid, user):
    """Checker step. The maker cannot approve. Records File 1 transactions so later runs flag them as duplicates."""
    run = get_run(rid)
    if run['status'] != 'PENDING':
        raise NachError('Only a run waiting for approval can be approved.')
    if user == (run.get('maker') or run['by_user']) and user != '(approval off)':
        raise NachError('You sent this run, so you cannot approve it. Another Checker or Admin must approve.')
    f1 = [r for r in run['rows'] if r['ok_for_file1'] and r.get('decision', 'Include') == 'Include']
    clash = db.rows('SELECT txn_id, run_id FROM nach_uploaded WHERE run_id<>?', (rid,))
    clash = {c['txn_id']: c['run_id'] for c in clash}
    again = [r['txn'] for r in f1 if r['txn'] in clash]
    if again:
        raise NachError(f'{len(again)} transaction(s) were approved in another run meanwhile (e.g. {again[0]} in {clash[again[0]]}). Send this run back.')
    db.executemany('INSERT INTO nach_uploaded VALUES(?,?,?,?,?,?)', [(r['txn'], rid, r['lan'], r['amount'], r['date'], db.now()) for r in f1 if r['txn']])
    db.execute("UPDATE nach_runs SET status='APPROVED', checker=?, approved_at=? WHERE id=?", (user, db.now(), rid))
    db.audit(user, rid, 'NACH run approved', f'{len(f1)} rows for AllCloud')


def send_back(rid, user, comment):
    run = get_run(rid)
    if run['status'] != 'PENDING':
        raise NachError('Only a run waiting for approval can be sent back.')
    if not (comment or '').strip():
        raise NachError('Write a comment so Operations knows what to fix.')
    rows = run['rows']
    for r in rows:
        r.pop('decided', None)
    db.execute("UPDATE nach_runs SET status='REVIEW', rows=?, comment=?, files=NULL WHERE id=?", (json.dumps(rows), comment.strip(), rid))
    db.audit(user, rid, 'NACH run sent back', comment.strip())


def file1_downloaded(rid, user):
    db.execute('UPDATE nach_runs SET f1_dl=1 WHERE id=?', (rid,))
    db.audit(user, rid, 'File 1 downloaded', '')


def mark_uploaded(rid, user):
    run = get_run(rid)
    if run['status'] not in ('APPROVED', 'DONE'):
        raise NachError('Only an approved run can be marked as uploaded.')
    if not run.get('f1_dl'):
        raise NachError('Download File 1 first.')
    db.execute("UPDATE nach_runs SET status='UPLOADED', uploaded_by=?, uploaded_at=? WHERE id=?", (user, db.now(), rid))
    db.audit(user, rid, 'Marked as uploaded to AllCloud', '')


def not_going(rows):
    """Rows that will not go to File 1, with a short reason and a filter group."""
    out = []
    for r in rows:
        if r['ok_for_file1'] and r.get('decision', 'Include') == 'Include':
            continue
        if r['ok_for_file1']:
            reason, grp = 'Duplicate (excluded)', 'dup'
        elif any(p.startswith('Check manually') for p in r['problems']):
            reason, grp = 'Check manually: Reason Code and Status disagree', 'check'
        elif not r['success']:
            desc = r['orig'][8] if len(r['orig']) > 8 else ''
            reason, grp = f"Not paid: {desc or 'code ' + (r.get('code') or '?')}", 'fail'
        elif r['match'] != 'Matched':
            reason, grp = r['match'], 'nf'
        else:
            reason, grp = '; '.join(r['problems']) or 'Not valid', 'bad'
        o = r['orig']
        out.append(dict(ref=r['umrn'], txn=r['txn'], name=o[3], amount=o[4], code=r.get('code', ''), status=r['status'], lan=r['lan'], reason=reason, group=grp))
    return out


def export_not_found(rid, path):
    """Rows without a LAN (any status), for fixing the master."""
    run = get_run(rid)
    wb = Workbook(); ws = wb.active; ws.title = 'Unmatched UMRN'
    ws.append(BANK_COLS + ['Matching Status'])
    for r in run['rows']:
        if r['match'] != 'Matched':
            ws.append(list(r['orig']) + [r['match']])
    _style(ws, text=True)
    wb.save(path); return path


def history():
    init()
    out = []
    for r in db.rows('SELECT * FROM nach_runs ORDER BY at DESC'):
        sm = json.loads(r['summary']) if r['summary'] else {}
        out.append(dict(Run=r['id'], Product=r.get('product') or '', Uploaded=r['at'], Maker=r.get('maker') or r['by_user'], Checker=r.get('checker') or '',
                        File=r['bank_file'], Rows=sm.get('Total bank rows', ''), **{'Paid (00)': sm.get('Paid rows (code 00)', sm.get('Status 00 rows', '')),
                        'To AllCloud': sm.get('Rows ready for AllCloud', ''), 'Amount ₹': sm.get('Amount ready for AllCloud (₹)', ''),
                        'LAN not found': sm.get('Paid, LAN not found', sm.get('Unmatched rows', '')),
                        'Status': STATUS_TEXT.get(r['status'], r['status'])}))
    return out


def runs_with_status(*statuses):
    init()
    q = ','.join('?' * len(statuses))
    return [r['id'] for r in db.rows(f'SELECT id FROM nach_runs WHERE status IN ({q}) ORDER BY at DESC', statuses)]


def _style(ws, text=False):
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='005E64')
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
