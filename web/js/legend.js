// The map key: one panel that explains whatever is switched on. METEO paints its own section
// (#wx-legend, see meteo.js); this module adds aircraft, ships, Intel, fires, earthquakes and cameras.

import { on } from './state.js';
import { adsb, CLASSES, ALT_STOPS, classIcons } from './adsb.js';
import { ais, CATS as SHIP_CATS, COV_STOPS, shipIcons } from './ais.js';
import { firms } from './firms.js';
import { quakes, AGE_COLOURS, NOT_QUAKE } from './quakes.js';
import { cams } from './ground.js';
import { intelKey } from './intel.js';
import { KIND_LABEL, KIND_COLOUR } from './camplayer.js';
import { $, h, toast } from './util.js';

const STORE = 'cheyenne.legend', SHOWN = 'cheyenne.legend.shown';
const phone = () => window.matchMedia('(max-width: 820px)').matches;
let open = true, shown = true, frame = 0;      // open: unfolded; shown: on the map at all

function remember() {
  try {
    localStorage.setItem(STORE, open ? 'open' : 'closed');
    localStorage.setItem(SHOWN, shown ? 'on' : 'off');
  } catch { /* private mode */ }
}

// ---------------------------------------------------------------- pieces

const sw = (colour, shape = '') => h('i', { class: `lg-sw ${shape}`.trim(), style: { '--c': colour }, 'aria-hidden': 'true' });
const item = (mark, label) => h('span', { title: label }, mark, label);
const items = (list) => h('div', { class: 'lg-items' }, list);
const note = (text) => h('div', { class: 'lg-note' }, text);

/** A colour bar with labels spread under it. */
function ramp(colours, labels, unit) {
  return h('div', { class: 'lg-ramp' },
    h('i', { style: { background: `linear-gradient(90deg, ${colours.join(', ')})` } }),
    h('div', null, labels.map((t) => h('span', null, t))),
    unit ? note(unit) : '');
}

function section(title, kids) {
  return h('div', { class: 'lg-sec' }, h('div', { class: 'lg-sec-head' }, title), kids);
}

// ---------------------------------------------------------------- sections

function aircraft() {
  if (!adsb.on) return null;
  const body = adsb.colour === 'alt'
    ? [ramp(ALT_STOPS.map(([a, c]) => `${c} ${(a / 40000) * 100}%`), ['0', '10K', '20K', '30K', '40K FT'], 'COLOUR: ALTITUDE')]
    : [items(CLASSES.map(([label, c], k) => (adsb.hidden.has(k) ? null : item(h('img', { src: classIcons[k], alt: '' }), label))).filter(Boolean))];
  body.push(note(`RED RING: EMERGENCY SQUAWK${adsb.trails ? '. LINE: LAST TEN MINUTES' : ''}`));
  return section('AIRCRAFT', body);
}

function ships() {
  if (!ais.on || (!ais.ships && !ais.cov)) return null;
  const body = [];
  if (ais.ships) {
    body.push(items(SHIP_CATS.map(([label, c], k) => (ais.hidden.has(k) ? null
      : item(shipIcons[k] ? h('img', { src: shipIcons[k], alt: '' }) : sw(c), label))).filter(Boolean)));
    if (ais.moving) body.push(note('ONLY SHIPS UNDER WAY'));
  }
  if (ais.cov) body.push(ramp(COV_STOPS.map(([, c]) => c), ['0.1', '1', '10', '100', '1000'], 'COVERAGE: REPORTS PER HOUR IN EACH 0.5° CELL'));
  return section('SHIPS (AIS)', body);
}

function intelSection() {
  const k = intelKey();
  if (!k || !k.cats.length) return null;
  return section('INTEL REPORTS', [
    items(k.cats.map(([label, url]) => item(h('img', { src: url, alt: '' }), label))),
    k.rings ? note('SHADED RING: PLACED ONLY TO A DISTRICT OR REGION, OR AN ESTIMATE') : '',
  ]);
}

function fires() {
  if (!firms.on) return null;
  return section('FIRES (FIRMS)', [
    ramp(['#ffb300', '#ff7a1a 30%', '#ff3b30 62%', '#fff1e6'], ['0', '8', '40', '250+ MW']),
    note('COLOUR: FIRE RADIATIVE POWER OF EACH DETECTION'),
  ]);
}

function earthquakes() {
  if (!quakes.on) return null;
  const ages = [['UNDER 1 H'], ['UNDER 1 DAY'], ['UNDER 1 WEEK'], ['OLDER']].map(([t], i) => item(sw(AGE_COLOURS[i][1]), t));
  return section('EARTHQUAKES', [
    items([...ages, item(sw(NOT_QUAKE), 'BLAST OR OTHER')]),
    h('div', { class: 'lg-sizes' }, [['M3', 6], ['M5', 11], ['M7', 17]].map(([t, d]) =>
      h('span', null, h('i', { class: 'lg-sw', style: { '--c': 'transparent', width: `${d}px`, height: `${d}px`, border: '1px solid var(--ink-dim)' } }), t))),
    note('SIZE: MAGNITUDE. LIGHT OUTLINE: M5 AND ABOVE'),
  ]);
}

function cameras() {
  if (!cams.on) return null;
  const shape = ['', 'ring', 'small'];
  return section('LIVE CAMERAS', [
    items(KIND_LABEL.map((t, i) => item(sw(KIND_COLOUR[i], shape[i]), t))),
    note('NUMBERED CIRCLE: A GROUP. BLUE EDGE IF ANY HAS LIVE VIDEO'),
  ]);
}

// ---------------------------------------------------------------- panel

function paint() {
  frame = 0;
  const el = $('#legend');
  if (!el) return 0;
  const parts = [aircraft(), ships(), intelSection(), fires(), earthquakes(), cameras()].filter(Boolean);
  $('#lg-layers').replaceChildren(...parts);
  const wx = $('#wx-legend');
  const meteo = wx && !wx.hidden;
  const names = [meteo ? 'METEO' : null, ...parts.map((p) => p.firstChild.textContent.replace(/ \(.*\)$/, ''))].filter(Boolean);
  el.hidden = !names.length || !shown;
  el.classList.toggle('closed', !open);
  const opt = $('#btn-key');
  if (opt) { opt.classList.toggle('on', shown); opt.setAttribute('aria-checked', String(shown)); }
  $('#legend-head').setAttribute('aria-expanded', String(open));
  $('#legend-sum').textContent = open ? '' : names.join(' · ');
  const nav = document.querySelector('#mnav [data-pane="key"]');
  if (nav) nav.classList.toggle('on', open && !el.hidden);
  return names.length;
}

/** Repaint once the current round of events has settled. */
export function paintLegend() {
  if (!frame) frame = requestAnimationFrame(paint);
}

/** Put the key on the map (unfolded) or take it off. With no argument: a folded or removed key
 *  comes back open, an open one is removed. */
export function toggleLegend(want) {
  shown = want === undefined ? !(shown && open) : want;
  if (shown) open = true;
  remember();
  const any = paint();
  if (shown && !any) toast('NOTHING ON THE MAP NEEDS A KEY YET');
  if (!shown) toast('KEY REMOVED: K OR OPTIONS > KEY BRINGS IT BACK');
}

/** Fold the key to its heading, or unfold it. */
function fold() {
  open = !open;
  remember();
  paint();
}

export function initLegend() {
  let saved = null;
  try { saved = localStorage.getItem(STORE); } catch { /* private mode */ }
  open = saved ? saved === 'open' : !phone();
  try { shown = localStorage.getItem(SHOWN) !== 'off'; } catch { /* private mode */ }
  $('#legend-body').append(h('div', { id: 'lg-layers' }));
  $('#legend-head').addEventListener('click', fold);
  $('#legend-close').addEventListener('click', () => toggleLegend(false));
  const opt = $('#btn-key');
  if (opt) opt.addEventListener('click', () => toggleLegend());
  for (const ev of ['adsb', 'ais', 'firms', 'quakes', 'cams', 'intel', 'intel-map', 'meteo', 'basemap']) on(ev, paintLegend);
  paint();
}
