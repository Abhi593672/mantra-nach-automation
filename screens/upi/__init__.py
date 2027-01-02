"""UPI Collection Reconciliation screens (the same layout as the NACH screens).

    home          UPI home: what is waiting for you, find a payment, the latest results, WhatsApp status
    runs_list     All UPI results: every result in one table; click a row to open it
    run_detail    One result: numbers, files, who did what and when, the next step
    new_run       New reconciliation: bank statement → Due Reports + LMS → WhatsApp payments → match → fix → send
    approvals     UPI approvals: the Checker approves, sends back or rejects
    agents        Agent list: WhatsApp sender → Collection Executive
    whatsapp_link WhatsApp link: QR, groups, link check (Admin, and any role given 'admin.whatsapp')
    common        small helpers shared by these screens
"""
import streamlit as st

import ui

from . import agents, approvals, home, new_run, run_detail, runs_list, whatsapp_link
from .common import show_flash

HOME, RUNS, RUN, NEW, APPROVALS, AGENTS, WHATSAPP = ('UPI · Home', 'UPI · Runs', 'UPI · Run', 'UPI · New Run', 'UPI · Approvals',
                                                   'UPI · Agents', 'UPI · WhatsApp')
SCREENS = {
    HOME: ('UPI home', 'What is waiting for you, find any payment, and the latest results.', home.render),
    RUNS: ('All UPI results', 'Every result with its credit dates, numbers and status. Click a row to open it.', runs_list.render),
    RUN: ('UPI result details', 'Everything about one result: numbers, files, who did what and when.', run_detail.render),
    NEW: ('New reconciliation', 'Accounts uploads the bank statement. Operations adds the Due Reports and LMS report, downloads the '
                                'WhatsApp payments, matches, fixes the exceptions and sends the result for approval.', new_run.render),
    APPROVALS: ('UPI approvals', 'Check what goes to AllCloud, then approve, send back or reject. The person who sent a result '
                                 'cannot decide on it.', approvals.render),
    AGENTS: ('Agent list', 'Which Collection Executive each WhatsApp sender is.', agents.render),
    WHATSAPP: ('WhatsApp link', 'The company WhatsApp number the portal reads payment screenshots from. The portal only reads the '
                                'collection group, when someone clicks "Download WhatsApp payments". It never sends.',
               lambda user, role, go: whatsapp_link.render(user, role)),
}
ACTIONS = {NEW: new_run.top_action}


def render(page, user, role, go):
    title, sub, draw = SCREENS[page]
    if page in ACTIONS:
        left, right = st.columns([3, 2], vertical_alignment='center')
        with left:
            ui.header('UPI reconciliation', title, sub)
        with right:
            ACTIONS[page](user, role)
    else:
        ui.header('UPI reconciliation', title, sub)
    show_flash()
    draw(user, role, go)
