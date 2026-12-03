"""WhatsApp sources.

1. ExportZipSource (working): reads the official WhatsApp "Export chat -> Include media" ZIP of the
   collection group (Android or iPhone format). No bot, no risk of the number being blocked.
2. WhatsAppWebRPASource (placeholder): the RPA connection described in the process document.
   It must first pass the WhatsApp access test (see README). It returns the same records, so the
   rest of the system does not change when it is plugged in.
"""
import re, zipfile, hashlib, os
from datetime import datetime

IMG_EXT = ('.jpg', '.jpeg', '.png', '.webp')
ANDROID = re.compile(r'^‎?(\d{1,2}/\d{1,2}/\d{2,4}),?\s(\d{1,2}:\d{2})\s?([apAP]\.?\s?[mM]\.?)?\s-\s(.*?):\s(.*)$')
IOS = re.compile(r'^‎?\[(\d{1,2}/\d{1,2}/\d{2,4}),?\s(\d{1,2}:\d{2}(?::\d{2})?)\s?([apAP]\.?\s?[mM]\.?)?\]\s(.*?):\s(.*)$')
ANDROID_ATT = re.compile(r'^‎?(\S+\.(?:jpe?g|png|webp|pdf|mp4|opus|webp))\s\(file attached\)\s*$', re.I)
IOS_ATT = re.compile(r'^‎?<attached:\s*(\S+)>\s*$', re.I)
OMITTED = re.compile(r'^‎?<?(media omitted|image omitted)>?\s*$', re.I)


def _ts(d, t, ap, order='DMY'):
    a, b, y = d.split('/')
    day, mon = (a, b) if order == 'DMY' else (b, a)
    y = int(y) + (2000 if len(y) == 2 else 0)
    ap = (ap or '').replace('.', '').replace(' ', '').upper()
    fmt = '%H:%M:%S' if t.count(':') == 2 else '%H:%M'
    tm = datetime.strptime(t, fmt)
    h = tm.hour
    if ap == 'PM' and h < 12: h += 12
    if ap == 'AM' and h == 12: h = 0
    return datetime(y, int(mon), int(day), h, tm.minute, tm.second)


class ExportZipSource:
    name = 'WhatsApp export ZIP'

    def __init__(self, zip_path, date_order='DMY'):
        self.zip_path, self.order = zip_path, date_order

    def fetch(self, start, end, image_dir):
        """Returns (messages, images, errors). start/end are dates (inclusive)."""
        z = zipfile.ZipFile(self.zip_path)
        names = {os.path.basename(n): n for n in z.namelist()}
        txts = [n for n in z.namelist() if n.lower().endswith('.txt')]
        if not txts:
            raise ValueError('The ZIP has no chat .txt file. Use WhatsApp > group > More > Export chat > Include media.')
        raw = z.read(txts[0]).decode('utf-8', errors='replace').replace('\r\n', '\n')
        msgs = []
        for line in raw.split('\n'):
            m = ANDROID.match(line) or IOS.match(line)
            if m:
                d, t, ap, sender, text = m.groups()
                try:
                    ts = _ts(d, t, ap, self.order)
                except ValueError:
                    continue
                msgs.append(dict(ts=ts, sender=sender.strip(), lines=[text]))
            elif msgs and line.strip():
                msgs[-1]['lines'].append(line)  # continuation / caption
        out_msgs, images, errors = [], [], []
        seq = 0
        for m in msgs:
            if not (start <= m['ts'].date() <= end):
                continue
            seq += 1
            first = m['lines'][0].strip()
            att = None
            a = ANDROID_ATT.match(first) or IOS_ATT.match(first)
            if a:
                att = a.group(1)
                caption = '\n'.join(l.strip() for l in m['lines'][1:]).strip()
            elif OMITTED.match(first):
                att = '<media omitted>'
                caption = '\n'.join(l.strip() for l in m['lines'][1:]).strip()
            else:
                caption = '\n'.join(l.strip() for l in m['lines']).strip()
            ref = hashlib.sha1(f"{m['ts']:%Y%m%d%H%M%S}|{m['sender']}|{att or caption[:60]}|{seq}".encode()).hexdigest()[:12].upper()
            rec = dict(seq=seq, msg_ref='WA-' + ref, sender=m['sender'], ts=m['ts'], text=caption if not att else '', attachment=att)
            out_msgs.append(rec)
            if att:
                is_img = att.lower().endswith(IMG_EXT) or att == '<media omitted>'
                if not is_img:
                    continue
                img = dict(seq=seq, msg_ref=rec['msg_ref'], sender=m['sender'], ts=m['ts'], filename=att, caption=caption, path=None, sha256=None, download_error=None)
                if att == '<media omitted>':
                    img['download_error'] = 'Image was not included in the export (exported "Without media").'
                elif att not in names:
                    img['download_error'] = 'Image file missing from the export (not downloaded on the phone, or deleted).'
                else:
                    data = z.read(names[att])
                    img['sha256'] = hashlib.sha256(data).hexdigest()
                    p = os.path.join(image_dir, f"{seq:04d}_{att}")
                    with open(p, 'wb') as f:
                        f.write(data)
                    img['path'] = p
                if img['download_error']:
                    errors.append(dict(sender=m['sender'], msg_ref=rec['msg_ref'], ts=m['ts'], filename=att, reason=img['download_error']))
                images.append(img)
        return out_msgs, images, errors


class WhatsAppWebRPASource:
    """Placeholder for the dedicated-account RPA described in the PRD.

    Design (to build only after the Week-1 access test passes):
      - Playwright with a persistent browser profile logged in to WhatsApp Web on the
        dedicated company number (QR scanned once by Admin).
      - Open the configured collection group, scroll up until messages older than `start`
        are loaded, read each message bubble (sender, time, caption/text), and download each
        image through the bubble's download action into `image_dir`.
      - Return exactly the same (messages, images, errors) structure as ExportZipSource.
      - Run only when a user clicks "Download WhatsApp Payments" (never as a listener),
        with human-like pacing, to reduce the risk of the number being restricted.
    """
    name = 'WhatsApp Web (RPA)'

    def __init__(self, group_name, profile_dir):
        self.group_name, self.profile_dir = group_name, profile_dir

    def fetch(self, start, end, image_dir):
        raise NotImplementedError('The WhatsApp Web RPA connection is not enabled yet. '
                                  'Use the WhatsApp export ZIP until the access test is approved.')
