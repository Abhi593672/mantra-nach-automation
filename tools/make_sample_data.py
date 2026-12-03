"""Creates realistic DUMMY input files for testing the Collection Reconciliation System.

Outputs (in sample_data/):
  ICICI_Statement_01-12-2026.xlsx      - bank statement (UPI credits, NEFT, interest, debits)
  AllCloud_Collection_01-12-2026.xlsx  - AllCloud collection report
  WhatsApp Chat - Mantra Collections.zip - WhatsApp "Export chat (with media)" of the collection group

Every case in the process document is represented (see SCENARIOS below).
All names, numbers and UTRs are invented.
"""
import io, os, random, zipfile
from datetime import datetime, timedelta
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import openpyxl
from openpyxl.styles import Font

OUT = os.path.join(os.path.dirname(__file__), '..', 'sample_data')
os.makedirs(OUT, exist_ok=True)
FD = '/usr/share/fonts/truetype/dejavu/'
def F(size, bold=False):
    return ImageFont.truetype(FD + ('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'), size)

# ---------------------------------------------------------------- screenshots
def gpay(amount, utr, when, payer, status='Completed'):
    im = Image.new('RGB', (720, 1400), 'white'); d = ImageDraw.Draw(im)
    d.ellipse((310, 120, 410, 220), fill='#1a73e8'); d.text((345, 140), 'M', font=F(56, True), fill='white')
    d.text((360, 260), 'To Mantra Capital Ltd', font=F(30), fill='#202124', anchor='mt')
    d.text((360, 330), f'₹{amount:,.0f}', font=F(96, True), fill='#202124', anchor='mt')
    col = '#188038' if status == 'Completed' else '#b06000'
    d.text((360, 480), ('✓ ' if status == 'Completed' else '') + status, font=F(32), fill=col, anchor='mt')
    d.text((360, 540), when.strftime('%d %b %Y, %I:%M %p').replace('AM', 'am').replace('PM', 'pm'), font=F(28), fill='#5f6368', anchor='mt')
    d.line((60, 640, 660, 640), fill='#e0e0e0', width=2)
    y = 680
    for k, v in [('UPI transaction ID', utr), ('To', 'MANTRA CAPITAL LIMITED'), ('', 'mantracapital@icici'), ('From', payer.upper()), ('Google transaction ID', 'CICAgO' + str(random.randint(10**8, 10**9)))]:
        if k: d.text((60, y), k, font=F(26), fill='#5f6368'); y += 40
        d.text((60, y), v, font=F(30), fill='#202124'); y += 70
    return im

def phonepe(amount, utr, when, payer, status='Transaction Successful'):
    im = Image.new('RGB', (720, 1400), '#f4f3f8'); d = ImageDraw.Draw(im)
    ok = 'Successful' in status
    d.rectangle((0, 0, 720, 260), fill='#2e7d32' if ok else '#ef6c00')
    d.text((60, 90), status, font=F(40, True), fill='white')
    d.text((60, 160), when.strftime('%I:%M %p on %d %b %Y').lower().replace(' am', ' am').replace('dec', 'Dec'), font=F(28), fill='white')
    d.rounded_rectangle((30, 300, 690, 620), 18, fill='white')
    d.text((60, 330), 'Paid to', font=F(26), fill='#666'); d.text((60, 380), 'Mantra Capital Limited', font=F(34, True), fill='#222')
    d.text((660, 380), f'₹{amount:,.0f}', font=F(40, True), fill='#222', anchor='ra')
    d.text((60, 450), 'mantracapital@icici', font=F(26), fill='#666')
    d.rounded_rectangle((30, 660, 690, 1000), 18, fill='white')
    d.text((60, 690), 'Transaction ID', font=F(26), fill='#666'); d.text((60, 735), 'T' + when.strftime('%y%m%d%H%M') + str(random.randint(10**8, 10**9)), font=F(30), fill='#222')
    d.text((60, 810), 'Debited from', font=F(26), fill='#666'); d.text((60, 855), payer + '  XXXX' + str(random.randint(1000, 9999)), font=F(30), fill='#222')
    d.text((60, 925), f'UTR: {utr}', font=F(30), fill='#222')
    return im

def paytm(amount, utr, when, payer, status='Payment Successful'):
    im = Image.new('RGB', (720, 1400), 'white'); d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 720, 120), fill='#00baf2'); d.text((40, 38), 'paytm', font=F(44, True), fill='white')
    d.text((360, 230), status, font=F(38, True), fill='#21c17a' if 'Success' in status else '#e53935', anchor='mt')
    d.text((360, 310), f'Rs. {amount:,.2f}', font=F(70, True), fill='#111', anchor='mt')
    d.text((360, 430), 'Paid to MANTRA CAPITAL LIMITED', font=F(28), fill='#333', anchor='mt')
    d.text((60, 560), 'UPI Ref No: ' + utr, font=F(30), fill='#111')
    d.text((60, 630), 'Date: ' + when.strftime('%d %b %Y, %I:%M %p'), font=F(30), fill='#111')
    d.text((60, 700), 'From: ' + payer, font=F(30), fill='#111')
    return im

def jpg(im, blur=0):
    if blur: im = im.resize((180, 350)).filter(ImageFilter.GaussianBlur(blur)).resize((720, 1400))
    b = io.BytesIO(); im.save(b, 'JPEG', quality=85); return b.getvalue()

# ---------------------------------------------------------------- scenarios
D1 = datetime(2026, 12, 1)
random.seed(42)
# (key, sender, LAN, amount, utr, app, status, in_bank, allcloud, how LAN is given)
S = [
    # A: already in AllCloud with same UTR / LAN / amount / date
    dict(k='A1', snd='Ravi Kumar (Agent)', lan='MC00104521', amt=4250, utr='633512408817', app=gpay, st=None, bank=True, ac='same', lanmode='caption', t='09:42'),
    # B: missing in AllCloud, LAN in the next message from same sender (another sender's LAN in between)
    dict(k='B1', snd='Ravi Kumar (Agent)', lan='MC00104522', amt=3800, utr='633512551209', app=phonepe, st=None, bank=True, ac=None, lanmode='next', t='10:05'),
    dict(k='B2', snd='Sunita Patil (Agent)', lan='MC00104530', amt=5200, utr='633513000477', app=paytm, st=None, bank=True, ac=None, lanmode='caption', t='10:12'),
    # C: AllCloud has same LAN/date/amount but a different UTR -> Override Required
    dict(k='C1', snd='Sunita Patil (Agent)', lan='MC00104531', amt=3100, utr='633513224518', app=phonepe, st=None, bank=True, ac='other_utr', lanmode='caption', t='10:31'),
    # D: AllCloud has the same UTR but a different amount
    dict(k='D1', snd='Sunita Patil (Agent)', lan='MC00104532', amt=2900, utr='633513391022', app=gpay, st=None, bank=True, ac='diff_amount', lanmode='caption', t='11:02'),
    # Amount mismatch between bank and screenshot
    dict(k='AMT', snd='Manoj Shetty (Agent)', lan='MC00104540', amt=2500, utr='633514102231', app=paytm, st=None, bank=2550, ac=None, lanmode='caption', t='11:20'),
    # Ambiguous pairing: two images in a row, then two LAN messages
    dict(k='AMB1', snd='Manoj Shetty (Agent)', lan='MC00104541', amt=1800, utr='633514300916', app=gpay, st=None, bank=True, ac=None, lanmode='batch', t='12:10'),
    dict(k='AMB2', snd='Manoj Shetty (Agent)', lan='MC00104542', amt=2100, utr='633514300958', app=gpay, st=None, bank=True, ac=None, lanmode='batch', t='12:10'),
    # Pending payment screenshot, no bank credit
    dict(k='PEND', snd='Priya Nair (Agent)', lan='MC00104550', amt=3600, utr='633515020341', app=phonepe, st='Transaction Pending', bank=False, ac=None, lanmode='caption', t='13:15'),
    # Unreadable (blurred) screenshot, bank credit exists
    dict(k='BLUR', snd='Priya Nair (Agent)', lan='MC00104551', amt=4700, utr='633515208862', app=gpay, st=None, bank=True, ac=None, lanmode='caption', t='13:40', blur=6),
    # No LAN anywhere
    dict(k='NOLAN', snd='Kiran Rao (Agent)', lan=None, amt=2750, utr='633516001184', app=phonepe, st=None, bank=True, ac=None, lanmode='none', t='14:05'),
    # Screenshot with no bank credit
    dict(k='NOBANK', snd='Kiran Rao (Agent)', lan='MC00104561', amt=3300, utr='633516233390', app=paytm, st=None, bank=False, ac=None, lanmode='caption', t='14:30'),
    # B (second app style), LAN in caption with extra words
    dict(k='B3', snd='Kiran Rao (Agent)', lan='MC00104562', amt=6150, utr='633516480027', app=gpay, st=None, bank=True, ac=None, lanmode='caption', t='15:12'),
]

# ---------------------------------------------------------------- WhatsApp export (Android format)
lines, media = [], {}
n = 0
def wa_time(hhmm):
    h, m = map(int, hhmm.split(':')); return D1.replace(hour=h, minute=m)
def stamp(dt):
    return dt.strftime('%d/%m/%y, %I:%M %p').replace('AM', 'am').replace('PM', 'pm')
def add_text(dt, snd, txt):
    lines.append(f'{stamp(dt)} - {snd}: {txt}')
def add_img(dt, snd, data, caption=None):
    global n; n += 1
    fn = f'IMG-{dt.strftime("%Y%m%d")}-WA{n:04d}.jpg'; media[fn] = data
    lines.append(f'{stamp(dt)} - {snd}: {fn} (file attached)' + (f'\n{caption}' if caption else ''))
    return fn

lines.append('01/12/26, 9:00 am - Messages and calls are end-to-end encrypted. No one outside of this chat, not even WhatsApp, can read or listen to them.')
add_text(D1.replace(hour=9, minute=15), 'Nilesh (Ops)', 'Good morning team. Please post UPI screenshots with LAN ID.')
imgs = {}
for s in S:
    dt = wa_time(s['t']); when = dt - timedelta(minutes=random.randint(1, 6))
    im = s['app'](s['amt'], s['utr'], when, random.choice(['Lakshmi Devi', 'Mahesh Gowda', 'Anitha R', 'Basavaraj H', 'Suresh Reddy']), **({'status': s['st']} if s['st'] else {}))
    data = jpg(im, s.get('blur', 0)); imgs[s['k']] = data
    if s['lanmode'] == 'caption':
        add_img(dt, s['snd'], data, f"{s['lan']}" if s['k'] != 'B3' else f"LAN {s['lan']} EMI Dec")
    elif s['lanmode'] == 'next':
        add_img(dt, s['snd'], data)
        add_text(dt + timedelta(minutes=1), 'Sunita Patil (Agent)', 'MC00104999 will pay tomorrow')   # other sender: must be ignored
        add_text(dt + timedelta(minutes=2), s['snd'], s['lan'])
    elif s['lanmode'] == 'batch':
        add_img(dt, s['snd'], data)
        if s['k'] == 'AMB2':
            add_text(dt + timedelta(minutes=1), s['snd'], 'MC00104541')
            add_text(dt + timedelta(minutes=1), s['snd'], 'MC00104542')
    elif s['lanmode'] == 'none':
        add_img(dt, s['snd'], data)
        add_text(dt + timedelta(minutes=1), s['snd'], 'Done ✅')
# Duplicate re-post of A1 (same image bytes)
add_img(wa_time('16:02'), 'Ravi Kumar (Agent)', imgs['A1'], 'MC00104521 resent')
# Failed download: media not included in export
lines.append(f"{stamp(wa_time('16:20'))} - Priya Nair (Agent): IMG-20261201-WA0099.jpg (file attached)\nMC00104552")
add_text(wa_time('17:45'), 'Nilesh (Ops)', 'Thanks all. Reconciliation at 6 pm.')

zp = os.path.join(OUT, 'WhatsApp Chat - Mantra Collections.zip')
with zipfile.ZipFile(zp, 'w') as z:
    z.writestr('WhatsApp Chat - Mantra Collections.txt', '\n'.join(lines) + '\n')
    for fn, data in media.items(): z.writestr(fn, data)

# ---------------------------------------------------------------- ICICI statement
rows = []
bal = 1250000.00
def credit(dt, remark, amt):
    rows.append([dt, dt, '', remark, 0.0, float(amt)])
def debit(dt, remark, amt):
    rows.append([dt, dt, '', remark, float(amt), 0.0])
for s in S:
    if s['bank'] is False: continue
    amt = s['amt'] if s['bank'] is True else s['bank']
    payer = random.choice(['LAKSHMI DEVI', 'MAHESH GOWDA', 'ANITHA R', 'BASAVARAJ H'])
    credit(wa_time(s['t']).date(), f"UPI/{s['utr']}/{payer}/okaxis/Payment from Ph", amt)
credit(D1.date(), 'UPI/633517005521/RAMESH B/ybl/EMI', 3450)          # bank credit with no screenshot
credit(D1.date(), 'NEFT-SBIN0001234-ABC TRADERS-INV 2231', 125000)      # non-collection
credit(D1.date(), 'INT.CR. FOR NOV-2026', 812.40)                       # non-collection
debit(D1.date(), 'NEFT-HDFC0000123-VENDOR PAYMENT', 45000)
debit(D1.date(), 'SMS CHARGES NOV 2026', 59)
wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Statement'
ws.append(['ICICI Bank Ltd. - Detailed Statement'])
ws.append(['Account Number', 'XXXXXXXX4521', '', 'Account Name', 'MANTRA CAPITAL LIMITED'])
ws.append(['Period', '01-12-2026 to 01-12-2026'])
ws.append([])
ws.append(['S No.', 'Value Date', 'Transaction Date', 'Cheque Number', 'Transaction Remarks', 'Withdrawal Amount (INR )', 'Deposit Amount (INR )', 'Balance (INR )'])
for c in ws[5]: c.font = Font(bold=True)
for i, r in enumerate(rows, 1):
    bal += r[5] - r[4]
    ws.append([i, r[0].strftime('%d/%m/%Y'), r[1].strftime('%d/%m/%Y'), r[2], r[3], r[4] or None, r[5] or None, round(bal, 2)])
ws.column_dimensions['E'].width = 60
wb.save(os.path.join(OUT, 'ICICI_Statement_01-12-2026.xlsx'))

# ---------------------------------------------------------------- AllCloud collection report
wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Collection Report'
hdr = ['AgreementNo', 'Customer Name', 'Received Date', 'Received Amount', 'Voucher Number', 'Mode of Payment', 'Channel', 'Ledger Name', 'Payment Type']
ws.append(hdr)
for c in ws[1]: c.font = Font(bold=True)
for s in S:
    if not s['ac']: continue
    utr, amt = s['utr'], s['amt']
    if s['ac'] == 'other_utr': utr = '633599912345'
    if s['ac'] == 'diff_amount': amt = s['amt'] + 100
    ws.append([s['lan'], 'Customer ' + s['lan'][-3:], D1.strftime('%d-%m-%Y'), amt, utr, 'Bank', 'UPI', 'ICICI Bank(Fixed)', 'EMI'])
ws.append(['MC00100017', 'Customer 017', D1.strftime('%d-%m-%Y'), 5000, 'NACH-77182', 'Bank', 'NACH', 'ICICI Bank', 'EMI'])
wb.save(os.path.join(OUT, 'AllCloud_Collection_01-12-2026.xlsx'))
print('sample data written to', os.path.abspath(OUT))
print('\n'.join(lines))
