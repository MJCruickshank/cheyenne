// INVESTIGATIONS: a place to assemble what the board has produced into one line of inquiry.
//
// An investigation starts with a question and ends with conclusions. In between sit its traces:
// share cards, graphs and other pictures made on the board, each added with the ADD TO
// INVESTIGATION button beside the product's own save buttons. A new trace waits in the tray on the
// left of the popover. Dragging it into the main space puts it on the line of inquiry, which runs
// from the question through every placed trace, in order, to the conclusions. The cards snap to
// a grid that snakes left to right and back, so the line is always one continuous path; dragging
// a card along it changes the order. Each trace has a title and room for a note on what it shows.
//
// Everything is kept in this browser (invstore.js). Exports are in invexport.js.

import { $, h, toast } from './util.js';
import * as store from './invstore.js';
import { openExport } from './invexport.js';

const CW = 280, HEAD_H = 28, IMG_H = 158, TEXT_H = 86, CH = HEAD_H + IMG_H + TEXT_H;   // a card on the line
const GX = 48, GY = 48, LEAD = 30;                                                     // gaps, and the line's run-in and run-out
const KINDS = { card: 'SHARE CARD', graph: 'GRAPH', timelapse: 'TIME-LAPSE' };
const SVG = 'http://www.w3.org/2000/svg';

let cur = null;                  // { inv, traces: Map(id -> trace) }: the investigation that is open
let list = [];                   // every investigation, newest first
let root = null, lineEl = null, pathEl = null, arrowsEl = null, hintEl = null, trayEl = null, spaceEl = null;
let hooks = {};
let resume = false;              // reopen the popover once the share card it opened is done with
let drag = null;                 // { id, from: 'tray' | 'line', index: slot on the line or null }
let saved = true;                // false when the browser keeps nothing between visits
const els = new Map();           // trace id -> its card on the line
const pending = new Map();       // key -> [timer, fn]: saves waiting for typing to pause

// ---------------------------------------------------------------- model

function later(key, fn) {
  if (pending.has(key)) clearTimeout(pending.get(key)[0]);
  pending.set(key, [setTimeout(() => { pending.delete(key); fn(); }, 400), fn]);
}

/** Makes every waiting save now. They start together, so all are under way if the page is closing. */
function flush() {
  const jobs = [...pending.values()];
  pending.clear();
  return Promise.all(jobs.map(([timer, fn]) => { clearTimeout(timer); return fn(); }));
}

const saveInv = () => later('inv', () => store.putInvestigation(cur.inv));
const saveTrace = (t) => later(`t:${t.id}`, () => store.putTrace(t));

async function load(id) {
  const inv = id && await store.getInvestigation(id);
  if (!inv) return false;
  const traces = new Map((await store.tracesOf(id)).map((t) => [t.id, t]));
  inv.order = (inv.order || []).filter((x) => traces.has(x));
  cur = { inv, traces };
  store.setActiveId(id);
  return true;
}

async function create(title) {
  const by = store.lastByline();
  const inv = { id: store.uid(), title, question: '', conclusions: '', handle: by.handle || '', logo: by.logo || '', order: [], created: Date.now() };
  await store.putInvestigation(inv);
  cur = { inv, traces: new Map() };
  store.setActiveId(inv.id);
}

/** Makes sure an investigation is open: the one last used, else the newest, else a new one. */
async function ensure() {
  if (cur) return;
  saved = await store.persistent();
  if (await load(store.activeId())) return;
  const all = await store.listInvestigations();
  if (!(all.length && await load(all[0].id))) await create('UNTITLED INVESTIGATION');
}

async function thumbOf(blob) {
  const bmp = await createImageBitmap(blob);
  const w = Math.min(560, bmp.width), ht = Math.round((bmp.height * w) / bmp.width);
  const cv = h('canvas', { width: w, height: ht });
  cv.getContext('2d').drawImage(bmp, 0, 0, w, ht);
  const out = { thumb: cv.toDataURL('image/jpeg', 0.82), w: bmp.width, h: bmp.height };
  bmp.close();
  return out;
}

/**
 * Adds a picture to the open investigation as a trace: { kind, title, detail, blob } (or a
 * canvas in place of the blob). It lands in the tray, not yet on the line. Returns the trace.
 */
export async function addTrace({ kind = 'card', title = 'TRACE', detail = '', blob = null, canvas = null }) {
  if (!blob && canvas) blob = await new Promise((r) => canvas.toBlob(r, 'image/png'));
  if (!blob) throw new Error('nothing to add');
  await ensure();
  const t = { id: store.uid(), inv: cur.inv.id, kind, title: String(title).slice(0, 80), detail: String(detail).slice(0, 160), text: '', added: Date.now(), ...(await thumbOf(blob)) };
  await store.addTrace(t, blob);
  await store.putInvestigation(cur.inv);                     // newest first in the picker
  cur.traces.set(t.id, t);
  const isOpen = root && !root.hidden;
  toast(`ADDED TO “${cur.inv.title.toUpperCase()}”${isOpen || resume ? '' : ': OPEN INVESTIGATIONS TO PLACE IT'}`, false, 4000);
  if (isOpen) renderTray();
  return t;
}

/** A button that makes a picture with `make()` ({ kind, title, detail, blob | canvas }) and adds it as a trace. */
export function traceButton(make, attrs = {}) {
  const btn = h('button', { ...attrs, title: 'Add this to the open investigation as a trace', onclick: async () => {
    btn.disabled = true;
    try { const t = await make(); if (t) await addTrace(t); }
    catch (e) { toast(`COULD NOT ADD: ${e.message}`.toUpperCase(), true, 4000); }
    btn.disabled = false;
  } }, 'ADD TO INVESTIGATION');
  return btn;
}

/** Called when a share card closes: back to the popover if it was the one that asked for the card. */
export function resumeInvestigation() {
  if (!resume) return;
  resume = false;
  openInvestigations();
}

// ---------------------------------------------------------------- the line of inquiry

/** The traces shown on the line, in order, with the one being dragged at the slot under the pointer. */
function sequence() {
  const seq = cur.inv.order.filter((id) => !drag || id !== drag.id);
  if (drag && drag.index !== null) seq.splice(Math.min(drag.index, seq.length), 0, drag.id);
  return seq;
}

/** Where `n` cards sit: rows that run left to right, then right to left, so neighbours stay adjacent. */
function grid(n) {
  const width = lineEl.clientWidth;
  const cols = Math.max(1, Math.floor((width + GX) / (CW + GX)));
  const x0 = Math.max(0, (width - (cols * CW + (cols - 1) * GX)) / 2);
  const rows = Math.max(1, Math.ceil(n / cols));
  const slot = (i) => {
    const r = Math.floor(i / cols), c = i % cols;
    return { x: x0 + (r % 2 ? cols - 1 - c : c) * (CW + GX), y: LEAD + r * (CH + GY) };
  };
  return { width, slot, height: 2 * LEAD + rows * CH + (rows - 1) * GY };
}

function syncLine() {
  const seq = sequence(), G = grid(seq.length);
  for (const [id, el] of els) if (!seq.includes(id)) { el.remove(); els.delete(id); }
  seq.forEach((id, i) => {
    let el = els.get(id);
    if (!el) { el = cardEl(cur.traces.get(id)); els.set(id, el); lineEl.append(el); }
    const p = G.slot(i);
    el.style.transform = `translate(${p.x}px, ${p.y}px)`;
    el.classList.toggle('ghost', !!drag && drag.id === id);
    el.querySelector('.n').textContent = String(i + 1).padStart(2, '0');
    const [back, on] = el.querySelectorAll('.mv');
    back.disabled = i === 0; on.disabled = i === seq.length - 1;
  });
  lineEl.style.height = `${G.height}px`;
  hintEl.hidden = seq.length > 0;

  // The line: down from the question, through the middle of every card, down to the conclusions.
  const mid = seq.map((_, i) => { const p = G.slot(i); return [p.x + CW / 2, p.y + CH / 2]; });
  const pts = mid.length ? [[mid[0][0], 0], ...mid, [mid[mid.length - 1][0], G.height]] : [[G.width / 2, 0], [G.width / 2, G.height]];
  pathEl.parentNode.setAttribute('viewBox', `0 0 ${Math.max(1, G.width)} ${G.height}`);
  pathEl.parentNode.style.height = `${G.height}px`;
  pathEl.setAttribute('d', pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' '));
  // An arrowhead in each gap shows which way the inquiry runs.
  const heads = [];
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1], [bx, by] = pts[i];
    let mx = (ax + bx) / 2, my = (ay + by) / 2;
    if (mid.length && i === 1) my = LEAD / 2;
    if (mid.length && i === pts.length - 1) my = G.height - LEAD / 2;
    heads.push(`<path d="M-5 -6 L5 0 L-5 6 Z" transform="translate(${mx.toFixed(1)} ${my.toFixed(1)}) rotate(${(Math.atan2(by - ay, bx - ax) * 180 / Math.PI).toFixed(0)})"/>`);
  }
  arrowsEl.innerHTML = heads.join('');
}

/** Everything that follows a change to which traces are on the line, or their order. */
function changed() {
  saveInv();
  syncLine();
  renderTray();
}

/** The slot a card dropped at (x, y) would take, or null when it is not over the main space. */
function dropIndex(x, y) {
  const space = spaceEl.getBoundingClientRect();
  if (x < space.left || x > space.right || y < space.top || y > space.bottom) return null;
  const r = lineEl.getBoundingClientRect();
  const n = cur.inv.order.filter((id) => id !== drag.id).length + 1, G = grid(n);
  let best = 0, least = Infinity;
  for (let i = 0; i < n; i++) {
    const p = G.slot(i), d = Math.hypot(x - r.left - p.x - CW / 2, y - r.top - p.y - CH / 2);
    if (d < least) { least = d; best = i; }
  }
  return best;
}

/** Starts a drag of a trace from the tray or from the line. Text boxes and buttons are left alone. */
function beginDrag(e, id, from) {
  if (e.button !== 0 || e.target.closest('button, input, textarea, select, a')) return;
  const sx = e.clientX, sy = e.clientY;
  let ghost = null;
  const move = (ev) => {
    if (!ghost) {
      if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 6) return;
      ghost = h('div', { class: 'inv-ghost' }, h('img', { src: cur.traces.get(id).thumb, alt: '' }));
      root.append(ghost);
      root.classList.add('dragging');
      const at = cur.inv.order.indexOf(id);
      drag = { id, from, index: from === 'line' ? at : null };
    }
    ev.preventDefault();
    ghost.style.transform = `translate(${ev.clientX - 80}px, ${ev.clientY - 45}px)`;
    const space = spaceEl.getBoundingClientRect();                       // near the top or bottom edge: scroll the space
    if (ev.clientX > space.left && ev.clientY > space.bottom - 36) spaceEl.scrollTop += 14;
    else if (ev.clientX > space.left && ev.clientY < space.top + 36) spaceEl.scrollTop -= 14;
    const index = dropIndex(ev.clientX, ev.clientY);
    if (index !== drag.index) { drag.index = index; syncLine(); }
  };
  const end = (ev) => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', end);
    window.removeEventListener('pointercancel', end);
    if (!ghost) return;
    ghost.remove();
    root.classList.remove('dragging');
    const d = drag;
    drag = null;
    // Dropped on the space: it takes that slot. Dragged off the line: back to the tray.
    // Let go over the tray having come from the tray, or a cancelled drag: nothing changes.
    if (ev.type === 'pointerup' && !(d.index === null && d.from === 'tray')) {
      const order = cur.inv.order.filter((x) => x !== d.id);
      if (d.index !== null) order.splice(Math.min(d.index, order.length), 0, d.id);
      cur.inv.order = order;
    }
    changed();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
}

function cardEl(t) {
  const step = (by) => {
    const o = cur.inv.order, i = o.indexOf(t.id), j = i + by;
    if (i < 0 || j < 0 || j >= o.length) return;
    o.splice(i, 1); o.splice(j, 0, t.id);
    changed();
  };
  const el = h('div', { class: 'inv-card', dataset: { id: t.id } },
    h('div', { class: 'inv-card-head' },
      h('b', { class: 'n' }),
      h('input', { class: 't', type: 'text', value: t.title, maxlength: 80, 'aria-label': 'Trace title', oninput: (e) => { t.title = e.target.value; saveTrace(t); }, onchange: renderTray }),
      h('button', { class: 'mv', title: 'Earlier in the line', 'aria-label': 'Move earlier in the line', onclick: () => step(-1) }, '◀'),
      h('button', { class: 'mv', title: 'Later in the line', 'aria-label': 'Move later in the line', onclick: () => step(1) }, '▶'),
      h('button', { class: 'x', title: 'Take off the line (it stays in the tray)', 'aria-label': 'Take off the line', onclick: () => { cur.inv.order = cur.inv.order.filter((x) => x !== t.id); changed(); } }, 'X')),
    h('div', { class: 'inv-card-img', title: 'Drag to move along the line' }, h('img', { src: t.thumb, alt: t.title, draggable: 'false' })),
    h('textarea', { maxlength: 600, placeholder: 'WHAT THIS SHOWS, AND WHY IT MATTERS', 'aria-label': 'Notes on this trace', oninput: (e) => { t.text = e.target.value; saveTrace(t); } }, t.text || ''));
  el.addEventListener('pointerdown', (e) => beginDrag(e, t.id, 'line'));
  return el;
}

// ---------------------------------------------------------------- the popover

/** A button that asks once more before it acts. */
function armed(label, title, fn) {
  let timer = null;
  const btn = h('button', { title, onclick: () => {
    if (!timer) { btn.textContent = 'SURE?'; btn.classList.add('warn'); timer = setTimeout(reset, 3000); return; }
    reset();
    fn();
  } }, label);
  const reset = () => { clearTimeout(timer); timer = null; btn.textContent = label; btn.classList.remove('warn'); };
  return btn;
}

function trayCard(t) {
  const at = cur.inv.order.indexOf(t.id);
  const el = h('div', { class: 'inv-tray-card' + (at >= 0 ? ' placed' : ''), dataset: { id: t.id } },
    h('img', { src: t.thumb, alt: '', draggable: 'false', title: 'Drag into the main space' }),
    h('div', { class: 'meta' },
      h('span', { class: 'kind' }, KINDS[t.kind] || 'TRACE'),
      h('b', null, t.title || 'UNTITLED'),
      t.detail ? h('span', { class: 'd' }, t.detail) : null),
    h('div', { class: 'acts' },
      at >= 0 ? h('span', { class: 'at' }, `Nº ${at + 1} ON THE LINE`)
        : h('button', { title: 'Put at the end of the line', onclick: () => { cur.inv.order.push(t.id); changed(); } }, 'PLACE'),
      armed('DELETE', 'Delete this trace from the investigation', async () => {
        cur.inv.order = cur.inv.order.filter((x) => x !== t.id);
        cur.traces.delete(t.id);
        await store.deleteTrace(t.id);
        changed();
      })));
  el.addEventListener('pointerdown', (e) => beginDrag(e, t.id, 'tray'));
  return el;
}

function renderTray() {
  const all = [...cur.traces.values()].sort((a, b) => b.added - a.added);
  const on = cur.inv.order.length;
  trayEl.replaceChildren(...[
    h('div', { class: 'inv-sub' }, 'TRACES', h('span', null, all.length ? `${on} OF ${all.length} ON THE LINE` : 'NONE YET')),
    h('button', { class: 'wide', title: 'Make a share card of the map as it is now, and add it as a trace', onclick: addMapView }, '+ THE MAP VIEW'),
    all.map(trayCard),
    h('p', { class: 'inv-note' }, all.length
      ? 'DRAG A TRACE INTO THE MAIN SPACE, OR PRESS PLACE. DRAG IT ALONG THE LINE TO CHANGE THE ORDER.'
      : 'TRACES ARE PICTURES MADE ON THE BOARD. START WITH THE MAP VIEW ABOVE.'),
    h('p', { class: 'inv-note' }, 'ADD MORE WITH THE “ADD TO INVESTIGATION” BUTTON ON ANY SHARE CARD, NIGHT-LIGHTS OR NDVI GRAPH, OR TIME-LAPSE.'),
    saved ? null : h('p', { class: 'inv-note warn' }, 'THIS BROWSER IS NOT KEEPING DATA: THE INVESTIGATION WILL BE LOST WHEN THE PAGE CLOSES. EXPORT IT BEFORE YOU LEAVE.'),
  ].flat().filter(Boolean));
}

function addMapView() {
  if (!hooks.mapCard) return;
  resume = true;
  close();
  hooks.mapCard();
}

/** A chosen picture as a small square PNG, cropped to its middle. */
async function logoFrom(file) {
  if (!file || !file.type.startsWith('image/')) throw new Error('not an image file');
  const bmp = await createImageBitmap(file), side = Math.min(bmp.width, bmp.height), S = 192;
  const cv = h('canvas', { width: S, height: S });
  cv.getContext('2d').drawImage(bmp, (bmp.width - side) / 2, (bmp.height - side) / 2, side, side, 0, 0, S, S);
  bmp.close();
  return cv.toDataURL('image/png');
}

function byline() {
  const { inv } = cur;
  const keep = () => { store.setLastByline(inv.handle, inv.logo); saveInv(); };
  const file = h('input', { type: 'file', accept: 'image/*', hidden: true, 'aria-label': 'Logo or display picture', onchange: async (e) => {
    try { inv.logo = await logoFrom(e.target.files[0]); keep(); render(); }
    catch (err) { toast(`COULD NOT USE THAT PICTURE: ${err.message}`.toUpperCase(), true, 4000); }
  } });
  return h('div', { class: 'inv-byline' },
    h('button', { class: 'inv-logo', title: 'Your logo or display picture, shown on every export', 'aria-label': 'Choose a logo or display picture', onclick: () => file.click() },
      inv.logo ? h('img', { src: inv.logo, alt: 'Your logo' }) : 'LOGO'),
    file,
    h('input', { class: 'inv-handle', type: 'text', value: inv.handle, maxlength: 40, placeholder: '@YOUR HANDLE', 'aria-label': 'Your social media handle', spellcheck: 'false',
      oninput: (e) => { inv.handle = e.target.value.trim(); keep(); } }),
    inv.logo ? h('button', { class: 'x', title: 'Remove the picture', 'aria-label': 'Remove the picture', onclick: () => { inv.logo = ''; keep(); render(); } }, 'X') : null);
}

function render() {
  const { inv } = cur;
  els.clear();
  const pick = h('select', { 'aria-label': 'Open another investigation', title: 'Open another investigation', onchange: async (e) => { await flush(); await load(e.target.value); render(); } },
    list.map((i) => h('option', { value: i.id, selected: i.id === inv.id }, ((i.id === inv.id ? inv.title : i.title) || 'UNTITLED').toUpperCase())));
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', 'inv-path');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  pathEl = document.createElementNS(SVG, 'path');
  arrowsEl = document.createElementNS(SVG, 'g');
  svg.append(pathEl, arrowsEl);
  hintEl = h('div', { class: 'inv-hint' }, 'DRAG TRACES HERE TO BUILD THE LINE OF INQUIRY');
  lineEl = h('div', { class: 'inv-line' }, svg, hintEl);
  trayEl = h('aside', { class: 'inv-tray', 'aria-label': 'Traces' });
  spaceEl = h('div', { class: 'inv-space' },
    h('div', { class: 'inv-top' },
      h('input', { class: 'inv-title', type: 'text', value: inv.title, maxlength: 80, placeholder: 'INVESTIGATION TITLE', 'aria-label': 'Investigation title',
        oninput: (e) => { inv.title = e.target.value; saveInv(); const o = pick.querySelector('option:checked'); if (o) o.textContent = (inv.title || 'UNTITLED').toUpperCase(); } }),
      byline()),
    h('section', { class: 'inv-block' },
      h('label', { for: 'inv-question' }, 'THE QUESTION'),
      h('textarea', { id: 'inv-question', maxlength: 400, rows: 2, placeholder: 'WHAT IS THIS INVESTIGATION TRYING TO FIND OUT?', oninput: (e) => { inv.question = e.target.value; saveInv(); } }, inv.question || '')),
    lineEl,
    h('section', { class: 'inv-block' },
      h('label', { for: 'inv-conclusions' }, 'CONCLUSIONS'),
      h('textarea', { id: 'inv-conclusions', maxlength: 1500, rows: 4, placeholder: 'WHAT THE TRACES SHOW, HOW SURE YOU ARE, AND WHAT IS STILL UNKNOWN', oninput: (e) => { inv.conclusions = e.target.value; saveInv(); } }, inv.conclusions || '')));
  root.replaceChildren(h('div', { class: 'inv-box panel' },
    h('div', { class: 'panel-head' },
      h('span', { id: 'inv-heading' }, 'INVESTIGATIONS'),
      h('div', { class: 'inv-tools' },
        pick,
        h('button', { title: 'Start a new investigation', onclick: async () => { await flush(); await create('UNTITLED INVESTIGATION'); list = await store.listInvestigations(); render(); root.querySelector('.inv-title').select(); } }, 'NEW'),
        armed('DELETE', 'Delete this investigation and its traces', async () => {
          pending.clear();
          await store.deleteInvestigation(inv.id);
          cur = null;
          await ensure();
          list = await store.listInvestigations();
          render();
        }),
        h('button', { class: 'primary', title: 'Make images or a PDF of this investigation', onclick: async () => { await flush(); openExport(cur.inv, cur.inv.order.map((id) => cur.traces.get(id))); } }, 'EXPORT'),
        h('button', { class: 'x', title: 'Close (Esc)', 'aria-label': 'Close', onclick: close }, 'X'))),
    h('div', { class: 'inv-body' }, trayEl, spaceEl)));
  renderTray();
  syncLine();
}

function onKey(e) {
  if (e.key !== 'Escape' || drag || !$('#modal').hidden) return;
  e.stopPropagation();
  close();
}

function close() {
  if (!root || root.hidden) return;
  root.hidden = true;
  document.removeEventListener('keydown', onKey, true);
  flush();
}

/** Opens the popover on the investigation last worked on. */
export async function openInvestigations() {
  await ensure();
  list = await store.listInvestigations();
  if (!root) {
    root = h('div', { id: 'inv', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'inv-heading', hidden: true });
    root.addEventListener('pointerdown', (e) => { if (e.target === root) close(); });
    document.body.append(root);
    new ResizeObserver(() => { if (!root.hidden && lineEl && lineEl.isConnected) syncLine(); }).observe(root);
    window.addEventListener('pagehide', flush);
    document.addEventListener('visibilitychange', () => { if (document.hidden) flush(); });
  }
  root.hidden = false;
  render();
  document.addEventListener('keydown', onKey, true);
}

export function initInvestigations(h_ = {}) {
  hooks = h_;
  for (const id of ['#btn-inv', '#btn-inv-menu']) { const b = $(id); if (b) b.addEventListener('click', openInvestigations); }
}
