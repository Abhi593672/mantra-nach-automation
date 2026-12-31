"""Creates DUMMY input files for trying the UPI reconciliation (all names, numbers and UTRs are invented).

Outputs (in sample_data/upi/):
  Detailed_Due_Report_SAMPLE_BL.xlsx / _VL.xlsx   SBL and SGL Due Reports (title rows, then 'Loan Number', 'Customer Name'…)
  SBL_SAMPLE_COLLECTION.xlsx                      LMS collection report (one UPI entry already entered by an agent)
  ICICI_Statement_SAMPLE.xlsx                     raw bank statement: UPI credits, a YESF bulk credit, NACH, a debit
  WhatsApp Chat - Automation.zip                  'Export chat (with media)': LAN messages first, screenshots after,
                                                  one screenshot sent twice, one with the UTR cut off, one wrong LAN

Run:  python tools/make_upi_sample.py   then upload the files on UPI → New reconciliation (chat ZIP under WhatsApp payments).
"""
import io
import os
import zipfile

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sample_data', 'upi')
DAY = '24/11/2026'
LOANS = [  # LAN, name, mobile, EMI, product
    ('MCL19990000000011', 'KESHAVRAM', '9000001111', 3000, 'SBL'), ('MCL19990000000022', 'ROHIT MAURYA', '9000002222', 4000, 'SBL'),
    ('MCL19990000000033', 'ANIL KUMAR', '9000003333', 2232, 'SBL'), ('MCL29990000000044', 'NITIN SHARMA', '9000004229', 1000, 'SGL'),
    ('MCL29990000000055', 'SITA RAJPUT', '9000005555', 3000, 'SGL'), ('MCL29990000000066', 'GEETA PATIL', '9000006666', 1500, 'SGL'),
]


def font(size):
    for f in ('DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 'arialbd.ttf'):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def shot(lines):
    """A plain payment-app style screenshot (big text so OCR reads it like a phone screenshot)."""
    im = Image.new('RGB', (720, 1280), 'white')
    d = ImageDraw.Draw(im)
    y = 120
    for text, size in lines:
        d.text((60, y), text, fill='black', font=font(size))
        y += size + 34
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=92)
    return b.getvalue()


def gpay(amount, utr, payer, when='24 Nov 2026, 10:30 am'):
    return shot([('Paid to', 30), ('M S SAVANI FINANCIALS LIMITED', 30), ('mssavanifinancials.eazypay@icici', 24),
                 (f'₹{amount:,}', 64), ('Completed', 30), (when, 26), (f'From: {payer}', 26), (f'UPI transaction ID: {utr}', 26)])


def paytm_cut(amount_words, payer, when='24 Nov, 12:02 PM'):
    return shot([('Paytm', 30), ('M S Savani Financi..', 30), ('mssavanifinancialslimited.eaz...', 24), (amount_words, 30),
                 ('Rupees', 26), ('Paid Successfully', 30), (f'From {payer}', 26), (f'{when}  Ref No: 618...', 26)])


def book(path, title, header, rows, blank=3):
    wb = Workbook()
    ws = wb.active
    ws.append([title])
    for _ in range(blank - 1):
        ws.append([])
    ws.append(header)
    for r in rows:
        ws.append(list(r))
    wb.save(path)


def main():
    os.makedirs(OUT, exist_ok=True)
    head = ['Branch Name', 'Loan Type', 'CIF Id', 'Loan Number', 'File No', 'Customer Name', 'Customer  Contact No',
            'Alternate Contact No', 'Installment Amount', 'Arrears In Amount ', 'DPD', 'Collection Executive']
    for p, suffix in (('SBL', 'BL'), ('SGL', 'VL')):
        book(os.path.join(OUT, f'Detailed_Due_Report_SAMPLE_{suffix}.xlsx'), 'Detail due Report', head,
             [('BRANCH', 'Secured Loan', i, lan, i, nm, mob, mob, emi, 0, 0, 'Ravi Kumar')
              for i, (lan, nm, mob, emi, prod) in enumerate(LOANS) if prod == p])
    book(os.path.join(OUT, 'SBL_SAMPLE_COLLECTION.xlsx'), 'Loan Collection',
         ['AgreementNo', 'Branch', 'CentreName', 'CustomerName', 'MobileNumber', 'TransactionDate', 'ModeOfPayment', 'Channel',
          'VoucherNo', 'InstrumentNo', 'LedgerName', 'AmountPaid'],
         [('MCL19990000000033', 'BRANCH', 'C', 'ANIL KUMAR', '9000003333', '2026-11-24', 'Bank', 'UPI', 'UPI/501000000005/', '0',
           'ICICI Bank', 2232)], blank=2)
    credits = [('UPI/501000000001/Payment from Ph/9000001111@axl/FINO PAYMENTS/AXL1', 3000),
               ('UPI/501000000003/UPI/rohit.m@okicici/STATE BANK OF I/ICI2', 4000),
               ('UPI/501000000005/UPI/anil@ybl/STATE BANK OF I/YBL3', 2232),
               ('UPI/618000000099/Money sent/geeta@paytm/KOTAK MAHINDRA/PTM4', 1500),
               ('UPI/501000000008/UPI/mohan@okaxis/AXIS BANK/AXI5', 8400),
               ('YESF262185858444', 52000), ('NACH - PAYU', 15000)]
    rows = [(i + 1, DAY, DAY, '', rem, '', amt, 100000 + i) for i, (rem, amt) in enumerate(credits)]
    rows.append((len(rows) + 1, DAY, DAY, '', 'NEFT/charges', 250, '', 99000))
    book(os.path.join(OUT, 'ICICI_Statement_SAMPLE.xlsx'), 'DETAILED STATEMENT',
         ['S No.', 'Value Date', 'Transaction Date', 'Cheque Number', 'Transaction Remarks', 'Withdrawal Amount (INR )',
          'Deposit Amount (INR )', 'Balance (INR )'], rows, blank=6)
    chat = [('12:01 pm', 'Ravi Kumar', 'ZZ9XX0YY1AAA00001\tMCL19990000000011\t20000001\tKESHAVRAM .'),
            ('12:01 pm', 'Ravi Kumar', 'ZZ9XX0YY1AAA00002\tMCL19990000000022\t20000002\tROHIT MAURYA'),
            ('12:02 pm', 'Ravi Kumar', 'Geeta Patil MCL29990000000066'),
            ('12:02 pm', 'Ravi Kumar', 'Mohan Lal jha MCL000999'),
            ('12:03 pm', 'Ravi Kumar', 'IMG-20261124-WA0001.jpg (file attached)'),
            ('12:03 pm', 'Ravi Kumar', 'IMG-20261124-WA0002.jpg (file attached)'),
            ('12:03 pm', 'Ravi Kumar', 'IMG-20261124-WA0003.jpg (file attached)'),
            ('12:04 pm', 'Ravi Kumar', 'IMG-20261124-WA0004.jpg (file attached)'),
            ('09:59 pm', 'Agent Two', 'IMG-20261124-WA0005.jpg (file attached)')]
    images = {'IMG-20261124-WA0001.jpg': gpay(3000, '501000000001', 'Mr Keshavram'),
              'IMG-20261124-WA0002.jpg': gpay(4000, '501000000003', 'ROHIT MAURYA'),
              'IMG-20261124-WA0003.jpg': paytm_cut('OneThousandFiveHundred', 'Geeta Patil'),
              'IMG-20261124-WA0004.jpg': gpay(8400, '501000000008', 'Mohan Lal Jha', '24 Nov 2026, 2:30 pm'),
              'IMG-20261124-WA0005.jpg': gpay(4000, '501000000003', 'ROHIT MAURYA')}   # sent again
    with zipfile.ZipFile(os.path.join(OUT, 'WhatsApp Chat - Automation.zip'), 'w') as z:
        z.writestr('WhatsApp Chat with Automation.txt', ''.join(f'24/11/26, {t} - {who}: {txt}\n' for t, who, txt in chat))
        for name, data in images.items():
            z.writestr(name, data)
    print('Dummy files written to', OUT)


if __name__ == '__main__':
    main()
