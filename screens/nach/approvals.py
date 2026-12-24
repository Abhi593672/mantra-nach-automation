"""Approvals: the Checker sees the full File 1, and every other file, before approving, sending back or rejecting."""
import os
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive, outputs

from .common import (
    can,
    can_decide,
    download,
    empty_file1_box,
    file1_frame,
    flash,
    inr,
    run_summary_cards,
    searchable_table,
    when,
    who,
)


def render(user, role, go):
    if not can_decide(role):
        st.info('Your role cannot approve, send back or reject results.')
        return
    if not nach.approval_on():
        ui.banner('Approval is switched off by Admin: File 1 is released as soon as Operations creates the files.', 'none')
    waiting = archive.find_runs(statuses=['PENDING'])
    if not waiting:
        ui.banner('Nothing is waiting for approval.', 'good')
        return
    ids = [r['id'] for r in waiting]
    by_id = {r['id']: r for r in waiting}
    cur = st.session_state.get('nach_run')
    rid = st.selectbox(f'Waiting for approval ({len(ids)})', ids, index=ids.index(cur) if cur in ids else 0,
                       format_func=lambda i: f"{nach.run_label(by_id[i])} · {i} · sent by {who(by_id[i].get('maker'))}")
    run = nach.get_run(rid)
    st.markdown(f"#### {ui.esc(nach.run_label(run))}")
    st.caption(f"{rid} · {run['bank_file']} · sent by {who(run.get('maker') or run['by_user'])} on {when(run['done_at'])}")
    run_summary_cards(run['rows'])
    if not empty_file1_box(run, user, with_download=False):   # File 3 is under the other files
        _file1(run, user)
    _decisions(run)
    _other_files(run, user)
    decide(run, user, role)


def check_copy(run, user):
    """Download of File 1 marked NOT APPROVED, for checking before approval."""
    files = run.get('files') or []
    if files:
        copy = outputs.file1_for_checking(db.fetch_file(files[0]), os.path.join(tempfile.mkdtemp(), 'NOT-APPROVED_' + os.path.basename(files[0])))
        download(copy, 'Download File 1 to check (marked NOT APPROVED)', 'ap_f1_' + run['id'], run['id'], user)


def _file1(run, user):
    df = file1_frame(run)
    rid = run['id']
    with st.container(border=True):
        total = pd.to_numeric(df.get('Received Amount', pd.Series(dtype=str)), errors='coerce').sum() if not df.empty else 0
        st.markdown(f'**File 1 for AllCloud · {len(df)} rows · {inr(total)}**')
        st.caption('Exactly what Operations will upload into AllCloud after your approval.')
        searchable_table(df, key='ap_f1_q_' + rid, placeholder='Search File 1 by LAN, amount or date')
        check_copy(run, user)


def _decisions(run):
    if not run.get('decisions'):
        return
    repeats = {k: v for k, v in run['decisions'].items() if 'Already in File 1' not in (v.get('reason') or '')}
    if repeats:
        st.markdown('**Repeated transactions and what Operations decided**')
        st.dataframe(pd.DataFrame([{'Bank row': k, 'Transaction ID': v['txn'], 'Decision': v['decision'], 'Why flagged': v['reason']}
                                   for k, v in repeats.items()]), hide_index=True, width='stretch')


def _other_files(run, user):
    rid = run['id']
    files = run.get('files') or []
    c1, c2, c3 = st.columns(3)
    with c1:
        download(files[1] if len(files) > 1 else None, 'File 2 · ICICI with LAN', 'ap2_' + rid, rid, user)
    with c2:
        download(files[2] if len(files) > 2 else None, 'File 3 · Unmatched UMRN', 'ap3_' + rid, rid, user)
    with c3:
        download(run.get('stored'), 'Original ICICI file', 'ap0_' + rid, rid, user)


def decide(run, user, role):
    """Approve, send back (to fix and resend) or reject (closed for good). Used on Approvals and on the run's page."""
    rid = run['id']
    if user == (run.get('maker') or run['by_user']):
        st.caption('You sent this result, so another Checker or Admin must approve or reject it.')
        return
    with st.container(border=True):
        st.markdown('**Your decision**')
        comment = st.text_input('Comment (needed to send back or reject)', key='ap_c_' + rid)
        a, b, c = st.columns(3)
        if can(role, 'nach.run.approve') and a.button('Approve', type='primary', width='stretch', key='ap_ok_' + rid):
            _act('Approving', lambda: nach.approve(rid, user), f"<b>{ui.esc(nach.run_label(run))}</b> approved. {ui.esc(who(nach.owner(run)))} "
                 'can now download File 1 and upload it into AllCloud.')
        if can(role, 'nach.run.send_back') and b.button('Send back to fix', width='stretch', key='ap_back_' + rid):
            _act('Sending back', lambda: nach.send_back(rid, user, comment),
                 f"<b>{ui.esc(nach.run_label(run))}</b> sent back to Operations with your comment.", 'warn')
        if can(role, 'nach.run.reject') and c.button('Reject', width='stretch', key='ap_rej_' + rid):
            _act('Rejecting', lambda: nach.reject(rid, user, comment),
                 f"<b>{ui.esc(nach.run_label(run))}</b> rejected. Nothing from it goes to AllCloud.", 'bad')
        st.caption('Send back: Operations fixes this result and sends it again. Reject: the result is closed for good '
                   '(for example the wrong file); the correct file is uploaded as a new result.')


def _act(doing, fn, done_text, kind='good'):
    with ui.Working(doing) as w:
        try:
            fn()
            w.done(ui.plain(done_text), toast=False)   # flash() shows the note after the reload
            flash(done_text, kind)
            st.rerun()
        except nach.NachError as e:
            w.failed('Not saved')
            st.error(str(e))
