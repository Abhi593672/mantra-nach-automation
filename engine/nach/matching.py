"""Steps 4-5: UMRN -> LAN matching, success check, duplicates and the processing summary.

These functions are pure (no database, no files) so every rule can be tested on its own.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from .rules import CHECK_MANUALLY, DATE_FORMATS, SUCCESS_CODES, SUCCESS_STATUS, Match


def parse_date(s):
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), f).date()
        except (ValueError, AttributeError):
            pass
    return None


def parse_amount(s):
    try:
        v = float(str(s).replace(',', '').replace('₹', '').strip())
        return round(v, 2) if v > 0 else None
    except ValueError:
        return None


def match_lan(umrn: str, umrn_lans: dict):
    """Step 4. Exact match against the LATEST UMRN of each LAN. Returns (LAN or '', matching status)."""
    if not umrn:
        return '', Match.MISSING
    lans = umrn_lans.get(umrn, [])
    if len(lans) == 1:
        return lans[0], Match.MATCHED
    if len(lans) > 1:
        return '', Match.MULTIPLE  # never guess between LANs
    return '', Match.NOT_FOUND  # not in the master, or only on an older row (older UMRNs are not accepted)


def is_success(code: str, status: str):
    """Step 5. Returns (paid?, problem text or None). Paid = Reason Code 00 AND Status 'Bill Payment Successful'."""
    code00 = code in SUCCESS_CODES
    ok_text = status.lower() == SUCCESS_STATUS
    problem = None if code00 == ok_text else f'{CHECK_MANUALLY}: Reason Code "{code}" but Status "{status}"'
    return code00 and ok_text, problem


def classify(v: dict, n: int, keep: list, umrn_lans: dict, all_umrn: set) -> dict:
    """One bank row -> a record with LAN, matching status, success, amount/date checks and File 1 eligibility."""
    umrn = v['Unique_Registration_Number'].strip().upper()
    rec = dict(
        n=n,
        orig=keep,
        umrn=umrn,
        txn=v['Transaction ID'].strip(),
        status=v['Status'].strip(),
        code=v['Reason Code'].strip(),
        problems=[],
        dup_group='',
        dup_reason='',
    )
    rec['lan'], rec['match'] = match_lan(umrn, umrn_lans)
    if rec['match'] == Match.NOT_FOUND and umrn in all_umrn:
        rec['match_note'] = 'Reference ID is only on an older row of the master'
    rec['success'], problem = is_success(rec['code'], rec['status'])
    if problem:
        rec['problems'].append(problem)
    rec['amount'] = parse_amount(v['Amount'])
    d = parse_date(v['Date'])
    rec['date'] = d.strftime('%d-%m-%Y') if d else ''
    if rec['success'] or problem:
        if rec['amount'] is None:
            rec['problems'].append(f'Invalid amount "{v["Amount"]}"')
        if d is None:
            rec['problems'].append(f'Invalid date "{v["Date"]}"')
    rec['ok_for_file1'] = rec['success'] and rec['match'] == Match.MATCHED and not rec['problems']
    return rec


def mark_duplicates(rows: list, already_uploaded: dict) -> None:
    """Flags Transaction IDs repeated in this file or already in an approved File 1, with a suggested decision:
    first copy Include, other copies and earlier-uploaded ones Exclude (the maker confirms)."""
    by_txn = defaultdict(list)
    for r in rows:
        if r['txn']:
            by_txn[r['txn']].append(r)
    for t, grp in by_txn.items():
        if len(grp) > 1:
            for k, r in enumerate(grp):
                r['dup_group'], r['dup_reason'] = t, f'Transaction ID appears {len(grp)} times in this file (copy {k + 1})'
    for r in rows:
        if r['txn'] in already_uploaded:
            r['dup_group'] = r['txn']
            runs = ', '.join(sorted(set(already_uploaded[r['txn']])))
            r['dup_reason'] = (r['dup_reason'] + '; ' if r['dup_reason'] else '') + 'Already in File 1 of result ' + runs
    seen = set()
    for r in rows:
        if r['dup_group'] and r['ok_for_file1']:
            r['decision'] = 'Exclude' if ('Already in File 1' in r['dup_reason'] or r['txn'] in seen) else 'Include'
            seen.add(r['txn'])


def in_file1(r: dict) -> bool:
    return r['ok_for_file1'] and r.get('decision', 'Include') == 'Include'


def unmatched(rows: list) -> list:
    """File 3: every bank row without a valid LAN mapping, whatever its status."""
    return [r for r in rows if r['match'] != Match.MATCHED]


def file1_breakdown(rows: list, master_lans: int) -> dict:
    """Why rows are (not) in File 1, for the box shown when File 1 is empty or small. Every row is in one line."""
    def amt(rs):
        return round(sum(float(r.get('amount') or 0) for r in rs), 2)
    groups = {'ready': [], 'no_lan': [], 'not_paid': [], 'already': [], 'other': []}
    for r in rows:
        if in_file1(r):
            groups['ready'].append(r)
        elif not r['success']:
            groups['not_paid'].append(r)
        elif r['match'] != Match.MATCHED:
            groups['no_lan'].append(r)
        elif 'Already in File 1' in (r.get('dup_reason') or ''):
            groups['already'].append(r)
        else:
            groups['other'].append(r)          # duplicates left out, bad amount or date, ...
    out = {k: (len(v), amt(v)) for k, v in groups.items()}
    if not groups['ready'] and groups['no_lan']:
        out['why'] = ('The LAN master is empty (0 LANs), so no UMRN can find its LAN. Upload the LAN master first, '
                      'then upload this ICICI file again.' if not master_lans else
                      f"{len(groups['no_lan'])} paid row(s) have UMRNs that are not in the LAN master. Download the unmatched "
                      'UMRNs (File 3), add their LANs on LAN master, then upload this ICICI file again.')
    elif not groups['ready'] and groups['already'] and not groups['no_lan']:
        out['why'] = 'Every paid row with a LAN is already in AllCloud from an earlier result.'
    elif not groups['ready']:
        out['why'] = 'No row in this file was paid (code 00), so nothing goes to AllCloud.'
    out['total'] = (len(rows), amt(rows))
    return out


def needs_manual_check(r: dict) -> bool:
    return any(p.startswith(CHECK_MANUALLY) for p in r['problems'])


def summary(rows: list) -> dict:
    """Section 8 processing summary (every figure comes from the uploaded data)."""
    f1 = [r for r in rows if in_file1(r)]
    paid = [r for r in rows if r['success']]
    return {
        'Total bank rows': len(rows),
        'Paid rows (code 00)': len(paid),
        'Rows ready for AllCloud': len(f1),
        'Failed rows (not paid)': len(rows) - len(paid),
        'Paid, LAN not found': len([r for r in paid if r['match'] != Match.MATCHED]),
        'Unmatched rows (all statuses)': len(unmatched(rows)),
        'Check manually': len([r for r in rows if needs_manual_check(r)]),
        'Duplicates to decide': len([r for r in rows if r['dup_group'] and r['ok_for_file1'] and not r.get('decided')]),
        'Duplicates excluded': len([r for r in rows if r['dup_group'] and r['ok_for_file1'] and r.get('decision') == 'Exclude']),
        'Paid with bad amount/date': len([r for r in paid if r['problems']]),
        'Amount ready for AllCloud (₹)': round(sum(r['amount'] for r in f1), 2),
        'Amount held, LAN missing (₹)': round(sum((r['amount'] or 0) for r in paid if r['match'] != Match.MATCHED), 2),
    }


def not_going(rows: list) -> list:
    """Rows that will not go to File 1, with a short reason and a filter group (Review screen)."""
    out = []
    for r in rows:
        if in_file1(r):
            continue
        if r['ok_for_file1']:
            reason, grp = 'Duplicate (excluded)', 'dup'
        elif needs_manual_check(r):
            reason, grp = 'Check manually: Reason Code and Status disagree', 'check'
        elif not r['success']:
            desc = r['orig'][8] if len(r['orig']) > 8 else ''
            reason, grp = f'Not paid: {desc or "code " + (r.get("code") or "?")}', 'fail'
        elif r['match'] != Match.MATCHED:
            reason, grp = r['match'], 'nf'
        else:
            reason, grp = '; '.join(r['problems']) or 'Not valid', 'bad'
        o = r['orig']
        out.append(
            dict(
                ref=r['umrn'],
                txn=r['txn'],
                name=o[3],
                amount=o[4],
                code=r.get('code', ''),
                status=r['status'],
                lan=r['lan'],
                reason=reason,
                group=grp,
            )
        )
    return out
