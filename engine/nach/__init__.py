"""ICICI NACH Collection Upload Automation (process document, section C).

Modules
  rules     fixed values: columns, success rule, matching statuses, AllCloud template, run statuses, settings
  store     database tables and folders
  excel     reading the bank / master files and styling the output files
  master    step 2   LAN - UMRN master (append-only, last row per LAN wins)
  matching  steps 4-5 UMRN -> LAN, success check, duplicates, summary (pure functions)
  outputs   section 5 File 1, File 2, File 3
  runs      the run life cycle: upload & check, send for approval, approve / send back, mark as uploaded

Screens use this package as `from engine import nach` and call the names re-exported below.
"""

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
from .rules import STATUS_TEXT, Match, NachError, NeedColumns, RunStatus, approval_on, voucher, voucher_bank
from .runs import (
    analyse,
    approve,
    export_not_found,
    file1_downloaded,
    generate,
    get_run,
    history,
    mark_uploaded,
    pending_duplicates,
    runs_with_status,
    send_back,
    status_signature,
    unmatched_count,
)
from .store import init

__all__ = [
    'STATUS_TEXT',
    'Match',
    'NachError',
    'NeedColumns',
    'RunStatus',
    'analyse',
    'approval_on',
    'approve',
    'batches',
    'conflicts',
    'current_map',
    'export_not_found',
    'file1_downloaded',
    'generate',
    'get_run',
    'history',
    'init',
    'lans_with_new_number',
    'lookup',
    'mark_uploaded',
    'master_add',
    'master_export',
    'master_rows',
    'master_template',
    'not_going',
    'pending_duplicates',
    'read_master_file',
    'runs_with_status',
    'send_back',
    'status_signature',
    'summary',
    'unmatched_count',
    'voucher',
    'voucher_bank',
]
