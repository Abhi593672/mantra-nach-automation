"""Reading a payment screenshot (GPay, PhonePe, Paytm, Navi, bank apps) with RapidOCR.

read(image bytes) -> {utr, utr_cut, amount, date, time, success, payee_ok, lan, text}. The text is kept so LAN pairing
can look for customer names on the screenshot. RapidOCR read all test screenshots correctly; Tesseract misread UTRs.
"""

from __future__ import annotations

import io
import re
import threading

from .rules import LAN_RE, PAYEE_WORDS

MON = r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)'
MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}
NUM = dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, eleven=11, twelve=12, thirteen=13,
           fourteen=14, fifteen=15, sixteen=16, seventeen=17, eighteen=18, nineteen=19, twenty=20, thirty=30, forty=40,
           fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)

_engine = None
_lock = threading.Lock()


def _ocr():
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _engine = RapidOCR()
    return _engine


def lines(data: bytes) -> list:
    """The screenshot's text lines, top to bottom (the image is enlarged 2x first: small text reads better)."""
    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert('RGB')
    im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    res, _ = _ocr()(np.array(im))
    res = sorted(res or [], key=lambda r: (round(r[0][0][1] / 12), r[0][0][0]))
    return [r[1].strip() for r in res]


def words_to_num(t: str):
    """'OneThousandFiveHundred' (Paytm writes the amount in words) -> 1500."""
    total = cur = 0
    for w in re.findall(r'[A-Z][a-z]+', t or ''):
        w = w.lower()
        if w in NUM:
            cur += NUM[w]
        elif w == 'hundred':
            cur *= 100
        elif w in ('thousand', 'lakh', 'crore'):
            total += cur * {'thousand': 1000, 'lakh': 100000, 'crore': 10000000}[w]
            cur = 0
        elif w not in ('and', 'only', 'rupees'):
            return None
    return (total + cur) or None


def fields(ls: list, year: int | None = None) -> dict:
    """The payment details found in the text lines. year: used when the screenshot shows '24 Nov' without a year."""
    flat = ' | '.join(ls)
    squashed = flat.replace(' ', '')
    utr = ''
    for i, ln in enumerate(ls):
        if re.search(r'UTR|UPI transaction ID|UPI txn ID|UPI Ref|Ref No|Transaction ID', ln, re.I):
            m = re.search(r'(?<!\d)(\d{12})(?!\d)', ln.replace(' ', '')) or (
                re.search(r'(?<!\d)(\d{12})(?!\d)', ls[i + 1].replace(' ', '')) if i + 1 < len(ls) else None)
            if m:
                utr = m.group(1)
                break
    if not utr:
        m = re.search(r'(?<![\dA-Z])(\d{12})(?!\d)', flat)
        utr = m.group(1) if m else ''
    amount = None
    for ln in ls:                   # the big amount line: "3,000", "R4,000", "₹1,500", "#1,000" (₹ is often read as 天)
        s = ln.replace(' ', '')
        m = re.fullmatch(r'(?:[₹₨R%z2#]|[^\x00-\x7f])?(\d{1,3}(?:,\d{2,3})+|\d{3,6})(?:\.\d\d)?', s)
        if m and not re.fullmatch(r'\d{3,6}', s):
            amount = float(m.group(1).replace(',', ''))
            break
    if amount is None:
        m = re.search(r'(?:Paymentof|₹)[₹R2]?(\d{1,3}(?:,\d{2,3})+)', squashed)
        amount = float(m.group(1).replace(',', '')) if m else None
    if amount and amount >= 1000 and str(int(amount)).startswith('2') and \
            re.search(r'Paymentof2' + str(int(amount))[1:], squashed.replace(',', '')):
        amount = float(str(int(amount))[1:])        # "₹4,000" misread as "24,000"
    if amount is None:                              # Paytm: "OneThousandFiveHundred Rupees"
        w = next((ln for ln in ls if re.fullmatch(r'(?:[A-Z][a-z]+){2,}', ln.replace(' ', '')) and words_to_num(ln)), None)
        amount = float(words_to_num(w)) if w else None
    day = ''
    d = re.search(r'(\d{1,2})\s?(' + MON + r')[a-z]*,?\s?(20\d\d)?', flat, re.I)
    if d:
        y = int(d.group(3)) if d.group(3) else year
        if y:
            day = f'{y:04d}-{MONTHS[d.group(2).lower()[:3]]:02d}-{int(d.group(1)):02d}'
    tm = re.search(r'(\d{1,2}):(\d{2})\s?(AM|PM|am|pm)', flat)
    hhmm = ''
    if tm:
        h = int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == 'pm' else 0)
        hhmm = f'{h:02d}:{tm.group(2)}'
    lan = LAN_RE.search(squashed.upper())
    return {
        'utr': utr, 'utr_cut': bool(re.search(r'Ref No:? ?\d{0,11}(?:\.\.\.|…)', flat)) and not utr,
        'amount': amount, 'date': day, 'time': hhmm,
        'success': bool(re.search(r'successful|completed|paid successfully|money sent|payment done|transaction successful', flat, re.I)),
        'payee_ok': any(w in squashed.upper() for w in PAYEE_WORDS),
        'lan': lan.group(1) if lan else '', 'text': flat,
    }


def read(data: bytes, year: int | None = None) -> dict:
    """OCR one screenshot. Never raises: an unreadable image comes back with empty fields and error set."""
    try:
        return {**fields(lines(data), year), 'error': ''}
    except Exception as e:   # a broken image must not stop the others
        return {'utr': '', 'utr_cut': False, 'amount': None, 'date': '', 'time': '', 'success': False, 'payee_ok': False,
                'lan': '', 'text': '', 'error': f'Image could not be read ({type(e).__name__}).'}
