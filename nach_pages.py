"""Screens for the ICICI NACH Collection Upload Automation (PRD Section C)."""
import os, tempfile
import pandas as pd
import streamlit as st
from engine import nach, db

OPS = ('Operations', 'Admin')


def _save(f):
    p = os.path.join(tempfile.mkdtemp(), f.name)
    with open(p, 'wb') as o:
        o.write(f.getbuffer())
    return p


def _dl(path, label, primary=False, key=None):
    db.fetch_file(path)
    if not os.path.exists(path):
        st.warning(f'{os.path.basename(path)} is no longer available.'); return
    with open(path, 'rb') as fh:
        st.download_button(label, fh.read(), os.path.basename(path), width='stretch', type='primary' if primary else 'secondary', key=key)


def _summary_cards(sm):
    keys = list(sm.keys())
    for row in (keys[:5], keys[5:]):
        cols = st.columns(len(row))
        for c, k in zip(cols, row):
            v = sm[k]
            c.metric(k.replace(' (₹)', ''), f'₹{v:,.2f}' if '₹' in k else v)


def render(page, user, role, logo):
    can = role in OPS
    # ------------------------------------------------------------ master
    if page == 'NACH · Master Upload':
        st.title('LAN – Reference Number Master')
        st.caption('Rows are added in Excel order and never deleted. Repeated rows are kept. For each LAN, the reference number in its **last** row is the only one used for matching.')
        rows = nach.master_rows()
        lan_cur, umrn_lans, _ = nach.current_map()
        c = st.columns(4)
        c[0].metric('Rows stored', f'{len(rows):,}')
        c[1].metric('LANs', f'{len(lan_cur):,}')
        from collections import Counter
        cnt = Counter(r['lan'] for r in rows)
        c[2].metric('LANs with more than one row', sum(1 for v in cnt.values() if v > 1))
        c[3].metric('Numbers on more than one LAN', sum(1 for u, l in umrn_lans.items() if len(l) > 1))
        st.subheader('Add rows')
        if can:
            st.caption('Excel or CSV with two columns: **LAN ID** and **Unique regi number**. First time: the full master. Later: only the new rows.')
            f = st.file_uploader('Master rows', type=['xlsx', 'csv'], label_visibility='collapsed')
            if f and st.button('➕ Add these rows to the master', type='primary'):
                try:
                    r = nach.master_add(_save(f), f.name, user)
                    st.success(f"{r['added']:,} rows added (batch {r['batch']}). {r['skipped']} rows skipped.")
                    for p in r['problems'][:20]:
                        st.warning(p)
                except Exception as e:
                    st.error(str(e))
        else:
            st.info('Only Operations or Admin can change the master.')
        t = os.path.join(tempfile.mkdtemp(), 'LAN_RefNo_Master_Template.xlsx')
        c1, c2 = st.columns(2)
        with c1:
            _dl(nach.master_template(t), '⬇️ Empty master template')
        with c2:
            if rows:
                _dl(nach.master_export(os.path.join(tempfile.mkdtemp(), 'LAN_RefNo_Master_Current.xlsx')), '⬇️ Download the full master (with "Used for matching?")')
        st.subheader('Look up a LAN or reference number')
        q = st.text_input('LAN ID or Unique regi number', placeholder='e.g. MCL10025').strip().upper()
        if q:
            hit = [r for r in rows if q in (r['lan'], r['umrn'])]
            if not hit:
                st.warning('Not in the master.')
            else:
                last = {}
                for r in rows: last[r['lan']] = r['seq']
                st.dataframe(pd.DataFrame([{'Row': r['seq'], 'LAN ID': r['lan'], 'Unique regi number': r['umrn'], 'Used for matching?': 'Yes (last row)' if last[r['lan']] == r['seq'] else 'No',
                                            'Batch': r['batch'], 'File': r['file'], 'By': r['by_user'], 'At': r['at']} for r in hit]), hide_index=True, width='stretch')
        st.subheader('Upload batches')
        b = db.rows('SELECT id AS "Batch", file AS "File", by_user AS "By", at AS "At", added AS "Added", skipped AS "Skipped" FROM nach_batches ORDER BY at DESC')
        if b:
            st.dataframe(pd.DataFrame(b), hide_index=True, width='stretch')

    # ------------------------------------------------------------ run
    elif page == 'NACH · ICICI File Upload':
        st.title('ICICI NACH File Upload')
        if not nach.master_rows():
            st.warning('The LAN – Reference Number master is empty. Upload it first on **NACH · Master Upload**.')
        if not can:
            st.info('Only Operations or Admin can process ICICI files.')
            st.stop()
        st.caption('Upload the Excel file ICICI sent (9 columns; extra columns like a manual "Lan" are ignored). Uploading the same file again is allowed and creates a new run.')
        f = st.file_uploader('ICICI NACH collection file', type=['xlsx', 'csv'])
        if f and st.button('Check file', type='primary'):
            try:
                st.session_state.nach_run = nach.analyse(_save(f), f.name, user)
            except Exception as e:
                st.error(str(e))
        rid = st.session_state.get('nach_run')
        if not rid:
            st.stop()
        run = nach.get_run(rid)
        st.divider()
        st.markdown(f"### Run {rid} · {run['bank_file']}")
        if run['status'] == 'DONE':
            st.success(f"Files created at {run['done_at']}.")
            _summary_cards(run['summary'])
            labels = ['📗 File 1 – AllCloud Collection Upload', '📘 File 2 – ICICI Collection with LAN ID', '📙 File 3 – LAN Not Found']
            for p, l in zip(run['files'], labels):
                _dl(p, f'{l}  ({os.path.basename(p)})', primary=p == run['files'][0], key='d' + p)
            st.caption('Upload File 1 into AllCloud yourself. Use File 3 to add missing mappings to the master, then upload the same ICICI file again.')
            if st.button('Process another file'):
                st.session_state.pop('nach_run'); st.rerun()
            st.stop()
        rows = run['rows']
        _summary_cards(nach.summary(rows))
        dups = [r for r in rows if r['dup_group'] and r['ok_for_file1']]
        decisions = {}
        if dups:
            st.subheader(f'Duplicate transactions – decide Include or Exclude ({len(dups)})')
            st.caption('Suggested: the first copy in this file is Included; repeated copies and transactions already put into File 1 of an earlier run are Excluded.')
            if len(dups) > 15:
                bulk = st.radio('Quick choice', ['Use suggestions', 'Exclude all', 'Include all'], horizontal=True)
            else:
                bulk = 'Use suggestions'
            df = pd.DataFrame([{'Bank row': r['n'], 'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'], 'Date': r['date'],
                                'Why flagged': r['dup_reason'],
                                'Decision': r['decision'] if bulk == 'Use suggestions' else bulk.split()[0]} for r in dups])
            ed = st.data_editor(df, hide_index=True, width='stretch', disabled=[c for c in df.columns if c != 'Decision'],
                                column_config={'Decision': st.column_config.SelectboxColumn(options=['Include', 'Exclude'], required=True)}, key='dup_ed_' + rid + bulk)
            decisions = {str(r['Bank row']): r['Decision'] for _, r in ed.iterrows()}
        with st.expander('Rows that will NOT go to AllCloud', expanded=False):
            st.dataframe(pd.DataFrame([{'Bank row': r['n'], 'Unique regi number': r['umrn'], 'Transaction ID': r['txn'], 'Status': r['status'], 'Reason Code': r.get('code', ''), 'LAN ID': r['lan'],
                                        'Matching': r['match'], 'Problem': '; '.join(r['problems'])}
                                       for r in rows if not r['ok_for_file1']]), hide_index=True, width='stretch')
        ok = st.checkbox('I have reviewed the duplicates and the summary.' if dups else 'I have reviewed the summary.')
        if st.button('📄 Create the three files', type='primary', disabled=not ok):
            try:
                nach.generate(rid, decisions, user); st.rerun()
            except Exception as e:
                st.error(str(e))

    # ------------------------------------------------------------ history
    elif page == 'NACH · Processing History':
        st.title('NACH Processing History')
        h = nach.history()
        if not h:
            st.info('No runs yet.'); st.stop()
        st.dataframe(pd.DataFrame(h), hide_index=True, width='stretch')
        pick = st.selectbox('Open run', [x['Run'] for x in h])
        run = nach.get_run(pick)
        if run['status'] != 'DONE':
            st.warning('This run was checked but its files were not created yet.')
            if st.button('Continue this run'):
                st.session_state.nach_run = pick; st.info('Open **NACH · ICICI File Upload** to finish it.')
            st.stop()
        _summary_cards(run['summary'])
        for p in run['files']:
            _dl(p, os.path.basename(p), key='h' + p)
        if run['decisions']:
            st.subheader('Duplicate decisions')
            st.dataframe(pd.DataFrame([{'Bank row': k, 'Transaction ID': v['txn'], 'Decision': v['decision'], 'Why flagged': v['reason']} for k, v in run['decisions'].items()]), hide_index=True, width='stretch')
