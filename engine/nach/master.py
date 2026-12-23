"""Step 2: the LAN - UMRN master.

Rules (process document):
  * every valid row is stored in the same order as the Excel file; nothing is ever deleted;
  * a repeated row is kept (both rows are stored);
  * for each LAN only the UMRN of its LAST stored row is used for matching (rows uploaded later come after earlier ones);
  * a UMRN that is the current number of two or more LANs is a conflict and is never used to guess a LAN.
"""

from __future__ import annotations

import os
import shutil
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .. import db
from .excel import norm, read_table, sheet_rows, style
from .rules import EMI_LAN_COL, EMI_REF_COL, EMI_SHEET, LAN_HEADERS, LAN_RE, REF_HEADERS, NachError, NeedColumns
from .store import folder, init, next_id

SOURCE_TEXT = {'emi': 'EMI DUE file', 'sheet': 'Master sheet'}


# ---------------------------------------------------------------- reading the file
def _pairs_from(rows: list, li: int, ri: int):
    """(pairs, skipped) from raw rows. Skipped = rows that have a LAN but no UMRN: (Excel row, LAN, UMRN, reason)."""
    pairs, skipped = [], []
    for n, r in enumerate(rows, start=1):
        lan = norm(r[li]) if li < len(r) else ''
        ref = norm(r[ri]) if ri < len(r) else ''
        if LAN_RE.match(lan) and ref:
            pairs.append((lan, ref))
        elif LAN_RE.match(lan):
            skipped.append((n, lan, ref, 'Reference ID blank'))
    return pairs, skipped


def _column_choices(sheets: dict) -> dict:
    """For the 'pick the columns' fallback: header text or a sample value for each column of each sheet."""
    out = {}
    for name, rows in sheets.items():
        width = max((len(r) for r in rows[:30]), default=0)
        cols = []
        for i in range(width):
            vals = [norm(r[i]) for r in rows[:30] if i < len(r) and norm(r[i])]
            label = (vals[0][:30] if vals else '(empty)') + (f'  e.g. {vals[1][:20]}' if len(vals) > 1 else '')
            cols.append((i, f'{get_column_letter(i + 1)} · {label}'))
        out[name] = cols
    return out


def read_master_file(path: str, mode: str, cols=None):
    """Returns (pairs, description, skipped rows).

    mode 'emi'   = the monthly EMI DUE file (sheet MAIN, column B = LAN, column R = reference number);
    mode 'sheet' = a two-column master (LAN ID + UMRN / Unique regi number).
    cols = (sheet name, LAN column index, reference column index) when the user picked them by hand.
    """
    if cols:
        sheet, li, ri = cols
        pairs, skipped = _pairs_from(sheet_rows(path, sheet).get(sheet, []), li, ri)
        if not pairs:
            raise NachError('No LAN values (e.g. MCL…, BHN…) found in the chosen column.')
        return pairs, f'Sheet {sheet} · chosen columns', skipped
    if mode == 'emi':
        sheets = sheet_rows(path)
        main = next((n for n in sheets if n.strip().upper() == EMI_SHEET), None)
        if main:
            rows = sheets[main]
            filled = [r for r in rows if len(r) > EMI_LAN_COL and norm(r[EMI_LAN_COL])]
            pairs, skipped = _pairs_from(rows, EMI_LAN_COL, EMI_REF_COL)
            if pairs and len(pairs) >= 0.5 * max(len(filled) - 1, 1):
                return pairs, f'Sheet {main} found · column B = LAN · column R = Reference ID', skipped
        raise NeedColumns(
            'The EMI DUE layout was not recognised (sheet MAIN, column B = LAN, column R = reference '
            'number). Pick the sheet and the two columns once.',
            _column_choices(sheets),
        )
    headers, rows, _ = read_table(path)
    flat = [' '.join(h.strip().lower().replace('_', ' ').split()) for h in headers]
    li = next((i for i, h in enumerate(flat) if h in LAN_HEADERS or h.replace(' ', '_') in LAN_HEADERS), None)
    ui = next((i for i, h in enumerate(flat) if h in REF_HEADERS), None)
    if li is None or ui is None:
        raise NachError(
            'Master sheet must have two columns: "LAN ID" and "Reference ID" ("UMRN Number" and "Unique regi number" also work). '
            'Found: ' + ', '.join(h for h in headers if h)
        )
    pairs, skipped = [], []
    for n, r in enumerate(rows, start=2):  # row 1 = headings
        lan = (r[li] if li < len(r) else '').strip().upper()
        ref = (r[ui] if ui < len(r) else '').strip().upper()
        if lan and ref:
            pairs.append((lan, ref))
        elif lan or ref:
            skipped.append((n, lan, ref, 'Reference ID blank' if lan else 'LAN ID blank'))
    return pairs, 'Columns LAN ID and Reference ID found', skipped


# ---------------------------------------------------------------- the stored master
def master_rows() -> list:
    init()
    return db.rows('SELECT seq, lan, umrn, batch, file, by_user, at FROM nach_master ORDER BY seq')


def current_map(rows: list | None = None):
    """Returns (LAN -> current UMRN, UMRN -> [LANs whose CURRENT UMRN it is], set of every UMRN ever stored)."""
    lan_cur, all_umrn = {}, set()
    for r in rows if rows is not None else master_rows():
        lan_cur[r['lan']] = r['umrn']  # later rows overwrite earlier ones -> the last row wins
        all_umrn.add(r['umrn'])
    umrn_lans = defaultdict(list)
    for lan, u in lan_cur.items():
        umrn_lans[u].append(lan)
    return lan_cur, umrn_lans, all_umrn


def master_add(path: str, original_name: str, user: str, mode: str = 'sheet', cols=None, step=None) -> dict:
    """Appends every valid row of the file to the master (repeats included) and reports what it found.

    repeated  = rows whose LAN already had exactly this UMRN as its current number (stored again, nothing changes);
    conflicts = UMRNs that are now the current number of more than one LAN (not used for matching until fixed).
    step: optional function called with a short plain-English line at each stage (the screen shows it).
    """
    say = step or (lambda text: None)
    init()
    say('Reading the file…')
    pairs, desc, skipped = read_master_file(path, mode, cols)
    if not pairs:
        extra = f' {len(skipped)} row(s) had a LAN or a Reference ID missing.' if skipped else ''
        raise NachError('No valid rows found in the file.' + extra)
    say(f'Comparing {len(pairs):,} rows with the master…')
    lan_cur, _, _ = current_map()
    repeated = 0
    for lan, ref in pairs:  # replay the file in order to count repeats exactly as the master will see them
        if lan_cur.get(lan) == ref:
            repeated += 1
        lan_cur[lan] = ref
    umrn_lans = defaultdict(set)
    for lan, ref in lan_cur.items():
        umrn_lans[ref].add(lan)
    lan_in_file = {ref: lan for lan, ref in pairs}  # last LAN the file gives for each UMRN
    conflicts = []  # (UMRN, other LANs that also have it, LAN in this file)
    for ref, lans in umrn_lans.items():
        if len(lans) > 1 and ref in lan_in_file:
            file_lan = lan_in_file[ref]
            conflicts.append((ref, ', '.join(sorted(lans - {file_lan})), file_lan))
    say(f'Saving {len(pairs):,} rows…')
    bid = next_id('MB', 'nach_batches')
    dst = os.path.join(folder('master'), f'{bid}_{os.path.basename(original_name)}')
    shutil.copy(path, dst)
    db.store_file(dst)
    at = db.now()
    source = SOURCE_TEXT.get(mode, 'Master sheet')
    with db.conn() as c:  # one transaction: all rows of the batch or none
        c.execute(
            'INSERT INTO nach_batches(id,file,by_user,at,added,skipped,notes,source,rows_read,known,conflicts) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (bid, original_name, user, at, len(pairs), len(skipped), desc, source, len(pairs), repeated, len(conflicts)),
        )
        c.executemany(
            'INSERT INTO nach_master(lan,umrn,batch,file,by_user,at) VALUES(?,?,?,?,?,?)',
            [(lan, ref, bid, original_name, user, at) for lan, ref in pairs],
        )
        c.executemany('INSERT INTO nach_conflicts VALUES(?,?,?,?,?)', [(bid, r, a, b, at) for r, a, b in conflicts])
    db.audit(
        user,
        bid,
        'NACH master rows added',
        f'{source} {original_name}: {len(pairs)} read, {len(pairs)} stored, {repeated} repeated, '
        f'{len(conflicts)} conflicts, {len(skipped)} skipped',
    )
    return dict(
        batch=bid,
        read=len(pairs),
        added=len(pairs),
        repeated=repeated,
        known=repeated,
        conflicts=conflicts,
        detected=desc,
        source=source,
        skipped=len(skipped),
        problems=skipped,
    )


def conflicts() -> list:
    """UMRNs that are currently the number of more than one LAN (not used for matching until fixed)."""
    _, umrn_lans, _ = current_map()
    return [(u, ls) for u, ls in umrn_lans.items() if len(ls) > 1]


def lookup(q: str) -> list:
    q = (q or '').strip().upper()
    return [r for r in master_rows() if q and q in (r['lan'], r['umrn'])]


def batches() -> list:
    init()
    return db.rows(
        'SELECT id, source, file, by_user, at, rows_read, added, known, conflicts, skipped FROM nach_batches ORDER BY at DESC'
    )


def lans_with_new_number(rows: list | None = None) -> int:
    """LANs that have more than one different UMRN in the master."""
    seen = defaultdict(set)
    for r in rows if rows is not None else master_rows():
        seen[r['lan']].add(r['umrn'])
    return sum(1 for v in seen.values() if len(v) > 1)


# ---------------------------------------------------------------- downloads
def master_template(path: str) -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Master'
    ws.append(['LAN ID', 'Reference ID (UMRN)'])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 28
    wb.save(path)
    return path


def master_export(path: str) -> str:
    rows = master_rows()
    lan_cur, _, _ = current_map(rows)
    last = {r['lan']: r['seq'] for r in rows}
    wb = Workbook()
    ws = wb.active
    ws.title = 'All rows'
    ws.append(['Row', 'LAN ID', 'Reference ID (UMRN)', 'Used for matching?', 'Batch', 'File', 'Uploaded by', 'Uploaded at'])
    for r in rows:
        used = 'Yes (last row)' if last[r['lan']] == r['seq'] else 'No'
        ws.append([r['seq'], r['lan'], r['umrn'], used, r['batch'], r['file'], r['by_user'], r['at']])
    style(ws)
    ws2 = wb.create_sheet('Current Reference ID per LAN')
    ws2.append(['LAN ID', 'Reference ID used for matching'])
    for lan, u in lan_cur.items():
        ws2.append([lan, u])
    style(ws2)
    wb.save(path)
    return path
