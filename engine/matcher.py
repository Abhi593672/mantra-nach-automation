"""Steps 6-9: match eligible bank credits with WhatsApp screenshots, then with AllCloud.

Produces three lists: matching rows (one per bank row), upload rows, exception rows.
"""
from datetime import date, timedelta

S_MATCHED = 'Matched / Already in AllCloud'
S_NEW = 'New AllCloud Upload'
S_EXC = 'Exception'
S_OVR = 'Exception - Override Required'
S_NONCOL = 'Non-collection credit'
S_DEBIT = 'Ignored debit'


def _d(s):
    return date.fromisoformat(s) if s else None


def amount_check(ocr_amt, ocr_raw, bank_amt):
    """Exact amount match. Allows only the common OCR misread of the rupee sign as a leading '7'."""
    if ocr_amt is None or bank_amt is None:
        return False, ''
    if round(ocr_amt, 2) == round(bank_amt, 2):
        return True, ''
    s = f'{ocr_amt:.2f}'
    if s.startswith('7') and round(float(s[1:]), 2) == round(bank_amt, 2) and '₹' not in (ocr_raw or '') and 'rs' not in (ocr_raw or '').lower():
        return True, 'OCR read the ₹ sign as "7"; amount confirmed against bank'
    return False, ''


def run(bank, images, allcloud, cfg, upload_history, session_id):
    tol = timedelta(days=cfg.get('date_tolerance_days', 0))
    match_rows, uploads, exceptions = [], [], []
    upload_utrs = set()
    linked_imgs = set()

    # evidence index: OCR UTR -> images (identical re-posts collapse onto their original)
    usable = [i for i in images if not i.get('download_error')]
    by_utr = {}
    for im in usable:
        if im.get('utr') and not (im.get('dup_flag') or '').startswith('Duplicate in this session'):
            by_utr.setdefault(im['utr'], []).append(im)
    ac_by_utr = {}
    for a in allcloud:
        ac_by_utr.setdefault(a['utr'], []).append(a)

    def exc(etype, source, mismatch, action, bank_row=None, img=None, ac=None, current='', expected='', status='Open'):
        exceptions.append(dict(
            exception_id=f'EX-{len(exceptions) + 1:04d}', type=etype, source=source,
            bank_row=bank_row['row_no'] if bank_row else '', bank_date=bank_row['txn_date'] if bank_row else '',
            bank_utr=(bank_row or {}).get('utr') or '', bank_amount=bank_row['credit'] if bank_row else '',
            wa_sender=img['sender'] if img else '', msg_ref=img['msg_ref'] if img else '', msg_time=str(img['ts']) if img else '',
            screenshot=img.get('path') or img.get('filename') if img else '',
            lan_raw=(img or {}).get('lan_raw') or '', lan_id=(img or {}).get('lan_id') or '', pairing=(img or {}).get('pairing') or '',
            ocr_utr=(img or {}).get('utr') or '', ocr_amount=(img or {}).get('amount') or '', ocr_date=(img or {}).get('pay_date') or '',
            ocr_status=(img or {}).get('pay_status') or '', ocr_result=(img or {}).get('ocr_result') or '',
            ac_lan=(ac or {}).get('lan', ''), ac_date=(ac or {}).get('date', ''), ac_amount=(ac or {}).get('amount', ''), ac_utr=(ac or {}).get('utr', ''),
            current=current, expected=expected, mismatch=mismatch, action=action, status=status))
        return exceptions[-1]['exception_id']

    for b in bank:
        row = dict(b, lan='', img=None, ac=None, status='', reason='')
        cls = b['classification']
        if cls == 'Debit':
            row['status'] = S_DEBIT
            match_rows.append(row); continue
        if cls != 'Eligible collection credit':
            row['status'] = S_NONCOL
            match_rows.append(row); continue

        cands = by_utr.get(b['utr'], [])
        if not cands:
            row['status'], row['reason'] = S_EXC, 'No WhatsApp screenshot found with this UTR'
            row['exc'] = exc('Screenshot missing', 'Bank', row['reason'],
                             'Ask the agent for the screenshot and LAN ID, or check unreadable screenshots in the Exception File.', b,
                             current='No screenshot', expected=f'Screenshot with UTR {b["utr"]}')
            match_rows.append(row); continue
        if len({c['sha256'] for c in cands}) > 1:
            for c in cands: linked_imgs.add(c['img_id'])
            row['img'] = cands[0]
            row['status'], row['reason'] = S_EXC, f'{len(cands)} different screenshots claim this UTR'
            row['exc'] = exc('Ambiguous evidence', 'Bank / WhatsApp', row['reason'], 'Check which agent/LAN this payment belongs to.', b, cands[0],
                             current=', '.join(c['msg_ref'] for c in cands), expected='One screenshot per payment')
            match_rows.append(row); continue
        im = cands[0]
        linked_imgs.add(im['img_id'])
        row['img'] = im
        row['lan'] = im.get('lan_id') or ''
        problems = []
        ok_amt, amt_note = amount_check(im.get('amount'), im.get('amount_raw'), b['credit'])
        if not ok_amt:
            problems.append(('Amount mismatch', f'Bank ₹{b["credit"]:,.2f} vs screenshot ₹{(im.get("amount") or 0):,.2f}',
                             f'{im.get("amount")}', f'{b["credit"]}', 'Confirm the paid amount with the agent; do not upload until resolved.'))
        if im.get('pay_status') != 'Success':
            problems.append(('Payment not successful in screenshot', f'Screenshot status: {im.get("pay_status") or "not readable"}',
                             im.get('pay_status') or '', 'Success', 'Check the payment with the customer/agent.'))
        if not im.get('pay_date'):
            problems.append(('Screenshot date not readable', 'Date could not be read from the screenshot', '', b['txn_date'], 'Check the screenshot manually.'))
        elif b['txn_date'] and abs(_d(im['pay_date']) - _d(b['txn_date'])) > tol:
            problems.append(('Date mismatch', f'Bank {b["txn_date"]} vs screenshot {im["pay_date"]} (allowed ±{tol.days} day)',
                             im['pay_date'], b['txn_date'], 'Check that this screenshot belongs to this credit.'))
        if not im.get('lan_id'):
            problems.append(('LAN ID not reliable', im.get('pairing') or 'No LAN ID', im.get('lan_raw') or '', 'One clear LAN ID',
                             'Ask the agent to confirm the LAN ID for this screenshot.'))
        if problems:
            row['status'] = S_EXC
            row['reason'] = '; '.join(p[1] for p in problems)
            ids = [exc(p[0], 'Bank / WhatsApp', p[1], p[4], b, im, current=p[2], expected=p[3]) for p in problems]
            row['exc'] = ', '.join(ids)
            match_rows.append(row); continue
        lan = im['lan_id']
        row['lan'] = lan
        note = amt_note
        # ---------- AllCloud comparison
        same_utr = ac_by_utr.get(b['utr'], [])
        if same_utr:
            a = same_utr[0]
            row['ac'] = a
            diffs = []
            if a['lan'] != lan: diffs.append(('LAN', a['lan'], lan))
            if a['amount'] is None or round(a['amount'], 2) != round(b['credit'], 2): diffs.append(('Amount', a['amount'], b['credit']))
            if not a['date'] or abs(_d(a['date']) - _d(b['txn_date'])) > tol: diffs.append(('Date', a['date'], b['txn_date']))
            if a['mode'] and a['mode'].upper() not in ('UPI', 'BANK'): diffs.append(('Payment mode', a['mode'], 'UPI'))
            if len(same_utr) > 1: diffs.append(('Records', f'{len(same_utr)} AllCloud rows', '1 row'))
            if not diffs:
                row['status'], row['reason'] = S_MATCHED, note
            else:
                row['status'] = S_EXC
                row['reason'] = 'AllCloud has this UTR with different ' + ', '.join(d[0] for d in diffs)
                row['exc'] = exc('AllCloud mismatch', 'AllCloud', row['reason'], 'Correct the AllCloud record (outside this system).', b, im, a,
                                 current='; '.join(f'{d[0]}: {d[1]}' for d in diffs), expected='; '.join(f'{d[0]}: {d[2]}' for d in diffs))
            match_rows.append(row); continue
        # no AllCloud row with this UTR: look for same LAN + same calendar date + same amount
        same = [a for a in allcloud if a['lan'] == lan and a['date'] == b['txn_date'] and a['amount'] is not None and round(a['amount'], 2) == round(b['credit'], 2)]
        if len(same) == 1:
            a = same[0]; row['ac'] = a
            row['status'], row['reason'] = S_OVR, f'AllCloud has this payment with UTR {a["utr"]}; bank/screenshot UTR is {b["utr"]}'
            row['exc'] = exc('Override Required', 'AllCloud', 'Same LAN, date and amount but a different UTR in AllCloud',
                             'Operations to correct the UTR in AllCloud outside this session. Do not upload.', b, im, a,
                             current=a['utr'], expected=b['utr'])
            match_rows.append(row); continue
        if len(same) > 1:
            row['status'], row['reason'] = S_EXC, f'{len(same)} AllCloud rows have the same LAN, date and amount'
            row['exc'] = exc('AllCloud ambiguous', 'AllCloud', row['reason'], 'Review the AllCloud rows manually.', b, im, same[0],
                             current=', '.join(a['utr'] for a in same), expected=b['utr'])
            match_rows.append(row); continue
        # ---------- Case B: new upload, with duplicate protection
        if b['utr'] in upload_utrs:
            row['status'], row['reason'] = S_EXC, 'Duplicate bank credit with the same UTR in this statement'
            row['exc'] = exc('Duplicate payment', 'Bank', row['reason'], 'Check the bank statement for a repeated line.', b, im)
        elif b['utr'] in upload_history:
            h = upload_history[b['utr']]
            row['status'], row['reason'] = S_EXC, f'Already in the AllCloud upload file of session {h["session_id"]}'
            row['exc'] = exc('Already prepared for upload', 'History', row['reason'],
                             'Check whether the earlier upload file was loaded into AllCloud. Do not upload again.', b, im,
                             current=h['session_id'], expected='Not uploaded before')
        else:
            upload_utrs.add(b['utr'])
            row['status'], row['reason'] = S_NEW, note
            uploads.append(dict(lan=lan, amount=b['credit'], date=b['txn_date'], utr=b['utr']))
        match_rows.append(row)

    # ---------- WhatsApp records not linked to an eligible bank credit
    for im in images:
        if im['img_id'] in linked_imgs:
            continue
        if im.get('download_error'):
            exc('Image download failed', 'WhatsApp', im['download_error'], 'Ask the agent to resend the screenshot.', img=im,
                current='No image', expected='Payment screenshot')
            continue
        if (im.get('dup_flag') or '').startswith('Duplicate in this session'):
            exc('Duplicate screenshot', 'WhatsApp', im['dup_flag'], 'No action needed unless the agent meant a different payment.', img=im,
                current=im['msg_ref'], expected=im.get('dup_of') or '')
            continue
        reasons = []
        if im.get('ocr_result') == 'Unreadable':
            reasons.append(('OCR unreadable', 'Payment details could not be read from the screenshot', 'Open the screenshot and check it manually; ask for a clearer screenshot.'))
        elif im.get('pay_status') in ('Pending', 'Failed'):
            reasons.append((f'Payment {im["pay_status"].lower()} in screenshot', f'Screenshot shows {im["pay_status"]}', 'Not a collection. Ask the customer to pay again or wait for the final status.'))
        elif (im.get('ocr_result') or '').startswith('Incomplete'):
            reasons.append(('OCR incomplete', im['ocr_result'], 'Check the screenshot manually.'))
        if not im.get('lan_id'):
            reasons.append(('LAN ID missing / ambiguous', im.get('pairing') or 'No LAN ID', 'Ask the agent to confirm the LAN ID.'))
        if im.get('utr') and not reasons:
            reasons.append(('Screenshot without bank credit', f'No eligible bank credit with UTR {im["utr"]} in this statement',
                            'Screenshot is not proof of payment. Check the next bank statement or with the customer.'))
        elif im.get('utr') and im.get('pay_status') == 'Success':
            reasons.append(('Screenshot without bank credit', f'No eligible bank credit with UTR {im["utr"]} in this statement',
                            'Screenshot is not proof of payment. Check the next bank statement.'))
        if (im.get('dup_flag') or '').startswith('Previously processed'):
            reasons.append(('Previously processed screenshot', im['dup_flag'], 'Already handled in an earlier session; review only if needed.'))
        if not reasons:
            reasons.append(('Unlinked screenshot', 'Screenshot not linked to any bank credit', 'Review manually.'))
        for r in reasons:
            exc(r[0], 'WhatsApp', r[1], r[2], img=im, current=im.get('utr') or im.get('pay_status') or '', expected='')
        linked_imgs.add(im['img_id'])

    return match_rows, uploads, exceptions
