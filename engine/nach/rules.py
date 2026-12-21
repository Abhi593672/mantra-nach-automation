"""Fixed rules and values of the ICICI NACH Collection Upload (process document, section C).

Everything a business user might ask about ("which column?", "what counts as paid?") is defined here,
so the rest of the code never repeats a literal.
"""

from __future__ import annotations

import os
import re

from .. import db

# ---------------------------------------------------------------- ICICI bank file (step 3)
BANK_COLS = [
    'Unique_Registration_Number',
    'Transaction ID',
    'Presentment Mode',
    'Customer Name',
    'Amount',
    'Date',
    'Status',
    'Reason Code',
    'Reason description',
]
REF_COL = 'Unique_Registration_Number'  # treated as the UMRN / reference number (step 3.4)
TEXT_COLS = ('Status', 'Reason Code', 'Unique_Registration_Number', 'Transaction ID')  # never converted to numbers

# Step 5: a row is a successful collection only when the Reason Code is 00 AND the Status text says successful.
# (The ICICI file carries "00" in Reason Code; Status holds the text "Bill Payment Successful" / "Bill Payment Failed".)
SUCCESS_CODES = ('00', '0')
SUCCESS_STATUS = 'bill payment successful'

DATE_FORMATS = [
    '%d-%m-%Y %H:%M:%S',
    '%d/%m/%Y %H:%M:%S',
    '%d-%m-%Y',
    '%d/%m/%Y',
    '%Y-%m-%d',
    '%d-%b-%Y',
    '%d %b %Y',
    '%d.%m.%Y',
    '%d-%m-%y',
    '%d/%m/%y',
    '%Y-%m-%d %H:%M:%S',
]

# ---------------------------------------------------------------- LAN - UMRN master (step 2)
LAN_HEADERS = ('lan id', 'lan', 'lan_id', 'agreementno', 'agreement no')
REF_HEADERS = (
    'reference id',
    'reference id (umrn)',
    'ref id',
    'reference no',
    'unique regi number',
    'unique registration number',
    'unique reg number',
    'reference number',
    'ref no',
    'umrn number',
    'umrn',
    'umrn no',
)
LAN_RE = re.compile(r'^[A-Z]{2,12}[0-9][A-Z0-9]{4,}$')  # MCL..., BHN..., WCARPLUNS... (letters then digits)
EMI_SHEET, EMI_LAN_COL, EMI_REF_COL = 'MAIN', 1, 17  # EMI DUE file: sheet MAIN, column B = LAN, column R = reference


# ---------------------------------------------------------------- matching status (step 4, File 3)
class Match:
    MATCHED = 'Matched'
    NOT_FOUND = 'LAN Not Found'  # UMRN not in the master, or only on an older row of a LAN
    MISSING = 'UMRN Missing'  # blank Unique_Registration_Number
    MULTIPLE = 'More Than One LAN Found'  # one UMRN is the current number of two or more LANs


CHECK_MANUALLY = 'Check manually'  # Reason Code and Status disagree: never uploaded


# ---------------------------------------------------------------- File 1: AllCloud upload (exact order)
UPLOAD_COLS = [
    'AssetType',
    'AssetNo',
    'Received Amount',
    'Received Date',
    'Ledger Name',
    'Late Payment',
    'Voucher Number',
    'Payment Type',
    'Cheque No',
    'Mode of Payment',
    'Channel',
    'Comments',
    'Interest Amount',
    'LPI Discount',
    'Collection Charges',
    'Upload Status',
    'Error Message',
]
ASSET_TYPE = 'AgreementNo'
LEDGER = 'ICICI Bank'
PAYMENT_TYPE = 'EMI'
PAYMENT_MODE = 'Bank'
CHANNEL = 'NACH'
UPLOAD_STATUS = 'ToDo'
RECEIVED_DATE_FORMAT = 'dd/mm/yyyy'  # real Excel date, as in the AllCloud template


# ---------------------------------------------------------------- products (one ICICI file per product and debit date)
PRODUCTS = ('SBL', 'SGL')


def product_from_name(file_name: str) -> str:
    """'NACH-SBL COLLECTION.xlsx' -> 'SBL'; '' when the name does not say (the screen then asks)."""
    found = [p for p in PRODUCTS if p in file_name.upper()]
    return found[0] if len(found) == 1 else ''


# ---------------------------------------------------------------- run life cycle
class RunStatus:
    REVIEW = 'REVIEW'  # uploaded and checked, maker reviewing
    PENDING = 'PENDING'  # sent for approval
    APPROVED = 'APPROVED'  # File 1 released
    DONE = 'DONE'  # older name of APPROVED (kept for old runs)
    UPLOADED = 'UPLOADED'  # marked as uploaded to AllCloud
    DISCARDED = 'DISCARDED'  # a draft thrown away by its maker or Admin (kept for the record)
    CHECKED = 'CHECKED'  # reviewed by the Checker with File 1 empty: nothing for AllCloud, closed
    REJECTED = 'REJECTED'  # closed for good by the Checker; the file may be uploaded again as a new run

    APPROVED_STATES = (APPROVED, DONE, UPLOADED)


STATUS_TEXT = {
    RunStatus.REVIEW: 'Draft',
    RunStatus.PENDING: 'Waiting for approval',
    RunStatus.APPROVED: 'Approved',
    RunStatus.DONE: 'Approved',
    RunStatus.UPLOADED: 'Uploaded to AllCloud',
    RunStatus.DISCARDED: 'Discarded',
    RunStatus.REJECTED: 'Rejected',
    RunStatus.CHECKED: 'Checked, nothing for AllCloud',
}


class NachError(Exception):
    """A problem the user must fix (shown on screen as it is)."""


class AlreadyDone(NachError):
    """The uploaded file was already handled in an earlier run: the screen offers to open that run."""

    def __init__(self, msg: str, run_id: str):
        super().__init__(msg)
        self.run_id = run_id


class NeedColumns(Exception):
    """The EMI DUE layout was not recognised: the user picks the sheet and the two columns once."""

    def __init__(self, msg: str, sheets: dict):
        super().__init__(msg)
        self.sheets = sheets  # {sheet name: [(column index, header text / sample)]}


# ---------------------------------------------------------------- Admin settings
def approval_on() -> bool:
    """Maker-checker approval before File 1 (Admin setting, on by default)."""
    return db.get_setting('nach_approval', 'on') == 'on'


def voucher_bank() -> str:
    """Voucher ending set by Admin: ICIC as in the AllCloud template, or ICICI."""
    return db.get_setting('nach_voucher_bank', os.environ.get('NACH_VOUCHER_BANK', 'ICIC'))


def voucher(date_text: str) -> str:
    """Voucher Number: TPSL-<DD-MM-YYYY>-NACH5287-<ICIC|ICICI>."""
    return f'TPSL-{date_text}-NACH5287-{voucher_bank()}'
