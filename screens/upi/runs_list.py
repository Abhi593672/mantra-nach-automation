"""All UPI results: every result with its period, numbers, status and who did what. Click a row to open it."""
import streamlit as st

import ui
from engine import upi

from .common import open_run


def render(user, role, go):
    rows = upi.history()
    if not rows:
        st.info('No UPI result yet. Upload the bank statement, then click Start reconciliation on New reconciliation.')
        return
    statuses = sorted({r['Status'] for r in rows})
    pick = st.multiselect('Status', statuses, key='upi_runs_status', placeholder='All statuses', label_visibility='collapsed')
    q = st.text_input('Search', key='upi_runs_q', placeholder='Search by result ID, date or person', label_visibility='collapsed').strip().lower()
    shown = [r for r in rows if (not pick or r['Status'] in pick) and (not q or q in ' '.join(str(v) for v in r.values()).lower())]
    if not shown:
        st.caption('No result matches.')
        return
    i = ui.clickable_table([{k: (f'{v:,.0f}' if k == 'Amount ₹' and isinstance(v, (int, float)) else v) for k, v in r.items()
                             if k != 'Started'} for r in shown], 'upi_runs')
    if i is not None:
        open_run(shown[i]['Result ID'], go)
