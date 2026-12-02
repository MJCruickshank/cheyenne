// Keyboard use: single-key shortcuts for the main controls, and Enter or Space on any list row
// that opens something with a click. The guide (guide.js) lists SHORTCUTS.

import { toggleLegend } from './legend.js';
import { openGuide } from './guide.js';
import { $, toast } from './util.js';

const click = (sel) => () => { const el = $(sel); if (el) el.click(); };

/** Flip a layer from its panel switch and say what happened. */
const layer = (block, name) => () => {
  const btn = $(`${block} .ov-head .lampbtn`);
  if (!btn) return;
  btn.click();
  const now = $(`${block} .ov-head .lampbtn`);
  toast(`${name} ${now && now.getAttribute('aria-pressed') === 'true' ? 'ON' : 'OFF'}`);
};

const tab = (name) => () => {
  $(`#tab-${name}`).click();
  document.body.classList.add('drawer-open');            // on a phone, the panel opens as a drawer
};

// [key, label, what it does, action]
export const SHORTCUTS = [
  ['?', '?', 'This guide', () => openGuide()],
  ['/', '/', 'Find a place or coordinates', () => { const i = $('#gaz-input'); i.focus(); i.select(); }],
  ['k', 'K', 'Map key on or off', () => toggleLegend()],
  ['1', '1', 'Trackable assets panel', tab('assets')],
  ['2', '2', 'Intel panel', tab('intel')],
  ['3', '3', 'Layers panel', tab('layers')],
  ['a', 'A', 'Aircraft on or off', layer('#adsb-block', 'AIRCRAFT')],
  ['s', 'S', 'Ships on or off', layer('#ais-block', 'SHIPS')],
  ['f', 'F', 'Fires on or off', layer('#firms-block', 'FIRES')],
  ['e', 'E', 'Earthquakes on or off', layer('#quake-block', 'EARTHQUAKES')],
  ['c', 'C', 'Live cameras on or off', layer('#ground-block', 'CAMERAS')],
  ['v', 'V', 'Vector board', click('#btn-base-vector')],
  ['i', 'I', 'Satellite imagery', click('#btn-base-imagery')],
  ['m', 'M', 'METEO weather', click('#btn-base-meteo')],
  ['[', '[', 'Board clock back one hour', click('.timectl [data-jump="-3600"]')],
  [']', ']', 'Board clock forward one hour', click('.timectl [data-jump="3600"]')],
  ['l', 'L', 'Board clock back to live', click('#btn-live')],
  ['g', 'G', 'Grid on or off', click('#btn-grat')],
  ['n', 'N', 'Night shading on or off', click('#btn-night')],
  ['r', 'R', 'Measure a distance', click('#btn-ruler')],
  ['Escape', 'ESC', 'Close the open menu, card or viewer', null],
];

// Rows built as plain elements with click handlers: give them a tab stop and a button role.
const ROWS = '.row-c, .irow, .res, .satrow, .bd-row, .g-top, .chip, .ly-text';

function makeFocusable(root) {
  const list = root.matches && root.matches(ROWS) ? [root] : [];
  if (root.querySelectorAll) list.push(...root.querySelectorAll(ROWS));
  for (const el of list) {
    if (!el.hasAttribute('tabindex')) el.tabIndex = 0;
    if (!el.hasAttribute('role')) el.setAttribute('role', 'button');
  }
}

const typing = (el) => el && (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable);

export function initKeys() {
  makeFocusable(document.body);
  new MutationObserver((records) => {
    for (const r of records) for (const n of r.addedNodes) if (n.nodeType === 1) makeFocusable(n);
  }).observe(document.body, { childList: true, subtree: true });

  document.addEventListener('keydown', (e) => {
    // Enter or Space on a focused row acts like a click.
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches(ROWS) && e.target === document.activeElement) {
      e.preventDefault();
      e.target.click();
      return;
    }
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || typing(document.activeElement)) return;
    // While a dialog is open only its own keys apply, except the guide itself.
    const dialog = !$('#modal').hidden || document.body.classList.contains('guide-open');
    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    const hit = SHORTCUTS.find(([k]) => k === key);
    if (!hit || !hit[3] || (dialog && key !== '?')) return;
    e.preventDefault();
    hit[3]();
  });
}
