// EARTHQUAKES: the USGS real-time earthquake feeds as a board overlay, and alerts for large
// earthquakes worldwide. The feeds allow browsers to fetch them directly and refresh each minute.
// Alerts run whenever the board is open, whether or not the overlay is shown.

import { emit } from './state.js';
import { map, setData } from './globe.js';
import { ANCHOR_OVERLAY, INK } from './basemap.js';
import { setTarget } from './mission.js';
import { setLamp, placePicker, closePicker } from './hud.js';
import { $, h, stamp, fmtPos, toast } from './util.js';

const FEED = 'https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/';
const WINDOWS = [['hour', 'HOUR'], ['day', 'DAY'], ['week', 'WEEK'], ['month', 'MONTH']];
const MINS = [['all', 'ALL'], ['2.5', 'M2.5+'], ['4.5', 'M4.5+']];
const THRESHOLDS = [[0, 'OFF'], [5, 'M5+'], [6, 'M6+'], [7, 'M7+']];
const ALERT_FEED = '4.5_day';
const ALERT_POLL_MS = 60000;
const ALERT_LOOKBACK_MS = 3 * 3600000;    // on opening the board, alert for unseen quakes this recent
const CARD_MS = 90000;
const AGE_COLOURS = [[1, '#ff453a'], [24, '#ff9f43'], [168, '#ffd27a'], [Infinity, '#b8a77a']];
const PAGER = { green: '#6fdc8c', yellow: '#ffd27a', orange: '#ff9f43', red: '#ff453a' };
const PAGER_TEXT = {
  green: 'GREEN: LITTLE OR NO DAMAGE EXPECTED', yellow: 'YELLOW: LOCAL DAMAGE OR CASUALTIES POSSIBLE',
  orange: 'ORANGE: SIGNIFICANT DAMAGE OR CASUALTIES LIKELY', red: 'RED: EXTENSIVE DAMAGE OR CASUALTIES PROBABLE',
};
const NOT_QUAKE = '#c49cff';             // explosions, quarry blasts and other non-earthquake events

const store = (() => { try { return window.localStorage; } catch { return null; } })();
const load = (k, d) => { try { const v = store && store.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } };
const save = (k, v) => { try { if (store) store.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable */ } };

const prefs = load('cy-quake-alerts', { th: 5, sound: true, desk: false });
export const quakes = {
  on: false, win: 'day', min: '2.5', busy: false, error: null, list: [], generated: null,
  th: prefs.th, sound: prefs.sound, desk: prefs.desk, alertError: null, lastAlert: null,
};

let refreshTimer = null, request = 0, pulseTimer = null;
const seen = load('cy-quake-seen', {});        // event id -> time first seen (ms)
let firstAlertPoll = true;

// ---------------------------------------------------------------- data

function slim(f) {
  const p = f.properties, [lon, lat, depth] = f.geometry.coordinates;
  return {
    id: f.id, ids: (p.ids || '').split(',').filter(Boolean), m: p.mag, mt: p.magType, t: p.time, up: p.updated,
    place: p.place || '', lon, lat, depth, type: p.type || 'earthquake', alert: p.alert, tsunami: p.tsunami,
    felt: p.felt, mmi: p.mmi, cdi: p.cdi, sig: p.sig, status: p.status, net: p.net, url: p.url,
  };
}

async function fetchFeed(name) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 45000);
  try {
    const r = await fetch(`${FEED}${name}.geojson`, { signal: ctl.signal, cache: 'no-cache' });
    if (!r.ok) throw new Error(`USGS HTTP ${r.status}`);
    const d = await r.json();
    if (!d || !Array.isArray(d.features)) throw new Error('unexpected reply from USGS');
    return { generated: d.metadata && d.metadata.generated, list: d.features.filter((f) => f.geometry && typeof f.properties.mag === 'number').map(slim) };
  } finally {
    clearTimeout(timer);
  }
}

const feedName = () => `${quakes.min}_${quakes.win}`;

async function refresh() {
  if (!quakes.on) return;
  const mine = ++request;
  quakes.busy = true;
  render();
  try {
    const res = await fetchFeed(feedName());
    if (mine !== request || !quakes.on) return;
    quakes.list = res.list; quakes.generated = res.generated; quakes.error = null;
    draw();
  } catch (e) {
    if (mine !== request) return;
    quakes.error = e.name === 'AbortError' ? 'USGS DID NOT ANSWER' : e.message;
  }
  quakes.busy = false;
  render();
  emit('quakes');
}

const ageColour = ['step', ['get', 'age'], ...AGE_COLOURS.slice(0, -1).flatMap(([hrs, c], i) => (i === 0 ? [c, hrs] : [c, hrs])), AGE_COLOURS[AGE_COLOURS.length - 1][1]];

function draw() {
  const now = Date.now();
  setData('cy-quakes', quakes.list.map((q) => ({
    type: 'Feature', geometry: { type: 'Point', coordinates: [q.lon, q.lat] },
    properties: { id: q.id, m: q.m, age: (now - q.t) / 3600000, nq: q.type !== 'earthquake' ? 1 : 0, lb: q.m >= 4.5 ? `M${q.m.toFixed(1)}` : '' },
  })));
  const recent = quakes.list.filter((q) => now - q.t < 3600000);
  setData('cy-quakes-pulse', recent.map((q) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [q.lon, q.lat] }, properties: { m: q.m } })));
  clearInterval(pulseTimer);
  if (recent.length && quakes.on) {
    pulseTimer = setInterval(() => {
      if (!map.getLayer('cy-quakes-pulse')) return;
      const phase = (Date.now() % 1800) / 1800;
      map.setPaintProperty('cy-quakes-pulse', 'circle-radius', ['+', ['*', ['get', 'm'], 2.4], 30 * phase]);
      map.setPaintProperty('cy-quakes-pulse', 'circle-stroke-opacity', 0.9 * (1 - phase));
    }, 80);
  }
}

// ---------------------------------------------------------------- map layers

function addLayers() {
  const empty = { type: 'FeatureCollection', features: [] };
  map.addSource('cy-quakes', { type: 'geojson', data: empty });
  map.addSource('cy-quakes-pulse', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-quakes-pulse', type: 'circle', source: 'cy-quakes-pulse', layout: { visibility: 'none' },
    paint: { 'circle-radius': 12, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ff453a', 'circle-stroke-width': 1.6 } }, ANCHOR_OVERLAY);
  // radius grows with magnitude (each step of 1 is about ten times the shaking amplitude)
  const r = (k) => ['interpolate', ['exponential', 1.6], ['get', 'm'], 0, 1.5 * k, 3, 3.5 * k, 5, 8 * k, 7, 17 * k, 9, 32 * k];
  map.addLayer({ id: 'cy-quakes', type: 'circle', source: 'cy-quakes', layout: { visibility: 'none', 'circle-sort-key': ['get', 'm'] },
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 1, r(0.7), 5, r(1), 10, r(1.4)],
      'circle-color': ['case', ['==', ['get', 'nq'], 1], NOT_QUAKE, ageColour],
      'circle-opacity': ['interpolate', ['linear'], ['get', 'age'], 0, 0.85, 168, 0.55, 720, 0.4],
      'circle-stroke-color': ['case', ['>=', ['get', 'm'], 5], '#fff1e6', 'rgba(1,6,8,0.85)'],
      'circle-stroke-width': ['case', ['>=', ['get', 'm'], 5], 1.2, 0.8],
    } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-quakes-label', type: 'symbol', source: 'cy-quakes', minzoom: 2.5, filter: ['>=', ['get', 'm'], 4.5], layout: {
    visibility: 'none', 'text-field': ['get', 'lb'], 'text-font': ['Noto Sans Regular'], 'text-size': 9.5,
    'text-anchor': 'left', 'text-offset': [1.1, 0], 'text-optional': true, 'symbol-sort-key': ['-', 10, ['get', 'm']],
  }, paint: { 'text-color': INK.white, 'text-halo-color': INK.halo, 'text-halo-width': 1.4 } }, ANCHOR_OVERLAY);
}

function setVisible(v) {
  for (const id of ['cy-quakes', 'cy-quakes-label', 'cy-quakes-pulse']) map.setLayoutProperty(id, 'visibility', v ? 'visible' : 'none');
}

export function setQuakes(patch) {
  const was = quakes.on;
  Object.assign(quakes, patch);
  setVisible(quakes.on);
  clearInterval(refreshTimer);
  if (!quakes.on) {
    request += 1; quakes.busy = false; quakes.list = [];
    clearInterval(pulseTimer);
    setData('cy-quakes', []); setData('cy-quakes-pulse', []);
    render(); emit('quakes');
    return;
  }
  refreshTimer = setInterval(() => { if (!document.hidden) refresh(); }, quakes.win === 'hour' || quakes.win === 'day' ? 60000 : 300000);
  if (!was || 'win' in patch || 'min' in patch) refresh();
  render(); emit('quakes');
}

// ---------------------------------------------------------------- globe interaction

export function quakeAt(point) {
  if (!quakes.on) return null;
  const pad = 6;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]], { layers: ['cy-quakes'] });
  if (!hit.length) return null;
  hit.sort((a, b) => b.properties.m - a.properties.m);
  return hit[0];
}

const ago = (ms) => {
  const s = Math.max(0, (Date.now() - ms) / 1000);
  return s < 90 ? `${Math.round(s)} S AGO` : s < 5400 ? `${Math.round(s / 60)} MIN AGO` : s < 172800 ? `${(s / 3600).toFixed(1)} H AGO` : `${Math.round(s / 86400)} D AGO`;
};
const kind = (q) => (q.type === 'earthquake' ? 'EARTHQUAKE' : q.type.toUpperCase());
const byId = (id) => quakes.list.find((q) => q.id === id);

export function describeQuake(f) {
  const q = byId(f.properties.id);
  if (!q) return { title: `M${f.properties.m}`, sub: '' };
  return { title: `M${q.m.toFixed(1)} ${kind(q)}`, sub: `${q.place.toUpperCase()}  ${ago(q.t)}  ${q.depth.toFixed(0)} KM DEEP` };
}

const roman = (v) => ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII'][Math.max(1, Math.min(12, Math.round(v))) - 1];

export function openQuake(id, x, y, q = byId(id)) {
  if (!q) return;
  const fact = (k, v, cls) => (v === null || v === undefined || v === '' ? '' : [h('dt', null, k), h('dd', cls ? { class: cls } : null, v)]);
  const pt = [q.lon, q.lat];
  const el = $('#picker');
  el.classList.add('wide');
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('span', { style: { color: q.type === 'earthquake' ? '#ff9f43' : NOT_QUAKE } }, `M${q.m.toFixed(1)}  ${kind(q)}`),
      h('button', { class: 'x', onclick: closePicker }, 'X')),
    h('div', { class: 'panel-body' },
      q.tsunami ? h('div', { class: 'ad-alert' }, 'TSUNAMI: USGS FLAGS THIS EVENT FOR TSUNAMI CENTRE MESSAGES. CHECK TSUNAMI.GOV') : '',
      h('dl', { class: 'facts' },
        fact('PLACE', q.place.toUpperCase()),
        fact('MAGNITUDE', `${q.m.toFixed(1)}${q.mt ? ` (${q.mt.toUpperCase()})` : ''}`),
        fact('TYPE', kind(q), q.type !== 'earthquake' ? 'amber' : ''),
        fact('TIME', `${stamp(q.t)}  ${ago(q.t)}`),
        fact('DEPTH', `${q.depth.toFixed(1)} KM${q.depth < 70 ? ' (SHALLOW)' : q.depth > 300 ? ' (DEEP)' : ''}`),
        fact('EPICENTRE', fmtPos(pt, 3)),
        fact('PAGER', q.alert ? PAGER_TEXT[q.alert] || q.alert.toUpperCase() : null, q.alert === 'red' || q.alert === 'orange' ? 'red' : q.alert === 'yellow' ? 'amber' : ''),
        fact('INTENSITY', q.mmi ? `MMI ${roman(q.mmi)} (SHAKEMAP ESTIMATE)` : null),
        fact('FELT', q.felt ? `${q.felt.toLocaleString('en')} REPORTS${q.cdi ? `, UP TO ${roman(q.cdi)}` : ''} (DID YOU FEEL IT?)` : null),
        fact('SIGNIFICANCE', q.sig !== null && q.sig !== undefined ? `${q.sig} OF ABOUT 1,000` : null),
        fact('STATUS', q.status === 'reviewed' ? 'REVIEWED BY A SEISMOLOGIST' : 'AUTOMATIC (MAY BE REVISED)'),
        fact('NETWORK', q.net ? q.net.toUpperCase() : null),
        fact('UPDATED', q.up ? `${stamp(q.up)}  ${ago(q.up)}` : null)),
      h('div', { class: 'links', style: { padding: '0 10px 8px' } },
        h('a', { href: q.url, target: '_blank', rel: 'noopener noreferrer' }, 'USGS EVENT PAGE'),
        h('a', { href: `${q.url}/shakemap/intensity`, target: '_blank', rel: 'noopener noreferrer' }, 'SHAKEMAP')),
      h('div', { class: 'i-note' }, 'MAGNITUDE, PLACE AND DEPTH ARE REVISED AS MORE STATIONS REPORT, OFTEN WITHIN MINUTES TO HOURS. EXPLOSIONS AND QUARRY BLASTS ARE LABELLED BY USGS ONLY WHEN IDENTIFIED.')),
    h('div', { class: 'btnrow' },
      h('button', { class: 'primary', title: 'Search satellite imagery of the epicentre, for example to look for damage', onclick: () => { closePicker(); setTarget(pt); toast(`FOCUS DESIGNATED ${fmtPos(pt, 3)}`); } }, 'DESIGNATE FOCUS')),
  );
  placePicker(x, y);
}

/** Flies to a quake and opens its card (from a list row or an alert). */
function goTo(q) {
  map.easeTo({ center: [q.lon, q.lat], zoom: Math.max(map.getZoom(), 5.5), duration: 1200 });
  map.once('moveend', () => {
    const r = map.getCanvas().getBoundingClientRect(), p = map.project([q.lon, q.lat]);
    openQuake(q.id, r.left + p.x, r.top + p.y, q);
  });
}

// ---------------------------------------------------------------- alerts

function rumble() {
  try {
    const ctx = rumble.ctx || (rumble.ctx = new (window.AudioContext || window.webkitAudioContext)());
    [[220, 0], [185, 0.22], [150, 0.44]].forEach(([freq, at]) => {
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'square'; osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.06, ctx.currentTime + at);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + 0.2);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + at); osc.stop(ctx.currentTime + at + 0.21);
    });
  } catch { /* audio not available until the page has been clicked */ }
}

function raise(q) {
  quakes.lastAlert = q;
  if (quakes.sound) rumble();
  const box = $('#alerts');
  const colour = q.alert ? PAGER[q.alert] : '#ff9f43';
  const card = h('button', { class: 'alert quake', style: { '--c': colour }, title: 'Show on the globe',
    onclick: () => { card.remove(); if (!quakes.on) setQuakes({ on: true }); goTo(q); } },
  h('span', { class: 'q-mag' }, q.m.toFixed(1)),
  h('span', { class: 'a-head' }, `EARTHQUAKE  M${q.m.toFixed(1)}${q.tsunami ? '  TSUNAMI FLAG' : ''}`),
  h('span', { class: 'a-body' }, `${q.place || fmtPos([q.lon, q.lat], 2)}. ${ago(q.t).toLowerCase()}, ${q.depth.toFixed(0)} km deep.${q.alert ? ` PAGER ${q.alert}.` : ''}`));
  box.prepend(card);
  setTimeout(() => card.remove(), CARD_MS);
  while (box.children.length > 4) box.lastChild.remove();
  if (quakes.desk && document.hidden && window.Notification && Notification.permission === 'granted') {
    try {
      const n = new Notification(`M${q.m.toFixed(1)} earthquake`, { body: `${q.place}\n${stamp(q.t)}, ${q.depth.toFixed(0)} km deep`, tag: q.id });
      n.onclick = () => { window.focus(); n.close(); if (!quakes.on) setQuakes({ on: true }); goTo(q); };
    } catch { /* notifications unavailable */ }
  }
}

async function pollAlerts() {
  if (!quakes.th) return;
  let res;
  try {
    res = await fetchFeed(ALERT_FEED);
    quakes.alertError = null;
  } catch (e) {
    quakes.alertError = e.name === 'AbortError' ? 'USGS DID NOT ANSWER' : e.message;
    setLamp('quakes', 'down', quakes.alertError);
    render();
    return;
  }
  const now = Date.now();
  const fresh = [];
  for (const q of res.list.sort((a, b) => a.t - b.t)) {
    if (q.type !== 'earthquake' || q.m < quakes.th) continue;
    if ([q.id, ...q.ids].some((id) => seen[id])) continue;
    for (const id of [q.id, ...q.ids]) seen[id] = now;
    if (now - q.t <= (firstAlertPoll ? ALERT_LOOKBACK_MS : 24 * 3600000)) fresh.push(q);
  }
  firstAlertPoll = false;
  for (const [id, t] of Object.entries(seen)) if (now - t > 3 * 86400000) delete seen[id];
  save('cy-quake-seen', seen);
  for (const q of fresh.slice(-3)) raise(q);
  if (fresh.length > 3) toast(`${fresh.length - 3} MORE EARTHQUAKES OF M${quakes.th}+ IN THE LAST HOURS`, false, 6000);
  if (fresh.length && quakes.on) refresh();
  setLamp('quakes', 'ok', `alerting on M${quakes.th}+; ${res.list.filter((q) => q.m >= quakes.th).length} in the last day`);
  render();
}

function setAlerts(patch) {
  Object.assign(quakes, patch);
  save('cy-quake-alerts', { th: quakes.th, sound: quakes.sound, desk: quakes.desk });
  if ('th' in patch) {
    if (!quakes.th) setLamp('quakes', '', 'alerts off');
    else { firstAlertPoll = true; pollAlerts(); }          // a lower threshold looks back only a few hours
  }
  render();
}

async function toggleDesktop() {
  if (quakes.desk) { setAlerts({ desk: false }); return; }
  if (!window.Notification) { toast('THIS BROWSER CANNOT SHOW NOTIFICATIONS', true); return; }
  const p = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
  if (p !== 'granted') { toast('NOTIFICATIONS ARE BLOCKED FOR THIS PAGE IN THE BROWSER SETTINGS', true, 5000); return; }
  setAlerts({ desk: true });
}

// ---------------------------------------------------------------- control block

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([val, label, title]) => h('button', { class: val === current ? 'on' : '', title, onclick: () => onPick(val) }, label)));
}

function rows(title, items) {
  if (!items.length) return '';
  return h('div', { class: 'ad-list' },
    h('div', { class: 'grp-head' }, h('b', null, title), h('span', null, String(items.length))),
    items.slice(0, 5).map((q) => h('a', { href: '#', class: 'ad-row q-row', title: 'Go to this event', onclick: (e) => { e.preventDefault(); goTo(q); } },
      h('i', { style: { background: q.type !== 'earthquake' ? NOT_QUAKE : AGE_COLOURS.find(([hrs]) => (Date.now() - q.t) / 3600000 < hrs)[1] } }),
      h('span', { class: 'nm' }, `M${q.m.toFixed(1)}`),
      h('span', { class: 'ty' }, q.place.toUpperCase()),
      h('span', { class: 'al' }, ago(q.t).replace(' AGO', '')))));
}

function statusLine() {
  if (quakes.error) return h('div', { class: 'ov-note red' }, `UNAVAILABLE: ${quakes.error}`.toUpperCase());
  if (!quakes.generated) return h('div', { class: 'ov-note amber' }, quakes.win === 'month' && quakes.min === 'all' ? 'RETRIEVING THE MONTH (ABOUT 7 MB)…' : 'RETRIEVING…');
  const list = quakes.list;
  const out = [h('div', { class: 'ov-note' }, `${list.length.toLocaleString('en')} EVENTS${quakes.min === 'all' ? '' : ` OF M${quakes.min}+`}, PAST ${quakes.win.toUpperCase()}. FEED ${stamp(quakes.generated).slice(-6)}${quakes.busy ? ' …' : ''}`)];
  const big = [...list].sort((a, b) => b.m - a.m);
  out.push(rows('LARGEST', big));
  const other = list.filter((q) => q.type !== 'earthquake');
  if (other.length) out.push(h('div', { class: 'ov-note' }, `${other.length} NOT EARTHQUAKES (EXPLOSIONS, QUARRY BLASTS, ICE QUAKES…), SHOWN IN VIOLET.`));
  return out;
}

function alertLine() {
  if (!quakes.th) return h('div', { class: 'ov-note' }, 'EARTHQUAKE ALERTS ARE OFF.');
  const last = quakes.lastAlert;
  return h('div', { class: 'ov-note' + (quakes.alertError ? ' red' : '') }, quakes.alertError ? `ALERTS: ${quakes.alertError}`.toUpperCase()
    : `ALERTING ON EVERY M${quakes.th}+ EARTHQUAKE WORLDWIDE, CHECKED EACH MINUTE${last ? `. LAST: M${last.m.toFixed(1)} ${last.place.toUpperCase()}, ${ago(last.t)}` : ''}.`);
}

function render() {
  const el = $('#quake-block');
  if (!el) return;
  el.replaceChildren(
    h('div', { class: 'row-c ov-head' + (quakes.on ? '' : ' off'), style: { '--c': '#ff9f43' }, title: 'USGS real-time earthquakes', onclick: () => setQuakes({ on: !quakes.on }) },
      h('button', { class: 'lampbtn' + (quakes.on ? ' lit' : ''), 'aria-pressed': String(quakes.on), title: quakes.on ? 'Hide earthquakes' : 'Show earthquakes',
        onclick: (e) => { e.stopPropagation(); setQuakes({ on: !quakes.on }); } }),
      h('span', { class: 'nm' }, 'EARTHQUAKES (USGS)'),
      h('span', { class: 'tag' }, 'LIVE')),
    h('div', { class: 'ov-body' },
      quakes.on ? [
        h('div', { class: 'ctl' },
          h('span', { class: 'k' }, 'WINDOW'), seg(WINDOWS, quakes.win, (w) => setQuakes({ win: w })),
          h('span', { class: 'k' }, 'SIZE'), seg(MINS, quakes.min, (m) => setQuakes({ min: m })),
          h('span', { class: 'k' }, 'ALERTS'), seg(THRESHOLDS.map(([v, l]) => [v, l, v ? `Alert for every earthquake of magnitude ${v} or more, anywhere` : 'No earthquake alerts']), quakes.th, (v) => setAlerts({ th: v })),
          h('span', { class: 'k' }, ''), h('div', { class: 'seg' },
            h('button', { class: quakes.sound ? 'on' : '', title: 'Play a sound with each alert', onclick: () => setAlerts({ sound: !quakes.sound }) }, 'SOUND'),
            h('button', { class: quakes.desk ? 'on' : '', title: 'Also show a desktop notification when the board is in the background', onclick: toggleDesktop }, 'DESKTOP'))),
        h('div', { class: 'q-key' }, ...[['< 1 H', AGE_COLOURS[0][1]], ['< 1 D', AGE_COLOURS[1][1]], ['< 1 WK', AGE_COLOURS[2][1]], ['OLDER', AGE_COLOURS[3][1]]].map(([t, c]) => h('span', null, h('i', { style: { background: c } }), t))),
        statusLine(),
      ] : '',
      alertLine(),
      quakes.on ? h('div', { class: 'ov-note attrib' }, 'DATA: ', h('a', { href: 'https://earthquake.usgs.gov/earthquakes/map/', target: '_blank', rel: 'noopener noreferrer' }, 'USGS EARTHQUAKE HAZARDS PROGRAM'), ' (PUBLIC DOMAIN)') : ''),
  );
}

/** For the Layers tab and share cards. */
export function quakeSummary() {
  if (!quakes.on) return null;
  const big = quakes.list.reduce((a, q) => (!a || q.m > a.m ? q : a), null);
  return { count: quakes.list.length, win: quakes.win, min: quakes.min, largest: big };
}

export function initQuakes() {
  addLayers();
  render();
  setLamp('quakes', quakes.th ? 'busy' : '', quakes.th ? 'checking' : 'alerts off');
  setTimeout(pollAlerts, 2500);
  setInterval(pollAlerts, ALERT_POLL_MS);
  setInterval(() => { if (quakes.on) { draw(); render(); } }, 60000);       // ages and colours move on
}
