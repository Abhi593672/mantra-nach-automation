"""ICICI NACH Collection Upload screens.

    home       NACH home: what is waiting, find a transaction, runs by collection date, one run's timeline and files
    new_run    New run: upload one or more ICICI files (SBL / SGL), check them, send for approval or discard
    approvals  Approvals: the Checker sees the full File 1 before approving or sending back
    master     LAN master: the LAN <-> Reference ID list
    common     small helpers shared by the screens (names, dates, money, downloads, messages)
"""
import ui

from . import approvals, home, master, new_run
from .common import show_flash

HOME, NEW, APPROVALS, MASTER = 'NACH · Home', 'NACH · New Run', 'NACH · Approvals', 'NACH · Master Upload'
# screens of the earlier 7-screen layout, opened from a saved sign-in or an old link
ALIAS = {'NACH · Dashboard': HOME, 'NACH · Output Files': HOME, 'NACH · Processing History': HOME,
         'NACH · ICICI File Upload': NEW, 'NACH · Review': NEW}
SCREENS = {
    HOME: ('NACH home', 'What is waiting for you, find any transaction, and every run by collection date with who did what and when.', home.render),
    NEW: ('New run', 'Upload the ICICI file(s), check what will go to AllCloud and what is held back, then send for approval.', new_run.render),
    APPROVALS: ('Approvals', 'Check the full File 1 before approving. The person who sent a run cannot approve it.', approvals.render),
    MASTER: ('LAN master', "Turns ICICI's Reference ID (Unique_Registration_Number) into Mantra's LAN. "
                           "Upload a master sheet (LAN ID + Reference ID), or the month's EMI DUE file.", master.render),
}


def render(page, user, role, go):
    title, sub, draw = SCREENS[ALIAS.get(page, page)]
    ui.header('ICICI NACH upload', title, sub)
    show_flash()
    draw(user, role, go)
