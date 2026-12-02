// Small heads-up-display pieces shared by every panel: link lamps, tooltip, boot log.

import { $, h } from './util.js';
import { anchor, mapPointAt } from './tether.js';

const LAMPS = [
  ['orbit', 'ORBIT DATA'],
  ['archive', 'ARCHIVE'],
  ['tasking', 'TASKING'],
  ['imagery', 'IMAGERY'],
  ['intel', 'INTEL'],
  ['ais', 'AIS'],
  ['adsb', 'ADS-B'],
  ['cams', 'CAMERAS'],
  ['quakes', 'QUAKES'],
];
const WORDS = { ok: 'NOMINAL', busy: 'WORKING', warn: 'DEGRADED', down: 'NO LINK', opt: 'NOT SET UP', '': 'STANDBY' };
// 'opt' is an optional extra that has not been set up: worth knowing, but nothing is wrong.
const RANK = { down: 4, warn: 3, busy: 2, ok: 1, opt: 0, '': 0 };
const states = new Map();

// The top bar shows one lamp for every link (the worst state wins); the list is in its drop-down.
export function initLamps() {
  $('#lamps').replaceChildren(...LAMPS.map(([id, label]) => h('div', { class: 'lamp', id: `lamp-${id}` }, h('i'), h('b', null, label), h('span', null, WORDS['']))));
  paintSummary();
}

function paintSummary() {
  const all = [...states.values()];
  const worst = all.reduce((a, s) => (RANK[s] > RANK[a] ? s : a), '');
  const count = (st) => all.filter((s) => s === st).length;
  const lamp = $('#links-lamp'), ct = $('#links-ct'), btn = $('#btn-links');
  if (!lamp) return;
  lamp.className = `lamp-i ${worst}`.trim();
  ct.textContent = worst === 'down' ? `${count('down')} DOWN` : worst === 'warn' ? `${count('warn')} DEGRADED` : '';
  ct.className = `links-ct ${worst}`;
  const up = all.filter((s) => s && s !== 'down' && s !== 'opt').length;
  btn.title = `Data links: ${up} up${count('down') ? `, ${count('down')} down` : ''}${count('warn') ? `, ${count('warn')} degraded` : ''}`
    + `${count('opt') ? `, ${count('opt')} optional extra not set up` : ''}. Click for the list`;
}

/** state: '' (standby) | 'ok' | 'busy' | 'warn' | 'down' | 'opt' (optional, not set up) */
export function setLamp(id, state, note) {
  const el = $(`#lamp-${id}`);
  if (!el) return;
  el.className = `lamp ${state}`.trim();
  el.lastChild.textContent = (note || WORDS[state]).toUpperCase();
  el.title = note || '';
  states.set(id, state);
  paintSummary();
}

const tip = () => $('#tooltip');

export function showTip(x, y, title, sub) {
  const el = tip();
  el.replaceChildren(title, sub ? h('span', { class: 'muted' }, sub) : '');
  el.hidden = false;
  const w = el.offsetWidth, ht = el.offsetHeight;
  el.style.left = `${Math.min(window.innerWidth - w - 8, x + 14)}px`;
  el.style.top = `${Math.max(8, Math.min(window.innerHeight - ht - 8, y - ht - 10))}px`;
}

export function hideTip() {
  tip().hidden = true;
}

// The floating card shared by footprint lists, fire detections and Intel reports.
export function closePicker() {
  const el = $('#picker');
  el.hidden = true;
  el.classList.remove('wide');
}

/**
 * Show the card near a screen point. `where` is the place it describes: [lon, lat], a function
 * giving the current position, null for none, or left out for the map point under (x, y). A card
 * the user has dragged away stays put while it shows the same place.
 */
export function placePicker(x, y, where) {
  const el = $('#picker');
  const stay = anchor(el, where === undefined ? mapPointAt(x, y) : where);
  el.hidden = false;
  hideTip();
  if (stay) return;
  const w = el.offsetWidth, ht = el.offsetHeight;
  el.style.left = `${Math.max(10, Math.min(window.innerWidth - w - 10, x + 12))}px`;
  el.style.top = `${Math.max(70, Math.min(window.innerHeight - ht - 120, y - 20))}px`;
}

export function bootLine(text, cls) {
  const log = $('#boot-log');
  if (!log) return;
  log.append(h('span', { class: cls || '' }, `> ${text}\n`));
}

export function bootDone() {
  const el = $('#boot');
  el.classList.add('done');
  setTimeout(() => el.remove(), 800);
}
