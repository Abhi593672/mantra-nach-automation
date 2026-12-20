"""NACH emails: who is told what, when a run changes hands. Sending and logging are in engine/mail.py.

  sent for approval  -> everyone whose role can approve, except the person who sent it
  approved           -> the run's owner (download File 1, upload into AllCloud, mark as uploaded)
  sent back          -> the run's owner, with the Checker's comment
  rejected           -> the run's owner, with the reason
  handed over        -> the new owner
"""

from __future__ import annotations

from html import escape

from .. import access, mail


def _name(run: dict) -> str:
    from .runs import run_label
    return run_label(run)


def waiting_for_approval(run: dict, maker: str) -> None:
    approvers = [u for u in access.usernames_with('nach.run.approve') if u != maker]
    to = mail.emails_of(usernames=approvers)
    label = _name(run)
    mail.send(to, f'Waiting for your approval: {label}', mail.page('A NACH run is waiting for your approval', [
        f'<b>{escape(label)}</b> was sent for approval by <b>{escape(maker)}</b>.',
        'Open <b>Approvals</b>, check the full File 1, then approve it or send it back with a comment.',
    ], 'Open the portal'), maker, run['id'])


def approved(run: dict, owner: str, checker: str) -> None:
    label = _name(run)
    mail.send(mail.emails_of(usernames=(owner,)), f'Approved: {label}', mail.page('Your NACH run is approved', [
        f'<b>{escape(label)}</b> was approved by <b>{escape(checker)}</b>.',
        'Next: on <b>NACH home</b>, download File 1, upload it into AllCloud, then click <b>Mark as uploaded</b>.',
    ], 'Open the portal'), checker, run['id'])


def sent_back(run: dict, owner: str, checker: str, comment: str) -> None:
    label = _name(run)
    mail.send(mail.emails_of(usernames=(owner,)), f'Sent back: {label}', mail.page('Your NACH run was sent back', [
        f'<b>{escape(checker)}</b> sent <b>{escape(label)}</b> back with this comment:',
        f'<i>{escape(comment)}</i>',
        'Open <b>New run</b> to fix it and send it again.',
    ], 'Open the portal'), checker, run['id'])


def rejected(run: dict, owner: str, checker: str, reason: str) -> None:
    label = _name(run)
    mail.send(mail.emails_of(usernames=(owner,)), f'Rejected: {label}', mail.page('Your NACH run was rejected', [
        f'<b>{escape(checker)}</b> rejected <b>{escape(label)}</b>. Reason:',
        f'<i>{escape(reason)}</i>',
        'Nothing from this run goes to AllCloud. If the file needs to be run again, upload the correct file on <b>New run</b>.',
    ], 'Open the portal'), checker, run['id'])


def handed_over(run: dict, to_user: str, admin: str, reason: str) -> None:
    label = _name(run)
    mail.send(mail.emails_of(usernames=(to_user,)), f'Handed to you: {label}', mail.page('A NACH run was handed to you', [
        f'Admin <b>{escape(admin)}</b> handed <b>{escape(label)}</b> to you. Reason: <i>{escape(reason)}</i>.',
        'Open <b>NACH home</b> to finish it.',
    ], 'Open the portal'), admin, run['id'])


def safely(fn, *args) -> None:
    """Email must never break a run step."""
    try:
        fn(*args)
    except Exception:
        pass
