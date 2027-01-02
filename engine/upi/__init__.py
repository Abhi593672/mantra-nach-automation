"""UPI Collection Reconciliation (the second automation).

Modules
  rules     fixed values: credit kinds, results, LAN pairing points, AllCloud FinancePayments layout, settings
  store     the `upi` schema (tables) and folders
  readers   bank statements (ICICI, AU), Detailed Due Reports (SBL _BL, SGL _VL), LMS collection reports
  ocr       payment screenshots -> UTR, amount, date, time, status, payee (RapidOCR)
  whatsapp  our WhatsApp Web bot (link by QR, download a date range, daily check) and the chat-export ZIP backup
  images    screenshots encrypted in the database, deleted after the keep period
  matching  bank credit <-> screenshot <-> LAN (pure functions)
  outputs   Matching File, AllCloud Upload File, Exception File
  master    the bank master: every credit of every statement once, and which run / outcome it has
  runs      the run life cycle: start a run from the open credits, inputs, match, fix exceptions, send, approve / send back / reject, mark uploaded
  agents    WhatsApp sender -> Collection Executive
  notify    who gets which email
  daily     once a day: reminder, WhatsApp check, old screenshots deleted

Screens use this package as `from engine import upi`.
"""

from . import agents, images, master, matching, whatsapp
from .daily import daily_jobs
from .readers import product_of_due
from .rules import (
    BANKS,
    LAN_RE,
    OLD_DAYS,
    PRODUCTS,
    STATUS_TEXT,
    Credit,
    Kind,
    RunStatus,
    Shot,
    Status,
    UpiError,
    approval_on,
    keep_days,
)
from .runs import (
    LATE_DAYS,
    approve,
    bank_files,
    decide,
    discard,
    drafts,
    file_downloaded,
    find,
    get_run,
    history,
    latest_refs,
    mark_uploaded,
    match,
    period_text,
    reject,
    run_label,
    run_screenshots,
    runs_with_status,
    send,
    send_back,
    start_run,
    statements,
    status_signature,
    timeline,
    upload_bank,
    upload_ref,
)
from .store import init

__all__ = [
    'BANKS', 'LAN_RE', 'OLD_DAYS', 'PRODUCTS', 'STATUS_TEXT', 'Kind', 'RunStatus', 'Shot', 'Status', 'UpiError', 'agents', 'approval_on', 'approve',
    'bank_files', 'daily_jobs', 'decide', 'discard', 'drafts', 'file_downloaded', 'find', 'get_run', 'history', 'images', 'init', 'keep_days',
    'latest_refs', 'mark_uploaded', 'match', 'matching', 'period_text', 'product_of_due', 'reject', 'run_label', 'LATE_DAYS', 'run_screenshots', 'runs_with_status', 'send',
    'send_back', 'start_run', 'statements', 'status_signature', 'timeline', 'upload_bank', 'upload_ref', 'whatsapp', 'master', 'Credit',
]
