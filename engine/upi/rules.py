"""Fixed rules and values of the UPI Collection Reconciliation.

Everything a business user might ask about ("which credits are UPI?", "when is a LAN paired on its own?",
"what goes into the AllCloud file?") is defined here, so the rest of the code never repeats a literal.
"""

from __future__ import annotations

import os
import re

from .. import db

# ---------------------------------------------------------------- products and banks
PRODUCTS = ('SBL', 'SGL')
DUE_PRODUCT = {'BL': 'SBL', 'VL': 'SGL'}         # Detailed Due Report file names end in _BL / _VL
BANKS = ('ICICI', 'AU')
LEDGER = {'ICICI': 'ICICI Bank', 'AU': 'AU Small Finance Bank'}   # AllCloud "Ledger Name" per bank account


# ---------------------------------------------------------------- bank credits: what kind each one is
class Kind:
    UPI = 'UPI'                    # one customer's UPI payment: matched one by one
    YESF = 'YESF bulk'             # one credit for many loans: needs the split file
    NACH = 'NACH / TPSL / PayU'    # handled by the NACH automation or the PayU settlement
    LOGIN = 'Login fees'
    OTHER = 'Other'


KIND_RULES = [   # first match wins; tested against the start / text of the bank remark (upper case)
    (Kind.UPI, re.compile(r'^UPI/')),
    (Kind.YESF, re.compile(r'^YESF')),
    (Kind.NACH, re.compile(r'NACH|TPSL|PAYU')),
    (Kind.LOGIN, re.compile(r'LOGIN')),
]
MATCHED_KINDS = (Kind.UPI,)        # only these go through matching; the rest are listed for information


# ---------------------------------------------------------------- one bank credit's result
class Status:
    READY = 'Ready to upload'                 # screenshot (or two bank-side signals), bank credit and LAN agree
    IN_LMS = 'Already in LMS'                 # the UTR is already entered in LMS: nothing to do
    UPLOADED = 'Already uploaded'             # the portal already sent this UTR to AllCloud in an earlier result
    EXCEPTION = 'Exception'                   # a person must choose the LAN, or leave the credit out
    LEFT_OUT = 'Left out'                     # a person decided it does not go to AllCloud (with the reason)
    NOT_UPI = 'Not a UPI credit'              # YESF, NACH, login fees, other: listed only


FOR_ALLCLOUD = (Status.READY,)


# ---------------------------------------------------------------- one credit's place in the bank master
class Credit:
    OPEN = 'Open'                           # waiting for the next run (new, or an exception carried forward)
    IN_RUN = 'In a run'                     # taken by a run that is not approved yet
    APPROVED = 'Approved, for AllCloud'     # in an approved run; Operations has not marked it uploaded yet
    UPLOADED = 'Uploaded to AllCloud'       # Operations marked the run as uploaded into AllCloud
    IN_LMS = 'Already in LMS'               # the agent had already entered it
    LEFT_OUT = 'Left out'                   # a person decided it does not go to AllCloud
    NOT_UPI = 'Not UPI (listed only)'       # YESF, NACH, PayU, login fees, other


OLD_DAYS = 30               # an open exception older than this many days is flagged "old"

# a screenshot that is not used for a credit, and why
class Shot:
    USED = 'Matched to a credit'
    DUPLICATE = 'Same screenshot sent again'
    NO_CREDIT = 'No bank credit found'
    NOT_PAID = 'Payment not successful'
    WRONG_PAYEE = 'Not paid to Mantra'
    UNREADABLE = 'UTR or amount not readable'


# ---------------------------------------------------------------- LAN pairing (the agreed rules)
PAYEE_WORDS = ('SAVANI', 'EAZYPAY')     # the screenshot must show M S Savani Financials (…eazypay@icici)
DATE_DAYS = 1                           # screenshot date within ±1 day of the bank credit
TIME_MINUTES = 15                       # a screenshot with a cut-off UTR: time within ±15 minutes of the credit
NAME_SCORE = 80                         # RapidFuzz score per name word: 'Sharma' = 'Sarma', 'Ram' != 'Raj'
NOISE_WORDS = {'emi', 'part', 'payment', 'paid', 'done', 'bucket', 'bkt', 'month', 'baki', 'kal', 'and', 'the', 'mr', 'mrs',
               'ms', 'shri', 'smt', 'jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
               'upi', 'from', 'sent', 'using', 'bank', 'limited', 'savani', 'financials', 'payments'}

# points per signal; a LAN is paired on its own only when it is the single clear winner
SIGNALS = {
    'caption': 3,          # the LAN typed with the screenshot
    'msg_name': 3,         # the agent's LAN message names a customer, and that name is on the screenshot (two sources agree)
    'name': 2,             # the Due Report customer name is in the bank remark (names repeat across loans: weaker)
    'mobile': 2,           # payer mobile / UPI ID last 4 digits = the customer's mobile in the Due Report
    'memory': 3,           # this UPI ID paid this LAN before (approved results and LMS)
    'agent': 1,            # the LAN belongs to the agent who sent the screenshot (Due Report "Collection Executive")
    'emi': 1,              # amount = the EMI of that LAN
}
AUTO_MIN = 3               # at least this many points ...
AUTO_LEAD = 2              # ... and this many more than the next LAN
NO_SHOT_MIN = 5            # with no screenshot: two independent strong signals (e.g. memory + mobile), never weak hints alone

LAN_RE = re.compile(r'\b([A-Z]{3}\d{5,15})\b')     # MCL + 14 digits, other loan books, and typos with digits missing
UTR_RE = re.compile(r'(?<!\d)(\d{12})(?!\d)')


# ---------------------------------------------------------------- AllCloud upload file (FinancePayments)
UPLOAD_SHEET = 'FinancePayments'
UPLOAD_COLS = ['AssetType', 'AssetNo', 'Received Amount', 'Received Date', 'Ledger Name', 'Late Payment', 'Voucher Number',
               'Payment Type', 'Cheque No', 'Mode of Payment', 'Channel', 'Comments', 'Interest Amount', 'LPI Discount',
               'Collection Charges', 'Upload Status', 'Error Message']
ASSET_TYPE, PAYMENT_TYPE, PAYMENT_MODE, CHANNEL = 'AgreementNo', 'EMI', 'Bank', 'UPI'


def voucher(utr: str) -> str:
    """Voucher Number and Cheque No: UPI/<UTR>/, as in Ops' AllCloud sheets."""
    return f'UPI/{utr}/'


# ---------------------------------------------------------------- run life cycle (same names as NACH)
class RunStatus:
    DRAFT = 'REVIEW'          # inputs being added, matched, exceptions being fixed
    PENDING = 'PENDING'       # sent for approval
    APPROVED = 'APPROVED'     # upload file released
    UPLOADED = 'UPLOADED'     # marked as uploaded to AllCloud
    REJECTED = 'REJECTED'
    DISCARDED = 'DISCARDED'
    CHECKED = 'CHECKED'       # approved with nothing for AllCloud: closed

    OPEN = (DRAFT, PENDING, APPROVED)


STATUS_TEXT = {
    RunStatus.DRAFT: 'Draft',
    RunStatus.PENDING: 'Waiting for approval',
    RunStatus.APPROVED: 'Approved',
    RunStatus.UPLOADED: 'Uploaded to AllCloud',
    RunStatus.REJECTED: 'Rejected',
    RunStatus.DISCARDED: 'Deleted',
    RunStatus.CHECKED: 'Checked, nothing for AllCloud',
}


class UpiError(Exception):
    """A problem the user must fix (shown on screen as it is)."""


# ---------------------------------------------------------------- Admin settings
def wa_number() -> str:
    """The WhatsApp number linked to the portal (a test number while testing; Mantra's company number in production)."""
    return db.get_setting('upi_wa_number', '')


def wa_groups() -> list:
    """The collection group name(s) the bot reads, one per line in Settings."""
    return [g.strip() for g in (db.get_setting('upi_wa_groups', '') or '').splitlines() if g.strip()]


def keep_days() -> int:
    """Screenshots are deleted after this many days (90 by default)."""
    try:
        return max(1, int(db.get_setting('upi_keep_days', '90')))
    except ValueError:
        return 90


def approval_on() -> bool:
    return db.get_setting('upi_approval', 'on') == 'on'


def session_dir() -> str:
    """Where the WhatsApp login of the linked number is kept (a permanent folder on the server)."""
    return os.environ.get('WA_SESSION_DIR', '').strip() or os.path.join(db.BASE, 'whatsapp_login')
