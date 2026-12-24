"""One run: its numbers, who did what and when, every file to download, and the next step allowed for you."""
import streamlit as st

import ui
from engine import access, nach
from engine.nach import archive

from . import approvals
from .common import (
    STATUS_KIND,
    can,
    can_decide,
    download,
    empty_file1_box,
    file1_frame,
    flash,
    run_summary_cards,
    searchable_table,
    when,
    who,
)

LIST_PAGE = 'NACH · Runs'
NEXT_STEP = {'REVIEW': 'Next: {o} checks it and sends it for approval.', 'PENDING': 'Next: a Checker approves, sends back or rejects it.',
             'APPROVED': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.',
             'DONE': 'Next: {o} downloads File 1, uploads it into AllCloud and marks it as uploaded.'}
NEXT_STEP_EMPTY = 'Next: a Checker confirms nothing goes to AllCloud (approve), sends it back or rejects it.'


def render(user, role, go):
    if st.button('← All results', type='tertiary'):
        go(LIST_PAGE)
        st.rerun()
    rid = st.session_state.get('nach_open')
    run = nach.get_run(rid) if rid else None
    if not run:
        st.info('Choose a result on All results to open it here.')
        return
    status, owner = run['status'], nach.owner(run)
    st.markdown(f"#### {ui.esc(nach.run_label(run))} &nbsp; {ui.pill(nach.STATUS_TEXT.get(status, status), STATUS_KIND.get(status, 'none'))}",
                unsafe_allow_html=True)
    st.caption(f"{rid} · ICICI file: {run['bank_file']} · uploaded by {who(run['by_user'])} on {when(run['at'])}")
    if run.get('comment') and status in ('REVIEW', 'REJECTED'):
        ui.banner(('Rejected' if status == 'REJECTED' else 'Sent back') + f" by {ui.esc(who(run.get('checker') or ''))}: "
                  f"<i>{ui.esc(run['comment'])}</i>", 'bad' if status == 'REJECTED' else 'warn')
    run_summary_cards(run['rows'])
    if status in ('REVIEW', 'PENDING', 'CHECKED'):
        empty_file1_box(run, user, with_download=False)
    left, right = st.columns([1.1, 1])
    with left:
        st.markdown('**What happened**')
        _timeline(run, status, owner)
    with right:
        st.markdown('**Files**')
        _files(run, user, role)
        _next_step(run, user, role, owner, go)
    if status == 'PENDING' and can_decide(role):
        approvals.decide(run, user, role)
    if can(role, 'nach.run.hand_over') and status in ('REVIEW', 'PENDING', 'APPROVED', 'DONE'):
        _hand_over(run, user, owner)
    df = file1_frame(run) if status in nach.RunStatus.APPROVED_STATES else None
    if df is not None and not df.empty:
        with st.expander(f'File 1 ({len(df)} rows)'):
            searchable_table(df, key='rd_f1_q_' + rid, placeholder='Search File 1')


def _timeline(run, status, owner):
    steps = [(f"<b>{ui.esc(who(x['username']))}</b> · {ui.esc(x['action'])}"
              + (f" · {ui.esc(str(x['detail'])[:120])}" if x['detail'] and not str(x['detail']).startswith('{') else ''),
              when(x['at']), False) for x in nach.timeline(run['id'])]
    empty = status == 'PENDING' and not (run.get('summary') or {}).get('Rows ready for AllCloud')
    if status in NEXT_STEP:
        steps.append((ui.esc(NEXT_STEP_EMPTY if empty else NEXT_STEP[status].format(o=who(owner))), '', True))
    ui.timeline(steps or [('No activity recorded for this result.', '', False)])


def _files(run, user, role):
    rid, status = run['id'], run['status']
    files = archive.run_files(run)
    if not can(role, 'nach.files.download'):
        st.caption(f'{len(files)} file(s). Your role cannot download result files.')
        return
    for label, path in files:
        download(path, label, f'rd_{label}_{rid}', rid, user, primary=label.startswith('File 1'))
    if status == 'PENDING':
        if can_decide(role):
            approvals.check_copy(run, user)
        st.caption('File 1 for AllCloud is released once the result is approved.' if (run.get('summary') or {}).get('Rows ready for AllCloud')
                   else 'This result has no File 1: nothing goes to AllCloud.')
    elif status in ('REVIEW', 'REJECTED', 'DISCARDED') and not files:
        st.caption('No output files: this result was not sent for approval.')
    if not files and status not in ('PENDING', 'REVIEW', 'REJECTED', 'DISCARDED'):
        st.caption('No files for this result.')


def _next_step(run, user, role, owner, go):
    rid, status = run['id'], run['status']
    if status in ('APPROVED', 'DONE') and can(role, 'nach.run.mark_uploaded'):
        if user != owner:
            st.caption(f'Only {who(owner)}, who made this result, can mark it as uploaded to AllCloud.')
        else:
            if not run.get('f1_dl'):
                st.caption('Download File 1, upload it into AllCloud, then mark it here.')
            if st.button('Mark as uploaded to AllCloud', type='primary', width='stretch', key='mk_' + rid, disabled=not run.get('f1_dl')):
                with ui.Working('Marking as uploaded to AllCloud') as w:
                    try:
                        nach.mark_uploaded(rid, user)
                        w.done(f'{nach.run_label(run)} marked as uploaded to AllCloud.', toast=False)
                        flash(f'<b>{ui.esc(nach.run_label(run))}</b> marked as uploaded to AllCloud.')
                        st.rerun()
                    except nach.NachError as e:
                        w.failed('Not marked')
                        st.error(str(e))
    if status == 'REVIEW' and can(role, 'nach.run.create') and (user == owner or can(role, 'nach.drafts.all')):
        if st.button('Continue this draft', type='primary', width='stretch', key='cd_' + rid):
            st.session_state.nach_run = rid
            go('NACH · New Run')
            st.rerun()


def _hand_over(run, user, owner):
    rid = run['id']
    with st.expander(f'Hand this result to another person (now: {who(owner)})'):
        others = [u for u in sorted(access.usernames_with('nach.run.create')) if u not in (owner, run.get('checker'))]
        if not others:
            st.caption('No other active member whose role can make results.')
            return
        to = st.selectbox('Give it to', others, format_func=who, key='ho_to_' + rid)
        why = st.text_input('Reason (e.g. on leave)', key='ho_why_' + rid)
        if st.button('Hand over', key='ho_b_' + rid):
            try:
                nach.hand_over(rid, to, user, why)
                flash(f'{rid} handed to {ui.esc(who(to))}. Only they can finish it now.')
                st.rerun()
            except nach.NachError as e:
                st.error(str(e))
