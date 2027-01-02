"""UPI approvals: the Checker sees exactly what goes to AllCloud, the LANs chosen by hand and the exceptions, then
approves, sends back or rejects. The person who sent a result cannot decide on it."""
import pandas as pd
import streamlit as st

import ui
from engine import upi

from .common import act, can, can_decide, dmy, download, inr, searchable_table, summary_cards, when, who


def render(user, role, go):
    if not can_decide(role):
        st.info('Your role cannot approve, send back or reject UPI results.')
        return
    if not upi.approval_on():
        ui.banner('Approval is switched off by Admin: the AllCloud file is released as soon as Operations creates the files.', 'none')
    ids = upi.runs_with_status('PENDING')
    if not ids:
        ui.banner('Nothing is waiting for approval.', 'good')
        return
    cur = st.session_state.get('upi_run')
    rid = st.selectbox(f'Waiting for approval ({len(ids)})', ids, index=ids.index(cur) if cur in ids else 0,
                       format_func=lambda i: f"{upi.run_label(upi.get_run(i))} · {i}")
    run = upi.get_run(rid)
    show(run, user)
    decide(run, user, role)


def show(run, user):
    """What the Checker needs to see (also used on the result's page)."""
    rows = run['rows'] or []
    st.markdown(f'#### {ui.esc(upi.run_label(run))}')
    st.caption(f"{run['id']} · sent by {who(run.get('maker'))} · matched {when(run.get('matched_at'))}")
    summary_cards(run['summary'])
    ready = [r for r in rows if r['status'] == upi.Status.READY]
    with st.container(border=True):
        st.markdown(f"**For AllCloud · {len(ready)} credit{'' if len(ready) == 1 else 's'} · {inr(sum(r['amount'] for r in ready))}**")
        st.caption('Exactly what Operations will upload into AllCloud after approval.')
        searchable_table(pd.DataFrame([{'LAN': r['lan'], 'Customer': r['customer'], 'Product': r['product'], 'Amount': inr(r['amount']),
                                        'Date': dmy(r['date']), 'UTR': r['utr'], 'How the LAN was found': r['how']} for r in ready]),
                         key='upi_ap_q_' + run['id'], placeholder='Search by LAN, name, UTR or amount')
    by_hand = [r for r in rows if r.get('decided_by')]
    if by_hand:
        with st.container(border=True):
            st.markdown(f'**Chosen by hand ({len(by_hand)})**')
            st.dataframe(pd.DataFrame([{'Row': r['n'], 'Amount': inr(r['amount']), 'UTR': r['utr'], 'Result': r['status'],
                                        'LAN': r['lan'], 'Reason / customer': r['note'] if r['status'] == upi.Status.LEFT_OUT else r['customer'],
                                        'By': who(r['decided_by'])} for r in by_hand]), hide_index=True, width='stretch')
    files = run.get('files') or []
    c1, c2 = st.columns(2)
    with c1:
        download(files[0] if files else None, 'Matching File', 'upi_ap_m_' + run['id'], run['id'], user)
    with c2:
        download(files[2] if len(files) > 2 else None, 'Exception File', 'upi_ap_e_' + run['id'], run['id'], user)


def decide(run, user, role):
    rid = run['id']
    if user == run.get('maker'):
        st.caption('You sent this result, so another Checker or Admin must approve or reject it.')
        return
    with st.container(border=True):
        st.markdown('**Your decision**')
        comment = st.text_input('Comment (needed to send back or reject)', key='upi_ap_c_' + rid)
        a, b, c = st.columns(3)
        label = upi.run_label(run)
        if can(role, 'upi.run.approve') and a.button('Approve', type='primary', width='stretch', key='upi_ap_ok_' + rid):
            act('Approving', lambda: upi.approve(rid, user),
                f'<b>{ui.esc(label)}</b> approved. {ui.esc(who(run.get("owner")))} can now download the AllCloud file.')
        if can(role, 'upi.run.send_back') and b.button('Send back to fix', width='stretch', key='upi_ap_back_' + rid):
            act('Sending back', lambda: upi.send_back(rid, user, comment), f'<b>{ui.esc(label)}</b> sent back with your comment.', 'warn')
        if can(role, 'upi.run.reject') and c.button('Reject', width='stretch', key='upi_ap_rej_' + rid):
            act('Rejecting', lambda: upi.reject(rid, user, comment), f'<b>{ui.esc(label)}</b> rejected. Nothing goes to AllCloud.', 'bad')
