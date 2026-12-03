"""Step 4: read UTR, amount, date, time and status from UPI payment screenshots (Tesseract OCR).

Original extracted text is kept; cleaned values are used only for matching.
Works for the common Google Pay / PhonePe / Paytm / BHIM layouts; unclear screenshots become exceptions.
"""
import re
from datetime import datetime
from PIL import Image, ImageOps
import pytesseract

UTR_LABELS = re.compile(r'(UPI\s*transaction\s*ID|UPI\s*Ref(?:erence)?\.?\s*(?:No|Number|ID)?|UTR(?:\s*No)?|Bank\s*Ref(?:erence)?\.?\s*No|Ref(?:erence)?\.?\s*No)\s*[:.\-]?\s*$|'
                        r'(UPI\s*transaction\s*ID|UPI\s*Ref(?:erence)?\.?\s*(?:No|Number|ID)?|UTR(?:\s*No)?|Bank\s*Ref(?:erence)?\.?\s*No|Ref(?:erence)?\.?\s*No)\s*[:.\-]?\s*(\d[\d\s]{10,16}\d)', re.I)
D12 = re.compile(r'(?<![\dA-Za-z])(\d{12})(?![\d])')
AMT_TAGGED = re.compile(r'(?:₹|Rs\.?|INR|=|%|\?)\s*([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.\d{1,2})?|[0-9]+(?:\.\d{1,2})?)', re.I)
AMT_PLAIN = re.compile(r'(?<![\d,.])([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.\d{2})?|[0-9]{3,7}\.\d{2})(?![\d,])')
MONTHS = 'jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec'
DATE_PATS = [
    (re.compile(r'(\d{1,2})\s+(' + MONTHS + r')[a-z]*,?\s+(\d{4})', re.I), 'dmy_text'),
    (re.compile(r'(' + MONTHS + r')[a-z]*\s+(\d{1,2}),?\s+(\d{4})', re.I), 'mdy_text'),
    (re.compile(r'(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})'), 'dmy_num'),
]
TIME_PAT = re.compile(r'(\d{1,2}):(\d{2})(?::\d{2})?\s*([ap]\.?\s?m\.?)?', re.I)


def ocr_image(path):
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert('L')
    if im.width < 1000:
        f = 1000 / im.width
        im = im.resize((int(im.width * f), int(im.height * f)))
    return pytesseract.image_to_string(im, config='--psm 6') + '\n' + pytesseract.image_to_string(im, config='--psm 4')


def _mon(m):
    return ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'].index(m[:3].lower()) + 1


def parse(text, cfg):
    t = text or ''
    lines = [l.strip() for l in t.split('\n') if l.strip()]
    res = dict(utr_raw='', utr=None, amount_raw='', amount=None, date_raw='', pay_date=None, time_raw='', status_raw='', pay_status=None)
    # --- UTR: labelled value first, then label on one line and number on the next, then any lone 12-digit number
    for i, l in enumerate(lines):
        m = UTR_LABELS.search(l)
        if m and m.group(3):
            digits = re.sub(r'\s', '', m.group(3))
            if len(digits) == 12:
                res['utr_raw'], res['utr'] = l, digits
                break
        if m and m.group(1) and i + 1 < len(lines):
            d = D12.search(lines[i + 1].replace(' ', ''))
            if d:
                res['utr_raw'], res['utr'] = lines[i] + ' / ' + lines[i + 1], d.group(1)
                break
    if not res['utr']:
        cands = sorted(set(m.group(1) for l in lines for m in [D12.search(l.replace(' ', ''))] if m))
        if len(cands) == 1:
            res['utr_raw'], res['utr'] = cands[0], cands[0]
    # --- amount: value next to a currency sign, else the first plain formatted amount
    for l in lines:
        if res['utr'] and res['utr'] in l.replace(' ', ''):
            continue
        m = AMT_TAGGED.search(l)
        if m:
            v = float(m.group(1).replace(',', ''))
            if v > 0:
                res['amount_raw'], res['amount'] = l, round(v, 2)
                break
    if res['amount'] is None:
        for l in lines:
            if res['utr'] and res['utr'] in l.replace(' ', ''):
                continue
            if re.search(r'XXXX|\d{2}:\d{2}', l):
                continue
            m = AMT_PLAIN.search(l)
            if m:
                res['amount_raw'], res['amount'] = l, round(float(m.group(1).replace(',', '')), 2)
                break
    # --- date and time
    for l in lines:
        for pat, kind in DATE_PATS:
            m = pat.search(l)
            if not m:
                continue
            try:
                if kind == 'dmy_text':
                    d = datetime(int(m.group(3)), _mon(m.group(2)), int(m.group(1))).date()
                elif kind == 'mdy_text':
                    d = datetime(int(m.group(3)), _mon(m.group(1)), int(m.group(2))).date()
                else:
                    y = int(m.group(3)); y += 2000 if y < 100 else 0
                    d = datetime(y, int(m.group(2)), int(m.group(1))).date()
            except ValueError:
                continue
            res['date_raw'], res['pay_date'] = l, str(d)
            tm = TIME_PAT.search(l)
            if tm:
                res['time_raw'] = tm.group(0).strip()
            break
        if res['pay_date']:
            break
    if not res['time_raw']:
        for l in lines:
            tm = TIME_PAT.search(l)
            if tm and not D12.search(l):
                res['time_raw'] = tm.group(0).strip()
                break
    # --- status
    low = t.lower()
    oc = cfg['ocr']
    for kind, words in (('Failed', oc['failed_words']), ('Pending', oc['pending_words']), ('Success', oc['success_words'])):
        hit = next((w for w in words if w in low), None)
        if hit:
            res['pay_status'] = kind
            res['status_raw'] = next((l for l in lines if hit in l.lower()), hit)
            break
    # --- overall OCR result
    missing = [k for k, v in (('UTR', res['utr']), ('amount', res['amount']), ('date', res['pay_date']), ('status', res['pay_status'])) if not v]
    if len(missing) >= 3:
        res['ocr_result'] = 'Unreadable'
    elif missing:
        res['ocr_result'] = 'Incomplete: ' + ', '.join(missing) + ' not read'
    else:
        res['ocr_result'] = 'Complete'
    return res
