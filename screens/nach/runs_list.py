"""All runs: every NACH run in one table. Click anywhere on a row to open it; "Download files" (top right) gives every file of
the listed runs as one ZIP."""
import os
import tempfile
from datetime import date, timedelta

import streamlit as st

import ui
from engine import db, nach
from engine.nach import archive

from .common import can, inr, open_run, when, who

PERIODS = ['All time', 'This month', 'Last month', 'Last 7 days', 'Today', 'Choose dates']
STATUS_FILTER = {'All': ['REVIEW', 'PENDING', 'APPROVED', 'DONE', 'UPLOADED', 'CHECKED', 'REJECTED'], 'Draft': ['REVIEW'], 'Waiting for approval': ['PENDING'],
                 'Approved, not in AllCloud yet': ['APPROVED', 'DONE'], 'In AllCloud': ['UPLOADED'], 'Checked, nothing for AllCloud': ['CHECKED'],
                 'Rejected': ['REJECTED'], 'Deleted': ['DISCARDED']}


def top_action(user, role):
    """Top right of the page: Download files (a ZIP of the runs listed below, in a pop-up)."""
    if can(role, 'nach.zip.download') and st.columns(2)[1].button('Download files', key='rl_dl', type='primary', width='stretch',
                                                                  icon=':material/download:'):
        st.session_state.rl_zip_open = True     # the page knows which runs are listed; it opens the pop-up


def render(user, role, go):
    kpis = st.empty()                      # filled once the filters below are known
    runs, span = _filtered()
    if runs is None:
        return
    if st.session_state.pop('rl_zip_open', False):
        if runs:
            _zip_dialog(runs, span, user)
        else:
            st.toast('No results match these filters, so there is nothing to download.', icon=':material/info:')
    if not runs:
        st.info('No results match these filters.' if span != 'all dates' else 'No results yet. Upload an ICICI file to make one.')
        return
    t = archive.totals(runs)
    with kpis:
        ui.cards([('Results', t['Results'], f'collection {span}'),
                  ('In File 1 for AllCloud', t['Rows in File 1'], inr(t['Amount in File 1 (₹)'])),
                  ('Waiting for approval', t['Waiting for approval'], '', 'warn' if t['Waiting for approval'] else ''),
                  ('Approved, not in AllCloud yet', t['Approved, not marked in AllCloud'], '',
                   'warn' if t['Approved, not marked in AllCloud'] else '')])
    ui.hint('Click a row to open the result: its details, who did what and when, and every file to download.')
    i = ui.clickable_table([_row(r) for r in runs], 'runs_table', widths={'Status': 150})
    if i is not None:
        open_run(runs[i]['id'], go)


def _filtered():
    """(runs, words for the period) from the filters at the top; runs is None when the dates are wrong."""
    # the filters sit plainly above the table (no box)
    c0, c1, c2, c3 = st.columns([1.6, 1.1, 0.7, 1.3])
    q = c0.text_input('Search', key='rl_q', placeholder='Result ID, file name or product')
    choice = c1.selectbox('Collection date', PERIODS, key='rl_period')
    product = c2.selectbox('Product', ['All', *nach.PRODUCTS], key='rl_product')
    status = c3.selectbox('Status', list(STATUS_FILTER), key='rl_status')
    d_from, d_to = _period(choice)
    if choice == 'Choose dates':
        a, b = st.columns(2)
        d_from = a.date_input('From', value=date.today().replace(day=1), format='DD/MM/YYYY', key='rl_from')
        d_to = b.date_input('To', value=date.today(), format='DD/MM/YYYY', key='rl_to')
        if d_from > d_to:
            st.error('"From" is after "To".')
            return None, ''
    runs = archive.find_runs(d_from, d_to, product, STATUS_FILTER[status], by='collection')
    if q.strip():
        ql = q.strip().lower()
        runs = [r for r in runs if ql in ' '.join([r['id'], r.get('bank_file') or '', r.get('product') or '', nach.run_label(r)]).lower()]
    span = 'all dates' if not d_from else (d_from.strftime('%d-%m-%Y') if d_from == d_to
                                           else f"{d_from.strftime('%d-%m-%Y')} to {d_to.strftime('%d-%m-%Y')}")
    return runs, span


def _period(choice):
    """(from, to) collection dates for a quick period; (None, None) means no limit."""
    today = date.today()
    if choice == 'Today':
        return today, today
    if choice == 'Last 7 days':
        return today - timedelta(days=6), today
    if choice == 'This month':
        return today.replace(day=1), today
    if choice == 'Last month':
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    return None, None


def _row(r):
    in_f1 = r['status'] in archive.IN_FILE1_STATES
    sm = r['summary'] or {}
    return {
        'Result ID': r['id'], 'Product': r.get('product') or '',
        'Collection date': nach.collection_text(r.get('coll_from') or '', r.get('coll_to') or ''),
        'Rows': str(r.get('n_rows') or ''), 'In File 1': str(sm.get('Rows ready for AllCloud', '')) if in_f1 else '',
        'Amount': inr(sm.get('Amount ready for AllCloud (₹)')) if in_f1 else '',
        'Status': nach.STATUS_TEXT.get(r['status'], r['status']),
        'Made by': who(r.get('maker') or r['by_user']), 'Uploaded': when(r.get('at')),
        'Checked by': who(r.get('checker')), 'In AllCloud on': when(r.get('uploaded_at')),
    }


@st.dialog('Download files', width='large')
def _zip_dialog(runs, span, user):
    st.markdown(f'**All files of the {len(runs)} result(s) listed** (collection {span}).')
    ui.hint('One ZIP: a Summary sheet, one combined File 1 of the approved results, and a folder per collection date and result '
            'with its files (File 1 only for approved results) and the original ICICI file.')
    sig = (span, tuple(r['id'] + r['status'] for r in runs))
    ready = st.session_state.get('rl_zip')
    if not (ready and ready[0] == sig):
        with ui.Working(f'Preparing the ZIP of {len(runs)} result(s)') as w:
            w.step('Collecting the files and writing the Summary sheet…')
            name = 'NACH_runs_' + span.replace(' ', '_') + '.zip'
            path, n = archive.build_zip(runs, os.path.join(tempfile.mkdtemp(), name))
            w.done(f'ZIP ready: {n} files.', toast=False)
        st.session_state.rl_zip = ready = (sig, path, n)
    path, n = ready[1], ready[2]
    with open(path, 'rb') as fh:
        st.download_button(f'Download ZIP ({n} files)', fh.read(), os.path.basename(path), type='primary', width='stretch',
                           icon=':material/download:',
                           on_click=lambda: db.audit(user, '', 'NACH files downloaded (ZIP)', f'{span}: {len(runs)} results, {n} files'))
