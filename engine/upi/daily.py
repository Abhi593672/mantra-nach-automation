"""Once a day, the first time anyone opens the portal: the UPI approval reminder, the WhatsApp check (Admins are
emailed when the number is no longer linked) and deleting screenshots older than the keep period."""

from __future__ import annotations

import os
from datetime import datetime

from .. import db
from . import images, notify, whatsapp
from .rules import session_dir


def daily_jobs() -> None:
    """Never raises: a daily job must never stop a page."""
    today = datetime.now().strftime('%Y-%m-%d')
    try:
        notify.daily_reminder()
    except Exception:
        pass
    if db.get_setting('upi_daily_day', '') == today:
        return
    try:
        db.set_setting('upi_daily_day', today, 'system')
        images.purge_old()
        if os.path.isdir(session_dir()) and db.get_setting('upi_wa_linked_at', '') and not whatsapp.busy():
            whatsapp.start_health('system')
    except Exception:
        pass
