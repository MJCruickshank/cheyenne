// The guide: numbered markers on the board's main controls, a panel that says what each one does,
// and the keyboard shortcuts. It opens by itself the first time the board is used, and from ? later.

import { SHORTCUTS } from './keys.js';
import { $, h } from './util.js';

const SEEN = 'cheyenne.guide';
const phone = () => window.matchMedia('(max-width: 820px)').matches;

// [anchor selector, title, text]. Anchors that are not on screen (a narrow window, a closed panel) are skipped.
const STOPS = [
  ['#btn-links', 'LINKS', 'The health of every data feed in one lamp. Amber or red means a feed is degraded or down: open it for the list.'],
  ['#gazetteer', 'LOCATE', 'Fly to a place name, or type coordinates such as 50.45, 30.52.'],
  ['#clock', 'BOARD TIME', 'The time the board shows, in UTC. Amber means you have stepped away from live.'],
  ['#time-group', 'TIME STEPS', 'Step back or forward. Satellites, tracks, night and METEO weather follow; LIVE returns to now.'],
  ['#btn-base-vector', 'VISUALISATION', 'The vector board, satellite imagery or METEO weather (geostationary images, wind and temperature).'],
  ['#btn-options', 'OPTIONS', 'Grid, night shading, scanlines, clock speed and the ruler.'],
  ['#btn-card', 'CARD', 'Turn the current view into an image to post, with credits and a suggested caption.'],
  ['#btn-inv', 'INVESTIGATIONS', 'Collect cards and graphs as traces, arrange them into a line of inquiry from a question to your conclusions, and export it as images or a PDF.'],
  ['#roster .panel-tabs', 'PANELS', 'Trackable assets (satellites, ships, aircraft, cameras, fires and earthquakes), the Intel monitor, and every layer on the map.'],
  ['#mnav', 'PANELS', 'Open the trackable assets, Intel and layers panels, and the map key.'],
  ['#globe', 'THE GLOBE', 'Drag to turn it, scroll or pinch to zoom. Click anything for details. Right-click (or press and hold) for weather, measuring and notes.'],
  ['#timeline', 'TIMELINE', 'Past and planned acquisitions of the selected constellation. Click one to see it.'],
  ['#legend', 'KEY', 'What the colours and symbols on the map mean, for whatever is switched on.'],
];

let layer = null;

function visible(el) {
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width < 4 || r.height < 4 || getComputedStyle(el).visibility === 'hidden') return null;
  if (r.right < 0 || r.bottom < 0 || r.left > innerWidth || r.top > innerHeight) return null;
  return r;
}

/** Where a stop's number goes: under top-bar controls, beside panels, in the middle of the globe. */
function spotFor(sel, r) {
  if (sel === '#globe') {
    const left = $('#roster') && visible($('#roster')) ? $('#roster').getBoundingClientRect().right : 0;
    const right = Math.min(innerWidth, $('#guide-box') ? $('#guide-box').getBoundingClientRect().left : innerWidth);
    return { x: (left + right) / 2, y: innerHeight * 0.45, box: null };
  }
  if (r.top < 80 && r.height < 70) return { x: r.left + r.width / 2, y: r.bottom + 14, box: r };
  if (r.bottom > innerHeight - 70) return { x: r.left + r.width / 2, y: r.top - 14, box: r };
  return { x: r.left + Math.min(r.width - 14, 26), y: r.top + 16, box: r };
}

export function closeGuide(seen = true) {
  if (!layer) return;
  layer.remove();
  layer = null;
  document.body.classList.remove('guide-open');
  removeEventListener('resize', place);
  if (!seen) return;
  try { localStorage.setItem(SEEN, 'seen'); } catch { /* private mode */ }
  const btn = $('#btn-guide');
  if (btn && !phone()) btn.focus();
}

function place() {
  if (!layer) return;
  const marks = layer.querySelector('.gd-marks');
  marks.replaceChildren();
  const panel = layer.querySelector('#guide-box').getBoundingClientRect();
  const underPanel = (x, y) => x > panel.left && x < panel.right && y > panel.top && y < panel.bottom;
  let n = 0;
  for (const li of layer.querySelectorAll('.gd-list li')) {
    const sel = li.dataset.sel;
    const r = visible($(sel));
    li.hidden = !r;
    if (!r) continue;
    n += 1;
    li.querySelector('.gd-n').textContent = n;
    const { x, y, box } = spotFor(sel, r);
    if (underPanel(x, y)) continue;                      // covered by the guide itself (a phone): the list still has it
    if (box) marks.append(h('div', { class: 'gd-frame', style: { left: `${box.left - 3}px`, top: `${box.top - 3}px`, width: `${box.width + 6}px`, height: `${box.height + 6}px` } }));
    marks.append(h('div', { class: 'gd-pin', style: { left: `${x}px`, top: `${y}px` } }, String(n)));
  }
}

export function openGuide() {
  if (layer) { closeGuide(); return; }
  document.querySelectorAll('.dropdown > button.open').forEach((b) => b.click());
  const keys = SHORTCUTS.map(([, label, what]) => h('div', { class: 'gd-key' }, h('kbd', null, label), h('span', null, what)));
  layer = h('div', { id: 'guide', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'gd-title' },
    h('div', { class: 'gd-marks', 'aria-hidden': 'true' }),
    h('section', { id: 'guide-box', class: 'panel' },
      h('div', { class: 'panel-head' }, h('span', { id: 'gd-title' }, 'FIELD GUIDE'), h('button', { class: 'x', title: 'Close (Esc)', onclick: closeGuide }, 'X')),
      h('div', { class: 'panel-body' },
        h('p', { class: 'gd-intro' }, 'Cheyenne puts open data on one globe: satellites and their imagery, ships, aircraft, live cameras, fires, earthquakes, weather and Intel reports. The numbers on the board match this list.'),
        h('ol', { class: 'gd-list' }, STOPS.map(([sel, title, text]) => h('li', { 'data-sel': sel }, h('b', { class: 'gd-n' }), h('div', null, h('strong', null, title), h('span', null, text))))),
        h('div', { class: 'gd-sub' }, 'KEYBOARD'),
        h('div', { class: 'gd-keys' }, keys),
        h('div', { class: 'gd-sub' }, 'TIPS'),
        h('ul', { class: 'gd-tips' },
          h('li', null, 'Start with a heading under Trackable Assets: each section opens to show its layers.'),
          h('li', null, 'The address bar keeps the view, so a bookmark or a shared link reopens it.'),
          h('li', null, 'Everything here is open data. Each layer credits its source, and share cards carry the credits.'))),
      h('div', { class: 'g-foot' }, h('div', { class: 'g-actions' },
        h('span', { class: 'gd-again' }, phone() ? 'OPEN AGAIN FROM OPTIONS > GUIDE' : 'OPEN AGAIN WITH ? OR OPTIONS > GUIDE'),
        h('button', { class: 'primary', onclick: closeGuide }, 'GOT IT')))));
  layer.addEventListener('mousedown', (e) => { if (e.target === layer) closeGuide(); });
  document.body.append(layer);
  document.body.classList.add('guide-open');
  addEventListener('resize', place);
  requestAnimationFrame(place);
  layer.querySelector('#guide-box .primary').focus();
}

/** Show the guide the first time, once the board is up and no other dialog is in the way. */
export function initGuide() {
  for (const id of ['#btn-guide', '#btn-guide-menu']) { const b = $(id); if (b) b.addEventListener('click', () => openGuide()); }
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && layer) { e.stopPropagation(); closeGuide(); } });
  let seen = 'seen';
  try { seen = localStorage.getItem(SEEN); } catch { /* private mode: do not nag */ }
  if (seen === 'seen') return;
  // Intel asks its own first-run question in a dialog: the guide steps aside for it and comes back after.
  const started = Date.now();
  let quiet = 0;
  const wait = setInterval(() => {
    let done = false;
    try { done = localStorage.getItem(SEEN) === 'seen'; } catch { /* keep waiting */ }
    if (done || Date.now() - started > 180000) { clearInterval(wait); return; }
    const dialog = !$('#modal').hidden;
    if (dialog && layer) { closeGuide(false); quiet = 0; return; }
    quiet = !dialog && !$('#boot') ? quiet + 1 : 0;
    if (!layer && quiet >= 5) openGuide();             // three seconds with nothing else asking
  }, 600);
}
