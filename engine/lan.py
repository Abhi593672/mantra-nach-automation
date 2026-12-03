"""Step 3: attach a LAN ID to each WhatsApp image.

Rules from the process document:
  1. LAN ID in the image caption -> use it.
  2. Otherwise look at the next text messages from the SAME sender, in message order.
  3. Only pair when the sequence clearly links the LAN to that image. Messages from other senders are never used.
  4. If the pairing is unclear (several images then several LANs, two LANs in one message, etc.) -> exception, never a guess.
"""
import re
from datetime import timedelta


def find_lans(text, lan_re):
    return sorted(set(m.group(0).upper() for m in lan_re.finditer((text or '').upper())))


def pair_lans(messages, images, cfg):
    lan_re = re.compile(cfg['lan_regex'], re.I)
    window = timedelta(minutes=cfg.get('lan_pairing_window_minutes', 30))
    by_seq = {m['seq']: m for m in messages}
    seqs = sorted(by_seq)
    used = {}  # text-message seq -> image seq

    for img in images:
        img.update(lan_raw='', lan_id=None, lan_source_ref='', pairing='')
        cap = find_lans(img.get('caption'), lan_re)
        if len(cap) == 1:
            img.update(lan_raw=img['caption'], lan_id=cap[0], lan_source_ref=img['msg_ref'], pairing='Caption')
            continue
        if len(cap) > 1:
            img.update(lan_raw=img['caption'], pairing='Ambiguous: caption has more than one LAN ID (' + ', '.join(cap) + ')')
            continue
        # look forward at the same sender's messages
        after = [by_seq[s] for s in seqs if s > img['seq'] and by_seq[s]['sender'] == img['sender']]
        found, reason, skipped = None, None, 0
        for m in after:
            if m['ts'] - img['ts'] > window:
                reason = f'No LAN message from the same sender within {window.seconds // 60} minutes'
                break
            if m['attachment']:
                reason = ('Ambiguous: sender posted another image before any LAN message' if not skipped else
                          'No LAN ID in the caption or in the same sender\'s following message(s)')
                break
            lans = find_lans(m['text'], lan_re)
            if not lans:
                skipped += 1
                continue  # e.g. "Done", "ok" - keep looking
            if len(lans) > 1:
                reason = 'Ambiguous: next message has more than one LAN ID (' + ', '.join(lans) + ')'
                break
            found = (m, lans[0])
            break
        if found:
            m, lan = found
            if m['seq'] in used:
                reason = 'Ambiguous: the LAN message is also claimed by another image'
                found = None
            else:
                used[m['seq']] = img['seq']
                img.update(lan_raw=m['text'], lan_id=lan, lan_source_ref=m['msg_ref'], pairing='Next message from same sender')
                continue
        img.update(pairing=reason or 'No LAN ID found in caption or in the same sender\'s next messages')

    # images that sit inside an unclear batch: an image followed directly by another image from the same
    # sender, then LAN messages, must not get a LAN even if it looked paired.
    img_by_seq = {i['seq']: i for i in images}
    for img in images:
        if img['pairing'] == 'Next message from same sender':
            before = [s for s in seqs if s < img['seq'] and by_seq[s]['sender'] == img['sender']]
            prev = img_by_seq.get(before[-1]) if before else None
            if prev and prev['pairing'].startswith('Ambiguous: sender posted another image'):
                used.pop(next((k for k, v in used.items() if v == img['seq']), None), None)
                img.update(lan_id=None, lan_raw='', lan_source_ref='',
                           pairing='Ambiguous: several images followed by several LAN messages; order cannot be proven')
                prev['pairing'] = 'Ambiguous: several images followed by several LAN messages; order cannot be proven'
    return images
