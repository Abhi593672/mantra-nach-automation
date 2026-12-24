"""NACH emails: who is told what, when a run changes hands. Sending, logging and Admin's on/off switches are in
engine/mail.py (each email has a kind, e.g. 'nach.approved').

  sent for approval      -> everyone whose role can approve, except the person who sent it
  daily reminder         -> the same people, for runs waiting more than 24 hours (once a day)
  decided by a Checker   -> the other people who could approve ("no action needed")
  approved               -> the run's owner: download File 1, upload into AllCloud, mark as uploaded
  sent back for changes  -> the run's owner, with the Checker's comment
  rejected               -> the run's owner, with the reason
  marked uploaded (done) -> the Checker who approved it, and Admins
  discarded after send-back -> the Checker who sent it back
  handed over            -> the new owner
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
    return [u for u in access.usernames_with('nach.run.approve') if u not in but]


def _send(to, subject, title, lines, by, run, kind):
    mail.send(to, subject, mail.page(title, lines, 'Open the portal'), by, run['id'], kind=kind)


def waiting_for_approval(run: dict, maker: str) -> None:
    from .runs import get_run
    label = _label(run)
    empty = not (get_run(run['id']).get('summary') or {}).get('Rows ready for AllCloud')
    _send(mail.emails_of(usernames=_approvers(but=(maker,))),
          f"{'Review only (0 rows for AllCloud)' if empty else 'Waiting for your approval'}: {label}",
          'A NACH result is waiting for your review' if empty else 'A NACH result is waiting for your approval', [
              f'<b>{escape(label)}</b> ({run["id"]}) was sent by <b>{escape(_who(maker))}</b>.',
              ('<b>File 1 is empty: nothing in this file can go to AllCloud.</b> Open <b>Approvals</b>, check why '
               '(LAN not found, not paid…), then approve to confirm, send it back, or reject it.') if empty else
              'Open <b>Approvals</b>, check the full File 1, then approve it, send it back for changes, or reject it.',
          ], maker, run, 'nach.waiting')


def checked_empty(run: dict, owner: str, checker: str) -> None:
    label = _label(run)
    _send(mail.emails_of(usernames=(owner,)), f'Checked, nothing for AllCloud: {label}', 'Your review-only result was checked', [
        f'<b>{escape(_who(checker))}</b> checked <b>{escape(label)}</b> ({run["id"]}) and confirmed nothing goes to AllCloud.',
        'The result is closed. There is no File 1 to upload.',
    ], checker, run, 'nach.approved')


def decided(run: dict, checker: str, what: str) -> None:
    """Tell the other possible approvers that this run needs nothing from them any more."""
    maker = run.get('maker') or run['by_user']
    label = _label(run)
    _send(mail.emails_of(usernames=_approvers(but=(maker, checker))), f'No action needed: {label}',
          'This result was already decided', [
              f'<b>{escape(_who(checker))}</b> {escape(what)} <b>{escape(label)}</b> ({run["id"]}).',
              'You do not need to do anything for this result.',
          ], checker, run, 'nach.decided')


def approved(run: dict, owner: str, checker: str) -> None:
    label = _label(run)
    _send(mail.emails_of(usernames=(owner,)), f'Approved: {label}', 'Your NACH result is approved', [
        f'<b>{escape(label)}</b> ({run["id"]}) was approved by <b>{escape(_who(checker))}</b>.',
        'Next: open <b>All results</b> → this result, download <b>File 1</b>, upload it into AllCloud, then click '
        '<b>Mark as uploaded to AllCloud</b>.',
    ], checker, run, 'nach.approved')


def sent_back(run: dict, owner: str, checker: str, comment: str) -> None:
    label = _label(run)
    _send(mail.emails_of(usernames=(owner,)), f'Changes needed: {label}', 'Your NACH result was sent back for changes', [
        f'<b>{escape(_who(checker))}</b> sent <b>{escape(label)}</b> ({run["id"]}) back with this comment:',
        f'<i>{escape(comment)}</i>',
        'Open <b>Upload ICICI file</b>, make the changes and send it for approval again (or delete it if it should not go ahead).',
    ], checker, run, 'nach.sent_back')


def rejected(run: dict, owner: str, checker: str, reason: str) -> None:
    label = _label(run)
    _send(mail.emails_of(usernames=(owner,)), f'Rejected: {label}', 'Your NACH result was rejected', [
        f'<b>{escape(_who(checker))}</b> rejected <b>{escape(label)}</b> ({run["id"]}). Reason:',
        f'<i>{escape(reason)}</i>',
        'Nothing from this result goes to AllCloud. To try again, upload the correct file on <b>Upload ICICI file</b>.',
    ], checker, run, 'nach.rejected')


def done(run: dict, maker: str) -> None:
    """Marked as uploaded to AllCloud: the run is finished."""
    label = _label(run)
    checker = run.get('checker') or ''
    to = mail.emails_of(usernames=(checker,)) + mail.admin_emails(but=(maker, checker))
    _send(to, f'Completed: {label}', 'A NACH result is complete', [
        f'<b>{escape(label)}</b> ({run["id"]}) was uploaded into AllCloud and marked done by <b>{escape(_who(maker))}</b>.',
        f'It was approved by <b>{escape(_who(checker))}</b>. The result is now closed.' if checker else 'The result is now closed.',
    ], maker, run, 'nach.done')


def discarded(run: dict, by: str, reason: str) -> None:
    """Only for a run a Checker had sent back: that Checker should know it will not come back."""
    last = db.one("SELECT username FROM audit WHERE session_id=? AND action IN ('NACH run sent back', 'NACH result sent back') ORDER BY at DESC", (run['id'],))
    checker = (last or {}).get('username') or ''
    if not checker or checker == by:
        return
    label = _label(run)
    _send(mail.emails_of(usernames=(checker,)), f'Deleted: {label}', 'A result you sent back was deleted', [
        f'<b>{escape(_who(by))}</b> deleted <b>{escape(label)}</b> ({run["id"]}), which you had sent back.',
        f'Reason: <i>{escape(reason)}</i>' if reason else 'It will not come back for approval.',
    ], by, run, 'nach.discarded')


def handed_over(run: dict, to_user: str, admin: str, reason: str) -> None:
    label = _label(run)
    _send(mail.emails_of(usernames=(to_user,)), f'Handed to you: {label}', 'A NACH result was handed to you', [
        f'<b>{escape(_who(admin))}</b> handed <b>{escape(label)}</b> ({run["id"]}) to you. Reason: <i>{escape(reason)}</i>.',
        'Open <b>All results</b> → this result to finish it.',
    ], admin, run, 'nach.handed_over')


def daily_reminder() -> int:
    """Once a day (the first time anyone opens the portal that day): remind approvers of runs waiting over 24 hours.
    Returns how many runs were in the reminder (0 when already done today or nothing is late)."""
    today = datetime.now().strftime('%Y-%m-%d')
    if db.get_setting('nach_reminder_day', '') == today:
        return 0
    db.set_setting('nach_reminder_day', today, 'system')
    cutoff = (datetime.now() - timedelta(hours=REMINDER_HOURS)).strftime('%Y-%m-%d %H:%M:%S')
    late = db.rows("SELECT * FROM nach_runs WHERE status='PENDING' AND done_at IS NOT NULL AND done_at < ? ORDER BY done_at", (cutoff,))
    if not late:
        return 0
    from .runs import run_label
    items = ''.join(f'<li><b>{escape(run_label(r))}</b> ({r["id"]}), sent {escape(str(r["done_at"])[:16])} by '
                    f'{escape(_who(r.get("maker") or r["by_user"]))}</li>' for r in late)
    # everyone who can approve, except someone whose only late runs are their own (they cannot approve those)
    to = mail.emails_of(usernames=[u for u in _approvers() if any((r.get('maker') or r['by_user']) != u for r in late)])
    mail.send(to, f'Reminder: {len(late)} NACH result(s) waiting for approval over {REMINDER_HOURS} hours',
              mail.page('Results still waiting for your approval', [
                  f'These results have waited more than {REMINDER_HOURS} hours:', f'<ul style="margin:0">{items}</ul>',
                  'Open <b>Approvals</b> to approve, send back or reject them.'], 'Open the portal'),
              'system', '', kind='nach.reminder')
    db.audit('system', '', 'Approval reminder sent', f'{len(late)} result(s) waiting over {REMINDER_HOURS} hours')
    return len(late)


def safely(fn, *args) -> None:
    """Email must never break a run step."""
    try:
        fn(*args)
    except Exception:
        pass
