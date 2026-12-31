"""One UPI result: numbers, every file, who did what and when, and the next step."""
import streamlit as st

import ui
from engine import upi

from . import approvals
from .common import STATUS_KIND, act, can, can_decide, download, when, who


def render(user, role, go):
    rid = st.session_state.get('upi_open')
    run = upi.get_run(rid) if rid else None
    if not run:
        st.info('Open a result from All UPI results.')
        return
    st.markdown(ui.pill(upi.STATUS_TEXT.get(run['status'], run['status']), STATUS_KIND.get(run['status'], 'none')), unsafe_allow_html=True)
    if run['status'] == upi.RunStatus.DRAFT:
        ui.banner('This result is a draft: Operations is still matching it on <b>New reconciliation</b>.', 'info')
    if run.get('rows'):
        approvals.show(run, user)
    files = run.get('files') or []
    released = run['status'] in (upi.RunStatus.APPROVED, upi.RunStatus.UPLOADED)
    if files and can(role, 'upi.files.download'):
        with st.container(border=True):
            st.markdown('**AllCloud upload file**')
            if released:
                download(files[1], 'Download the AllCloud upload file (FinancePayments)', 'upi_rd_up_' + rid, rid, user, primary=True)
            else:
                st.caption('Available after a Checker approves the result.')
    if run['status'] == upi.RunStatus.APPROVED and user == run.get('owner'):
        with st.container(border=True):
            st.markdown('**Next: upload into AllCloud, then mark it done**')
            if st.button('Mark as uploaded to AllCloud', type='primary', disabled=not run.get('f1_dl'), key='upi_mark_' + rid):
                act('Saving', lambda: upi.mark_uploaded(rid, user), f'{upi.run_label(run)} marked as uploaded. The result is closed.')
            if not run.get('f1_dl'):
                st.caption('Download the AllCloud file first.')
    if run['status'] == upi.RunStatus.PENDING and can_decide(role):
        approvals.decide(run, user, role)
    with st.expander('Who did what and when'):
        ui.timeline([(f"<b>{ui.esc(t['action'])}</b> · {ui.esc(who(t['username']))}<br>{ui.esc(str(t['detail'])[:300])}", when(t['at']), False)
                     for t in upi.timeline(rid)])
    for f in upi.bank_files(rid):
        st.caption(f"Bank statement: {f['bank']} · {f['file']} · uploaded by {who(f['by_user'])} {when(f['at'])}")
