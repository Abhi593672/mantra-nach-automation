"""LAN master: the list that turns ICICI's Reference ID (UMRN) into Mantra's LAN. Rows are only ever added."""
import os
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import nach

from .common import can, save_upload


def top_action():
    """Top right of the page: download the whole master (shown once it has rows)."""
    if nach.master_rows():
        with open(nach.master_export(os.path.join(tempfile.mkdtemp(), 'LAN_Master.xlsx')), 'rb') as fh:
            st.download_button('Download master', fh.read(), 'LAN_Master.xlsx', key='dlm', type='primary', width='stretch',
                               icon=':material/download:', help='The full LAN master as an Excel file')


def render(user, role, go):
    maker = can(role, 'nach.master.edit')
    lan_cur, _, _ = nach.current_map()
    cf = nach.conflicts()
    rows = nach.master_rows()
    ui.cards([('LANs in master', f'{len(lan_cur):,}'), ('Rows stored', f'{len(rows):,}'),
              ('LANs with a newer Reference ID', nach.lans_with_new_number(rows)),
              ('Conflicts to check', len(cf), '', 'warn' if cf else '')])
    with st.container(border=True):
        st.markdown('**Add rows to the master**')
        if not maker:
            st.info('Your role can see the master but not change it.')
        else:
            mode = st.radio('What are you uploading?', ['sheet', 'emi'], horizontal=True,
                            format_func=lambda m: 'Master sheet (LAN ID + Reference ID)' if m == 'sheet' else 'EMI DUE file')
            st.caption('A two-column Excel: LAN ID and Reference ID (headings "UMRN Number" or "Unique regi number" also work). Upload only the new rows each time; '
                       'for a LAN with a new Reference ID just add a new row, the latest row is used.'
                       if mode == 'sheet' else "The monthly \"EMI DUE FOR THE MONTH OF …\" Excel as it is: sheet MAIN, LAN from column B, Reference ID from column R.")
            if mode == 'sheet':
                with open(nach.master_template(os.path.join(tempfile.mkdtemp(), 'LAN_Master_Template.xlsx')), 'rb') as fh:
                    st.download_button('Download the empty master sheet template', fh.read(), 'LAN_Master_Template.xlsx',
                                       key='dlt', type='tertiary', icon=':material/download:')
            f = st.file_uploader('Master file', type=['xlsx', 'xlsm', 'xlsb', 'csv'] if mode == 'sheet' else ['xlsx', 'xlsm', 'xlsb'], key='mf_' + mode)
            if f and st.button('Add to master', type='primary'):
                st.session_state.mfile = (save_upload(f), f.name, mode)
                st.session_state.pop('mcols', None); st.session_state.pop('mresult', None)
            if st.session_state.get('mfile'):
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
                    st.rerun()   # refresh the totals at the top of the page
                if need:
                    e = need
                    st.warning(str(e))
                    sheet = st.selectbox('Sheet', list(e.sheets))
                    opts = e.sheets[sheet]
                    c1, c2 = st.columns(2)
                    li = c1.selectbox('Column with the LAN', opts, format_func=lambda o: o[1])
                    ri = c2.selectbox('Column with the Reference ID', opts, format_func=lambda o: o[1], index=min(1, len(opts) - 1))
                    if st.button('Use these columns', type='primary'):
                        st.session_state.mcols = (sheet, li[0], ri[0]); st.rerun()
            res = st.session_state.get('mresult')
            if res:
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
    c1, c2 = st.columns(2)
    with c1.container(border=True):
        st.markdown('**Find a LAN or Reference ID**')
        q = st.text_input('LAN ID or Reference ID', key='lk')
        if q:
            hit = nach.lookup(q)
            if not hit:
                st.warning('Not in the master. Add it with the next EMI DUE file or a master sheet.')
            else:
                last = {}
                for r in rows:
                    last[r['lan']] = r['seq']
                st.dataframe(pd.DataFrame([{'LAN ID': r['lan'], 'Reference ID': r['umrn'], 'Used for matching?': 'Yes (latest row)' if last[r['lan']] == r['seq'] else 'No (older row)',
                                            'Batch': r['batch'], 'By': r['by_user'], 'At': r['at']} for r in hit]), hide_index=True, width='stretch')
    with c2.container(border=True):
        st.markdown('**Rules**')
        st.markdown('- Rows are only added, **never deleted**; a repeated row is **kept**.\n- If a LAN appears again with a new Reference ID, its **latest row** is used.\n'
                    '- One Reference ID with two different LANs is a **conflict**, never guessed.\n- Every batch records its source, who uploaded it and when.')
    if cf:
        with st.container(border=True):
            st.markdown(f'**Conflicts to check ({len(cf)})**: these Reference IDs are on more than one LAN and are not used until fixed (upload the correct pair in a master sheet).')
            st.dataframe(pd.DataFrame([{'Reference ID': u, 'LANs': ', '.join(lans)} for u, lans in cf]), hide_index=True, width='stretch')
    b = nach.batches()
    if b:
        with st.container(border=True):
            st.markdown('**Upload batches**')
            st.dataframe(pd.DataFrame([{'Batch': x['id'], 'Source': x.get('source') or 'Master sheet', 'File': x['file'], 'By': x['by_user'], 'At': x['at'],
                                        'Rows read': x.get('rows_read') or x['added'], 'Stored': x['added'], 'Repeated (kept)': x.get('known') or 0,
                                        'Conflicts': x.get('conflicts') or 0, 'Skipped': x.get('skipped') or 0} for x in b]), hide_index=True, width='stretch')
