"""LAN master: the list that turns ICICI's Reference ID (UMRN) into Mantra's LAN. Rows are only ever added."""
import os
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import nach

from .common import can, save_upload


def top_action(user, role):
    """Top right of the page: Add master (opens the upload pop-up) and Download master, side by side."""
    has_rows = bool(nach.master_rows())
    maker = can(role, 'nach.master.edit')
    cols = st.columns(2 if (has_rows and maker) else 1)
    i = 0
    if maker:
        if cols[0].button('Add master', key='add_master', type='primary', width='stretch', icon=':material/add:'):
            st.session_state.pop('mfile', None); st.session_state.pop('mcols', None)
            _add_dialog(user)
        i = 1
    if has_rows:
        with open(nach.master_export(os.path.join(tempfile.mkdtemp(), 'LAN_Master.xlsx')), 'rb') as fh:
            cols[min(i, len(cols) - 1)].download_button('Download master', fh.read(), 'LAN_Master.xlsx', key='dlm', width='stretch',
                                                        icon=':material/download:', help='The full LAN master as an Excel file')


@st.dialog('Add rows to the LAN master', width='large')
def _add_dialog(user):
    mode = st.radio('What are you uploading?', ['sheet', 'emi'], horizontal=True,
                    format_func=lambda m: 'Master sheet (LAN ID + Reference ID)' if m == 'sheet' else 'EMI DUE file')
    if mode == 'sheet':
        ui.hint('A two-column Excel: LAN ID and Reference ID (headings "UMRN Number" or "Unique regi number" also work). '
                'Upload only the new rows; for a LAN with a new Reference ID add a new row, the latest row is used.')
        with open(nach.master_template(os.path.join(tempfile.mkdtemp(), 'LAN_Master_Template.xlsx')), 'rb') as fh:
            st.download_button('Download the empty master sheet template', fh.read(), 'LAN_Master_Template.xlsx',
                               key='dlt', type='tertiary', icon=':material/download:')
    else:
        ui.hint('The monthly "EMI DUE FOR THE MONTH OF …" Excel as it is: sheet MAIN, LAN from column B, Reference ID from column R.')
    f = st.file_uploader('Master file', type=['xlsx', 'xlsm', 'xlsb', 'csv'] if mode == 'sheet' else ['xlsx', 'xlsm', 'xlsb'],
                         key='mf_' + mode)
    if st.button('Add to master', type='primary', disabled=not f, width='stretch'):
        st.session_state.mfile = (save_upload(f), f.name, mode)
        st.session_state.pop('mcols', None)
    if not st.session_state.get('mfile'):
        return
    path, name, m = st.session_state.mfile
    res = need = None
    with ui.Working(f'Adding {name} to the LAN master') as w:
        try:
            res = nach.master_add(path, name, user, m, st.session_state.get('mcols'), step=w.step)
            w.done(f"LAN master updated: {res['added']:,} rows stored from {name} ({res['repeated']:,} repeated, "
                   f"{len(res['conflicts'])} conflicts, {res['skipped']:,} skipped).")
        except nach.NeedColumns as e:
            need = e
            w.box.update(label='Choose which columns hold the LAN and the Reference ID', state='complete', expanded=False)
        except nach.NachError as e:
            w.failed(f'{name} was not added')
            st.error(str(e)); st.session_state.pop('mfile', None)
        except Exception:
            w.failed(f'{name} was not added')
            st.error('This file could not be read. Check that it is the right Excel file (not password-protected) and try again.')
            st.session_state.pop('mfile', None)
    if res:
        st.session_state.mresult = res; st.session_state.pop('mfile'); st.session_state.pop('mcols', None)
        st.rerun()   # closes the pop-up; the page shows the result and the new totals
    if need:
        st.warning(str(need))
        sheet = st.selectbox('Sheet', list(need.sheets))
        opts = need.sheets[sheet]
        c1, c2 = st.columns(2)
        li = c1.selectbox('Column with the LAN', opts, format_func=lambda o: o[1])
        ri = c2.selectbox('Column with the Reference ID', opts, format_func=lambda o: o[1], index=min(1, len(opts) - 1))
        if st.button('Use these columns', type='primary'):
            st.session_state.mcols = (sheet, li[0], ri[0]); st.rerun(scope='fragment')


def _result(res):
    ui.banner(f"<b>{ui.esc(res['detected'])}</b><br>{res['read']:,} rows read · {res['added']:,} stored · {res['repeated']:,} repeated (kept) · "
              f"{len(res['conflicts'])} conflicts · {res['skipped']:,} skipped (batch {res['batch']})",
              'good' if not (res['conflicts'] or res['skipped']) else 'warn')
    if res['skipped']:
        st.markdown(f"**{res['skipped']} row(s) skipped**: a LAN or a Reference ID is missing. Fill them in and upload those rows again.")
        st.dataframe(pd.DataFrame([{'Excel row': n, 'LAN ID': lan or '(blank)', 'Reference ID': u or '(blank)', 'Why skipped': why}
                                   for n, lan, u, why in res['problems']]), hide_index=True, width='stretch')
    if res['conflicts']:
        st.dataframe(pd.DataFrame([{'Reference ID': r, 'LAN already in master': a, 'LAN in this file': b, 'What happens': 'Not used until fixed'}
                                   for r, a, b in res['conflicts']]), hide_index=True, width='stretch')


def render(user, role, go):
    lan_cur, _, _ = nach.current_map()
    cf = nach.conflicts()
    rows = nach.master_rows()
    ui.cards([('LANs in master', f'{len(lan_cur):,}'), ('Rows stored', f'{len(rows):,}'),
              ('LANs with a newer Reference ID', nach.lans_with_new_number(rows)),
              ('Conflicts to check', len(cf), '', 'warn' if cf else '')])
    if st.session_state.get('mresult'):
        with st.container(border=True):
            _result(st.session_state.mresult)
            if st.button('Close', key='mresult_close', type='tertiary'):
                st.session_state.pop('mresult'); st.rerun()
    if not rows and not can(role, 'nach.master.edit'):
        st.info('The LAN master is empty. Ask Operations to add it.')
    with st.container(border=True):
        st.markdown('**Find a LAN or Reference ID**')
        q = st.text_input('LAN ID or Reference ID', key='lk', placeholder='Type the full LAN or Reference ID')
        if q:
            hit = nach.lookup(q)
            if not hit:
                st.warning('Not in the master. Add it with the next EMI DUE file or a master sheet.')
            else:
                last = {}
                for r in rows:
                    last[r['lan']] = r['seq']
                st.dataframe(pd.DataFrame([{'LAN ID': r['lan'], 'Reference ID': r['umrn'],
                                            'Used for matching?': 'Yes (latest row)' if last[r['lan']] == r['seq'] else 'No (older row)',
                                            'Batch': r['batch'], 'By': r['by_user'], 'At': r['at']} for r in hit]), hide_index=True, width='stretch')
    b = nach.batches()
    if b:
        with st.container(border=True):
            st.markdown('**Upload batches**' + ui.info('Every upload to the master, newest first: its source, who added it and when, '
                                                       'and how many rows were stored, repeated, in conflict or skipped.'), unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([{'Batch': x['id'], 'Source': x.get('source') or 'Master sheet', 'File': x['file'], 'By': x['by_user'], 'At': x['at'],
                                        'Rows read': x.get('rows_read') or x['added'], 'Stored': x['added'], 'Repeated (kept)': x.get('known') or 0,
                                        'Conflicts': x.get('conflicts') or 0, 'Skipped': x.get('skipped') or 0} for x in b]), hide_index=True, width='stretch')
    if cf:
        with st.container(border=True):
            st.markdown(f'**Conflicts to check ({len(cf)})**' + ui.info('These Reference IDs are on more than one LAN and are not used until fixed: '
                                                                         'upload the correct pair in a master sheet.'), unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([{'Reference ID': u, 'LANs': ', '.join(lans)} for u, lans in cf]), hide_index=True, width='stretch')
