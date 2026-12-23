"""New run: upload one or more ICICI files (SBL, SGL or both), check them, then send for approval or discard."""
import os
import tempfile

import pandas as pd
import streamlit as st

import ui
from engine import nach
from engine.nach import archive

from .common import can, download, empty_file1_box, flash, open_run, run_summary_cards, save_upload, searchable_table, when, who

HELD_GROUPS = {'nf': 'LAN not found', 'check': 'Check manually', 'bad': 'Bad amount or date', 'dup': 'Repeated in this file',
               'fail': 'Not paid (failed)'}


def render(user, role, go):
    if not can(role, 'nach.run.create'):
        st.info('Your role cannot make NACH runs.')
        return
    if not nach.master_rows():
        ui.banner('The LAN master is empty. Add it first on <b>LAN master</b>, otherwise every collected row will be "LAN Not Found".', 'warn')
    _upload(user, go)
    drafts = [r for r in archive.find_runs(statuses=['REVIEW']) if can(role, 'nach.drafts.all') or nach.owner(r) == user]
    if not drafts:
        st.caption('Your drafts appear here after you check a file.')
        return
    if can(role, 'nach.run.send'):
        _send_all(drafts, user, go)
    run = _pick_draft(drafts)
    _review(run, user, role, go)


# ------------------------------------------------------------------ upload one or more files
def _upload(user, go):
    with st.container(border=True):
        st.markdown('**Upload ICICI file(s)**')
        st.caption('One file per product, exactly as ICICI sent it. Upload SBL, SGL, or both together.')
        n = st.session_state.get('nr_upload_n', 0)
        files = st.file_uploader('ICICI files', type=['xlsx', 'csv'], accept_multiple_files=True, key=f'nr_files_{n}',
                                 label_visibility='collapsed') or []
        products = {}
        for i, f in enumerate(files):
            guess = nach.product_from_name(f.name)
            options = list(nach.PRODUCTS)
            c1, c2 = st.columns([3, 1])
            c1.markdown(f'{ui.esc(f.name)}' + ('' if guess else ' · <b>choose the product</b>'), unsafe_allow_html=True)
            products[f.name] = c2.selectbox('Product', options, index=options.index(guess) if guess else None,
                                            key=f'nr_prod_{n}_{i}', label_visibility='collapsed', placeholder='Product')
        chosen = list(products.values())
        problem = ('Choose the product for every file.' if None in chosen
                   else 'Two files are marked as the same product. Upload one file per product.' if len(set(chosen)) < len(chosen) else '')
        if problem and files:
            st.warning(problem)
        if files and st.button(f'Check {len(files)} file(s)', type='primary', disabled=bool(problem)):
            results = []
            with ui.Working(f'Checking {len(files)} file(s)' if len(files) > 1 else f'Checking the {products[files[0].name]} file',
                            total=len(files)) as w:
                for f in files:
                    w.next(f'{products[f.name]} · {f.name}' if len(files) > 1 else f.name)
                    try:
                        rid = nach.analyse(save_upload(f), f.name, user, product=products[f.name], step=w.step)
                        run = nach.get_run(rid)
                        sm = nach.summary(run['rows'])
                        results.append(('good', f"{f.name}: checked as {rid}. {run['n_rows']:,} rows, "
                                                f"{sm['Rows ready for AllCloud']:,} ready for AllCloud.", None))
                        st.session_state.nach_run = rid
                    except nach.AlreadyDone as e:   # not an error: the file was handled before; offer that run
                        results.append(('info', f'{f.name}: {e}', e.run_id))
                    except nach.NachError as e:   # one bad file must not stop the others
                        results.append(('bad', f'{f.name}: {e}', None))
                    except Exception:
                        results.append(('bad', f'{f.name}: this file could not be read. Check that it is the ICICI Excel or CSV '
                                               'as ICICI sent it, and try again.', None))
                good = sum(1 for r in results if r[0] == 'good')
                if good == len(results):
                    w.done(results[0][1] if good == 1 else f'{good} files checked. Review each draft below.')
                elif good:
                    w.done(f'{good} of {len(results)} files checked. See the messages below.', toast=False)
                elif any(r[0] == 'bad' for r in results):
                    w.failed('No new run was made. See the message below.')
                else:
                    w.done('This file was handled before. See below.', toast=False)
            st.session_state.nr_results = results
            st.session_state.nr_upload_n = n + 1          # empty the upload box
            st.rerun()
        results = st.session_state.get('nr_results', [])
        for i, (kind, text, earlier) in enumerate(results):
            if not earlier:
                ui.banner(ui.esc(text), kind)
                continue
            c1, c2 = st.columns([5, 1])
            with c1:
                ui.banner(ui.esc(text), kind)
            if c2.button('Open that run', key=f'nr_open_{i}', type='primary', width='stretch'):
                st.session_state.pop('nr_results', None)
                open_run(earlier, go)
        if results and not any(r[2] for r in results):
            st.session_state.pop('nr_results', None)


# ------------------------------------------------------------------ several drafts at once (e.g. SBL and SGL)
def _send_all(drafts, user, go):
    """One button for drafts that need no decision: something goes to File 1 and no transaction is repeated in the file."""
    if len(drafts) < 2 or not nach.approval_on():
        return
    ready = []
    for d in drafts:
        rows = nach.get_run(d['id'])['rows']
        repeats = any(r['dup_group'] and r['ok_for_file1'] and 'Already in File 1' not in r['dup_reason'] for r in rows)
        if not repeats and nach.summary(rows)['Rows ready for AllCloud'] and not d.get('comment'):
            ready.append(d)
    if len(ready) < 2:
        return
    with st.container(border=True):
        st.markdown(f'**Send {len(ready)} drafts together**: ' + ', '.join(ui.esc(nach.run_label(d)) for d in ready), unsafe_allow_html=True)
        ok = st.checkbox('I have checked each of these drafts below.', key='send_all_ok')
        if st.button(f'Send all {len(ready)} for approval', disabled=not ok):
            sent = []
            with ui.Working(f'Sending {len(ready)} drafts for approval', total=len(ready)) as w:
                for d in ready:
                    w.next(nach.run_label(d))
                    w.step('Creating the files for ' + nach.run_label(d) + '…')
                    try:
                        nach.generate(d['id'], {}, user)
                        sent.append(nach.run_label(d))
                    except nach.NachError as e:
                        st.error(f"{d['id']}: {e}")
                if sent:
                    w.done('Sent to the Checker: ' + ', '.join(sent) + '.', toast=False)
                else:
                    w.failed('Nothing was sent')
            if sent:
                flash('Sent to the Checker: ' + ', '.join(ui.esc(x) for x in sent) + '.')
                st.session_state.pop('nach_run', None)
                go('NACH · Home')
                st.rerun()


# ------------------------------------------------------------------ choose a draft
def _pick_draft(drafts):
    ids = [r['id'] for r in drafts]
    by_id = {r['id']: r for r in drafts}
    cur = st.session_state.get('nach_run')
    rid = st.selectbox(f'Your drafts ({len(drafts)})', ids, index=ids.index(cur) if cur in ids else 0,
                       format_func=lambda i: f"{nach.run_label(by_id[i])} · {i}" + (' · sent back' if by_id[i].get('comment') else ''))
    st.session_state.nach_run = rid
    return nach.get_run(rid)


# ------------------------------------------------------------------ check one draft
def _review(run, user, role, go):
    rid, rows = run['id'], run['rows']
    st.markdown(f"#### {ui.esc(nach.run_label(run))}")
    st.caption(f"{rid} · {run['bank_file']} · uploaded by {who(run['by_user'])} on {when(run['at'])}")
    if run.get('comment'):
        ui.banner(f"Sent back by the Checker: “{ui.esc(run['comment'])}”", 'bad')
    decisions = _repeats_in_this_file(rows, rid)
    sm = run_summary_cards(rows)
    empty_file1_box(run, user, with_download=False)   # the unmatched list download is just below
    _already_in_allcloud(rows)
    _held_back(rows, rid, user)
    with st.container(border=True):
        if not sm['Rows ready for AllCloud']:
            approval = nach.approval_on()
            st.markdown('**Nothing goes to AllCloud from this file.** Fix the LANs and upload again, discard it, '
                        + ('or send it to a Checker to confirm nothing was missed.' if approval else 'or close it as checked.'))
            ok = st.checkbox('I have checked why File 1 is empty.', key='rv0_' + rid)
            may_send = can(role, 'nach.run.send')
            if st.button('Send for review (no File 1)' if approval else 'Close as checked (nothing for AllCloud)',
                         disabled=not ok or not may_send):
                with ui.Working('Sending for review' if approval else 'Closing the run') as w:
                    try:
                        w.step('Creating the files…')
                        nach.generate(rid, decisions, user, review_only=True)
                        st.session_state.pop('nach_run', None)
                        text = (f"<b>{ui.esc(nach.run_label(run))}</b> sent to the Checker for review (0 rows for AllCloud)." if approval
                                else f"<b>{ui.esc(nach.run_label(run))}</b> closed as checked: nothing for AllCloud.")
                        w.done(text, toast=False)   # flash() below shows the note
                        flash(text)
                        go('NACH · Home')
                        st.rerun()
                    except nach.NachError as e:
                        w.failed('Not sent')
                        st.error(str(e))
        else:
            ok = st.checkbox(f"I have checked this run: {sm['Rows ready for AllCloud']} rows go to File 1.", key='rv_' + rid)
            approval = nach.approval_on()
            may_send = can(role, 'nach.run.send')
            if not may_send:
                st.caption('Your role can make runs but not send them for approval.')
            if st.button('Send for approval' if approval else 'Create the files', type='primary', disabled=not ok or not may_send):
                with ui.Working('Sending for approval' if approval else 'Creating the files') as w:
                    try:
                        w.step('Creating File 1, File 2 and File 3…')
                        nach.generate(rid, decisions, user)
                        st.session_state.pop('nach_run', None)
                        st.session_state.nh_pick_want = rid
                        text = (f"<b>{ui.esc(nach.run_label(run))}</b> sent to the Checker. File 1 appears under the run on NACH home once approved."
                                if approval else f"Files for <b>{ui.esc(nach.run_label(run))}</b> are ready (approval is switched off).")
                        w.done(text, toast=False)   # flash() below shows the note
                        flash(text)
                        go('NACH · Home')
                        st.rerun()
                    except nach.NachError as e:
                        w.failed('Not sent')
                        st.error(str(e))
        _discard(run, user, role)


def _repeats_in_this_file(rows, rid):
    """The only duplicates a person decides: the same Transaction ID twice in this file. Rows already in AllCloud
    are left out automatically and are not shown here."""
    repeats = [r for r in rows if r['dup_group'] and r['ok_for_file1'] and 'Already in File 1' not in r['dup_reason']]
    if not repeats:
        return {}
    with st.container(border=True):
        st.markdown(f'**Same transaction twice in this file ({len(repeats)} rows) · choose Include or Exclude**')
        st.caption('Suggested: the first copy is included, the repeat excluded.')
        df = pd.DataFrame([{'Bank row': r['n'], 'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'],
                            'Date': r['date'], 'Decision': r.get('decision', 'Exclude')} for r in repeats])
        edited = st.data_editor(df, hide_index=True, width='stretch', disabled=[c for c in df.columns if c != 'Decision'],
                                column_config={'Decision': st.column_config.SelectboxColumn(options=['Include', 'Exclude'], required=True)},
                                key='dup_' + rid)
    decisions = {str(r['Bank row']): r['Decision'] for _, r in edited.iterrows()}
    for r in rows:
        if str(r['n']) in decisions:
            r['decision'] = decisions[str(r['n'])]
    return decisions


def _already_in_allcloud(rows):
    done = [r for r in rows if r['ok_for_file1'] and 'Already in File 1' in r['dup_reason']]
    if not done:
        return
    runs = sorted({x.strip() for r in done for x in r['dup_reason'].split('Already in File 1 of run')[-1].split(',')})
    with st.expander(f"{len(done)} collected row(s) are already in AllCloud (run {', '.join(runs)}) and are left out automatically"):
        st.dataframe(pd.DataFrame([{'Transaction ID': r['txn'], 'LAN ID': r['lan'], 'Amount': r['amount'], 'Date': r['date']} for r in done]),
                     hide_index=True, width='stretch')


def _held_back(rows, rid, user):
    held = nach.not_going([r for r in rows if not (r['ok_for_file1'] and 'Already in File 1' in r['dup_reason'])])
    if not held:
        return
    counts = {g: len([x for x in held if x['group'] == g]) for g in HELD_GROUPS}
    with st.container(border=True):
        st.markdown(f'**Not going to AllCloud ({len(held)} rows)**')
        st.caption(' · '.join(f'{label}: {counts[g]}' for g, label in HELD_GROUPS.items() if counts[g]))
        c1, c2 = st.columns([3, 1])
        group = c1.radio('Show', ['all', *[g for g in HELD_GROUPS if counts[g]]], horizontal=True, key='held_' + rid,
                         format_func=lambda g: 'All' if g == 'all' else HELD_GROUPS[g], label_visibility='collapsed')
        with c2:
            path = nach.export_not_found(rid, os.path.join(tempfile.mkdtemp(), f'Unmatched_UMRN_{rid}.xlsx'))
            download(path, 'Download unmatched list', 'dl_nf_' + rid, rid, user)
        view = [x for x in held if group == 'all' or x['group'] == group]
        searchable_table(pd.DataFrame([{'Reference ID': x['ref'], 'Transaction ID': x['txn'], 'Customer': x['name'], 'Amount': x['amount'],
                                        'Reason Code': x['code'], 'LAN ID': x['lan'], 'Why': x['reason']} for x in view]),
                         key='held_q_' + rid, placeholder='Search by LAN, Reference ID, Transaction ID or name')


def _discard(run, user, role):
    with st.expander('Discard this draft (wrong file, or uploaded by mistake)'):
        why = st.text_input('Why is it discarded?', key='disc_' + run['id'])
        if st.button('Discard draft', key='discb_' + run['id']):
            try:
                nach.discard(run['id'], user, can(role, 'nach.drafts.all'), why)
                st.session_state.pop('nach_run', None)
                flash(f"Draft <b>{ui.esc(nach.run_label(run))}</b> discarded. It stays in the history as Discarded.", 'warn')
                st.rerun()
            except nach.NachError as e:
                st.error(str(e))
