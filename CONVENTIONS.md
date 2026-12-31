# Code conventions – Mantra Collection Portal

Read this before changing anything. Every change follows the closest existing implementation; when in doubt, copy
the pattern of the neighbouring file rather than inventing a new one.

## 1. Layers (who does what)

| Layer | Where | Does | Never does |
|---|---|---|---|
| Start-up and routing | `app.py` | Loads secrets, runs the sign-in gate, draws the menu and Home, sends each page to its screen | Business rules, SQL for features, forms with logic |
| Screens (UI) | `screens/` – `auth.py`, `navigation.py`, `admin.py`, `nach/*.py`, `upi/*.py` | Draw the page, read the form, call **one** engine function, show its message or error | Checks, SQL, sending emails, writing the log |
| Services (rules) | `engine/` – `members.py`, `access.py`, `nach/runs.py`, `nach/master.py`, `nach/archive.py`, `nach/lookup.py`, `upi/runs.py`, `upi/whatsapp.py`, `upi/agents.py` | Business rules, validation, writing the activity log, triggering notices | Streamlit calls (`st.*`) |
| Notices | `engine/mail.py` (sending, switches), `engine/nach/notify.py` (NACH emails), `engine/upi/notify.py` (UPI emails), `engine/members.py` (account emails) | Build and send emails; never stop the step that caused them | Change data |
| Data access | `engine/db.py` (`one`, `rows`, `execute`, `conn`, settings, users, sign-in keys), `engine/nach/store.py` (NACH tables), `engine/upi/store.py` (UPI tables, schema `upi`) | All SQL, always with `?` placeholders | Business decisions |
| Constants | `engine/nach/rules.py` (statuses, codes, columns, `STATUS_TEXT`), `engine/upi/rules.py` (credit kinds, results, LAN pairing points, AllCloud layout), `engine/access.py` (`CATALOG`, `PAGES`), `engine/mail.py` (`NOTICES`) | One definition of each name, label and number | — |
| Shared UI pieces | `ui.py` (header, cards, banner, pill, timeline, brand CSS), `screens/nach/common.py` (who/when/inr, download with logging, searchable table, summary cards, empty File 1 box) | Reused by every screen | Feature-specific logic |

## 2. Validation and errors

* Every check lives in the engine, so no screen (or future API) can skip it. Examples: `members.check_new`,
  `members.check_password`, `db.password_problem`, `db.valid_email`, the checks at the top of `nach.runs.*`.
* A problem the person must fix raises the layer's error with plain words for the screen:
  `members.MemberError`, `access.RoleError`, `nach.NachError` (and `nach.AlreadyDone` with the earlier run's ID), `upi.UpiError`.
* Screens catch only those errors and show `str(e)`. Never show a Python error, SQL or a stack trace to a user.
* Engine functions that change something return the message to show (e.g. `members.set_email(...) -> str`).
  In `screens/admin.py`, forms call them through `_act(lambda: ...)`.

## 3. Security (never weaken)

* Every page and action is a permission in `engine/access.py` (`CATALOG`, `PAGES`). Screens ask
  `access.can(role, 'perm')` / `can_open`; the engine re-checks rules that must hold whatever is ticked
  (maker ≠ checker, only the maker marks uploaded, the last active Admin stays).
* SQL only with `?` placeholders through `db.*`; never build SQL from user text.
* Secrets only in hosting secrets / environment variables (`DATABASE_URL`, `FIRST_ADMIN_*`, `BREVO_API_KEY`, `MAIL_FROM`,
  `SCREENSHOT_KEY`). The WhatsApp login folder (`WA_SESSION_DIR`) is a secret too: never copied, committed or logged.
  Never in code, the README, tests, logs, emails or chat. Passwords, codes and invite tokens are stored only as hashes.
* Messages never reveal whether an email ID has an account (forgot password, invites).
* Real customer data is never committed; tests use made-up rows (`tests/conftest.py`).

## 4. Adding things (the one place for each)

* **A screen:** a file under `screens/` (NACH: `screens/nach/`, registered in `screens/nach/__init__.py` `SCREENS`),
  the page in `screens/navigation.py` `GROUPS`, its permission in `access.PAGES`, and a line in `access.CATALOG`.
* **A permission:** one line in `access.CATALOG` (it appears on Roles & permissions, off for every role until ticked).
* **A notice:** one line in `mail.NOTICES` (its on/off switch appears in Settings) and a function in
  `nach/notify.py` or `members.py` that calls `mail.send(..., kind='...')`. Call it with `notify.safely(...)` or after
  the change is saved, so a failed email never undoes or blocks the step.
* **A setting:** `db.get_setting(key, default)` / `db.set_setting(key, value, user)`; shown on Admin → Settings.
* **A table or column:** in `engine/db.py` `SCHEMA` (shared), `engine/nach/store.py` (NACH) or `engine/upi/store.py`
  (UPI, always `upi.<table>`), added so existing
  databases keep working (`CREATE TABLE IF NOT EXISTS`, add-column migrations).

## 5. Style

* Python 3.12, `ruff check app.py ui.py screens engine tests`
  must pass (rules in `pyproject.toml`).
* Plain English in the UI and in messages: short sentences, the action to take, no jargon. Dates `DD-MM-YYYY`, money `₹ 1,23,456`.
* A docstring at the top of each file saying what it holds; short comments only where the reason is not obvious.
* Keep Streamlit state minimal: widget keys are unique per item (`'ap_ok_' + rid`); never set a widget's
  `st.session_state` value after the widget is drawn in the same run (use a "next" key read before drawing).
* No duplicate helpers, queries or API calls: search for an existing one first (`grep -rn`).
* Spacing (the Mantra design system; all of it lives in `ui.py`, never inline on a page):
  4px tight pair (label above a title) · 8px parts of one item (field label and box) · 16px items in one group
  (fields of a form, cards in a row) · 24px between groups (header to first box, box to box) · 40px page edge,
  the same on all four sides. A gap inside a group is always smaller than the gap between groups. Each group is
  one white box (`st.container(border=True)`) with 24px padding on all sides; do not put a box inside a box.
* Page patterns (all helpers in `ui.py`): the page's main action is a primary button at the top right; an upload or a
  form for one action opens in a pop-up (`st.dialog`); a destructive action asks for a reason, then confirms.
  Explanations go behind an (i) (`ui.info`, the page subtitle); guidance needed while acting is shown with `ui.hint`.
  Lists that open an item use `ui.clickable_table` (click anywhere on a row; a chevron is the cue). Filters and search
  sit directly above their table, not in a box. Results and errors also show as a note at the top right (`ui.Working`,
  `ui.toast_next`). Icons: Material Symbols, thin weight, one size.

## 6. Before every push (review checklist)

1. Tests: `python3 -m pytest -q` (SQLite) and with `TEST_DATABASE_URL=postgresql://...` (PostgreSQL). Add tests
   for new rules in `tests/`.
2. Lint as above.
3. Open every changed page for every role (AppTest) and click through the changed flow.
4. Read the final diff: no unrelated files, no leftover code, no duplicated logic, no secrets, no weakened checks.
5. After pushing to `main`, **reboot the Streamlit Cloud app** (Manage app → ⋮ → Reboot): Streamlit Cloud can keep
   old copies of changed engine files in memory, which breaks the page until a reboot.

## 7. UPI reconciliation

UPI lives in `engine/upi/` and `screens/upi/` and never imports NACH code except the shared Excel helpers
(`engine/nach/excel.py`: `sheet_rows`, `style`) and screen helpers (`screens/nach/common.py`: names, dates, money).
Its tables are in the schema `upi` (local SQLite: a second file attached as `upi` in `db.conn`). The matching rules are
pure functions in `engine/upi/matching.py` with their points in `engine/upi/rules.py`; change a rule there, add a test in
`tests/test_upi_matching.py`, and re-check accuracy against a statement Ops already worked on (`matching.accuracy`):
"wrong" must stay 0. The WhatsApp bot (`engine/upi/whatsapp.py`, `wa_collect.js`) only reads; it must never type or send.
The first UPI version (sessions, bank_rows… in `public`) was removed; its tables stay so older databases are unchanged.
