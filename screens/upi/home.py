"""UPI home: what is waiting for you, find a payment by UTR / LAN / UPI ID, the latest results, WhatsApp status."""
import pandas as pd
import streamlit as st

import ui
from engine import upi

from .common import NEW_PAGE, can, open_run, when, who


def waiting_for(user, role):
    """[(text, page)] — the text's third word is the result id (the Dashboard opens it)."""
    out = []
    if can(role, 'upi.run.approve'):
        for rid in upi.runs_with_status('PENDING'):
            if (upi.get_run(rid) or {}).get('maker') != user:
                out.append((f'UPI result {rid} is waiting for your approval.', 'UPI · Approvals'))
    for r in upi.drafts():
        if can(role, 'upi.run.create') and (r.get('owner') in (user, '', None)):
            out.append((f'UPI result {r["id"]} is a draft' + (f' (sent back: "{r["comment"]}")' if r.get('comment') else '')
                        + '. Match it, fix the exceptions and send it for approval.', NEW_PAGE))
    if can(role, 'upi.run.create'):
        for rid in upi.runs_with_status('APPROVED'):
            if (upi.get_run(rid) or {}).get('owner') == user:
                out.append((f'UPI result {rid} is approved. Download the AllCloud file, upload it, then mark it as uploaded.', 'UPI · Run'))
    return out


def render(user, role, go):
    todo = waiting_for(user, role)
    if not todo:
        ui.banner('Nothing is waiting for you.', 'good')
    for i, (text, target) in enumerate(todo[:8]):
        c1, c2 = st.columns([5, 1], vertical_alignment='center')
        with c1:
            ui.banner(f'<b>Waiting for you:</b> {ui.esc(text)}', 'warn')
        if c2.button('Open', key=f'upi_todo{i}', type='primary', width='stretch'):
            rid = text.split()[2]
            if target == 'UPI · Run':
                open_run(rid, go)
            st.session_state.upi_run = rid
            go(target)
            st.rerun()
    _whatsapp_line()
    with st.container(border=True):
        st.markdown('**Find a payment**')
        q = st.text_input('Find a payment', placeholder='UTR, LAN or payer UPI ID (at least 4 characters)', key='upi_find',
                          label_visibility='collapsed')
        if q.strip():
            hits = upi.find(q)
            if hits:
                st.dataframe(pd.DataFrame(hits), hide_index=True, width='stretch')
            else:
                st.caption('No credit in any UPI result matches.')
    rows = upi.history()[:8]
    with st.container(border=True):
        st.markdown('**Latest results**')
        if not rows:
            st.caption('No UPI result yet. Upload the bank statement, then click **Start reconciliation** on **New reconciliation**.')
        else:
            pick = ui.clickable_table([{k: r[k] for k in ('Result ID', 'Credits', 'Ready', 'Exceptions', 'Status')} for r in rows],
                                      'upi_home_runs')
            if pick is not None:
                open_run(rows[pick]['Result ID'], go)


def _whatsapp_line():
    info = upi.whatsapp.linked_info()
    if not info['linked_at']:
        ui.banner('WhatsApp is not linked yet. An Admin links the company number on <b>UPI reconciliation → WhatsApp link</b>. '
                  'Until then, payments can be added from the group\'s chat export (ZIP).', 'none')
    elif info['health'] == 'unlinked':
        ui.banner('WhatsApp is <b>not linked any more</b>. An Admin must link it again on <b>WhatsApp link</b>.', 'bad')
    else:
        st.caption(f"WhatsApp linked{(' · ' + info['number']) if info['number'] else ''} · groups: "
                   f"{', '.join(info['groups']) or 'not set'} · last checked {when(info['health_at'])}"
                   f"{(' · linked by ' + who(info['linked_by'])) if info['linked_by'] else ''}")
