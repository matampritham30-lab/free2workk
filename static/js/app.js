(() => {
'use strict';

/* ---------- tiny helpers (DOM is built with textContent, so user text is never parsed as HTML) ---------- */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return n;
}
const rupee = n => '₹' + Number(n).toLocaleString('en-IN');
const stars = n => '★'.repeat(Math.round(n)) + '☆'.repeat(5 - Math.round(n));
const store = {
  get(k, d) { try { return localStorage.getItem(k) || d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};
function toast(msg, kind = '') {
  const t = el('div', { class: 'toast ' + kind, text: msg });
  $('#toasts').append(t);
  setTimeout(() => t.remove(), kind === 'error' ? 6000 : 4000);
}
function busy(btn, on) { if (btn) { btn.disabled = on; } }

/* ---------- API with CSRF ---------- */
let csrf = $('meta[name=csrf-token]').content;
async function refreshCsrf() {
  const r = await fetch('/api/csrf', { credentials: 'same-origin' });
  csrf = (await r.json()).token;
}
async function api(path, { method = 'GET', body } = {}, retry = true) {
  const opts = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  if (method !== 'GET') opts.headers['X-CSRFToken'] = csrf;
  let res, data = {};
  try { res = await fetch(path, opts); data = await res.json(); }
  catch { return { ok: false, status: 0, message: 'Network problem. Check your connection and try again.' }; }
  if (res.status === 400 && retry && /session expired/i.test(data.message || '')) { await refreshCsrf(); return api(path, { method, body }, false); }
  data.status = res.status; data.ok = res.ok && data.ok !== false;
  return data;
}

/* ---------- state ---------- */
const state = { customer: null, google: false, services: [], areas: [], dash: null, after: null };

/* ---------- theme ---------- */
function applyTheme(t) { document.documentElement.dataset.theme = t; store.set('f2w-theme', t); }
const savedTheme = store.get('f2w-theme', '');
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
$('#themeBtn').addEventListener('click', () => {
  const dark = document.documentElement.dataset.theme === 'dark' || (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
  applyTheme(dark ? 'light' : 'dark');
});

/* ---------- views ---------- */
function setView(v) {
  if (v === 'dashboard' && !state.customer) { openAuth(() => setView('dashboard')); return; }
  document.body.dataset.view = v;
  if (v === 'dashboard') { history.replaceState(null, '', '#dashboard'); loadDashboard(); window.scrollTo(0, 0); }
  else if (location.hash === '#dashboard') history.replaceState(null, '', '#top');
}
$('#dashBtn').addEventListener('click', () => setView('dashboard'));
$('#backHome').addEventListener('click', () => setView('home'));
$('#brand').addEventListener('click', () => setView('home'));
$$('[data-home]').forEach(a => a.addEventListener('click', () => { if (document.body.dataset.view !== 'home') setView('home'); }));

function renderAuthState() {
  const c = state.customer;
  $('#signInBtn').hidden = !!c; $('#dashBtn').hidden = !c; $('#logoutBtn').hidden = !c;
  $('#googleRow').hidden = !state.google;
  if (!c) { $('#unread').hidden = true; if (document.body.dataset.view === 'dashboard') document.body.dataset.view = 'home'; }
}
async function loadMe() {
  const r = await api('/api/me');
  state.customer = r.customer || null; state.google = !!r.google_enabled;
  renderAuthState();
  if (state.customer) refreshUnread();
}
async function refreshUnread() {
  const r = await api('/api/dashboard');
  if (!r.ok) return;
  state.dash = r;
  const n = r.notifications.filter(x => !x.read).length;
  const b = $('#unread'); b.textContent = n; b.hidden = n === 0;
}
$('#logoutBtn').addEventListener('click', async () => {
  await api('/api/auth/logout', { method: 'POST', body: {} });
  await refreshCsrf();
  state.customer = null; state.dash = null; renderAuthState(); setView('home'); toast('Signed out.');
});
$('#signInBtn').addEventListener('click', () => openAuth());

/* ---------- services ---------- */
const grid = $('#serviceGrid');
function serviceCard(s) {
  const rating = s.rating ? el('span', {}, el('span', { class: 'stars', text: stars(s.rating) }), ` ${s.rating} (${s.review_count})`)
                          : el('span', { class: 'muted', text: 'No verified reviews yet' });
  return el('article', { class: 'card' },
    el('div', { class: 'ico', 'aria-hidden': 'true', text: s.icon }),
    el('h3', { text: s.name }),
    el('p', { text: s.description }),
    el('div', { class: 'meta' }, el('span', {}, 'From ', el('b', { text: rupee(s.price_from) })), el('span', { text: s.duration }), rating),
    el('div', { class: 'row-btns' },
      el('button', { class: 'btn ghost', type: 'button', onclick: () => openService(s), text: 'Details' }),
      el('button', { class: 'btn', type: 'button', onclick: () => startBooking(s), text: 'Book now' })));
}
function renderServices() {
  const q = $('#q').value.trim().toLowerCase();
  const list = state.services.filter(s => !q || (s.name + ' ' + s.description).toLowerCase().includes(q));
  grid.replaceChildren(...list.map(serviceCard));
  $('#svcCount').textContent = list.length ? `${list.length} of ${state.services.length} services` : 'No service matches that search. Try “plumbing” or “cleaning”.';
}
async function loadServices() {
  const r = await api('/api/services');
  if (!r.ok) { grid.replaceChildren(el('p', { class: 'error', text: r.message })); return; }
  state.services = r.services; state.areas = r.areas; renderServices();
}
$('#q').addEventListener('input', renderServices);
$('#searchForm').addEventListener('submit', e => { e.preventDefault(); renderServices(); $('#services').scrollIntoView(); });

function reviewNode(r) {
  return el('div', { class: 'review' },
    el('div', {}, el('span', { class: 'stars', text: stars(r.rating) }), ' ', el('b', { text: r.name }),
      el('span', { class: 'tag', text: r.verified ? 'Verified booking' : 'Sample feedback' })),
    el('p', { text: r.comment }), el('small', { text: r.date }));
}
function openService(s) {
  $('#svcTitle').textContent = `${s.icon} ${s.name}`;
  $('#svcBody').replaceChildren(
    el('p', { text: s.description }),
    el('p', {}, 'Starting at ', el('b', { text: rupee(s.price_from) }), ` · ${s.duration}. The final quote is confirmed before work starts.`),
    el('button', { class: 'btn wide', type: 'button', text: 'Book now', onclick: () => { $('#svcDlg').close(); startBooking(s); } }),
    el('h3', { text: 'Feedback' }),
    ...(s.reviews.length ? s.reviews.map(reviewNode) : [el('p', { class: 'muted', text: 'No feedback yet.' })]));
  $('#svcDlg').showModal();
}

/* ---------- today's windows in the hero ---------- */
async function loadHeroSlots() {
  for (let i = 0; i < 3; i++) {
    const d = new Date(Date.now() + i * 864e5);
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const r = await api('/api/availability?date=' + iso);
    if (r.ok && r.slots.length) {
      $('#slotsDay').textContent = i === 0 ? 'today' : i === 1 ? 'tomorrow' : d.toLocaleDateString('en-IN', { weekday: 'long' });
      $('#slotList').replaceChildren(...r.slots.map(s => el('li', {}, el('b', { text: s.label }), el('span', { text: 'Request only' }))));
      $('#slotNote').textContent = r.notice; return;
    }
  }
  $('#slotList').replaceChildren(el('li', { class: 'muted', text: 'No windows available right now.' }));
}

/* ---------- auth dialog ---------- */
const authDlg = $('#authDlg');
let otpEmail = '', resendTimer = null;
function openAuth(after) {
  state.after = after || null;
  $('#otpSend').hidden = false; $('#otpVerify').hidden = true; $('#authErr').textContent = '';
  authDlg.showModal();
}
function startResendCountdown(sec) {
  const b = $('#otpResend'); clearInterval(resendTimer); let left = sec; b.disabled = true;
  const tick = () => { b.textContent = left > 0 ? `Send a new code in ${left}s` : 'Send a new code'; b.disabled = left > 0; if (left-- <= 0) clearInterval(resendTimer); };
  tick(); resendTimer = setInterval(tick, 1000);
}
async function sendOtp(form, btn) {
  const f = Object.fromEntries(new FormData(form));
  busy(btn, true);
  const r = await api('/api/auth/guest/send-otp', { method: 'POST', body: f });
  busy(btn, false);
  if (!r.ok) { $('#authErr').textContent = r.message; if (r.retry_after) startResendCountdown(r.retry_after); return; }
  otpEmail = f.email; $('#authErr').textContent = '';
  $('#otpSend').hidden = true; $('#otpVerify').hidden = false;
  $('#otpInfo').textContent = r.message; startResendCountdown(60);
  $('#otpVerify [name=otp]').focus();
}
$('#otpSend').addEventListener('submit', e => { e.preventDefault(); sendOtp(e.target, $('button[type=submit]', e.target)); });
$('#otpResend').addEventListener('click', () => sendOtp($('#otpSend'), $('#otpResend')));
$('#otpVerify').addEventListener('submit', async e => {
  e.preventDefault(); const btn = $('button[type=submit]', e.target); busy(btn, true);
  const r = await api('/api/auth/guest/verify-otp', { method: 'POST', body: { email: otpEmail, otp: new FormData(e.target).get('otp') } });
  busy(btn, false);
  if (!r.ok) { $('#authErr').textContent = r.message; return; }
  await refreshCsrf();               // the session was reset on login
  state.customer = r.customer; renderAuthState(); refreshUnread();
  authDlg.close(); e.target.reset(); toast('Signed in as ' + r.customer.name + '.');
  const next = state.after; state.after = null; if (next) next();
});

/* ---------- booking ---------- */
const bookDlg = $('#bookDlg'), bookForm = $('#bookForm');
let bookingService = null;
function setDateBounds(input, rules) {
  const d = new Date(), pad = n => String(n).padStart(2, '0');
  const fmt = x => `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;
  input.min = fmt(d); input.max = fmt(new Date(Date.now() + (rules || 30) * 864e5));
}
async function fillSlots(form, hintEl) {
  const date = form.elements.date.value, sel = form.elements.time;
  sel.replaceChildren();
  if (!date) return;
  const r = await api('/api/availability?date=' + encodeURIComponent(date));
  if (!r.ok || !r.slots.length) { sel.append(el('option', { value: '', text: 'No windows on this date' })); if (hintEl) hintEl.textContent = r.message || 'Pick another date. Requests need at least 3 hours notice.'; return; }
  r.slots.forEach(s => sel.append(el('option', { value: s.value, text: s.label })));
  if (hintEl) hintEl.textContent = r.notice;
}
async function startBooking(service) {
  if (!state.customer) { openAuth(() => startBooking(service)); return; }
  bookingService = service;
  $('#bookTitle').textContent = `Request ${service.name}`;
  bookForm.reset(); setDateBounds(bookForm.elements.date);
  const pick = $('#areaPick').value; if (pick) bookForm.elements.locality.value = pick;
  $('#slotHint').textContent = 'Choose a date to see request windows.'; bookForm.elements.time.replaceChildren();
  if (!state.dash) await refreshUnread();
  const saved = (state.dash && state.dash.addresses) || [];
  $('#savedWrap').hidden = !saved.length;
  $('#savedPick').replaceChildren(el('option', { value: '', text: 'Enter a new address' }), ...saved.map(a => el('option', { value: a.id, text: `${a.label}: ${a.address}, ${a.locality}` })));
  bookDlg.showModal();
}
$('#savedPick').addEventListener('change', e => {
  const a = ((state.dash && state.dash.addresses) || []).find(x => String(x.id) === e.target.value); if (!a) return;
  bookForm.elements.address.value = a.address; bookForm.elements.locality.value = a.locality; bookForm.elements.pincode.value = a.pincode;
});
bookForm.elements.date.addEventListener('change', () => fillSlots(bookForm, $('#slotHint')));
bookForm.addEventListener('submit', async e => {
  e.preventDefault(); const btn = $('button[type=submit]', bookForm); busy(btn, true);
  const f = Object.fromEntries(new FormData(bookForm)); f.service_id = bookingService.id;
  const r = await api('/api/bookings', { method: 'POST', body: f });
  if (!r.ok) { busy(btn, false); toast(r.message, 'error'); return; }
  if (f.save && !$('#savedPick').value) await api('/api/addresses', { method: 'POST', body: f });
  busy(btn, false); bookDlg.close(); toast(`${r.message} Reference ${r.booking.confirmation}.`);
  await refreshUnread(); setView('dashboard');
});

/* ---------- dashboard ---------- */
async function loadDashboard() {
  const r = await api('/api/dashboard');
  if (!r.ok) { toast(r.message, 'error'); return; }
  state.dash = r; renderDashboard();
}
function bookingCard(b) {
  const acts = [];
  if (b.status === 'Pending') {
    acts.push(el('button', { class: 'btn ghost small', type: 'button', text: 'Reschedule', onclick: () => openReschedule(b) }));
    acts.push(el('button', { class: 'btn danger small', type: 'button', text: 'Cancel request', onclick: () => cancelBooking(b) }));
  }
  if (b.status === 'Completed' && !b.reviewed) acts.push(el('button', { class: 'btn small', type: 'button', text: 'Write a review', onclick: () => openReview(b) }));
  return el('article', { class: 'card booking' },
    el('header', {}, el('h4', { text: `${b.icon} ${b.service}` }), el('span', { class: 'pill ' + b.status.replace(' ', '-'), text: b.status })),
    el('div', { class: 'ref', text: `Ref ${b.confirmation}` }),
    el('div', { text: `${b.date}, ${b.time} · ${b.locality}` }),
    el('div', { class: 'muted', text: b.address + ' – ' + b.pincode }),
    el('div', {}, el('b', { text: 'Arrival: ' }), b.estimated_arrival),
    el('ul', { class: 'timeline' }, b.timeline.map(t => el('li', { text: `${t.at}: ${t.note || t.status}` }))),
    acts.length ? el('div', { class: 'row-btns' }, acts) : null);
}
function renderDashboard() {
  const d = state.dash;
  $('#bookingList').replaceChildren(...(d.bookings.length ? d.bookings.map(bookingCard)
    : [el('div', { class: 'card' }, el('p', { text: 'No requests yet. Pick a service to send your first one.' }), el('button', { class: 'btn', type: 'button', text: 'Browse services', onclick: () => { setView('home'); $('#services').scrollIntoView(); } }))]));
  $('#noteList').replaceChildren(...(d.notifications.length ? d.notifications.map(n =>
    el('div', { class: 'note' + (n.read ? '' : ' unread'), onclick: async () => { if (!n.read) { await api(`/api/notifications/${n.id}/read`, { method: 'POST', body: {} }); loadDashboard(); refreshUnread(); } } },
      el('b', { text: n.title }), el('span', { text: n.message }), el('small', { text: n.created_at })))
    : [el('p', { class: 'muted', text: 'Nothing new.' })]));
  $('#addrList').replaceChildren(...(d.addresses.length ? d.addresses.map(a =>
    el('div', { class: 'note' }, el('b', { text: a.label }), el('span', { text: `${a.address}, ${a.locality} ${a.pincode}` }),
      el('button', { class: 'link', type: 'button', text: 'Delete', onclick: async () => { const r = await api('/api/addresses/' + a.id, { method: 'DELETE' }); toast(r.message, r.ok ? '' : 'error'); loadDashboard(); } })))
    : [el('p', { class: 'muted', text: 'No saved addresses.' })]));
  const n = d.notifications.filter(x => !x.read).length; const b = $('#unread'); b.textContent = n; b.hidden = n === 0;
}
async function cancelBooking(b) {
  if (!confirm(`Cancel request ${b.confirmation}? This cannot be undone.`)) return;
  const r = await api(`/api/bookings/${b.id}/cancel`, { method: 'POST', body: {} });
  toast(r.message, r.ok ? '' : 'error'); loadDashboard();
}
$('#readAll').addEventListener('click', async () => { await api('/api/notifications/read-all', { method: 'POST', body: {} }); loadDashboard(); });
$('#addrForm').addEventListener('submit', async e => {
  e.preventDefault(); const r = await api('/api/addresses', { method: 'POST', body: Object.fromEntries(new FormData(e.target)) });
  toast(r.message, r.ok ? '' : 'error'); if (r.ok) { e.target.reset(); loadDashboard(); }
});

const reDlg = $('#reDlg'), reForm = $('#reForm'); let reBooking = null;
function openReschedule(b) { reBooking = b; reForm.reset(); setDateBounds(reForm.elements.date); reForm.elements.time.replaceChildren(); reDlg.showModal(); }
reForm.elements.date.addEventListener('change', () => fillSlots(reForm));
reForm.addEventListener('submit', async e => {
  e.preventDefault(); const r = await api(`/api/bookings/${reBooking.id}/reschedule`, { method: 'POST', body: Object.fromEntries(new FormData(reForm)) });
  toast(r.message, r.ok ? '' : 'error'); if (r.ok) { reDlg.close(); loadDashboard(); }
});
const revDlg = $('#revDlg'), revForm = $('#revForm'); let revBooking = null;
function openReview(b) { revBooking = b; revForm.reset(); $('#revTitle').textContent = `Review ${b.service}`; revDlg.showModal(); }
revForm.addEventListener('submit', async e => {
  e.preventDefault(); const f = Object.fromEntries(new FormData(revForm)); f.booking_id = revBooking.id;
  const r = await api('/api/reviews', { method: 'POST', body: f });
  toast(r.message, r.ok ? '' : 'error'); if (r.ok) { revDlg.close(); loadDashboard(); loadServices(); }
});

/* ---------- assistant (chatbot.py via /api/chat) ---------- */
const chat = { open: false, started: false, lang: store.get('f2w-lang', 'en'), role: 'customer' };
const log = $('#chatLog');
function botText(text) {              // supports **bold** safely
  const frag = document.createDocumentFragment();
  text.split(/(\*\*[^*]+\*\*)/g).forEach(p => frag.append(/^\*\*[^*]+\*\*$/.test(p) ? el('strong', { text: p.slice(2, -2) }) : document.createTextNode(p)));
  return frag;
}
function addMsg(kind, content) { const m = el('div', { class: 'msg ' + kind }, content); log.append(m); log.scrollTop = log.scrollHeight; return m; }
function runAction(a) {
  const svc = state.services.find(s => s.slug === a.slug);
  $('#chatPanel').hidden = true; chat.open = false; $('#chatBtn').setAttribute('aria-expanded', 'false');
  if (a.type === 'book_service' && svc) startBooking(svc);
  else if (a.type === 'view_service' && svc) openService(svc);
  else if (a.type === 'open_dashboard') setView('dashboard');
  else { setView('home'); $('#services').scrollIntoView(); }
}
async function ask(message, silent) {
  if (!silent) addMsg('me', message);
  const r = await api('/api/chat', { method: 'POST', body: { message, language: chat.lang, role: chat.role } });
  if (!r.ok) { addMsg('bot', r.message || 'The assistant is unavailable right now.'); return; }
  if (r.language !== chat.lang) { chat.lang = r.language; $('#chatLang').value = r.language; store.set('f2w-lang', r.language); }
  addMsg('bot', botText(r.reply));
  if (r.actions && r.actions.length) { const box = el('div', { class: 'msg-actions' }, r.actions.map(a => el('button', { class: 'btn small', type: 'button', text: a.label, onclick: () => runAction(a) }))); log.append(box); }
  $('#chatQuick').replaceChildren(...r.quick_replies.map(q => el('button', { type: 'button', text: q.label, onclick: () => ask(q.query) })));
  log.scrollTop = log.scrollHeight;
}
function toggleChat(force) {
  chat.open = force ?? !chat.open; $('#chatPanel').hidden = !chat.open; $('#chatBtn').setAttribute('aria-expanded', String(chat.open));
  if (chat.open) { if (!chat.started) { chat.started = true; ask('hello', true); } $('#chatInput').focus(); }
}
$('#chatBtn').addEventListener('click', () => toggleChat());
$('#chatClose').addEventListener('click', () => toggleChat(false));
$('#chatLang').value = chat.lang;
$('#chatLang').addEventListener('change', e => { chat.lang = e.target.value; store.set('f2w-lang', chat.lang); log.replaceChildren(); ask('hello', true); });
$('#chatRole').addEventListener('change', e => { chat.role = e.target.value; log.replaceChildren(); ask('hello', true); });
$('#chatForm').addEventListener('submit', e => { e.preventDefault(); const i = $('#chatInput'); const v = i.value.trim(); if (v) { i.value = ''; ask(v); } });

/* ---------- close dialogs on backdrop click; flash after Google redirect ---------- */
$$('dialog').forEach(d => d.addEventListener('click', e => { if (e.target === d) d.close(); }));
const authParam = new URLSearchParams(location.search).get('auth');
if (authParam) {
  history.replaceState(null, '', location.pathname + location.hash);
  const msgs = { ok: ['Signed in with Google.', ''], error: ['We could not verify your Google account. Please try again.', 'error'], unconfigured: ['Google sign-in is not set up yet. Use the email code instead.', 'error'] };
  if (msgs[authParam]) toast(...msgs[authParam]);
}

/* ---------- welcome video (plays when the site opens, once per browser session) ---------- */
const intro = {
  dlg: $('#introDlg'), vid: $('#introVideo'), snd: $('#introSound'),
  seen() { try { return sessionStorage.getItem('f2w_intro') === '1'; } catch { return false; } },
  mark() { try { sessionStorage.setItem('f2w_intro', '1'); } catch { /* private mode */ } },
  open() {
    if (!this.dlg || this.dlg.open) return;
    this.vid.currentTime = 0; this.vid.muted = true; this.syncSound();
    this.dlg.showModal();
    // Browsers only allow autoplay when muted; the viewer can switch sound on.
    const p = this.vid.play(); if (p && p.catch) p.catch(() => { /* viewer can press play */ });
  },
  syncSound() { this.snd.textContent = this.vid.muted ? '🔊 Turn sound on' : '🔇 Mute'; },
};
if (intro.dlg) {
  intro.snd.addEventListener('click', () => { intro.vid.muted = !intro.vid.muted; intro.syncSound(); if (intro.vid.paused) intro.vid.play().catch(() => {}); });
  $('#introSkip').addEventListener('click', () => intro.dlg.close());
  $('#introReplay').addEventListener('click', () => intro.open());
  intro.vid.addEventListener('ended', () => setTimeout(() => { if (intro.dlg.open) intro.dlg.close(); }, 600));
  intro.dlg.addEventListener('close', () => { intro.vid.pause(); intro.mark(); });
}

(async function init() {
  if (intro.dlg && !intro.seen() && !authParam) intro.open();
  await Promise.all([loadMe(), loadServices(), loadHeroSlots()]);
  if (location.hash === '#dashboard') setView('dashboard');
})();
})();
