"""UPI emails: who is told what, when a result changes hands. Sending, logging and Admin's on/off switches are in
engine/mail.py (each email has a kind, e.g. 'upi.approved').

  bank statement uploaded -> everyone who can make UPI results (Operations): they can start
  sent for approval       -> everyone whose role can approve UPI results, except the person who sent it
  daily reminder          -> the same people, for results waiting more than 24 hours (once a day)
  decided by a Checker    -> the other people who could approve ("no action needed")
  approved / sent back / rejected -> the result's maker
  marked uploaded (done)  -> the Checker who approved it, and Admins
  WhatsApp not linked     -> Admins (the daily check or a download found the number unlinked)
"""

from __future__ import annotations

from datetime import datetime, timedelta
from html import escape

from .. import access, db, mail

REMINDER_HOURS = 24


def _label(run: dict) -> str:
    from .runs import run_label
    return run_label(run)


def _who(username: str) -> str:
    u = db.one('SELECT full_name, email FROM users WHERE username=?', (username,)) or {}
    return u.get('full_name') or u.get('email') or username or ''


def _approvers(but=()) -> list:
    return [u for u in access.usernames_with('upi.run.approve') if u not in but]


def _send(to, subject, title, lines, by, rid, kind):
    mail.send(to, subject, mail.page(title, lines, 'Open the portal'), by, rid, kind=kind)


def bank_uploaded(got: dict, file: str, by: str) -> None:
    """A statement was added to the bank master: Operations can start a run."""
    if not got.get('new_upi'):
        return
    makers = [u for u in access.usernames_with('upi.run.create') if u != by]
    period = f"{got['first'][8:10]}-{got['first'][5:7]}-{got['first'][:4]} to {got['last'][8:10]}-{got['last'][5:7]}-{got['last'][:4]}"
    _send(mail.emails_of(usernames=makers), f"Bank statement added: {got['new_upi']} new UPI credits", 'New bank credits are ready for UPI matching', [
        f'<b>{escape(_who(by))}</b> uploaded <b>{escape(file)}</b> ({period}): <b>{got["new_upi"]}</b> new UPI credits '
        f'were added to the bank master ({got["already"]} were already there).',
        'Open <b>UPI reconciliation → New reconciliation</b>, download the WhatsApp payments and start the reconciliation.',
    ], by, '', 'upi.bank')


def waiting(run: dict, maker: str) -> None:
    sm = run.get('summary') or {}
    _send(mail.emails_of(usernames=_approvers(but=(maker,))), f'Waiting for your approval: UPI {_label(run)}',
          'A UPI result is waiting for your approval', [
              f'<b>{escape(_label(run))}</b> ({run["id"]}) was sent by <b>{escape(_who(maker))}</b>.',
              f"Ready for AllCloud: <b>{sm.get('Ready to upload', 0)}</b> credits (₹ {sm.get('Amount ready (₹)', 0):,.2f}). "
              f"Exceptions left: {sm.get('Exceptions', 0)}.",
              'Open <b>UPI reconciliation → Approvals</b>, check it, then approve, send back or reject.',
          ], maker, run['id'], 'upi.waiting')


def decided(run: dict, checker: str, what: str) -> None:
    maker = run.get('maker') or ''
    _send(mail.emails_of(usernames=_approvers(but=(maker, checker))), f'No action needed: UPI {_label(run)}',
          'This UPI result was already decided', [
              f'<b>{escape(_who(checker))}</b> {escape(what)} <b>{escape(_label(run))}</b> ({run["id"]}).',
              'You do not need to do anything for this result.',
          ], checker, run['id'], 'upi.decided')


def approved(run: dict, checker: str, has_rows: bool) -> None:
    _send(mail.emails_of(usernames=(run.get('owner') or run.get('maker'),)), f'Approved: UPI {_label(run)}',
          'Your UPI result is approved', [
              f'<b>{escape(_label(run))}</b> ({run["id"]}) was approved by <b>{escape(_who(checker))}</b>.',
              ('Next: open the result, download the <b>AllCloud upload file</b>, upload it into AllCloud, then click '
               '<b>Mark as uploaded</b>.') if has_rows else 'Nothing in it goes to AllCloud, so the result is closed.',
          ], checker, run['id'], 'upi.approved')


def sent_back(run: dict, checker: str, comment: str) -> None:
    _send(mail.emails_of(usernames=(run.get('owner') or run.get('maker'),)), f'Changes needed: UPI {_label(run)}',
          'Your UPI result was sent back for changes', [
              f'<b>{escape(_who(checker))}</b> sent <b>{escape(_label(run))}</b> ({run["id"]}) back with this comment:',
              f'<i>{escape(comment)}</i>',
              'Open <b>New reconciliation</b>, make the changes and send it for approval again.',
          ], checker, run['id'], 'upi.sent_back')


def rejected(run: dict, checker: str, reason: str) -> None:
    _send(mail.emails_of(usernames=(run.get('owner') or run.get('maker'),)), f'Rejected: UPI {_label(run)}',
          'Your UPI result was rejected', [
              f'<b>{escape(_who(checker))}</b> rejected <b>{escape(_label(run))}</b> ({run["id"]}). Reason:',
              f'<i>{escape(reason)}</i>', 'Nothing from this result goes to AllCloud.',
          ], checker, run['id'], 'upi.rejected')


def done(run: dict, maker: str) -> None:
    checker = run.get('checker') or ''
    to = mail.emails_of(usernames=(checker,)) + mail.admin_emails(but=(maker, checker))
    _send(to, f'Completed: UPI {_label(run)}', 'A UPI result is complete', [
        f'<b>{escape(_label(run))}</b> ({run["id"]}) was uploaded into AllCloud and marked done by <b>{escape(_who(maker))}</b>.',
    ], maker, run['id'], 'upi.done')


def whatsapp_unlinked(by: str) -> None:
    _send(mail.admin_emails(), 'Action needed: WhatsApp is not linked to the portal', 'WhatsApp is not linked', [
        'The portal could not open WhatsApp with the linked company number, so WhatsApp payments cannot be downloaded.',
        'Open <b>UPI reconciliation → WhatsApp link</b> and link the number again by scanning the QR code with the company phone. '
        'Meanwhile, Operations can upload the group\'s chat export (ZIP).',
    ], by, '', 'upi.whatsapp')


def daily_reminder() -> int:
    """Once a day: remind approvers of UPI results waiting over 24 hours."""
    today = datetime.now().strftime('%Y-%m-%d')
    if db.get_setting('upi_reminder_day', '') == today:
        return 0
    db.set_setting('upi_reminder_day', today, 'system')
    cutoff = (datetime.now() - timedelta(hours=REMINDER_HOURS)).strftime('%Y-%m-%d %H:%M:%S')
    def sent_at(rid):
        r = db.one("SELECT MAX(at) AS at FROM audit WHERE session_id=? AND action='UPI result sent for approval'", (rid,)) or {}
        return r.get('at') or ''
    late = [r for r in db.rows("SELECT id, maker, period_from, period_to, summary FROM upi.runs WHERE status='PENDING'")
            if sent_at(r['id']) < cutoff]
    if not late:
        return 0
    items = ''.join(f'<li><b>{escape(_label(r))}</b> ({r["id"]}), sent by {escape(_who(r.get("maker") or ""))}</li>' for r in late)
    to = mail.emails_of(usernames=[u for u in _approvers() if any(r.get('maker') != u for r in late)])
    mail.send(to, f'Reminder: {len(late)} UPI result(s) waiting for approval over {REMINDER_HOURS} hours',
              mail.page('UPI results still waiting for your approval', [f'<ul style="margin:0">{items}</ul>',
                        'Open <b>UPI reconciliation → Approvals</b>.'], 'Open the portal'), 'system', '', kind='upi.reminder')
    return len(late)


def safely(fn, *args) -> None:
    """Email must never break a step."""
    try:
        fn(*args)
    except Exception:
        pass
