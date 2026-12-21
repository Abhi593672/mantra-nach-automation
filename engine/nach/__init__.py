"""ICICI NACH Collection Upload Automation (process document, section C).

Modules
  rules     fixed values: columns, success rule, matching statuses, AllCloud template, run statuses, settings
  store     database tables and folders
  excel     reading the bank / master files and styling the output files
  master    step 2   LAN - UMRN master (append-only, last row per LAN wins)
  matching  steps 4-5 UMRN -> LAN, success check, duplicates, summary (pure functions)
  outputs   section 5 File 1, File 2, File 3
  runs      the run life cycle: upload & check, send for approval, approve / send back, mark as uploaded
  archive   runs by date, their files and the ZIP of a period
  notify    who gets which email when a run changes hands (sending is in engine/mail.py)
  lookup    find a transaction by LAN, Transaction ID, Reference ID, name or collection date

Screens use this package as `from engine import nach` and call the names re-exported below.
"""

from .lookup import find
from .master import (
    batches,
    conflicts,
    current_map,
    lans_with_new_number,
    lookup,
    master_add,
    master_export,
    master_rows,
    master_template,
    read_master_file,
)
from .matching import not_going, summary
from .rules import (
    PRODUCTS,
    STATUS_TEXT,
    AlreadyDone,
    Match,
    NachError,
    NeedColumns,
    RunStatus,
    approval_on,
    product_from_name,
    voucher,
    voucher_bank,
)
from .runs import (
    analyse,
    approve,
    breakdown,
    collection_text,
    discard,
    export_not_found,
    file1_downloaded,
    file_downloaded,
    generate,
    get_run,
    hand_over,
    history,
    mark_uploaded,
    owner,
    pending_duplicates,
    reject,
    run_label,
    runs_with_status,
    send_back,
    status_signature,
    timeline,
    unmatched_count,
)
from .store import init

__all__ = [
    'PRODUCTS',
    'STATUS_TEXT',
    'Match',
    'AlreadyDone',
    'NachError',
    'NeedColumns',
    'RunStatus',
    'analyse',
    'approval_on',
    'approve',
    'collection_text',
    'discard',
    'find',
    'batches',
    'conflicts',
    'current_map',
    'export_not_found',
    'file1_downloaded',
    'file_downloaded',
    'generate',
    'get_run',
    'hand_over',
    'history',
    'init',
    'lans_with_new_number',
    'lookup',
    'mark_uploaded',
    'owner',
    'product_from_name',
    'run_label',
    'master_add',
    'master_export',
    'master_rows',
    'master_template',
    'not_going',
    'pending_duplicates',
    'read_master_file',
    'breakdown',
    'reject',
    'runs_with_status',
    'send_back',
    'status_signature',
    'timeline',
    'summary',
    'unmatched_count',
    'voucher',
    'voucher_bank',
]
