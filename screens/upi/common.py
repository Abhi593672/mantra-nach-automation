"""Helpers shared by the UPI screens (names, dates and money come from the NACH helpers: one copy of each)."""
import os

import streamlit as st

import ui
from engine import db, upi
from engine.access import can
from screens.nach.common import flash, inr, save_upload, searchable_table, show_flash, when, who

__all__ = ['can', 'can_decide', 'download', 'flash', 'inr', 'open_run', 'save_upload', 'searchable_table', 'show_flash',
           'summary_cards', 'when', 'who', 'act', 'STATUS_KIND', 'RUN_PAGE', 'NEW_PAGE', 'dmy']

DECIDE = ('upi.run.approve', 'upi.run.send_back', 'upi.run.reject')
STATUS_KIND = {'REVIEW': 'info', 'PENDING': 'warn', 'APPROVED': 'good', 'UPLOADED': 'good', 'CHECKED': 'good',
               'DISCARDED': 'none', 'REJECTED': 'bad'}
RUN_PAGE, NEW_PAGE = 'UPI · Run', 'UPI · New Run'


def can_decide(role):
    return any(can(role, p) for p in DECIDE)


def dmy(d):
    d = str(d or '')
    return f'{d[8:10]}-{d[5:7]}-{d[:4]}' if len(d) >= 10 and d[4] == '-' else d


def download(path, label, key, rid, user, primary=False):
    """A download button for one file of a UPI result; every download is written to the result's log."""
    path = db.fetch_file(path) if path else path
    if not path or not os.path.exists(path):
        st.caption(f'{label}: not available yet.')
        return
    with open(path, 'rb') as fh:
        st.download_button(label, fh.read(), os.path.basename(path), key=key, width='stretch',
                           type='primary' if primary else 'secondary', on_click=lambda: upi.file_downloaded(rid, user, label))


def open_run(rid, go):
    st.session_state.upi_open = rid
    go(RUN_PAGE)
    st.rerun()


def summary_cards(sm):
    sm = sm or {}
    ui.cards([('UPI credits', f"{sm.get('UPI credits', 0):,}", f"of {sm.get('Bank credits', 0):,} bank credits"),
              ('Ready to upload', f"{sm.get('Ready to upload', 0):,}", inr(sm.get('Amount ready (₹)', 0)), 'hi'),
              ('Already in LMS', f"{sm.get('Already in LMS', 0) + sm.get('Already uploaded', 0):,}", 'nothing to do'),
              ('Exceptions', f"{sm.get('Exceptions', 0):,}", inr(sm.get('Amount in exceptions (₹)', 0)),
               'warn' if sm.get('Exceptions') else '')])


def act(doing, fn, done_text=None, kind='good'):
    """Run one engine step behind a 'working' box; show its message after the reload, or the problem to fix."""
    with ui.Working(doing) as w:
        try:
            out = fn()
            text = done_text or (out if isinstance(out, str) else 'Done.')
            w.done(ui.plain(text), toast=False)
            flash(text, kind)
            st.rerun()
        except upi.UpiError as e:
            w.failed('Not done')
            st.error(str(e))
