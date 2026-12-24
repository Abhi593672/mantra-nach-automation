"""NACH home: what is waiting for you, find a transaction, the latest runs and the NACH activity log."""

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive

from .common import RUN_PAGE, STATUS_KIND, can, can_decide, open_run, when, who


def render(user, role, go):
    _waiting_for_you(user, role, go)
    _find_transaction()
    _latest_runs(go)
    with st.expander('NACH activity log'):
        _activity_log()


# ------------------------------------------------------------------ waiting for you
def _waiting_for_you(user, role, go):
    items = []
    if can_decide(role):
        for r in archive.find_runs(statuses=['PENDING']):
            items.append((f"<b>{ui.esc(nach.run_label(r))}</b> ({r['id']}) is waiting for your approval.", 'Open', RUN_PAGE, r['id']))
    if can(role, 'nach.run.create'):
        for r in archive.find_runs(statuses=['REVIEW', 'APPROVED', 'DONE']):
            if nach.owner(r) != user:
                continue      # each person sees only their own runs here
            label = f"<b>{ui.esc(nach.run_label(r))}</b> ({r['id']})"
            if r['status'] == 'REVIEW':
                items.append((label + ' is a draft' + (' sent back by the Checker' if r.get('comment') else '')
                              + '. Check it and send it for approval, or delete it.', 'Open', 'NACH · New Run', r['id']))
            else:
                items.append((label + ' is approved. Download File 1, upload it into AllCloud, then mark it as uploaded.',
                              'Open', RUN_PAGE, r['id']))
    if not items:
        ui.banner('Nothing is waiting for you.', 'good')
    for i, (text, button, target, rid) in enumerate(items[:8]):
        c1, c2 = st.columns([5, 1], vertical_alignment='center')
        c1.markdown(f'<div class="mc-banner" style="background:#FFF4DB;color:#6B4500">{text}</div>', unsafe_allow_html=True)
        if c2.button(button, key=f'wait{i}', type='primary', width='stretch'):
            if target == RUN_PAGE:
                open_run(rid, go)
            st.session_state.nach_run = rid
            go(target)
            st.rerun()


# ------------------------------------------------------------------ find a transaction
def _find_transaction():
    with st.container(border=True):
        st.markdown('**Find a transaction**')
        q = st.text_input('Find', key='nach_find', label_visibility='collapsed',
                          placeholder='LAN, Transaction ID, Reference ID, customer name, or a collection date (DD-MM-YYYY)')
        if len(q.strip()) >= 3:
            hits = nach.find(q)
            if not hits:
                st.caption('Not found in any result.')
            else:
                st.caption(f'{len(hits)} match(es), newest result first' + (' (first 300 shown)' if len(hits) >= 300 else ''))
                st.dataframe(pd.DataFrame(hits), hide_index=True, width='stretch', height=min(38 * (len(hits) + 1) + 4, 380))
        elif q.strip():
            st.caption('Type at least 3 characters.')


# ------------------------------------------------------------------ latest runs
def _latest_runs(go):
    runs = archive.find_runs()[:5]
    if not runs:
        return
    with st.container(border=True):
        a, b = st.columns([4, 1], vertical_alignment='center')
        a.markdown('**Latest results**')
        if b.button('All results →', type='tertiary', width='stretch'):
            go('NACH · Runs')
            st.rerun()
        for r in runs:
            c1, c2 = st.columns([5, 1], vertical_alignment='center')
            c1.markdown(f"{ui.esc(nach.run_label(r))} · <span style='color:#6b7280'>{r['id']}</span> &nbsp; "
                        f"{ui.pill(nach.STATUS_TEXT.get(r['status'], r['status']), STATUS_KIND.get(r['status'], 'none'))}",
                        unsafe_allow_html=True)
            if c2.button('Open', key='lr_' + r['id'], width='stretch'):
                open_run(r['id'], go)


# ------------------------------------------------------------------ activity log
def _activity_log():
    st.caption('Every NACH action, newest first: master uploads, ICICI uploads, sent for approval, approved, sent back, '
               'handed over, deleted, every file download and marked as uploaded.')
    q = st.text_input('Search the log', key='nach_log_q', placeholder='Result, person, action or detail', label_visibility='collapsed')
    logs = db.rows("SELECT at, username, session_id, action, detail FROM audit "
                   "WHERE session_id LIKE 'NR-%' OR session_id LIKE 'MB-%' OR action LIKE 'NACH%' ORDER BY at DESC LIMIT 2000")
    if q:
        ql = q.lower()
        logs = [x for x in logs if ql in ' '.join(str(v) for v in x.values()).lower()]
    if not logs:
        st.info('No NACH activity recorded yet.')
        return
    st.dataframe(pd.DataFrame([{'Time': when(x['at']), 'Who': who(x['username']), 'Result / batch': x['session_id'],
                                'Action': x['action'], 'Detail': x['detail']} for x in logs[:500]]), hide_index=True, width='stretch')
