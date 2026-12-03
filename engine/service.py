"""Session workflow: create -> upload reports -> WhatsApp download -> Start Matching (lock) -> outputs -> validate -> close."""
import json, os, shutil, traceback
from datetime import datetime
from . import db, sources, whatsapp, lan, ocr, matcher, outputs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cfg():
    return json.load(open(os.path.join(ROOT, 'config.json')))


class WorkflowError(Exception):
    pass


def new_session(user):
    db.init()
    today = datetime.now().strftime('%Y%m%d')
    n = len(db.rows("SELECT id FROM sessions WHERE id LIKE ?", (f'RS-{today}-%',))) + 1
    sid = f'RS-{today}-{n:03d}'
    db.execute('INSERT INTO sessions(id,created_at,created_by,status) VALUES(?,?,?,?)', (sid, db.now(), user, 'OPEN'))
    db.session_dir(sid)
    db.audit(user, sid, 'Session created')
    return sid


def get(sid):
    return db.one('SELECT * FROM sessions WHERE id=?', (sid,))


def _require_open(sid):
    s = get(sid)
    if not s:
        raise WorkflowError('Session not found.')
    if s['status'] != 'OPEN':
        raise WorkflowError(f'Session {sid} is {s["status"]}. Inputs can only change while the session is OPEN.')
    return s


def upload_bank(sid, src_path, original_name, user):
    _require_open(sid)
    dst = os.path.join(db.session_dir(sid), 'inputs', 'bank_' + os.path.basename(original_name))
    shutil.copy(src_path, dst)
    rows, problems, period = sources.read_bank(dst, cfg())
    db.execute('DELETE FROM bank_rows WHERE session_id=?', (sid,))
    db.executemany('INSERT INTO bank_rows VALUES(?,?,?,?,?,?,?,?,?,?)',
                   [(sid, r['row_no'], r['value_date'], r['txn_date'], r['remarks'], r['debit'], r['credit'], r['classification'], r['utr'], r['mode']) for r in rows])
    db.execute('UPDATE sessions SET bank_file=?, bank_by=?, bank_at=?, bank_period=? WHERE id=?', (original_name, user, db.now(), period, sid))
    db.audit(user, sid, 'Bank statement uploaded', f'{original_name}: {len(rows)} rows')
    return rows, problems


def upload_allcloud(sid, src_path, original_name, user):
    _require_open(sid)
    dst = os.path.join(db.session_dir(sid), 'inputs', 'allcloud_' + os.path.basename(original_name))
    shutil.copy(src_path, dst)
    rows, problems = sources.read_allcloud(dst, cfg())
    db.execute('DELETE FROM ac_rows WHERE session_id=?', (sid,))
    db.executemany('INSERT INTO ac_rows VALUES(?,?,?,?,?,?,?,?)',
                   [(sid, r['row_no'], r['lan'], r['date'], r['amount'], r['utr'], r['mode'], json.dumps(r['raw'])) for r in rows])
    db.execute('UPDATE sessions SET ac_file=?, ac_by=?, ac_at=? WHERE id=?', (original_name, user, db.now(), sid))
    db.audit(user, sid, 'AllCloud report uploaded', f'{original_name}: {len(rows)} rows')
    return rows, problems


def download_whatsapp(sid, source, start, end, user, progress=None):
    """Runs the WhatsApp source, LAN pairing, duplicate flags and OCR. Records are stored but not matched yet."""
    _require_open(sid)
    c = cfg()
    d = db.session_dir(sid)
    img_dir = os.path.join(d, 'images')
    for f in os.listdir(img_dir):
        os.remove(os.path.join(img_dir, f))
    msgs, images, errors = source.fetch(start, end, img_dir)
    for i, im in enumerate(images, 1):
        im['img_id'] = f'IMG-{i:04d}'
    lan.pair_lans(msgs, images, c)
    # duplicates: same image bytes within this session, or already processed in an earlier session
    seen = {}
    for im in images:
        im['dup_flag'], im['dup_of'] = '', ''
        if im.get('sha256'):
            if im['sha256'] in seen:
                first = seen[im['sha256']]
                im['dup_flag'], im['dup_of'] = f'Duplicate in this session: same image as {first["img_id"]} ({first["msg_ref"]})', first['img_id']
            else:
                seen[im['sha256']] = im
            prev = db.one('SELECT session_id FROM processed_refs WHERE key IN (?,?) AND session_id<>?', (im['sha256'], im['msg_ref'], sid))
            if prev and not im['dup_flag']:
                im['dup_flag'] = f'Previously processed in session {prev["session_id"]}'
    # OCR
    for i, im in enumerate(images, 1):
        if progress: progress(i / max(len(images), 1), f'Reading screenshot {i} of {len(images)}')
        if im.get('path'):
            try:
                txt = ocr.ocr_image(im['path'])
                im.update(ocr_text=txt, **ocr.parse(txt, c))
            except Exception as e:
                im.update(ocr_text='', ocr_result=f'Unreadable (OCR error: {e})')
        else:
            im.update(ocr_text='', ocr_result='No image')
    db.execute('DELETE FROM wa_messages WHERE session_id=?', (sid,))
    db.execute('DELETE FROM wa_images WHERE session_id=?', (sid,))
    db.executemany('INSERT INTO wa_messages VALUES(?,?,?,?,?,?,?)', [(sid, m['seq'], m['msg_ref'], m['sender'], str(m['ts']), m['text'], m['attachment']) for m in msgs])
    cols = ['img_id', 'seq', 'msg_ref', 'sender', 'ts', 'filename', 'path', 'sha256', 'caption', 'lan_raw', 'lan_id', 'lan_source_ref', 'pairing',
            'download_error', 'dup_flag', 'dup_of', 'ocr_text', 'utr_raw', 'utr', 'amount_raw', 'amount', 'date_raw', 'pay_date', 'time_raw',
            'status_raw', 'pay_status', 'ocr_result']
    db.executemany(f'INSERT INTO wa_images(session_id,{",".join(cols)}) VALUES(?{",?" * len(cols)})',
                   [(sid, *[str(im.get(k)) if k == 'ts' else im.get(k) for k in cols]) for im in images])
    summary = dict(messages=len(msgs), images=len([i for i in images if i.get('path')]), download_errors=len(errors),
                   duplicates=len([i for i in images if i['dup_flag']]),
                   ocr_complete=len([i for i in images if i.get('ocr_result') == 'Complete']),
                   unreadable=len([i for i in images if (i.get('ocr_result') or '').startswith(('Unreadable', 'Incomplete'))]),
                   missing_lan=len([i for i in images if i.get('path') and not i.get('lan_id')]))
    db.execute('UPDATE sessions SET wa_start=?, wa_end=?, wa_source=?, wa_by=?, wa_at=?, wa_summary=? WHERE id=?',
               (str(start), str(end), source.name, user, db.now(), json.dumps(summary), sid))
    db.audit(user, sid, 'WhatsApp download', summary)
    return summary


def readiness(sid):
    s = get(sid)
    issues = []
    if not s['bank_file']: issues.append('ICICI bank statement not uploaded')
    if not s['ac_file']: issues.append('AllCloud collection report not uploaded')
    if not s['wa_at']: issues.append('WhatsApp payments not downloaded')
    return issues


def start_matching(sid, user, progress=None):
    s = _require_open(sid)
    issues = readiness(sid)
    if issues:
        raise WorkflowError('Cannot start matching: ' + '; '.join(issues))
    db.execute("UPDATE sessions SET status='LOCKED', match_by=?, match_start=? WHERE id=?", (user, db.now(), sid))
    db.audit(user, sid, 'Start Matching - session locked')
    return _process(sid, user, progress)


def restart(sid, user, progress=None):
    s = get(sid)
    if s['status'] not in ('FAILED', 'LOCKED'):
        raise WorkflowError('Only a FAILED (or stuck LOCKED) session can be restarted.')
    r = json.loads(s['restarts'] or '[]'); r.append(dict(at=db.now(), by=user))
    db.execute('UPDATE sessions SET restarts=?, error=NULL WHERE id=?', (json.dumps(r), sid))
    db.audit(user, sid, 'Admin restart using the same locked data')
    return _process(sid, user, progress)


def _process(sid, user, progress=None):
    c = cfg()
    try:
        db.execute("UPDATE sessions SET status='MATCHING' WHERE id=?", (sid,))
        if progress: progress(.1, 'Reading eligible bank credits')
        bank = db.rows('SELECT * FROM bank_rows WHERE session_id=? ORDER BY row_no', (sid,))
        ac = db.rows('SELECT * FROM ac_rows WHERE session_id=? ORDER BY row_no', (sid,))
        imgs = db.rows('SELECT * FROM wa_images WHERE session_id=? ORDER BY seq', (sid,))
        for i in imgs:
            i['ts'] = datetime.fromisoformat(i['ts'])
        hist = {r['utr']: r for r in db.rows('SELECT * FROM upload_history WHERE session_id<>?', (sid,))}
        if progress: progress(.4, 'Matching bank credits with screenshots and AllCloud')
        match_rows, uploads, exceptions = matcher.run(bank, imgs, ac, c, hist, sid)
        if progress: progress(.75, 'Writing the three Excel files')
        s = get(sid)
        out_dir = os.path.join(db.session_dir(sid), 'outputs')
        files = outputs.write_all(out_dir, s, match_rows, uploads, exceptions, c['upload_template'])
        for f in files: db.store_file(f)
        # copy screenshots next to the outputs so the hyperlinks work after download
        # ---- Step 11 validation
        problems = []
        if len(match_rows) != len(bank): problems.append('Not every bank row has a result')
        if any(not m['status'] for m in match_rows): problems.append('Some bank rows have no status')
        linked = {m['img']['img_id'] for m in match_rows if m.get('img')}
        exc_imgs = {e['msg_ref'] for e in exceptions if e['msg_ref']}
        for i in imgs:
            if i['img_id'] not in linked and i['msg_ref'] not in exc_imgs and not i['dup_of']:
                problems.append(f'Screenshot {i["img_id"]} not linked or excepted')
        for i in imgs:
            if i['download_error'] and i['msg_ref'] not in exc_imgs:
                problems.append(f'Download failure {i["msg_ref"]} not in Exception File')
        utrs = [u['utr'] for u in uploads]
        if len(utrs) != len(set(utrs)): problems.append('Duplicate rows in the AllCloud Upload File')
        if problems:
            raise RuntimeError('Validation failed: ' + '; '.join(problems))
        # ---- persist history so later sessions can detect duplicates
        db.executemany('INSERT OR IGNORE INTO upload_history VALUES(?,?,?,?,?)', [(u['utr'], u['lan'], u['amount'], sid, db.now()) for u in uploads])
        keys = [(i['sha256'], sid, db.now()) for i in imgs if i['sha256']] + [(i['msg_ref'], sid, db.now()) for i in imgs]
        db.executemany('INSERT OR IGNORE INTO processed_refs VALUES(?,?,?)', keys)
        from collections import Counter
        summary = dict(bank_rows=len(match_rows), statuses=dict(Counter(m['status'] for m in match_rows)), uploads=len(uploads),
                       exceptions=len(exceptions), exception_types=dict(Counter(e['type'] for e in exceptions)),
                       files=[os.path.basename(f) for f in files])
        db.execute("UPDATE sessions SET status='CLOSED', match_end=?, summary=? WHERE id=?", (db.now(), json.dumps(summary), sid))
        db.audit(user, sid, 'Matching complete - session closed', summary)
        if progress: progress(1.0, 'Done - session closed')
        return summary
    except Exception as e:
        db.execute("UPDATE sessions SET status='FAILED', error=? WHERE id=?", (f'{e}\n{traceback.format_exc()}', sid))
        db.audit(user, sid, 'Matching failed', str(e))
        raise


def output_files(sid):
    d = os.path.join(db.session_dir(sid), 'outputs')
    s = get(sid) or {}
    for name in (json.loads(s.get('summary') or '{}').get('files') or []):
        db.fetch_file(os.path.join(d, name))   # restore from the database after a cloud restart
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.xlsx'))


def bundle(sid):
    """ZIP of the three files plus the screenshots, so the screenshot links in Excel work."""
    import zipfile
    d = db.session_dir(sid)
    zp = os.path.join(d, f'{sid}_outputs.zip')
    with zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in output_files(sid):
            z.write(f, os.path.basename(f))
        for f in os.listdir(os.path.join(d, 'images')):
            z.write(os.path.join(d, 'images', f), 'images/' + f)
    return zp
