"""The matching rules: bank credit <-> screenshot <-> LAN. Pure functions (no database, no screen), so every rule
is tested on its own.

For each UPI credit of the bank statement:
  1. Already in LMS (its UTR is in the LMS report) or already uploaded by the portal -> nothing to do.
  2. Its screenshot: same UTR (and amount); a screenshot whose UTR is cut off is used only when exactly one credit
     has the same amount, date and time (±15 minutes).
  3. Possible LANs, each with points (rules.SIGNALS): the screenshot's caption, LAN messages of the same agent near
     the screenshot whose customer name is on the screenshot, payer memory, mobile last 4 digits, the agent's own
     loans, amount = EMI. Message order alone never decides.
  4. Ready to upload only when one valid LAN is the clear winner and the screenshot passes the safety checks
     (paid to Mantra, successful, date within ±1 day); otherwise an Exception with the possible LANs ranked.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from rapidfuzz import fuzz, process

from .rules import (
    AUTO_LEAD,
    AUTO_MIN,
    DATE_DAYS,
    LAN_RE,
    MATCHED_KINDS,
    NAME_SCORE,
    NO_SHOT_MIN,
    NOISE_WORDS,
    SIGNALS,
    TIME_MINUTES,
    Shot,
    Status,
)

MEMORY_TIMES = 2           # payer memory counts fully only after this many payments to the same LAN
NEAR_MESSAGES = 15          # LAN messages of the same agent this many messages before / after a screenshot, same day


# ---------------------------------------------------------------- names
def name_tokens(text: str) -> list:
    return [w for w in re.findall(r'[a-z]{3,}', (text or '').lower()) if w not in NOISE_WORDS]


def name_on(name: str, text: str) -> bool:
    """True when every word of the customer name (3+ letters, not 'emi', 'paid'...) is on the screenshot / remark,
    allowing small spelling differences ('Ramesh .' = 'RAMESH', 'Sharma' = 'Sarma')."""
    want = name_tokens(name)
    have = set(re.findall(r'[a-z]{3,}', (text or '').lower()))
    if not want or not have:
        return False
    for w in want:
        if w in have:
            continue
        best = process.extractOne(w, have, scorer=fuzz.ratio)
        if not best or best[1] < NAME_SCORE:
            return False
    return True


def lans_in(text: str) -> list:
    """LANs typed in a message or caption (spaces removed first: agents type 'MCL 1999 0000 000011')."""
    t = re.sub(r'(?<=[A-Z0-9]) (?=[0-9])', '', (text or '').upper())
    return list(dict.fromkeys(m for m in LAN_RE.findall(t)))


def near_typo(lan: str, due: dict) -> list:
    """Due Report LANs one character away from a LAN that is not in it ('Did you mean')."""
    if not lan or lan in due:
        return []
    return sorted(x for x in due if len(x) == len(lan) and sum(a != b for a, b in zip(x, lan, strict=True)) == 1)


# ---------------------------------------------------------------- screenshots
def prepare_shots(shots: list) -> list:
    """Order screenshots by time and mark the ones that cannot be used: sent again, not paid, not to Mantra, unreadable."""
    seen = {}
    out = []
    for s in sorted(shots, key=lambda x: (x.get('ts') or '', x.get('img_id') or '')):
        s = dict(s)
        o = s.get('ocr') or {}
        key = o.get('utr') or s.get('sha256') or ''
        if key and key in seen:
            s['state'], s['dup_of'] = Shot.DUPLICATE, seen[key]
        elif not o.get('success') and (o.get('utr') or o.get('amount')):
            s['state'] = Shot.NOT_PAID
        elif not o.get('payee_ok') and (o.get('utr') or o.get('amount')):
            s['state'] = Shot.WRONG_PAYEE
        elif not o.get('amount') or not (o.get('utr') or o.get('utr_cut') or o.get('time')):
            s['state'] = Shot.UNREADABLE
        else:
            s['state'] = Shot.NO_CREDIT        # until a credit takes it
        if key and key not in seen:
            seen[key] = s.get('img_id')
        out.append(s)
    return out


def shot_lans(shot: dict, messages: list, due: dict) -> dict:
    """Possible LANs for one screenshot from the WhatsApp side: {lan: [points, [reasons]]}."""
    cand = defaultdict(lambda: [0, []])
    text = ((shot.get('ocr') or {}).get('text') or '') + ' ' + (shot.get('caption') or '')

    def add(lan, sig, why):
        if sig not in cand[lan][1]:
            cand[lan][0] += SIGNALS[sig]
            cand[lan][1].append(why)
    for lan in lans_in(shot.get('caption')) + lans_in((shot.get('ocr') or {}).get('lan')):
        add(lan, 'caption', 'LAN typed with the screenshot')
    ids = [m['msg_id'] for m in messages]
    if shot.get('msg_id') in ids:
        i = ids.index(shot['msg_id'])
        day = (shot.get('ts') or '')[:10]
        for m in messages[max(0, i - NEAR_MESSAGES): i + NEAR_MESSAGES + 1]:
            if m['msg_id'] == shot['msg_id'] or m.get('sender') != shot.get('sender') or (m.get('ts') or '')[:10] != day:
                continue
            for lan in lans_in(m.get('text')):
                names = [re.sub(LAN_RE, ' ', m.get('text') or '')] + ([due[lan]['name']] if lan in due else [])
                if any(name_tokens(n) and name_on(n, text) for n in names):
                    add(lan, 'msg_name', 'customer name of the agent\'s LAN message is on the screenshot')
                elif lan not in cand:     # a suggestion only: 0 points, message order never decides
                    cand[lan][1].append('LAN message from the same agent nearby')
    return {k: v for k, v in cand.items()}


# ---------------------------------------------------------------- credits <-> screenshots
def _minutes(d1: str, t1: str, d2: str, t2: str):
    try:
        a = datetime.strptime(f'{d1} {t1}', '%Y-%m-%d %H:%M')
        b = datetime.strptime(f'{d2} {t2}', '%Y-%m-%d %H:%M')
        return abs((a - b).total_seconds()) / 60
    except ValueError:
        return None


def _days(d1: str, d2: str):
    try:
        return abs((datetime.strptime(d1, '%Y-%m-%d') - datetime.strptime(d2, '%Y-%m-%d')).days)
    except ValueError:
        return None


def pair_shots(credits: list, shots: list) -> dict:
    """{credit n: screenshot} by UTR; then screenshots with a cut-off UTR by amount + date + time (± 15 minutes; the same
    day when the statement has no times), only when exactly one credit fits."""
    by_utr = {}
    for s in shots:
        u = (s.get('ocr') or {}).get('utr')
        if u and s['state'] == Shot.NO_CREDIT:
            by_utr.setdefault(u, s)
    out = {}
    for c in credits:
        s = by_utr.get(c.get('utr'))
        if s:
            out[c['n']] = s
    taken = {id(s) for s in out.values()}
    free = [c for c in credits if c['n'] not in out and c['kind'] in MATCHED_KINDS]
    for s in shots:
        o = s.get('ocr') or {}
        if s['state'] != Shot.NO_CREDIT or id(s) in taken or o.get('utr'):
            continue
        def close(c, o=o):
            if c.get('time') and o.get('time'):          # both have a time: within ±15 minutes
                gap = _minutes(c['date'], c['time'], o.get('date') or c['date'], o['time'])
                return gap is not None and gap <= TIME_MINUTES     # 0 minutes apart is a fit too
            return bool(o.get('date')) and o['date'] == c['date']     # statement without times: the same day
        fits = [c for c in free if abs(c['amount'] - (o.get('amount') or -1)) < 0.01 and close(c)]
        if len(fits) == 1:
            out[fits[0]['n']] = s
            free.remove(fits[0])
            taken.add(id(s))
    return out


# ---------------------------------------------------------------- one credit's LAN
def _bank_side(c: dict, cand: dict, due: dict, memory: dict, agent_exec: str) -> None:
    """Add the bank-side signals to the possible LANs (in place)."""
    def add(lan, sig, why):
        if why not in cand.setdefault(lan, [0, []])[1]:
            cand[lan][0] += SIGNALS[sig]
            cand[lan][1].append(why)
    paid = memory.get(c.get('vpa') or '') or {}
    for lan, n in paid.items():
        if n >= MEMORY_TIMES and len(paid) == 1:      # a payer seen often, always for the same loan
            add(lan, 'memory', f'this UPI ID paid only this LAN before ({n} times)')
        else:                                         # seen once, or paying for several loans: a hint only
            cand.setdefault(lan, [0, []])
            cand[lan][0] += 1
            cand[lan][1].append(f'this UPI ID paid this LAN before ({n} time{"s" if n != 1 else ""})')
    last4 = c.get('last4') or ''
    if last4:
        same = [x for x in due.values() if last4 in (x['mobile'][-4:], x['alt_mobile'][-4:])]
        for x in same:
            if x['lan'] in cand or len(same) == 1:
                add(x['lan'], 'mobile', f'payer mobile ends {last4} like the customer\'s')
    if c.get('payer'):
        same = [x for x in due.values() if name_on(x['name'], c['payer'])]
        for x in same:
            if x['lan'] in cand or len(same) == 1:
                add(x['lan'], 'name', 'payer name in the bank remark matches the customer')
    for lan in list(cand):
        x = due.get(lan)
        if not x:
            continue
        if agent_exec and x.get('executive') and agent_exec.lower() == x['executive'].lower():
            add(lan, 'agent', 'loan of the agent who sent the screenshot')
        if any(abs(c['amount'] - v) < 1 for v in (x.get('emi') or 0, x.get('overdue') or 0) if v):
            add(lan, 'emi', 'amount equals the EMI / overdue')


def _decide(cand: dict, due: dict, has_shot: bool) -> tuple:
    """(lan or '', why) when one valid LAN clearly wins, else ('', reason for the exception)."""
    valid = sorted(((v[0], lan) for lan, v in cand.items() if lan in due), reverse=True)
    proven_bad = [x for x, v in cand.items() if x not in due and v[0] > 0]      # a LAN with proof that is not active
    if not valid:
        if proven_bad:
            return '', 'LAN not in the Due Report: ' + ', '.join(proven_bad)
        return '', ('No LAN with proof (LAN messages nearby: ' + ', '.join(cand) + ')') if cand else 'No LAN found'
    top, lan = valid[0]
    second = valid[1][0] if len(valid) > 1 else 0
    need = AUTO_MIN if has_shot else NO_SHOT_MIN
    if top >= need and top - second >= AUTO_LEAD:
        return lan, '; '.join(cand[lan][1])
    bad = [x for x in proven_bad if cand[x][0] >= top]
    if bad:
        return '', 'LAN not in the Due Report: ' + ', '.join(bad)
    if top >= need:
        return '', 'More than one LAN fits: ' + ', '.join(x[1] for x in valid if x[0] >= top - AUTO_LEAD + 1)
    return '', 'Not enough proof for the LAN (best guess ' + lan + ': ' + ('; '.join(cand[lan][1]) or 'no signal') + ')'


def suggestions(cand: dict, due: dict) -> list:
    """Possible LANs best first, with typo suggestions for LANs not in the Due Report: [{lan, points, why, valid}]."""
    out = []
    for lan, (pts, why) in cand.items():
        out.append({'lan': lan, 'points': pts, 'why': '; '.join(why), 'valid': lan in due,
                    'name': due.get(lan, {}).get('name', '')})
        for t in near_typo(lan, due):
            out.append({'lan': t, 'points': pts, 'why': f'did you mean {t}? ({lan} is not in the Due Report)', 'valid': True,
                        'name': due[t]['name']})
    out.sort(key=lambda s: (not s['valid'], -s['points'], s['lan']))
    seen, uniq = set(), []
    for s in out:
        if s['lan'] not in seen:
            seen.add(s['lan'])
            uniq.append(s)
    return uniq[:5]


def match(credits: list, due: dict, lms: list, shots: list, messages: list, memory: dict | None = None,
          uploaded: dict | None = None, agents: dict | None = None, decisions: dict | None = None) -> tuple:
    """All credits of a result -> (rows, screenshots). due: {lan: loan}; lms: LMS entries; shots: screenshots with
    'ocr'; messages: the group's messages (time order); memory: {vpa: {lan: times}}; uploaded: {utr: result id};
    agents: {sender: Collection Executive}; decisions: {credit n: {'lan', 'by'} or {'leave', 'by'}} made by people."""
    memory, uploaded, agents, decisions = memory or {}, uploaded or {}, agents or {}, decisions or {}
    in_lms = {}
    for e in lms:
        if e.get('utr'):
            in_lms.setdefault(e['utr'], e['lan'])
    shots = prepare_shots(shots)
    upi = [c for c in credits if c['kind'] in MATCHED_KINDS]
    open_credits = [c for c in upi if c['utr'] not in in_lms and c['utr'] not in uploaded]
    paired = pair_shots(open_credits, shots)
    used = {id(x) for x in paired.values()}   # credits already done (LMS / uploaded) keep their screenshot too
    done_paired = pair_shots([c for c in upi if c['utr'] in in_lms or c['utr'] in uploaded],
                             [sh for sh in shots if id(sh) not in used])
    rows, seen_utr = [], set()
    for c in credits:
        r = {k: c.get(k, '') for k in ('n', 'bank', 'date', 'time', 'amount', 'remark', 'kind', 'utr', 'vpa', 'payer', 'last4', 'ops_lan')}
        r.update(status='', lan='', product='', customer='', how='', note='', shot='', suggestions=[], decided_by='')
        rows.append(r)
        if c['kind'] not in MATCHED_KINDS:
            r['status'], r['note'] = Status.NOT_UPI, c['kind']
            continue
        if c['utr'] in seen_utr:
            r['status'], r['note'] = Status.LEFT_OUT, 'Same UTR appears earlier in this result (statement uploaded twice?)'
            continue
        seen_utr.add(c['utr'])
        if c['utr'] in in_lms or c['utr'] in uploaded:
            if c['utr'] in in_lms:
                r['status'], r['lan'], r['how'] = Status.IN_LMS, in_lms[c['utr']], 'UTR found in the LMS report'
            else:
                r['status'], r['how'] = Status.UPLOADED, f"Sent to AllCloud in result {uploaded[c['utr']]}"
            s = done_paired.get(c['n'])
            if s:                           # its screenshot belongs to this credit (nothing more to do with it)
                s['state'], s['credit'] = Shot.USED, c['n']
                r['shot'] = s.get('img_id', '')
        else:
            s = paired.get(c['n'])
            cand = {}
            problems = []
            if s:
                s['state'], s['credit'] = Shot.USED, c['n']
                r['shot'] = s.get('img_id', '')
                o = s.get('ocr') or {}
                if o.get('amount') and abs(o['amount'] - c['amount']) >= 0.01:
                    problems.append(f"amount on the screenshot is ₹{o['amount']:,.0f}, the bank credit is ₹{c['amount']:,.0f}")
                if o.get('date') and (_days(o['date'], c['date']) or 0) > DATE_DAYS:
                    problems.append(f"screenshot date {o['date']} is more than {DATE_DAYS} day from the credit")
                cand = shot_lans(s, messages, due)
            _bank_side(c, cand, due, memory, agents.get(s.get('sender') or '', '') if s else '')
            r['suggestions'] = suggestions(cand, due)
            lan, why = _decide(cand, due, bool(s))
            if lan and not problems:
                r['status'], r['lan'], r['how'] = Status.READY, lan, why
            else:
                r['status'], r['note'] = Status.EXCEPTION, '; '.join(problems) or why
                if not s and not cand:
                    r['note'] = 'No screenshot and no LAN found for this credit'
        d = decisions.get(str(c['n'])) or decisions.get(c['n'])
        if d and r['status'] in (Status.EXCEPTION, Status.READY):
            if d.get('leave'):
                r['status'], r['note'], r['lan'] = Status.LEFT_OUT, d['leave'], ''
            elif d.get('lan') in due:
                r['status'], r['lan'], r['how'], r['note'] = Status.READY, d['lan'], 'LAN chosen by ' + d.get('by', ''), ''
            r['decided_by'] = d.get('by', '')
        if r['lan'] in due:
            r['product'], r['customer'] = due[r['lan']]['product'], due[r['lan']]['name']
    return rows, shots


# ---------------------------------------------------------------- numbers
def summary(rows: list) -> dict:
    def n(st):
        return sum(1 for r in rows if r['status'] == st)

    def amt(st):
        return round(sum(r['amount'] for r in rows if r['status'] == st), 2)
    return {
        'Bank credits': len(rows),
        'UPI credits': sum(1 for r in rows if r['status'] != Status.NOT_UPI),
        'Ready to upload': n(Status.READY), 'Amount ready (₹)': amt(Status.READY),
        'Already in LMS': n(Status.IN_LMS), 'Already uploaded': n(Status.UPLOADED),
        'Exceptions': n(Status.EXCEPTION), 'Amount in exceptions (₹)': amt(Status.EXCEPTION),
        'Left out': n(Status.LEFT_OUT), 'Not UPI (listed only)': n(Status.NOT_UPI),
    }


def accuracy(rows: list) -> dict:
    """Against a statement Ops already worked on (its Loan column): of the LANs the portal decided on its own,
    how many equal Ops' LAN. 'wrong' must be 0."""
    auto = [r for r in rows if r['status'] == Status.READY and not r.get('decided_by') and r.get('ops_lan')]
    lms = [r for r in rows if r['status'] == Status.IN_LMS and r.get('ops_lan')]
    wrong = [r for r in auto if r['lan'] != r['ops_lan']]
    return {'decided on its own': len(auto), 'same as Ops': len(auto) - len(wrong), 'wrong': len(wrong),
            'in LMS, same LAN as Ops': sum(1 for r in lms if r['lan'] == r['ops_lan']), 'in LMS': len(lms),
            'wrong rows': [(r['n'], r['utr'], r['lan'], r['ops_lan'], r['how']) for r in wrong][:20]}
