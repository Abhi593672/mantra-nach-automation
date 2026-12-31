// Runs inside WhatsApp Web with the group open (engine/upi/whatsapp.py). Collects the messages between fromMs and toMs.
// Returns [{id, ts, sender, fromMe, text, images: [{w, h, data}]}]. Read only: it scrolls and reads, it never types or sends.
async ({fromMs, toMs, withImages}) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const main = document.querySelector('#main');
  if (!main) throw new Error('No chat is open');
  // Find the message list's scroll area. Wait up to 30 s for the messages to appear.
  const findScroll = () => {
    const row = main.querySelector('div[role="row"]');
    for (let d = row?.parentElement; d && d !== main; d = d.parentElement)
      if (/auto|scroll/.test(getComputedStyle(d).overflowY)) return d;
    return [...main.querySelectorAll('div')].find(
      d => d.scrollHeight > d.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(d).overflowY)) || null;
  };
  let sc = null;
  for (let i = 0; i < 60 && !sc; i++) { sc = findScroll(); if (!sc) await sleep(500); }
  if (!sc) throw new Error('Chat scroll area not found');

  // "[12:03 pm, 4/12/2026] Agent Name: " -> {ts, sender}
  const parseMeta = m => {
    const x = /\[(\d{1,2}):(\d{2})\s*([ap]m),\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\]\s*(.*?)\s*:\s*$/i.exec(m || '');
    if (!x) return null;
    let h = +x[1] % 12; if (/pm/i.test(x[3])) h += 12;
    return {ts: new Date(+x[6], +x[5] - 1, +x[4], h, +x[2]).getTime(), sender: x[7].trim()};
  };
  const metaOf = row => parseMeta(row.querySelector('[data-pre-plain-text]')?.getAttribute('data-pre-plain-text'));
  const earliest = () => {
    for (const row of main.querySelectorAll('div[role="row"]')) { const p = metaOf(row); if (p) return p.ts; }
    return null;
  };

  // 1. Scroll up until the oldest loaded message is before the start date (or the chat start is reached).
  let still = 0, lastH = -1;
  for (let i = 0; i < 150 && still < 5; i++) {
    const e = earliest();
    if (e !== null && e < fromMs) break;
    const older = [...main.querySelectorAll('button, div[role="button"]')].find(b => /get older messages/i.test(b.innerText));
    if (older) older.click();   // asks the phone for older messages (read only)
    sc.scrollTop = 0; await sleep(1500);
    if (sc.scrollHeight === lastH) still++; else { still = 0; lastH = sc.scrollHeight; }
  }

  // 2. Walk down, reading each message once (the list is virtual: rows come and go while scrolling).
  const out = new Map();
  let ctx = {ts: null, sender: null};
  const fullImg = row => [...row.querySelectorAll('img')].filter(im => im.src.startsWith('blob:') && im.naturalWidth >= 200);
  const isImage = row => [...row.querySelectorAll('img')].some(im => im.width >= 150);
  const toDataUrl = async src => {
    const b = await (await fetch(src)).blob();
    return await new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsDataURL(b); });
  };
  for (let guard = 0; guard < 2000; guard++) {
    for (const row of main.querySelectorAll('div[role="row"]')) {
      const id = row.querySelector('[data-id]')?.getAttribute('data-id');
      const p = metaOf(row);
      if (!id) { if (p) ctx = p; continue; }
      if (out.has(id)) { if (p) ctx = p; continue; }
      let ts = p?.ts ?? null, sender = p?.sender ?? null;
      if (p) ctx = p;
      else {
        const t = /(\d{1,2}):(\d{2})\s*([ap]m)/i.exec(row.innerText);
        if (ctx.ts !== null && t) {
          const d = new Date(ctx.ts); let h = +t[1] % 12; if (/pm/i.test(t[3])) h += 12;
          d.setHours(h, +t[2], 0, 0); ts = d.getTime();
        } else ts = ctx.ts;
        sender = ctx.sender;
      }
      let imgs = fullImg(row);
      if (isImage(row) && !imgs.length) {          // full image not loaded yet: bring it into view and wait
        row.scrollIntoView({block: 'center'});
        for (let k = 0; k < 20 && !imgs.length; k++) { await sleep(300); imgs = fullImg(row); }
      }
      const text = [...row.querySelectorAll('span.selectable-text')].map(s => s.innerText.trim()).filter(Boolean).join('\n');
      const rec = {id, ts, sender, fromMe: id.startsWith('true_') || !!row.querySelector('[data-icon^="msg-check"], [data-icon^="msg-dblcheck"], [data-icon^="msg-time"]'), text,
                   images: imgs.map(im => ({w: im.naturalWidth, h: im.naturalHeight}))};
      if (withImages) for (let k = 0; k < imgs.length; k++) rec.images[k].data = await toDataUrl(imgs[k].src);
      if (!text && !imgs.length && !isImage(row)) continue;   // system notices, deleted messages
      out.set(id, rec);
    }
    if (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 5) break;
    sc.scrollTop += sc.clientHeight * 0.5; await sleep(900);
  }
  return [...out.values()].filter(m => m.ts !== null && m.ts >= fromMs && m.ts <= toMs);
}
