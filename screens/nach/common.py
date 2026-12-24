"""Helpers shared by the NACH screens."""
import os
import tempfile
import time

import pandas as pd
import streamlit as st

import ui
from engine import db, nach
from engine.access import can

DECIDE = ('nach.run.approve', 'nach.run.send_back', 'nach.run.reject')   # any of these makes someone a checker


def can_decide(role):
    return any(can(role, p) for p in DECIDE)

STATUS_KIND = {'CHECKED': 'good', 'REVIEW': 'info', 'PENDING': 'warn', 'APPROVED': 'good', 'DONE': 'good', 'UPLOADED': 'good', 'DISCARDED': 'none',
               'REJECTED': 'bad'}
RUN_PAGE = 'NACH · Run'


def when(at):
    """'2026-12-18 10:02:33' -> '18-12-2026 10:02'."""
    s = str(at or '')
    return f'{s[8:10]}-{s[5:7]}-{s[0:4]} {s[11:16]}'.strip() if len(s) >= 16 and s[4] == '-' else s


def who(username):
    """A person's name for the screen (the username when no name is set). Names are read at most once a minute."""
    if not username:
        return ''
    cache = st.session_state.get('_names')
    if not cache or time.time() - cache[0] > 60:
        cache = (time.time(), {u['username']: (u.get('full_name') or u['username']) for u in db.rows('SELECT username, full_name FROM users')})
        st.session_state._names = cache
    return cache[1].get(username, username)


def inr(v):
    """1234567.5 -> '₹12,34,567.50' (Indian grouping)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return '—'
    whole, dec = f'{v:.2f}'.split('.')
    sign, whole = ('-', whole[1:]) if whole.startswith('-') else ('', whole)
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ','.join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + ',' + tail
    return f'{sign}₹{whole}' + ('' if dec == '00' else '.' + dec)


def save_upload(f):
    """Write an uploaded file to a temporary folder and return its path."""
    path = os.path.join(tempfile.mkdtemp(), f.name)
    with open(path, 'wb') as out:
        out.write(f.getbuffer())
    return path


def flash(text, kind='good'):
    """A message that survives the page reload after an action, also shown as a short note in the corner."""
    st.session_state.nach_flash = (text, kind)
    if kind != 'bad':
        ui.toast_next(text)


def show_flash():
    msg = st.session_state.pop('nach_flash', None)
    if msg:
        ui.banner(msg[0], msg[1])


def download(path, label, key, rid, user, primary=False, file_name=None):
    """A download button for one file of a run; every download is written to the run's log."""
    path = db.fetch_file(path) if path else path
    if not path or not os.path.exists(path):
        st.caption(f'{label}: no longer available.')
        return
    with open(path, 'rb') as fh:
        st.download_button(label, fh.read(), file_name or os.path.basename(path), key=key, width='stretch',
                           type='primary' if primary else 'secondary', on_click=lambda: nach.file_downloaded(rid, user, label))


def searchable_table(df, key, placeholder='Search', height=None):
    """A table with one search box above it that filters on every column."""
    q = st.text_input(placeholder, key=key, placeholder=placeholder, label_visibility='collapsed').strip().lower()
    if q:
        df = df[df.astype(str).apply(lambda col: col.str.lower().str.contains(q, regex=False)).any(axis=1)]
    if df.empty:
        st.caption('No rows match.' if q else 'No rows.')
        return
    st.dataframe(df, hide_index=True, width='stretch', height=height or min(38 * (len(df) + 1) + 4, 420))


def run_summary_cards(rows):
    """The few numbers a person needs about one ICICI file."""
    sm = nach.summary(rows)
    attention = sm['Paid, LAN not found'] + sm['Check manually'] + sm['Paid with bad amount/date']
    ui.cards([('Rows in the file', sm['Total bank rows']),
              ('Collected (Reason Code 00)', sm['Paid rows (code 00)']),
              ('In File 1 for AllCloud', sm['Rows ready for AllCloud'], inr(sm['Amount ready for AllCloud (₹)']), 'hi'),
              ('Need attention', attention, 'collected but held back', 'warn' if attention else '')])
    return sm


def file1_frame(run):
    """File 1 of a run as a table (empty when there is none yet)."""
    files = run.get('files') or []
    path = db.fetch_file(files[0]) if files else None
    if not path or not os.path.exists(path):
        return pd.DataFrame()
    df = pd.read_excel(path, dtype=str).fillna('')
    if 'Received Date' in df:      # a real Excel date in the file; DD-MM-YYYY on screen
        df['Received Date'] = df['Received Date'].map(lambda v: f'{v[8:10]}-{v[5:7]}-{v[0:4]}' if len(v) >= 10 and v[4] == '-' else v)
    return df


def open_run(rid, go):
    """Open one run's detail page (from the list, a notice or a message)."""
    st.session_state.nach_open = rid
    st.session_state.runs_table_n = st.session_state.get('runs_table_n', 0) + 1   # forget the clicked row in the list
    go(RUN_PAGE)
    st.rerun()


def empty_file1_box(run, user=None, with_download=True):
    """When File 1 is empty: how many rows fell where, why, and the next step. Returns True if File 1 is empty."""
    b = nach.breakdown(run['rows'])
    if b['ready'][0]:
        return False
    total = b['total'][0]
    lines = [('Paid (00) but LAN not found in LAN master', b['no_lan']), ('Not paid (e.g. 04 Balance insufficient)', b['not_paid']),
             ('Already in AllCloud (earlier result)', b['already']), ('Left out (duplicates, bad amount or date)', b['other'])]
    rows_html = ''.join(f'<tr><td>{ui.esc(t)}</td><td style="text-align:right">{n}</td><td style="text-align:right">{inr(a) if a else "—"}</td></tr>'
                        for t, (n, a) in lines if n)
    ui.banner(f'<b>File 1 is empty: 0 of {total} rows can go to AllCloud.</b>'
              f'<table style="margin:8px 0;border-collapse:collapse;min-width:60%">'
              f'<tr><th style="text-align:left">Where the rows went</th><th style="text-align:right">Rows</th><th style="text-align:right">Amount</th></tr>'
              f'{rows_html}<tr><td><b>Ready for File 1</b></td><td style="text-align:right"><b>0</b></td><td style="text-align:right"><b>₹ 0</b></td></tr></table>'
              f"<b>Why:</b> {ui.esc(b.get('why', ''))}", 'warn')
    if with_download and b['no_lan'][0]:
        p = os.path.join(tempfile.mkdtemp(), f"Unmatched-UMRN_{run['id']}.xlsx")
        from engine.nach import outputs
        outputs.file3_unmatched(run['rows'], p)
        download(p, f"Download the unmatched UMRNs ({nach.unmatched_count(run['rows'])} rows)",
                 'umrn_' + run['id'], run['id'], user or '')
    return True
