"""Step 10: the three Excel files (Matching, AllCloud Upload, Exception)."""
import os
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

UPLOAD_COLS = ['AssetType', 'AssetNo', 'Received Amount', 'Received Date', 'Ledger Name', 'Late Payment', 'Voucher Number',
               'Payment Type', 'Cheque No', 'Mode of Payment', 'Channel', 'Comments', 'Interest Amount', 'LPI Discount',
               'Collection Charges', 'Upload Status', 'Error Message']
HEAD = PatternFill('solid', fgColor='005E64')
FILLS = {'Matched': 'DCEEEC', 'New AllCloud Upload': 'D9F2E3', 'Override': 'FCE3EC', 'Exception': 'FDF0D5', 'Non-collection': 'F1F1F1', 'Ignored': 'F1F1F1'}
thin = Side(style='thin', color='D0D7D8')


def _ddmmyyyy(s):
    return date.fromisoformat(s).strftime('%d-%m-%Y') if s else ''


def _sheet(ws, headers, rows, widths=None, status_col=None, link_col=None):
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = HEAD
        c.alignment = Alignment(wrap_text=True, vertical='center')
    ws.row_dimensions[1].height = 32
    for r in rows:
        ws.append(r)
    for i, h in enumerate(headers, 1):
        w = (widths or {}).get(h) or min(max(len(str(h)), *(len(str(r[i - 1])) for r in rows)) + 2 if rows else len(h) + 2, 48)
        ws.column_dimensions[get_column_letter(i)].width = max(w, 10)
    text_cols = [i for i, h in enumerate(headers) if any(k in h for k in ('UTR', 'Voucher', 'Message Ref', 'LAN'))]
    for row in ws.iter_rows(min_row=2):
        for i in text_cols:
            row[i].number_format = '@'
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            c.alignment = Alignment(vertical='top', wrap_text=False)
        if status_col is not None:
            st = str(row[status_col].value or '')
            for k, col in FILLS.items():
                if k in st:
                    row[status_col].fill = PatternFill('solid', fgColor=col)
                    break
        if link_col is not None:
            c = row[link_col]
            if c.value and os.path.exists(str(c.value)):
                c.hyperlink = 'images/' + os.path.basename(str(c.value))
                c.value = os.path.basename(str(c.value))
                c.font = Font(color='0563C1', underline='single')


def write_all(out_dir, session, match_rows, uploads, exceptions, ups_cfg):
    os.makedirs(out_dir, exist_ok=True)
    sid = session['id']
    # ---------------- Matching file
    wb = Workbook(); ws = wb.active; ws.title = 'Matching'
    H = ['Bank Row', 'Bank Value Date', 'Bank Txn Date', 'Bank Remarks', 'Debit', 'Credit', 'Bank Classification', 'Bank UTR', 'Payment Mode',
         'Verified LAN ID', 'WhatsApp Sender', 'WhatsApp Message Ref', 'WhatsApp Time', 'Screenshot', 'LAN Pairing',
         'OCR UTR', 'OCR Amount', 'OCR Date', 'OCR Time', 'OCR Status', 'OCR Result',
         'AllCloud LAN', 'AllCloud Date', 'AllCloud Amount', 'AllCloud UTR', 'Matching Status', 'Reason', 'Exception ID']
    R = []
    for m in match_rows:
        im, ac = m.get('img') or {}, m.get('ac') or {}
        R.append([m['row_no'], _ddmmyyyy(m['value_date']), _ddmmyyyy(m['txn_date']), m['remarks'], m['debit'] or '', m['credit'] or '',
                  m['classification'], m.get('utr') or '', m.get('mode') or '', m.get('lan') or '',
                  im.get('sender', ''), im.get('msg_ref', ''), str(im.get('ts', '') or ''), im.get('path') or '', im.get('pairing', ''),
                  im.get('utr') or '', im.get('amount') or '', _ddmmyyyy(im.get('pay_date')) if im.get('pay_date') else '', im.get('time_raw', ''),
                  im.get('pay_status') or '', im.get('ocr_result') or '',
                  ac.get('lan', ''), _ddmmyyyy(ac.get('date')) if ac.get('date') else '', ac.get('amount', ''), ac.get('utr', ''),
                  m['status'], m.get('reason', ''), m.get('exc', '')])
    _sheet(ws, H, R, {'Bank Remarks': 44, 'Reason': 60, 'LAN Pairing': 36}, status_col=H.index('Matching Status'), link_col=H.index('Screenshot'))
    _summary(wb, session, match_rows, uploads, exceptions)
    f1 = os.path.join(out_dir, f'Matching_File_{sid}.xlsx'); wb.save(f1)
    # ---------------- AllCloud upload file (exact 17-column template)
    wb = Workbook(); ws = wb.active; ws.title = 'Upload'
    R = []
    for u in uploads:
        v = {'AssetType': ups_cfg['AssetType'], 'AssetNo': u['lan'], 'Received Amount': u['amount'], 'Received Date': _ddmmyyyy(u['date']),
             'Ledger Name': ups_cfg['Ledger Name'], 'Voucher Number': u['utr'], 'Payment Type': ups_cfg['Payment Type'],
             'Mode of Payment': ups_cfg['Mode of Payment'], 'Channel': ups_cfg['Channel'], 'Upload Status': ups_cfg['Upload Status']}
        R.append([v.get(c, None) for c in UPLOAD_COLS])
    _sheet(ws, UPLOAD_COLS, R)
    for row in ws.iter_rows(min_row=2):
        row[6].number_format = '@'
        row[6].value = str(row[6].value)
    f2 = os.path.join(out_dir, f'AllCloud_Upload_File_{sid}.xlsx'); wb.save(f2)
    # ---------------- Exception file
    wb = Workbook(); ws = wb.active; ws.title = 'Exceptions'
    H = ['Exception ID', 'Exception Type', 'Source', 'Bank Row', 'Bank Date', 'Bank UTR', 'Bank Amount', 'WhatsApp Sender', 'WhatsApp Message Ref',
         'Message Time', 'Screenshot', 'LAN (original text)', 'LAN ID', 'LAN Pairing', 'OCR UTR', 'OCR Amount', 'OCR Date', 'OCR Status', 'OCR Result',
         'AllCloud LAN', 'AllCloud Date', 'AllCloud Amount', 'AllCloud UTR', 'Current Value', 'Expected Value', 'Mismatch', 'Suggested Action', 'Status']
    R = [[e['exception_id'], e['type'], e['source'], e['bank_row'], _ddmmyyyy(e['bank_date']) if e['bank_date'] else '', e['bank_utr'], e['bank_amount'],
          e['wa_sender'], e['msg_ref'], e['msg_time'], e['screenshot'], e['lan_raw'], e['lan_id'], e['pairing'], e['ocr_utr'], e['ocr_amount'],
          _ddmmyyyy(e['ocr_date']) if e['ocr_date'] else '', e['ocr_status'], e['ocr_result'], e['ac_lan'],
          _ddmmyyyy(e['ac_date']) if e['ac_date'] else '', e['ac_amount'], e['ac_utr'], e['current'], e['expected'], e['mismatch'], e['action'], e['status']]
         for e in exceptions]
    _sheet(ws, H, R, {'Mismatch': 50, 'Suggested Action': 50, 'LAN Pairing': 36}, status_col=H.index('Exception Type'), link_col=H.index('Screenshot'))
    for row in ws.iter_rows(min_row=2):
        if row[1].value == 'Override Required':
            for c in row[:3]: c.fill = PatternFill('solid', fgColor='FCE3EC')
    f3 = os.path.join(out_dir, f'Exception_File_{sid}.xlsx'); wb.save(f3)
    return f1, f2, f3


def _summary(wb, s, match_rows, uploads, exceptions):
    ws = wb.create_sheet('Summary', 0)
    from collections import Counter
    st = Counter(m['status'] for m in match_rows)
    ex = Counter(e['type'] for e in exceptions)
    lines = [('Session ID', s['id']), ('Bank statement', s.get('bank_file')), ('AllCloud report', s.get('ac_file')),
             ('WhatsApp range', f"{s.get('wa_start')} to {s.get('wa_end')}"), ('Matching started by', s.get('match_by')), ('', ''),
             ('Bank rows', len(match_rows))] + [(k, v) for k, v in st.most_common()] + [('', ''), ('AllCloud upload rows', len(uploads)),
             ('Exceptions', len(exceptions))] + [('  ' + k, v) for k, v in ex.most_common()]
    for a, b in lines:
        ws.append([a, b])
    ws.column_dimensions['A'].width = 40; ws.column_dimensions['B'].width = 50
    for c in ws['A']: c.font = Font(bold=True)
