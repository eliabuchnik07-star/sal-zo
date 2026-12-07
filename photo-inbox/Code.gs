/**
 * סלסה פראייר · תיבת תמונות מגולשים (Google Apps Script)
 *
 * Runs free under the site's Google account (salsafrayer@gmail.com), deployed as a web app
 * ("Execute as: Me", "Who has access: Anyone"). It:
 *   1. receives a product photo a visitor took on the site (the visitor ticked the permission box),
 *   2. saves it in Google Drive and logs it in a Google Sheet,
 *   3. every few minutes cleans new photos (white background, removes price stickers and hands)
 *      with OpenAI's image editing, if an OpenAI key is set,
 *   4. emails the site owner: the photo received, the cleaned result and which product, with
 *      approve / reject buttons,
 *   5. lists approved photos for the site's hourly update (scripts/import_photos.py), which adds them
 *      to site/data/images.json. Nothing goes on the site without the owner's approval.
 *
 * Setup (once): paste this file into a new Apps Script project, run setup(), then
 * Deploy > New deployment > Web app (Execute as: Me, Who has access: Anyone) and put the web app
 * URL in site/data/photo-upload.json.
 *
 * Script properties (Project Settings > Script properties):
 *   OPENAI_API_KEY      optional. Without it photos are not cleaned here; the site's update then only
 *                       replaces the background with white after approval.
 *   OWNER_EMAIL         optional, where approval emails go (default: this Google account).
 *   MAX_AI_PER_MONTH    optional, a cap on paid cleanups per month (default 200).
 *   SECRET, FOLDER_ID, SHEET_ID are created by setup(); do not share SECRET.
 */

const SITE = 'https://salsafrayer.com/';
const P = PropertiesService.getScriptProperties();
const COLS = ['id', 'time', 'barcode', 'name', 'status', 'origId', 'procId', 'note', 'decided', 'ai'];
const MAX_IMAGE_CHARS = 4500000;   // base64 of ~3.3MB; the site sends ~0.3-1MB
const MAX_OPEN = 300;              // photos waiting (new + review) before uploads pause
const MAX_PER_BARCODE = 2;         // open photos per product
const MAX_PER_10MIN = 40;          // all uploads together, against floods

const UPGRADE = 'שדרוג: במוצר הזה יש היום תמונה כללית, והתמונה הזאת תחליף אותה.';
const PROMPT = 'Product catalog photo: keep ONLY the product package exactly as it is (same design, text, logo, ' +
  'colors and shape - do not redraw, translate or change any printed text). Remove the background completely and ' +
  'place the product centered on a pure white background with a soft natural shadow. Remove any hand or fingers ' +
  'holding it. Remove any store price sticker, shelf label or discount sticker stuck on the package and restore ' +
  'the original package design underneath.';

/* ---------- one-time setup ---------- */
function setup() {
  if (!P.getProperty('SECRET')) P.setProperty('SECRET', Utilities.getUuid() + Utilities.getUuid());
  if (!P.getProperty('FOLDER_ID')) P.setProperty('FOLDER_ID', DriveApp.createFolder('סלסה - תמונות מגולשים').getId());
  if (!P.getProperty('SHEET_ID')) {
    const ss = SpreadsheetApp.create('סלסה - יומן תמונות מגולשים');
    ss.getSheets()[0].appendRow(COLS);
    P.setProperty('SHEET_ID', ss.getId());
  }
  ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('processQueue').timeBased().everyMinutes(5).create();
  ScriptApp.newTrigger('cleanup').timeBased().everyDays(1).atHour(4).create();
  Logger.log('מוכן. עכשיו: Deploy > New deployment > Web app.');
}

/* ---------- web endpoints ---------- */
function doPost(e) {
  // the approve / reject buttons on the review page are a normal form post
  if (e.parameter && e.parameter.a === 'decide') return decide_(e.parameter);
  let body;
  try { body = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, error: 'bad request' }); }
  if (body.action === 'upload') return json_(upload_(body));
  if (body.action === 'decide') return json_(decideJson_(body));
  return json_({ ok: false, error: 'unknown action' });
}

function doGet(e) {
  const a = (e.parameter && e.parameter.a) || '';
  if (a === 'review') return reviewPage_(e.parameter.id, e.parameter.t, e.parameter.d);
  if (a === 'approved') return json_(approvedList_());
  if (a === 'info') return json_(info_(e.parameter.id, e.parameter.t));
  return json_({ ok: true, service: 'salsa photo inbox' });
}

/* ---------- upload from the site ---------- */
function upload_(b) {
  const barcode = String(b.barcode || '').trim(), name = String(b.name || '').trim().slice(0, 150);
  if (b.consent !== true) return { ok: false, error: 'consent' };
  if (!/^[0-9A-Za-z_-]{1,24}$/.test(barcode)) return { ok: false, error: 'barcode' };
  const img = String(b.image || '');
  if (!img || img.length > MAX_IMAGE_CHARS) return { ok: false, error: 'size' };
  let bytes;
  try { bytes = Utilities.base64Decode(img); } catch (err) { return { ok: false, error: 'image' }; }
  if (bytes.length < 20000 || (bytes[0] & 0xff) !== 0xff || (bytes[1] & 0xff) !== 0xd8) return { ok: false, error: 'image' };

  const cache = CacheService.getScriptCache(), bucket = 'n' + Math.floor(Date.now() / 600000);
  const n = Number(cache.get(bucket) || 0);
  if (n >= MAX_PER_10MIN) return { ok: false, error: 'busy' };
  cache.put(bucket, String(n + 1), 900);

  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const rows = rows_();
    const open = rows.filter(r => r.status === 'new' || r.status === 'review');
    if (open.length >= MAX_OPEN) return { ok: false, error: 'busy' };
    if (open.filter(r => r.barcode === barcode).length >= MAX_PER_BARCODE) return { ok: true, dup: true };
    const id = Utilities.formatDate(new Date(), 'Asia/Jerusalem', 'yyMMddHHmmss') + '-' + Utilities.getUuid().slice(0, 6);
    const file = folder_().createFile(Utilities.newBlob(bytes, 'image/jpeg', id + '-orig.jpg'));
    const note = b.upgrade === true ? UPGRADE : '';   // replaces a general (stock / AI) photo
    sheet_().appendRow([id, new Date(), "'" + barcode, name, 'new', file.getId(), '', note, '', '']);
    return { ok: true, id: id };
  } finally { lock.releaseLock(); }
}

/* ---------- every 5 minutes: clean new photos and email the owner ---------- */
function processQueue() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const t0 = Date.now();
    for (const r of rows_()) {
      if (r.status !== 'new') continue;
      if (Date.now() - t0 > 4 * 60 * 1000) break;   // Apps Script runs stop at 6 minutes
      const orig = DriveApp.getFileById(r.origId).getBlob();
      let proc = null, note = r.note === UPGRADE ? UPGRADE : '';
      if (P.getProperty('OPENAI_API_KEY') && aiLeft_() > 0) {
        try { proc = aiClean_(orig); countAi_(); }
        catch (err) { note = (note ? note + ' ' : '') + 'הניקוי האוטומטי נכשל: ' + String(err.message || err).slice(0, 200); }
      } else if (P.getProperty('OPENAI_API_KEY')) note = (note ? note + ' ' : '') + 'הגעתם לתקרת הניקויים החודשית';
      let procId = '';
      if (proc) procId = folder_().createFile(proc.setName(r.id + '-clean.jpg')).getId();
      set_(r, { status: 'review', procId: procId, note: note, ai: proc ? 'yes' : '' });
      try { mailOwner_(r, orig, proc, note); } catch (err) { set_(r, { note: (note + ' | המייל נכשל: ' + err).slice(0, 300) }); }
    }
  } finally { lock.releaseLock(); }
}

function aiClean_(blob) {
  const res = UrlFetchApp.fetch('https://api.openai.com/v1/images/edits', {
    method: 'post',
    headers: { Authorization: 'Bearer ' + P.getProperty('OPENAI_API_KEY') },
    payload: {
      model: P.getProperty('OPENAI_MODEL') || 'gpt-image-2',
      prompt: PROMPT,
      image: blob.setName('photo.jpg'),
      quality: P.getProperty('OPENAI_QUALITY') || 'low',
      size: 'auto',
      output_format: 'jpeg',
    },
    muteHttpExceptions: true,
  });
  const j = JSON.parse(res.getContentText() || '{}');
  if (res.getResponseCode() !== 200 || !j.data || !j.data[0] || !j.data[0].b64_json)
    throw new Error((j.error && j.error.message) || ('HTTP ' + res.getResponseCode()));
  return Utilities.newBlob(Utilities.base64Decode(j.data[0].b64_json), 'image/jpeg', 'clean.jpg');
}

function aiLeft_() {
  const k = 'ai_' + Utilities.formatDate(new Date(), 'Asia/Jerusalem', 'yyyyMM');
  return Number(P.getProperty('MAX_AI_PER_MONTH') || 200) - Number(P.getProperty(k) || 0);
}
function countAi_() {
  const k = 'ai_' + Utilities.formatDate(new Date(), 'Asia/Jerusalem', 'yyyyMM');
  P.setProperty(k, String(Number(P.getProperty(k) || 0) + 1));
}

function mailOwner_(r, orig, proc, note) {
  const url = webUrl_(), t = token_(r.id);
  const link = d => SITE + 'review.html?id=' + encodeURIComponent(r.id) + '&t=' + t + (d ? '&d=' + d : '');
  const product = esc_(r.name || 'מוצר') + ' · ברקוד ' + esc_(r.barcode);
  const imgs = { orig: orig.setName('orig.jpg') };
  if (proc) imgs.proc = proc.setName('clean.jpg');
  const cell = (cid, title) => `<td style="padding:6px;vertical-align:top;text-align:center"><div style="font-weight:700;margin-bottom:6px">${title}</div>` +
    `<img src="cid:${cid}" style="width:240px;max-width:100%;border:1px solid #ddd;border-radius:10px;background:#fff"></td>`;
  const btn = (href, txt, bg) => `<a href="${href}" style="display:inline-block;background:${bg};color:#fff;text-decoration:none;font-weight:700;padding:12px 22px;border-radius:10px;margin:4px">${txt}</a>`;
  const html = `<div dir="rtl" style="font-family:Arial,sans-serif;font-size:16px;color:#17231b">
    <h2 style="color:#176b38;margin:0 0 8px">נשלחה תמונה חדשה לאתר 📸</h2>
    <p style="margin:0 0 4px">המוצר: <b>${product}</b></p>
    <p style="margin:0 0 12px"><a href="${SITE}#/p/${encodeURIComponent(r.barcode)}">לדף המוצר באתר</a></p>
    <table role="presentation"><tr>${cell('orig', 'התמונה שהתקבלה')}${proc ? cell('proc', 'אחרי הניקוי (כך תופיע באתר)') : ''}</tr></table>
    ${note ? `<p style="color:#a85b00">${esc_(note)}</p>` : ''}
    ${proc ? '' : '<p style="color:#5f6f63">אחרי האישור הרקע יוחלף בלבן אוטומטית (בלי הסרת מדבקות).</p>'}
    <p>השולח/ת אישרו שהתמונה שלהם ושמותר לאתר להציג אותה.</p>
    <p>${btn(link('approve'), '✅ לאשר', '#176b38')} ${btn(link('reject'), '❌ לדחות', '#c0362c')}</p>
    <p style="color:#5f6f63;font-size:13px">הכפתורים פותחים דף בדיקה באתר, ושם לוחצים שוב לאישור סופי.</p></div>`;
  MailApp.sendEmail({
    to: P.getProperty('OWNER_EMAIL') || Session.getEffectiveUser().getEmail(),
    subject: 'סלסה: תמונה חדשה לאישור · ' + (r.name || r.barcode),
    htmlBody: html, inlineImages: imgs, name: 'סלסה פראייר',
  });
}

/* ---------- review page (opened from the email) ---------- */
function reviewPage_(id, t, d) {
  const r = rows_().find(x => x.id === id);
  if (!r || !t || t !== token_(id)) return page_('<p>הקישור לא תקין.</p>');
  const img = fid => fid ? 'data:image/jpeg;base64,' + Utilities.base64Encode(DriveApp.getFileById(fid).getBlob().getBytes()) : '';
  const head = `<h1>${esc_(r.name || 'מוצר')}</h1><p class="m">ברקוד ${esc_(r.barcode)} · <a target="_blank" href="${SITE}#/p/${encodeURIComponent(r.barcode)}">לדף המוצר באתר</a></p>`;
  if (r.status !== 'review') {
    const st = { approved: '✅ התמונה כבר אושרה.', rejected: '❌ התמונה נדחתה.', published: '✅ התמונה כבר באתר.', new: '⏳ התמונה עוד בעיבוד, נסו שוב בעוד כמה דקות.' }[r.status] || r.status;
    return page_(head + `<p class="big">${st}</p>`);
  }
  const url = webUrl_();
  const form = (dec, txt, cls) => `<form method="post" action="${url}" target="_top"><input type="hidden" name="a" value="decide">` +
    `<input type="hidden" name="id" value="${esc_(id)}"><input type="hidden" name="t" value="${t}"><input type="hidden" name="d" value="${dec}">` +
    `<button class="${cls}">${txt}</button></form>`;
  const ask = d === 'reject' ? 'לדחות את התמונה?' : d === 'approve' ? 'לאשר ולהעלות לאתר?' : 'מה עושים עם התמונה?';
  return page_(head + `<div class="imgs"><figure><figcaption>התמונה שהתקבלה</figcaption><img src="${img(r.origId)}"></figure>` +
    (r.procId ? `<figure><figcaption>אחרי הניקוי (כך תופיע באתר)</figcaption><img src="${img(r.procId)}"></figure>` : '') + `</div>` +
    (r.note ? `<p class="warn">${esc_(r.note)}</p>` : '') +
    (r.procId ? '' : '<p class="m">אחרי האישור הרקע יוחלף בלבן אוטומטית.</p>') +
    `<p class="big">${ask}</p><div class="btns">${form('approve', '✅ לאשר', 'ok')}${form('reject', '❌ לדחות', 'no')}</div>`);
}

function decide_(p) {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const r = rows_().find(x => x.id === p.id);
    if (!r || p.t !== token_(p.id)) return page_('<p>הקישור לא תקין.</p>');
    if (r.status !== 'review') return reviewPage_(p.id, p.t);
    if (p.d === 'approve') {
      set_(r, { status: 'approved', decided: new Date() });
      return page_(`<h1>✅ אושר</h1><p class="big">התמונה של <b>${esc_(r.name || r.barcode)}</b> תופיע באתר בעדכון הקרוב (בדרך כלל תוך שעה).</p>`);
    }
    set_(r, { status: 'rejected', decided: new Date() });
    [r.origId, r.procId].filter(Boolean).forEach(f => { try { DriveApp.getFileById(f).setTrashed(true); } catch (e) { } });
    return page_('<h1>❌ נדחה</h1><p class="big">התמונה לא תעלה לאתר ונמחקה.</p>');
  } finally { lock.releaseLock(); }
}

/* ---------- review page on the site (site/review.html) ----------
   Opening a script.google.com page from the Gmail app on a phone signed in to several Google accounts often ends
   on Google Drive's "unable to open the file" page. The email links therefore open salsafrayer.com/review.html,
   which reads the photo and sends the decision here with plain requests (no Google sign-in involved). */
function info_(id, t) {
  const r = rows_().find(x => x.id === id);
  if (!r || !t || t !== token_(id)) return { ok: false, error: 'link' };
  const b64 = fid => fid ? Utilities.base64Encode(DriveApp.getFileById(fid).getBlob().getBytes()) : '';
  const open = r.status === 'review';
  return { ok: true, id: r.id, barcode: r.barcode, name: r.name, status: r.status, note: r.note || '',
    orig: open ? b64(r.origId) : '', proc: open ? b64(r.procId) : '' };
}

function decideJson_(b) {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const r = rows_().find(x => x.id === b.id);
    if (!r || !b.t || b.t !== token_(b.id)) return { ok: false, error: 'link' };
    if (r.status !== 'review') return { ok: true, status: r.status, already: true };
    if (b.d === 'approve') { set_(r, { status: 'approved', decided: new Date() }); return { ok: true, status: 'approved' }; }
    if (b.d === 'reject') {
      set_(r, { status: 'rejected', decided: new Date() });
      [r.origId, r.procId].filter(Boolean).forEach(f => { try { DriveApp.getFileById(f).setTrashed(true); } catch (e) { } });
      return { ok: true, status: 'rejected' };
    }
    return { ok: false, error: 'decision' };
  } finally { lock.releaseLock(); }
}

/* ---------- for the site's hourly update ---------- */
// approved photos of the last 14 days; the site's update adds each once (it keeps the id in images.json)
function approvedList_() {
  const since = Date.now() - 14 * 86400000, out = [];
  for (const r of rows_()) {
    if (r.status !== 'approved' || !(r.decided instanceof Date) || r.decided.getTime() < since) continue;
    const fid = r.procId || r.origId;
    out.push({ id: r.id, barcode: r.barcode, name: r.name, cleaned: !!r.procId,
      image: Utilities.base64Encode(DriveApp.getFileById(fid).getBlob().getBytes()) });
    if (out.length >= 40) break;
  }
  return { ok: true, items: out };
}

// daily: originals of approved photos are not needed after two weeks (the site keeps its own copy)
function cleanup() {
  const old = Date.now() - 15 * 86400000;
  for (const r of rows_()) {
    if (r.status === 'approved' && r.decided instanceof Date && r.decided.getTime() < old) {
      [r.origId, r.procId].filter(Boolean).forEach(f => { try { DriveApp.getFileById(f).setTrashed(true); } catch (e) { } });
      set_(r, { status: 'published' });
    }
  }
}

/* ---------- helpers ---------- */
// The public /exec address of this web app. ScriptApp.getService().getUrl() can return the editor's test
// address, which only opens for a signed-in editor (Google shows "unable to open the file"), so the address
// is taken from the site's own settings (site/data/photo-upload.json) and kept; WEB_URL can override it.
function webUrl_() {
  let u = P.getProperty('WEB_URL');
  if (!u) {
    try { u = JSON.parse(UrlFetchApp.fetch(SITE + 'data/photo-upload.json').getContentText()).url; } catch (e) { }
    if (u && /\/exec$/.test(u)) P.setProperty('WEB_URL', u); else u = ScriptApp.getService().getUrl();
  }
  return u;
}

// Run once by hand to email again every photo still waiting for a decision (e.g. after a link fix).
function resendReviews() {
  for (const r of rows_()) {
    if (r.status !== 'review') continue;
    const orig = DriveApp.getFileById(r.origId).getBlob(), proc = r.procId ? DriveApp.getFileById(r.procId).getBlob() : null;
    mailOwner_(r, orig, proc, r.note || '');
  }
}

function sheet_() { return SpreadsheetApp.openById(P.getProperty('SHEET_ID')).getSheets()[0]; }
function folder_() { return DriveApp.getFolderById(P.getProperty('FOLDER_ID')); }
function rows_() {
  const v = sheet_().getDataRange().getValues();
  return v.slice(1).map((row, i) => { const o = { _row: i + 2 }; COLS.forEach((c, j) => o[c] = c === 'barcode' ? String(row[j]) : row[j]); return o; });
}
function set_(r, vals) {
  const sh = sheet_();
  Object.keys(vals).forEach(k => { r[k] = vals[k]; sh.getRange(r._row, COLS.indexOf(k) + 1).setValue(vals[k]); });
}
function token_(id) {
  return Utilities.base64EncodeWebSafe(Utilities.computeHmacSha256Signature(String(id), P.getProperty('SECRET'))).replace(/=+$/, '').slice(0, 32);
}
function esc_(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function json_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function page_(body) {
  return HtmlService.createHtmlOutput(`<!doctype html><html dir="rtl" lang="he"><head><meta charset="utf-8"><style>
    body{font-family:Arial,sans-serif;margin:0;padding:20px;background:#f7f9f6;color:#17231b}
    h1{color:#176b38;margin:0 0 6px;font-size:1.5rem}.m{color:#5f6f63;margin:0 0 14px}.big{font-size:1.2rem;font-weight:700}
    .warn{color:#a85b00}.imgs{display:flex;gap:14px;flex-wrap:wrap}figure{margin:0;flex:1 1 260px;max-width:420px}
    figcaption{font-weight:700;margin-bottom:6px}img{width:100%;border:1px solid #ddd;border-radius:12px;background:#fff}
    .btns{display:flex;gap:12px;flex-wrap:wrap}button{font-size:1.1rem;font-weight:700;border:0;border-radius:12px;padding:14px 26px;color:#fff;cursor:pointer}
    .ok{background:#176b38}.no{background:#c0362c}</style></head><body>${body}</body></html>`)
    .setTitle('סלסה · אישור תמונה').addMetaTag('viewport', 'width=device-width, initial-scale=1');
}
