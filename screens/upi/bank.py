"""Bank master: every credit of every uploaded bank statement, once, with its status and the run that handled it."""
from datetime import datetime

import pandas as pd
import streamlit as st

import ui
from engine import upi

from .common import can, dmy, inr, when, who

STATUSES = [upi.Credit.OPEN, upi.Credit.IN_RUN, upi.Credit.APPROVED, upi.Credit.UPLOADED, upi.Credit.IN_LMS, upi.Credit.LEFT_OUT, upi.Credit.NOT_UPI]


def banner():
    """One line for New reconciliation and this page: how big the master is and what is open."""
    c = upi.master.counts()
    if not c['total']:
        return c, 'The bank master is empty. Upload the ICICI statement (top right).'
    text = (f"Bank master: <b>{c['total']:,}</b> credits up to <b>{dmy(c['last_date'])}</b> · open for the next run: <b>{c['open']:,}</b>"
            + (f" ({c['carried']:,} carried forward" + (f", <b>{c['old']:,} older than {upi.OLD_DAYS} days</b>" if c['old'] else '') + ')'
               if c['carried'] else ''))
    return c, text


def render(user, role, go):
    c, text = banner()
    ui.banner(text, 'warn' if c['old'] else 'none')
    if c['total']:
        table(role, 'upi_bank')


def table(role, key, run_id=''):
    """The bank master as a table with filters and an Excel download (the Bank master page, and New reconciliation)."""
    f1, f2, f3, f4 = st.columns([3, 2, 2, 3], vertical_alignment='bottom')
    pick = f1.multiselect('Status', STATUSES, key=f'{key}_st', placeholder='All statuses')
    d1 = f2.date_input('From', value=None, format='DD-MM-YYYY', key=f'{key}_from')
    d2 = f3.date_input('To', value=None, format='DD-MM-YYYY', key=f'{key}_to')
    q = f4.text_input('Search', key=f'{key}_q', value=run_id, placeholder='UTR, LAN, UPI ID or run ID')
    rows = upi.master.rows_for_screen(pick, d1.strftime('%Y-%m-%d') if d1 else '', d2.strftime('%Y-%m-%d') if d2 else '', q)
    total = sum(float(r['amount'] or 0) for r in rows)
    a, b = st.columns([3, 1], vertical_alignment='center')
    a.caption(f'{len(rows):,} credits shown · {inr(total)}')
    if rows and can(role, 'upi.files.download'):
        b.download_button('Download Excel', upi.master.excel(rows), f"Bank_master_{datetime.now():%d-%m-%Y}.xlsx", width='stretch',
                          key=f'{key}_dl', icon=':material/download:')
    if not rows:
        st.caption('No credit matches.')
        return
    df = pd.DataFrame([{'Date': dmy(r['date']), 'Time': r['time'], 'Bank': r['bank'], 'Amount': inr(r['amount']), 'UTR': r['utr'],
                        'Kind': r['kind'], 'Status': r['status'], 'LAN': r['lan'], 'Run': r['run_id'], 'Note': r['note'],
                        'Payer UPI ID': r['vpa'], 'Bank remark': r['remark']} for r in rows[:5000]])
    st.dataframe(df, hide_index=True, width='stretch', height=420)
    if len(rows) > 5000:
        st.caption('Only the first 5,000 are shown. Narrow the dates, or download the Excel for all of them.')
    with st.expander('Statements uploaded'):
        st.dataframe(pd.DataFrame([{'Uploaded': when(s['at']), 'By': who(s['by_user']), 'Bank': s['bank'], 'File': s['file'],
                                    'Credits from': dmy(s['period_from']), 'to': dmy(s['period_to']), 'Credits in the file': s['n_rows'],
                                    'New UPI credits': s['n_upi']} for s in upi.statements()]), hide_index=True, width='stretch')
