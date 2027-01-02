"""The WhatsApp side: our own WhatsApp Web bot (Playwright, read only) and the chat-export ZIP backup.

  link      Admin links the company number once: the page shows WhatsApp's QR code, Admin scans it on the phone
            (WhatsApp > Linked devices > Link a device). The login is kept in rules.session_dir().
  download  when someone clicks "Download WhatsApp payments": open the collection group(s), wait until the phone has
            copied the history, read the messages and screenshots of the chosen dates, OCR each new screenshot.
  health    a quick daily check that the number is still linked (Admins are emailed when it is not).
  import_zip  backup: the group's "Export chat (with media)" ZIP uploaded by hand.

The bot never types, sends or reacts, and never runs on its own schedule. One task runs at a time (one browser
profile). Tasks run in a background thread; screens read state() to show progress and the QR code.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
import re
import shutil
import threading
import time
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

from .. import db
from . import images, ocr
from .rules import UpiError, session_dir, wa_groups
from .store import init, next_id

IST = ZoneInfo('Asia/Kolkata')
CHAT_LIST = '[aria-label="Chat list"], #pane-side'
SEARCH = ('input[aria-label="Search or start a new chat"], '
          'div[contenteditable="true"][aria-label="Search or start a new chat"]')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/141.0.0.0 Safari/537.36')
LINK_SECONDS, SYNC_MINUTES = 180, 15
with open(os.path.join(os.path.dirname(__file__), 'wa_collect.js'), encoding='utf-8') as _f:
    _JS = '\n'.join(ln for ln in _f.read().splitlines() if not ln.lstrip().startswith('//'))

_busy = threading.Lock()
STATE = {'job': '', 'kind': '', 'status': 'idle', 'text': '', 'qr': None, 'result': None, 'by': '', 'at': 0.0}


def state() -> dict:
    return dict(STATE)


def busy() -> bool:
    return _busy.locked()


def last_job(kind: str) -> dict | None:
    """The newest finished WhatsApp task of one kind, with its result in words (for the screens)."""
    init()
    r = db.one("SELECT * FROM upi.wa_jobs WHERE kind=? AND status<>'running' ORDER BY at DESC, id DESC LIMIT 1", (kind,))
    if not r:
        return None
    text = r.get('detail') or ''
    if r['status'] == 'done' and kind == 'download':
        try:
            got = ast.literal_eval(text)
            saved = db.one('SELECT COUNT(*) AS n FROM upi.wa_images')['n']
            text = (f"{got.get('messages', 0)} messages read, {got.get('new_screenshots', 0)} new screenshots "
                    f"({saved} screenshots saved in all)")
        except (ValueError, SyntaxError):
            pass
    elif r['status'] == 'failed':
        text = 'Failed: ' + (text if not text.split(':')[0].endswith('Error') else 'WhatsApp could not be opened. Try again.')
    return {**r, 'text': text}


def linked_info() -> dict:
    return {'number': db.get_setting('upi_wa_number', ''), 'linked_at': db.get_setting('upi_wa_linked_at', ''),
            'linked_by': db.get_setting('upi_wa_linked_by', ''), 'health': db.get_setting('upi_wa_health', ''),
            'health_at': db.get_setting('upi_wa_health_at', ''), 'groups': wa_groups()}


# ---------------------------------------------------------------- running a task in the background
def _say(text: str) -> None:
    STATE['text'] = text


def _start(kind: str, user: str, target, *args) -> str:
    init()
    if not _busy.acquire(blocking=False):
        raise UpiError('WhatsApp is busy with another task. Wait until it finishes, then try again.')
    jid = next_id('WA', 'upi.wa_jobs')
    STATE.update(job=jid, kind=kind, status='running', text='Opening WhatsApp…', qr=None, result=None, by=user, at=time.time())
    db.execute('INSERT INTO upi.wa_jobs(id, kind, by_user, at, status, detail) VALUES(?,?,?,?,?,?)',
               (jid, kind, user, db.now(), 'running', ''))

    def run():
        try:
            result = target(*args)
            STATE.update(status='done', result=result, qr=None)
            db.execute('UPDATE upi.wa_jobs SET status=?, detail=?, finished_at=? WHERE id=?', ('done', str(result)[:500], db.now(), jid))
        except UpiError as e:
            STATE.update(status='failed', text=str(e), qr=None)
            db.execute('UPDATE upi.wa_jobs SET status=?, detail=?, finished_at=? WHERE id=?', ('failed', str(e), db.now(), jid))
        except Exception as e:      # never show a stack trace: the activity log keeps the error type
            msg = 'WhatsApp could not be opened on the server. Try again; if it keeps failing, use the ZIP backup and tell DevOps.'
            STATE.update(status='failed', text=msg, qr=None)
            db.execute('UPDATE upi.wa_jobs SET status=?, detail=?, finished_at=? WHERE id=?',
                       ('failed', f'{type(e).__name__}: {str(e)[:300]}', db.now(), jid))
        finally:
            _busy.release()
    threading.Thread(target=run, daemon=True, name=f'whatsapp-{kind}').start()
    return jid


def _browser(p):
    os.makedirs(session_dir(), exist_ok=True)
    return p.chromium.launch_persistent_context(
        session_dir(), headless=os.environ.get('WA_HEADLESS', '1') != '0', user_agent=UA, locale='en-IN',
        timezone_id='Asia/Kolkata', viewport={'width': 1280, 'height': 900},
        args=['--disable-blink-features=AutomationControlled'])


def _open(p, wait_s: int):
    ctx = _browser(p)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto('https://web.whatsapp.com/', wait_until='domcontentloaded', timeout=60000)
    try:
        page.wait_for_selector(CHAT_LIST, timeout=wait_s * 1000)
        return ctx, page, True
    except Exception:
        return ctx, page, False


# ---------------------------------------------------------------- link (QR)
def start_link(user: str) -> str:
    return _start('link', user, _link, user)


def _link(user: str) -> str:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx, page, ok = _open(p, 15)
        if ok:                         # this server already has a working login: nothing to scan
            ctx.close()
            _found_linked(user)
            return ('WhatsApp is already linked, so no QR code is needed. To link a different number, '
                    'click Unlink first, then Link WhatsApp.')
        try:
            end = time.time() + LINK_SECONDS
            while not ok and time.time() < end:
                qr = page.locator('div[data-ref] canvas, canvas[aria-label*="Scan"], canvas[aria-label*="scan"]').first
                if qr.count():
                    STATE['qr'] = qr.screenshot()
                    _say('Scan this QR code on the company phone: WhatsApp → Linked devices → Link a device.')
                time.sleep(2)
                ok = page.locator(CHAT_LIST).count() > 0
            if not ok:
                raise UpiError('The QR code was not scanned within 3 minutes. Click "Link WhatsApp" to get a new code.')
            _say('Linked. WhatsApp is copying the chat history from the phone (first time only)…')
            _wait_sync(page)
        finally:
            ctx.close()
    db.set_setting('upi_wa_linked_at', db.now(), user)
    db.set_setting('upi_wa_linked_by', user, user)
    db.set_setting('upi_wa_health', 'ok', user)
    db.set_setting('upi_wa_health_at', db.now(), user)
    db.audit(user, '', 'WhatsApp linked', db.get_setting('upi_wa_number', ''))
    return 'WhatsApp is linked.'


def _found_linked(user: str) -> None:
    """The saved login works. If the portal has no record of the link (e.g. a new, empty database), record it now."""
    if not db.get_setting('upi_wa_linked_at', ''):
        db.set_setting('upi_wa_linked_at', db.now(), user)
        db.set_setting('upi_wa_linked_by', user, user)
    db.set_setting('upi_wa_health', 'ok', user)
    db.set_setting('upi_wa_health_at', db.now(), user)


def unlink(user: str) -> str:
    """Forget the login on the server. The phone still lists the device until it is removed there."""
    if busy():
        raise UpiError('WhatsApp is busy with another task. Try again in a minute.')
    shutil.rmtree(session_dir(), ignore_errors=True)
    if os.path.isdir(os.path.join(session_dir(), 'Default')):     # a file was still in use: the old login is still there
        raise UpiError('The old WhatsApp login could not be removed (a file is still in use). Wait a minute and try again.')
    for k in ('upi_wa_linked_at', 'upi_wa_linked_by', 'upi_wa_health'):
        db.set_setting(k, '', user)
    db.audit(user, '', 'WhatsApp unlinked on the server', '')
    return 'The portal is unlinked. Also remove it on the phone: WhatsApp → Linked devices → tap the device → Log out.'


# ---------------------------------------------------------------- health check
def start_health(user: str = 'system') -> str:
    return _start('health', user, _health, user)


def _health(user: str) -> str:
    from playwright.sync_api import sync_playwright
    if not os.path.isdir(session_dir()):
        ok = False
    else:
        with sync_playwright() as p:
            ctx, _page, ok = _open(p, 60)
            ctx.close()
    was = db.get_setting('upi_wa_health', '')
    if ok:
        _found_linked(user)
    else:
        db.set_setting('upi_wa_health', 'unlinked', user)
        db.set_setting('upi_wa_health_at', db.now(), user)
    if not ok and was != 'unlinked':
        from . import notify
        notify.safely(notify.whatsapp_unlinked, user)
    return 'WhatsApp is linked and working.' if ok else 'WhatsApp is not linked. An Admin must link it again.'


# ---------------------------------------------------------------- download
def _ms(day: str, end: bool = False) -> int:
    d = datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=IST)
    if end:
        d = d.replace(hour=23, minute=59, second=59)
    return int(d.timestamp() * 1000)


def start_download(day_from: str, day_to: str, user: str) -> str:
    groups = wa_groups()
    if not groups:
        raise UpiError('No WhatsApp group is set. An Admin must enter the collection group name (UPI reconciliation → WhatsApp link).')
    if day_from > day_to:
        raise UpiError('The start date is after the end date.')
    return _start('download', user, _download, groups, day_from, day_to, user)


_FIND_CHAT = """async ([name, scroll]) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const pane = document.querySelector('#pane-side');
  const find = () => [...document.querySelectorAll('#pane-side span[title], [aria-label="Chat list"] span[title], [aria-label="Search results."] span[title]')]
    .find(s => (s.getAttribute('title') || '').trim() === name);
  let span = find();
  if (!span && scroll && pane) {                       // walk down the chat list until the group shows
    pane.scrollTop = 0; await sleep(600);
    for (let i = 0; i < 120 && !(span = find()); i++) {
      if (pane.scrollTop + pane.clientHeight >= pane.scrollHeight - 2) break;
      pane.scrollTop += pane.clientHeight * 0.7; await sleep(450);
    }
  }
  if (!span) return false;
  span.scrollIntoView({block: 'center'}); await sleep(400);
  for (const t of ['mousedown', 'mouseup', 'click'])
    span.dispatchEvent(new MouseEvent(t, {bubbles: true, cancelable: true, view: window}));
  return true;
}"""
_IS_OPEN = "name => (document.querySelector('#main header')?.innerText || '').trim().startsWith(name)"


def _close_popups(page) -> None:
    """After linking, WhatsApp may show a pop-up (notifications, what's new) over the page: close it."""
    for _ in range(2):
        page.keyboard.press('Escape')
        time.sleep(0.4)
    for label in ('OK', 'Continue', 'Not now', 'Close', 'Got it'):
        b = page.locator(f'[role="dialog"] button:has-text("{label}")').first
        if b.count():
            try:
                b.click(timeout=3000)
                time.sleep(0.5)
            except Exception:
                pass


def _opened(page, name: str, seconds: int) -> bool:
    try:
        page.wait_for_function(_IS_OPEN, arg=name, timeout=seconds * 1000)
        return True
    except Exception:
        return False


def _real_click(page, name: str) -> None:
    try:
        page.locator(f'#pane-side span[title="{name}"], [aria-label="Chat list"] span[title="{name}"]').first.click(
            timeout=5000, force=True)
    except Exception:
        pass


def _open_group(page, name: str) -> str:
    """Open the group. Three ways, each checked by the group's name appearing in the chat header:
    1. find it in the chat list (scrolling down if needed) and click it; 2. a real mouse click on it;
    3. type the name into the search box key by key and click the result. Returns the way that worked."""
    _close_popups(page)
    if page.evaluate(_FIND_CHAT, [name, True]) and _opened(page, name, 8):
        return 'chat list'
    _real_click(page, name)
    if _opened(page, name, 6):
        return 'mouse click'
    page.evaluate("""() => { const i = document.querySelector('input[aria-label="Search or start a new chat"],'
                  + ' div[contenteditable="true"][aria-label="Search or start a new chat"]'); if (i) { i.focus(); i.click(); } }""")
    time.sleep(0.5)
    page.keyboard.press('Control+A')
    page.keyboard.type(name, delay=60)
    time.sleep(3)
    if page.evaluate(_FIND_CHAT, [name, False]) and _opened(page, name, 8):
        return 'search'
    _real_click(page, name)
    if _opened(page, name, 8):
        return 'search + click'
    raise UpiError(f'The group "{name}" could not be opened. Check the group name in WhatsApp link (exactly as in WhatsApp), '
                   'and that the linked number is still in the group.')


def _debug_picture(page) -> str:
    """A picture of what the hidden browser showed when a download failed (for support; kept on the server only)."""
    try:
        path = os.path.join(session_dir(), '..', 'whatsapp_last_error.png')
        page.screenshot(path=path)
        return os.path.abspath(path)
    except Exception:
        return ''


def _wait_sync(page) -> None:
    """A newly linked device first copies the chat history from the phone: wait until that is finished."""
    end, clear = time.time() + SYNC_MINUTES * 60, 0
    time.sleep(8)
    while time.time() < end:
        syncing = page.evaluate("() => /Syncing older messages|Syncing chats/i.test(document.body.textContent)")
        clear = 0 if syncing else clear + 1
        if clear >= 3:
            return
        if syncing:
            _say('WhatsApp is copying the chat history from the phone (keep the phone online)…')
        time.sleep(15 if syncing else 5)


def _download(groups: list, day_from: str, day_to: str, user: str) -> dict:
    from playwright.sync_api import sync_playwright
    total = {'messages': 0, 'new_screenshots': 0, 'groups': len(groups)}
    with sync_playwright() as p:
        ctx, page, ok = _open(p, 45)
        try:
            if not ok:
                db.set_setting('upi_wa_health', 'unlinked', user)
                raise UpiError('The WhatsApp number is not linked any more. An Admin must link it again '
                               '(UPI reconciliation → WhatsApp link). Meanwhile, use the ZIP backup.')
            for g in groups:
                _say(f'Opening the group "{g}"…')
                try:
                    _wait_sync(page)               # a newly linked device first copies the history
                    how = _open_group(page, g)
                    _say(f'Group "{g}" opened ({how}). Checking the history is complete…')
                    _wait_sync(page)               # the group's own "Syncing older messages" shows once it is open
                    page.wait_for_selector('#main div[role="row"]', timeout=30000)
                except UpiError:
                    _debug_picture(page)
                    raise
                except Exception as e:
                    pic = _debug_picture(page)
                    raise RuntimeError(f'{type(e).__name__} while opening "{g}". Screen saved: {pic}') from e
                _say(f'Reading "{g}" from {day_from} to {day_to}…')
                msgs = page.evaluate(_JS, {'fromMs': _ms(day_from), 'toMs': _ms(day_to, end=True), 'withImages': True})
                for m in msgs:
                    m['ts'] = datetime.fromtimestamp(m['ts'] / 1000, IST).strftime('%Y-%m-%d %H:%M')
                got = save_messages(msgs, g, user, 'WhatsApp Web')
                total['messages'] += got['messages']
                total['new_screenshots'] += got['new_screenshots']
        finally:
            ctx.close()
    db.set_setting('upi_wa_health', 'ok', user)
    db.set_setting('upi_wa_health_at', db.now(), user)
    db.audit(user, '', 'WhatsApp payments downloaded',
             f"{day_from} to {day_to} · {', '.join(groups)} · {total['messages']} messages · {total['new_screenshots']} new screenshots")
    return total


# ---------------------------------------------------------------- saving (bot and ZIP)
def save_messages(msgs: list, grp: str, user: str, source: str) -> dict:
    """Store messages and their screenshots; OCR each screenshot once. Messages already saved are skipped."""
    init()
    have = {r['msg_id'] for r in db.rows('SELECT msg_id FROM upi.wa_messages WHERE grp=?', (grp,))}
    new_imgs = 0
    for i, m in enumerate(sorted(msgs, key=lambda x: x['ts'])):
        mid = m['id']
        if mid not in have:
            db.execute('INSERT OR IGNORE INTO upi.wa_messages(msg_id, grp, ts, sender, from_me, text, n_images, source, '
                       'fetched_by, fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (mid, grp, m['ts'], m.get('sender') or '', 1 if m.get('fromMe') else 0, m.get('text') or '',
                        len(m.get('images') or []), source, user, db.now()))
        for k, im in enumerate(m.get('images') or [], 1):
            data = im.get('bytes') or base64.b64decode((im.get('data') or '').partition(',')[2] or '')
            if not data:
                continue
            img_id = f'{mid}_{k}'
            if db.one('SELECT 1 AS x FROM upi.wa_images WHERE img_id=?', (img_id,)):
                continue
            _say(f'Reading screenshot {i + 1} of {len(msgs)}…')
            result = ocr.read(data, int(m['ts'][:4]))
            blob, enc = images.pack(data)
            db.execute('INSERT OR IGNORE INTO upi.wa_images(img_id, msg_id, grp, ts, sender, caption, sha256, data, enc, ocr, '
                       'fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (img_id, mid, grp, m['ts'], m.get('sender') or '', m.get('text') or '', images.sha256(data), blob, enc,
                        json.dumps(result), db.now()))
            new_imgs += 1
    return {'messages': len(msgs), 'new_screenshots': new_imgs}


# ---------------------------------------------------------------- ZIP backup
LINE_ANDROID = re.compile(r'^(\d{1,2}/\d{1,2}/\d{2,4}), (\d{1,2}:\d{2}(?:\s?[apAP]\.?[mM]\.?)?) - ([^:]+): (.*)$')
LINE_IOS = re.compile(r'^\[(\d{1,2}/\d{1,2}/\d{2,4}), (\d{1,2}:\d{2})(?::\d{2})?(\s?[APap][Mm])?\] ([^:]+): (.*)$')
ATTACH = re.compile(r'<attached: ([^>]+)>|^(\S+\.(?:jpe?g|png|webp)) \(file attached\)', re.I)


def _when(day: str, hm: str) -> str:
    d, mo, y = (int(x) for x in day.split('/'))
    y += 2000 if y < 100 else 0
    t = re.sub(r'[.\s]', '', hm.lower())
    h, mi = int(t.split(':')[0]), int(t.split(':')[1][:2])
    if t.endswith(('am', 'pm')):
        h = h % 12 + (12 if t.endswith('pm') else 0)
    return f'{y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}'


def parse_export(zip_path: str) -> list:
    """WhatsApp 'Export chat (with media)' ZIP -> messages like the bot's: [{id, ts, sender, text, images}]."""
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise UpiError('This is not a ZIP file. In WhatsApp: open the group → ⋮ → More → Export chat → Include media.') from e
    txt = next((n for n in z.namelist() if n.lower().endswith('.txt')), None)
    if not txt:
        raise UpiError('No chat text was found in the ZIP. Export the chat again with "Include media".')
    names = {os.path.basename(n): n for n in z.namelist()}
    msgs = []
    for raw in z.read(txt).decode('utf-8-sig', errors='replace').splitlines():
        line = raw.replace('\u200e', '').strip()
        a, b = LINE_ANDROID.match(line), LINE_IOS.match(line)
        if a or b:
            if a:
                day, hm, who, text = a.groups()
            else:
                day, hm, ampm, who, text = b.groups()
                hm += ampm or ''
            msgs.append({'ts': _when(day, hm), 'sender': who.strip(), 'text': text, 'images': [], 'fromMe': False, 'line': len(msgs)})
        elif msgs:
            msgs[-1]['text'] += '\n' + line
    for m in msgs:
        keep = []
        for ln in m['text'].splitlines():
            at = ATTACH.search(ln)
            fn = at and (at.group(1) or at.group(2))
            if fn and fn in names:
                m['images'].append({'bytes': z.read(names[fn])})
            elif not (fn or ln.strip() in ('<Media omitted>', 'image omitted')):
                keep.append(ln)
        m['text'] = '\n'.join(keep).strip()
        key = f"{m['ts']}|{m['sender']}|{m['text']}|" + '|'.join(hashlib.sha256(i['bytes']).hexdigest() for i in m['images'])
        m['id'] = 'zip_' + hashlib.sha256((key if m['images'] or m['text'] else f"{key}|{m['line']}").encode()).hexdigest()[:20]
    return msgs


def import_zip(zip_path: str, grp: str, user: str) -> dict:
    grp = (grp or '').strip() or (wa_groups() or ['WhatsApp export'])[0]
    msgs = parse_export(zip_path)
    got = save_messages(msgs, grp, user, 'ZIP export')
    db.audit(user, '', 'WhatsApp chat ZIP uploaded', f"{grp} · {got['messages']} messages · {got['new_screenshots']} new screenshots")
    return got


# ---------------------------------------------------------------- reading back
def messages(day_from: str, day_to: str) -> list:
    """Messages of all groups in the period (time order), for LAN pairing."""
    init()
    return db.rows('SELECT msg_id, grp, ts, sender, text, n_images FROM upi.wa_messages WHERE ts >= ? AND ts <= ? ORDER BY grp, ts',
                   (day_from, day_to + ' 23:59'))


def screenshots(day_from: str, day_to: str) -> list:
    init()
    out = []
    for r in db.rows('SELECT img_id, msg_id, grp, ts, sender, caption, sha256, ocr, deleted_at FROM upi.wa_images '
                     'WHERE ts >= ? AND ts <= ? ORDER BY ts', (day_from, day_to + ' 23:59')):
        r['ocr'] = json.loads(r['ocr'] or '{}')
        out.append(r)
    return out
