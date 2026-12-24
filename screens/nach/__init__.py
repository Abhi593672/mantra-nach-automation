"""ICICI NACH Collection Upload screens.

    home       NACH home: what is waiting for you, find a transaction, the latest runs, the activity log
    runs_list  All runs: every run in one table with filters; click a row to open it; ZIP of the listed runs
    run_detail One run: numbers, who did what and when, every file, and the next step
    new_run    Upload ICICI file: upload one or more ICICI files (SBL / SGL), check them, send for approval or delete
    approvals  Approvals: the Checker sees the full File 1 (or why it is empty), then approves, sends back or rejects
    master     LAN master: the LAN <-> Reference ID list
    common     small helpers shared by the screens (names, dates, money, downloads, messages)
"""
import streamlit as st

import ui

from . import approvals, home, master, new_run, run_detail, runs_list
from .common import show_flash

HOME, NEW, APPROVALS, MASTER = 'NACH · Home', 'NACH · New Run', 'NACH · Approvals', 'NACH · Master Upload'
RUNS, RUN = 'NACH · Runs', 'NACH · Run'
# screens of the earlier 7-screen layout, opened from a saved sign-in or an old link
ALIAS = {'NACH · Dashboard': HOME, 'NACH · Output Files': RUNS, 'NACH · Processing History': RUNS,
         'NACH · ICICI File Upload': NEW, 'NACH · Review': NEW}
SCREENS = {
    HOME: ('NACH home', 'What is waiting for you, find any transaction, and the latest results.', home.render),
    RUNS: ('All results', 'Every result with its product, collection date, status and who did what. Click a row to open it.', runs_list.render),
    RUN: ('Result details', 'Everything about one result: numbers, who did what and when, and every file.', run_detail.render),
    NEW: ('Upload ICICI file', 'Upload the ICICI file(s), check what will go to AllCloud and what is held back, then send for approval.', new_run.render),
    APPROVALS: ('Approvals', 'Check the full File 1, then approve, send back or reject. The person who sent a result cannot decide on it.', approvals.render),
    MASTER: ('LAN master', "Turns ICICI's Reference ID (Unique_Registration_Number) into Mantra's LAN. "
                           "Upload a master sheet (LAN ID + Reference ID), or the month's EMI DUE file.", master.render),
}


ACTIONS = {MASTER: master.top_action, NEW: new_run.top_action, RUNS: runs_list.top_action}   # a page-level button drawn at the top right, beside the title


def render(page, user, role, go):
    pid = ALIAS.get(page, page)
    title, sub, draw = SCREENS[pid]
    if pid in ACTIONS:
        left, right = st.columns([3, 2], vertical_alignment='center')
        with left:
            ui.header('ICICI NACH upload', title, sub)
        with right:
            ACTIONS[pid](user, role)
    else:
        ui.header('ICICI NACH upload', title, sub)
    show_flash()
    draw(user, role, go)
