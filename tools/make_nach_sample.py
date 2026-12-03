"""Dummy files for testing the ICICI NACH Collection Upload Automation.

sample_data/nach/
  LAN_RefNo_Master_Initial.xlsx  2,000+ rows (some LANs re-mandated -> several rows; some repeated rows; one UMRN on two LANs)
  LAN_RefNo_Master_New_Dec.xlsx  20 new LANs + one LAN with a new UMRN
  ICICI_NACH_Collection_05-12-2026.xlsx   the 9-column ICICI file (success + failed rows, all test cases)
All values are invented.
"""
import os, random
from openpyxl import Workbook
from openpyxl.styles import Font

random.seed(7)
OUT = os.path.join(os.path.dirname(__file__), '..', 'sample_data', 'nach')
os.makedirs(OUT, exist_ok=True)
U = lambda n: f'ICIC70216122{n:08d}'

def save(rows, header, name, fmt=None):
    wb = Workbook(); ws = wb.active
    ws.append(header)
    for c in ws[1]: c.font = Font(bold=True)
    for r in rows: ws.append(r)
    if fmt: fmt(ws)
    for col in 'ABCDEFGHI': ws.column_dimensions[col].width = 24
    wb.save(os.path.join(OUT, name))

# ---- initial master
master = [[f'MCL{10000 + i}', U(i)] for i in range(1, 2001)]
for i in range(20, 50):                       # 30 LANs got a new mandate: later row = new UMRN
    master.append([f'MCL{10000 + i}', U(500000 + i)])
master.append(['MCL10003', U(3)])             # exact repeated row (kept)
master.append(['MCL10077', U(77)])            # exact repeated row (kept)
master.append(['MCL10601', U(600)])           # MCL10601's last UMRN = MCL10600's UMRN -> one UMRN, two current LANs
master.append(['', U(999999)])                # invalid row (blank LAN) -> skipped
save(master, ['LAN ID', 'Unique regi number'], 'LAN_RefNo_Master_Initial.xlsx')

# ---- next month's additions
new = [[f'MCL{12000 + i}', U(700000 + i)] for i in range(1, 21)]
new.append(['MCL10010', U(800010)])           # re-mandate of an existing LAN
save(new, ['LAN ID', 'Unique regi number'], 'LAN_RefNo_Master_New_Dec.xlsx')

# ---- ICICI NACH file
names = ['LAKSHMI DEVI', 'MAHESH GOWDA', 'ANITHA R', 'BASAVARAJ H', 'SURESH REDDY', 'KAVYA N', 'RAMESH B', 'GEETHA S']
rows, tx = [], 9100045000
def add(umrn, amt, status, code='', desc='', date='05-12-2026', txn=None):
    global tx
    tx += 1
    status = 'Bill Payment Successful' if status == '00' else ('Bill Payment Failed' if status != 'MISMATCH' else 'Bill Payment Failed')
    rows.append([umrn, str(txn or tx), 'NACH - ACH - DR', random.choice(names), amt, date + ' 00:00:00', status, code, '' if desc == 'Success' else desc])

for i in random.sample(range(60, 1900), 55):          # normal successful collections
    add(U(i), random.choice([2150, 2480, 3100, 3600, 4250, 5200]), '00', '00', 'Success')
for i in random.sample(range(60, 1900), 8):           # failed collections
    code, desc = random.choice([('04', 'Balance Insufficient'), ('01', 'Account Closed or Transferred'), ('68', 'A/c blocked or frozen'), ('05', 'Not arranged for')])
    add(U(i), 3100, code, code, desc)
add(U(500025), 2900, '00', '00', 'Success')                 # new UMRN of re-mandated LAN MCL10025 -> matched
add(U(30), 2900, '00', '00', 'Success')                     # OLD UMRN of MCL10030 -> not accepted
add(U(600), 3300, '00', '00', 'Success')                    # UMRN on two current LANs -> review
add('', 2500, '00', '00', 'Success')                        # blank UMRN
add('ICIC7021612299999999', 4100, '00', '00', 'Success')    # unknown UMRN, success
add('ICIC7021612299999998', 4100, '04', '04', 'Balance Insufficient')  # unknown UMRN, failed -> still in File 3
add(U(700005), 3800, '00', '00', 'Success')                 # new-month LAN MCL12005: unmatched until the new master rows are added
add(U(700012), 3800, '00', '00', 'Success')                 # new-month LAN MCL12012
add(U(800010), 2700, '00', '00', 'Success')                 # MCL10010 new UMRN (only in the new-month file)
add(U(1500), 'NA', '00', '00', 'Success')                   # success row with invalid amount
add(U(1501), 3600, '00', '00', 'Success', date='31-11-2026')# success row with invalid date
add(U(1502), 4250, '00', '00', 'Success', txn=9100045201)   # duplicate Transaction ID (two identical lines)
add(U(1502), 4250, '00', '00', 'Success', txn=9100045201)
add(U(1503), 3100, 'MISMATCH', '00', '')                    # Reason Code 00 but Status says Failed -> Check manually

def fmt(ws):
    # one Reason Code cell stored as the number 0 shown as "00" (common in Excel) - must still count as 00
    c = ws.cell(row=3, column=8); c.value = 0; c.number_format = '00'
save(rows, ['Unique_Registration_Number', 'Transaction ID', 'Presentment Mode', 'Customer Name', 'Amount', 'Date', 'Status',
            'Reason Code', 'Reason description'], 'ICICI_NACH_Collection_05-12-2026.xlsx', fmt)
print('written to', os.path.abspath(OUT), len(master), len(new), len(rows))
