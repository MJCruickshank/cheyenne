// ADS-B: live aircraft from free community receiver networks, fetched by the local server
// (adsb.py) for the board's view. Between updates, airborne aircraft are moved along their track
// once a second, so they glide instead of jumping.

import { emit } from './state.js';
import { map, setData } from './globe.js';
import { INK } from './basemap.js';
import { setTarget } from './mission.js';
import { setLamp, placePicker, closePicker } from './hud.js';
import { $, h, getJSON, stamp, fmtPos, toast, clamp, wrapLon } from './util.js';

const REFRESH_MS = 5000;
const EXTRAPOLATE_S = 45;                 // never dead-reckon further than this

export const CLASSES = [
  ['MILITARY', '#ff6b6b'], ['OF INTEREST', '#ffd27a'], ['AIRLINER', '#5ac8fa'], ['BUSINESS / REGIONAL', '#40e0d0'],
  ['LIGHT AIRCRAFT', '#c49cff'], ['HELICOPTER', '#6fdc8c'], ['DRONE / BALLOON', '#f4f4f4'], ['OTHER / UNKNOWN', '#8a9ba8'],
];

const ALT_STOPS = [[0, '#ff9f43'], [4000, '#ffd27a'], [10000, '#c6ff5c'], [20000, '#5ac8fa'], [30000, '#7d8cff'], [40000, '#e07dff']];

const CATEGORY = {
  A1: 'LIGHT (UNDER 7 T)', A2: 'SMALL (7 TO 34 T)', A3: 'LARGE (34 TO 136 T)', A4: 'HIGH-VORTEX LARGE (E.G. B757)', A5: 'HEAVY (OVER 136 T)',
  A6: 'HIGH PERFORMANCE', A7: 'ROTORCRAFT', B1: 'GLIDER', B2: 'LIGHTER THAN AIR', B3: 'PARACHUTIST', B4: 'ULTRALIGHT', B6: 'UNMANNED (UAV)',
  B7: 'SPACE VEHICLE', C1: 'SURFACE EMERGENCY VEHICLE', C2: 'SURFACE SERVICE VEHICLE', C3: 'FIXED OBSTACLE',
};

const SOURCE = {
  adsb_icao: 'ADS-B', adsb_icao_nt: 'ADS-B (NON-TRANSPONDER DEVICE)', adsr_icao: 'ADS-R (REBROADCAST)', adsr_other: 'ADS-R (REBROADCAST)',
  tisb_icao: 'TIS-B (RADAR, REBROADCAST)', tisb_trackfile: 'TIS-B (RADAR, REBROADCAST)', tisb_other: 'TIS-B (RADAR, REBROADCAST)',
  adsc: 'ADS-C (VIA SATELLITE)', mlat: 'MLAT (TIMED BY SEVERAL RECEIVERS)', mode_s: 'MODE S (NO POSITION OF ITS OWN)', adsb_other: 'ADS-B (ANONYMOUS ADDRESS)',
};

const FEEDS = { adsbfi: 'ADSB.FI', adsblol: 'ADSB.LOL' };

export const adsb = {
  on: false, trails: false, ground: true, colour: 'type', hidden: new Set(),
  meta: null, error: null, sel: null, follow: false,
};

let list = [], trails = [], skew = 0, request = 0, refreshTimer = null, tickTimer = null, moveTimer = null, selTrail = [];

// ---------------------------------------------------------------- icons (signed distance fields, so one image takes any colour)

const SHAPES = {
  plane(g, c) {
    const r = [[0, -14], [1.5, -12.8], [2.1, -10], [2.1, -3.8], [13.2, 2.4], [13.2, 5.2], [2.1, 2.4], [1.7, 8.6], [5.6, 11.8], [5.6, 13.6], [0, 12.4]];
    const pts = [...r, ...r.slice(1, -1).reverse().map(([x, y]) => [-x, y])];
    g.beginPath();
    pts.forEach(([x, y], i) => (i ? g.lineTo(c + x, c + y) : g.moveTo(c + x, c + y)));
    g.closePath(); g.fill();
  },
  heli(g, c) {
    g.beginPath(); g.ellipse(c, c - 1, 4.2, 6, 0, 0, Math.PI * 2); g.fill();
    g.fillRect(c - 1, c + 3, 2, 10);
    g.fillRect(c - 4, c + 11, 8, 1.8);
    g.save(); g.translate(c, c - 1);
    for (const a of [Math.PI / 4, -Math.PI / 4]) { g.save(); g.rotate(a); g.fillRect(-13, -1, 26, 2); g.restore(); }
    g.restore();
  },
  dot(g, c) {
    g.beginPath(); g.arc(c, c, 5, 0, Math.PI * 2); g.fill();
    g.fillRect(c - 1, c - 10, 2, 6);
  },
};

function sdfImage(draw) {
  const css = 40, px = css * 2, R = 8;
  const cv = document.createElement('canvas');
  cv.width = cv.height = px;
  const g = cv.getContext('2d');
  g.scale(2, 2); g.fillStyle = '#fff';
  draw(g, css / 2);
  const a = g.getImageData(0, 0, px, px).data;
  const inside = new Uint8Array(px * px);
  for (let i = 0; i < px * px; i++) inside[i] = a[i * 4 + 3] > 127 ? 1 : 0;
  const out = new Uint8ClampedArray(px * px * 4);
  for (let y = 0; y < px; y++) {
    for (let x = 0; x < px; x++) {
      const me = inside[y * px + x];
      let best = R * R + 1;
      for (let dy = -R; dy <= R; dy++) {
        const yy = y + dy;
        if (yy < 0 || yy >= px) { if (me) best = Math.min(best, dy * dy); continue; }
        for (let dx = -R; dx <= R; dx++) {
          const xx = x + dx;
          const other = xx < 0 || xx >= px ? 0 : inside[yy * px + xx];
          if (other !== me) { const d2 = dx * dx + dy * dy; if (d2 < best) best = d2; }
        }
      }
      const d = (Math.sqrt(best) - 0.5) * (me ? -1 : 1);            // signed distance to the edge, device pixels
      out[(y * px + x) * 4 + 3] = 255 - 255 * (d / R + 0.25);
    }
  }
  return { width: px, height: px, data: out };
}

/** A coloured, non-SDF picture of a class's icon for the panel. */
function iconUrl(shape, colour) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = 40;
  const g = cv.getContext('2d');
  g.fillStyle = colour;
  g.translate(20, 20); g.scale(1.2, 1.2); g.translate(-20, -20);
  SHAPES[shape](g, 20);
  return cv.toDataURL();
}

const shapeOf = (k, cat) => (k === 5 || cat === 'A7' ? 'heli' : k === 6 || (cat && cat[0] === 'C') ? 'dot' : 'plane');
const classIcons = CLASSES.map(([, c], k) => iconUrl(k === 5 ? 'heli' : k === 6 ? 'dot' : 'plane', c));

function colourExpr() {
  if (adsb.colour === 'alt') {
    return ['case', ['==', ['get', 'g'], 1], '#8a9ba8',
      ['interpolate', ['linear'], ['coalesce', ['get', 'a'], 0], ...ALT_STOPS.flat()]];
  }
  return ['match', ['get', 'k'], ...CLASSES.flatMap(([, c], k) => [k, c]), '#8a9ba8'];
}

function addLayers() {
  for (const s of Object.keys(SHAPES)) {
    const id = `adsb-${s}`;
    if (map.hasImage(id)) map.removeImage(id);
    map.addImage(id, sdfImage(SHAPES[s]), { sdf: true, pixelRatio: 2 });
  }
  const empty = { type: 'FeatureCollection', features: [] };
  map.addSource('cy-adsb-trail', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-adsb-trail', type: 'line', source: 'cy-adsb-trail', layout: { visibility: 'none', 'line-join': 'round' },
    paint: { 'line-color': colourExpr(), 'line-width': 1.1, 'line-opacity': 0.5 } }, 'cy-target');
  map.addSource('cy-adsb-seltrail', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-adsb-seltrail', type: 'line', source: 'cy-adsb-seltrail', layout: { 'line-join': 'round' },
    paint: { 'line-color': INK.amber, 'line-width': 1.6, 'line-opacity': 0.9 } }, 'cy-target');
  map.addSource('cy-adsb', { type: 'geojson', data: empty, buffer: 32 });
  map.addLayer({ id: 'cy-adsb-alert', type: 'circle', source: 'cy-adsb', filter: ['to-boolean', ['get', 'e']], layout: { visibility: 'none' },
    paint: { 'circle-radius': 15, 'circle-color': 'rgba(255,69,58,0.12)', 'circle-stroke-color': '#ff453a', 'circle-stroke-width': 1.8 } }, 'cy-target');
  map.addLayer({ id: 'cy-adsb', type: 'symbol', source: 'cy-adsb',
    layout: {
      visibility: 'none',
      'icon-image': ['get', 'ic'],
      'icon-rotate': ['coalesce', ['get', 'h'], 0], 'icon-rotation-alignment': 'map',
      'icon-allow-overlap': true, 'icon-ignore-placement': true,
      // zoom must be the top-level input, so each stop is multiplied by the class and ground factor
      'icon-size': ['interpolate', ['linear'], ['zoom'], ...[[2, 0.42], [6, 0.55], [9, 0.68], [13, 0.85]].flatMap(([z, s]) => [z,
        ['*', s, ['match', ['get', 'k'], 2, 1, 0, 1, 1, 1, 3, 0.88, 5, 0.95, 4, 0.74, 0.8], ['case', ['==', ['get', 'g'], 1], 0.8, 1]]])],
      'text-field': ['step', ['zoom'], '', 7.5, ['get', 'n'], 9.5, ['get', 'lb']],
      'text-font': ['Noto Sans Regular'], 'text-size': 9.5, 'text-offset': [0, 1.5], 'text-anchor': 'top', 'text-optional': true,
    },
    paint: {
      'icon-color': colourExpr(), 'icon-halo-color': 'rgba(1,6,8,0.9)', 'icon-halo-width': 1.2,
      'icon-opacity': ['case', ['==', ['get', 'g'], 1], 0.55, ['>', ['get', 'age'], 60], 0.5, 1],
      'text-color': INK.white, 'text-halo-color': INK.halo, 'text-halo-width': 1.4,
    } }, 'cy-target');
  map.addSource('cy-adsb-sel', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-adsb-sel', type: 'circle', source: 'cy-adsb-sel',
    paint: { 'circle-radius': 14, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': INK.amber, 'circle-stroke-width': 1.6 } }, 'cy-target');
}

function applyStyle() {
  const vis = (v) => (v ? 'visible' : 'none');
  map.setLayoutProperty('cy-adsb', 'visibility', vis(adsb.on));
  map.setLayoutProperty('cy-adsb-alert', 'visibility', vis(adsb.on));
  map.setLayoutProperty('cy-adsb-trail', 'visibility', vis(adsb.on && adsb.trails));
  map.setLayoutProperty('cy-adsb-seltrail', 'visibility', vis(adsb.on));
  map.setLayoutProperty('cy-adsb-sel', 'visibility', vis(adsb.on));
  map.setPaintProperty('cy-adsb', 'icon-color', colourExpr());
  map.setPaintProperty('cy-adsb-trail', 'line-color', adsb.colour === 'alt' ? '#7d8cff' : colourExpr());
  const filter = ['all', ['!', ['in', ['get', 'k'], ['literal', [...adsb.hidden]]]], adsb.ground ? true : ['==', ['get', 'g'], 0]];
  map.setFilter('cy-adsb', filter);
  map.setFilter('cy-adsb-trail', ['!', ['in', ['get', 'k'], ['literal', [...adsb.hidden]]]]);
}

// ---------------------------------------------------------------- data

/** The visible area plus a margin, sent so the server fetches what is on screen. */
function viewArea() {
  const b = map.getBounds();
  let w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
  const dx = (e - w) * 0.1, dy = (n - s) * 0.1;
  w -= dx; e += dx; s -= dy; n += dy;
  if (e - w >= 360) { w = -180; e = 180; }
  return [wrapLon(w), clamp(s, -89.9, 89.9), e - w >= 360 ? 180 : wrapLon(e), clamp(n, -89.9, 89.9)].map((v) => +v.toFixed(3));
}

async function load() {
  if (!adsb.on) return;
  const mine = ++request;
  try {
    const res = await getJSON(`/api/adsb?view=${viewArea().join(',')}${adsb.trails ? '&trails=1' : ''}`);
    if (mine !== request || !adsb.on) return;
    if (!res || !Array.isArray(res.ac)) throw new Error('the server is out of date: restart it (./run.sh) for aircraft');
    list = res.ac; trails = res.trails || [];
    skew = res.now - Date.now() / 1000;
    adsb.meta = res.meta; adsb.error = null;
    if (adsb.sel) refreshSelected();
  } catch (e) {
    if (mine !== request) return;
    adsb.error = e.message;
  }
  const m = adsb.meta;
  setLamp('adsb', adsb.error || (m && m.error) ? 'down' : m && m.status === 'RECEIVING' ? 'ok' : 'busy',
    adsb.error || (m && (m.error || `${m.inView} aircraft in view`)) || 'connecting');
  draw();
  render();
  emit('adsb');
}

/** Where an aircraft is now, by dead reckoning from its last position. */
function now(a, t) {
  if (a.g || !a.s || a.h === null || a.h === undefined || a.s < 30) return [a.lo, a.la];
  const dt = clamp(t - a.t, 0, EXTRAPOLATE_S);
  const nm = (a.s * dt) / 3600, br = (a.h * Math.PI) / 180;
  const lat = a.la + (nm * Math.cos(br)) / 60;
  return [wrapLon(a.lo + (nm * Math.sin(br)) / (60 * Math.cos((a.la * Math.PI) / 180))), lat];
}

const fl = (a) => (a.g ? 'GND' : a.a === null || a.a === undefined ? '' : a.a >= 18000 ? `FL${Math.round(a.a / 100)}` : `${a.a.toLocaleString('en')} FT`);

function draw() {
  if (!adsb.on) return;
  const t = Date.now() / 1000 + skew;
  const feats = list.map((a) => ({
    type: 'Feature', geometry: { type: 'Point', coordinates: now(a, t) },
    properties: { x: a.x, n: a.n, k: a.k, g: a.g, a: a.a, h: a.h, e: a.e || '', age: Math.round(t - a.t), ic: `adsb-${shapeOf(a.k, a.c)}`,
      lb: `${a.n}\n${fl(a)}${a.s && !a.g ? `  ${Math.round(a.s)} KN` : ''}` },
  }));
  setData('cy-adsb', feats);
  if (adsb.trails) {
    setData('cy-adsb-trail', trails.map((tr) => {
      const a = list.find((p) => p.x === tr.x);
      const pts = a ? [...tr.p, now(a, t)] : tr.p;
      return { type: 'Feature', geometry: { type: 'LineString', coordinates: pts }, properties: { k: tr.k, a: a ? a.a : 0, g: a ? a.g : 0 } };
    }));
  }
  const sel = adsb.sel && list.find((a) => a.x === adsb.sel);
  if (sel) {
    const p = now(sel, t);
    setData('cy-adsb-sel', [{ type: 'Feature', geometry: { type: 'Point', coordinates: p }, properties: {} }]);
    setData('cy-adsb-seltrail', selTrail.length ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: [...selTrail, p] }, properties: {} }] : []);
    if (adsb.follow && !map.isMoving()) map.easeTo({ center: p, duration: 900, easing: (x) => x });
  } else {
    setData('cy-adsb-sel', []);
  }
}

export function setAdsb(patch) {
  const was = adsb.on;
  Object.assign(adsb, patch);
  applyStyle();
  clearInterval(refreshTimer); clearInterval(tickTimer);
  if (!adsb.on) {
    request += 1;
    list = []; trails = [];
    clearAircraft();
    setData('cy-adsb', []); setData('cy-adsb-trail', []);
    if (was) fetch('/api/adsb', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"action":"stop"}' }).catch(() => {});
    setLamp('adsb', '');
    adsb.meta = null;
    render();
    emit('adsb');
    return;
  }
  refreshTimer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
  tickTimer = setInterval(() => { if (!document.hidden) draw(); }, 1000);
  if (!was || 'trails' in patch) load();
  else draw();
  render();
  emit('adsb');
}

// ---------------------------------------------------------------- aircraft on the globe

export function aircraftAt(point) {
  if (!adsb.on) return null;
  const pad = 9;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]], { layers: ['cy-adsb'] });
  if (!hit.length) return null;
  hit.sort((a, b) => a.properties.k - b.properties.k);
  return hit[0];
}

export function describeAircraft(f) {
  const p = f.properties;
  const a = list.find((x) => x.x === p.x) || {};
  return {
    title: `${p.n}${a.ty ? `  ${a.ty}` : ''}`,
    sub: `${CLASSES[p.k][0]}  ${fl(a) || 'ALT N/A'}${a.s && !a.g ? `  ${Math.round(a.s)} KN` : ''}${p.e ? `  SQUAWK ${p.e}` : ''}`,
  };
}

export function clearAircraft() {
  adsb.sel = null; adsb.follow = false; selTrail = [];
  setData('cy-adsb-sel', []);
  setData('cy-adsb-seltrail', []);
}

async function refreshSelected() {
  try {
    const d = await getJSON(`/api/adsb/aircraft?hex=${adsb.sel}`);
    if (d.hex === adsb.sel) selTrail = d.trail.map((p) => [p[2], p[1]]);
  } catch { /* gone out of coverage: keep the last trail */ }
}

const ago = (sec) => (sec < 90 ? `${Math.round(sec)} S AGO` : sec < 5400 ? `${Math.round(sec / 60)} MIN AGO` : `${(sec / 3600).toFixed(1)} H AGO`);

function integrity(d) {
  if (!d.src || !d.src.startsWith('adsb') || d.nic === null || d.nic === undefined) return null;
  const poor = d.nic === 0 || (d.nacp !== null && d.nacp !== undefined && d.nacp < 6);
  return { text: `${poor ? 'DEGRADED' : 'NORMAL'} (NIC ${d.nic}, NACP ${d.nacp ?? '?'})${poor ? ': POSSIBLE GPS JAMMING OR SPOOFING' : ''}`, poor };
}

export async function openAircraft(hex, x, y) {
  let d;
  try {
    d = await getJSON(`/api/adsb/aircraft?hex=${encodeURIComponent(hex)}`);
  } catch (e) {
    toast(`AIRCRAFT: ${e.message}`.toUpperCase(), true);
    return;
  }
  if (adsb.sel !== d.hex) adsb.follow = false;
  adsb.sel = d.hex;
  selTrail = d.trail.map((p) => [p[2], p[1]]);
  draw();
  const pt = [d.lon, d.lat];
  const fact = (key, val, cls) => (val === null || val === undefined || val === '' ? '' : [h('dt', null, key), h('dd', cls ? { class: cls } : null, val)]);
  const flags = [d.flags & 1 && 'MILITARY', d.flags & 2 && 'OF INTEREST', d.flags & 4 && 'PIA (PRIVACY ADDRESS)', d.flags & 8 && 'LADD (LIMITED DISPLAY)'].filter(Boolean);
  const integ = integrity(d);
  const mins = d.trail.length > 1 ? (d.trail[d.trail.length - 1][0] - d.trail[0][0]) / 60 : 0;
  const vr = d.vr ? `${d.vr > 0 ? '+' : ''}${Math.round(d.vr).toLocaleString('en')} FT/MIN ${Math.abs(d.vr) < 200 ? 'LEVEL' : d.vr > 0 ? 'CLIMBING' : 'DESCENDING'}` : null;
  const k = d.klass;
  const el = $('#picker');
  el.classList.add('wide');
  const close = () => { closePicker(); clearAircraft(); };
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('span', { style: { color: CLASSES[k][1] } }, d.flight || d.reg || d.hex.toUpperCase()), h('button', { class: 'x', onclick: close }, 'X')),
    h('div', { class: 'panel-body' },
      d.alert ? h('div', { class: 'ad-alert' }, `SQUAWK ${d.sq || ''} ${d.alert}`.replace('  ', ' ')) : '',
      h('dl', { class: 'facts' },
        fact('CALLSIGN', d.flight),
        fact('REGISTRATION', d.reg),
        fact('TYPE', d.desc ? `${d.desc.toUpperCase()}${d.type ? ` (${d.type})` : ''}` : d.type),
        fact('OPERATOR', d.op ? d.op.toUpperCase() : null),
        fact('BUILT', d.year),
        fact('ICAO ADDRESS', d.hex.toUpperCase()),
        fact('CLASS', `${CLASSES[k][0]}${d.cat ? `, ${CATEGORY[d.cat] || d.cat}` : ''}`),
        fact('FLAGS', flags.join(', ') || null),
        fact('SQUAWK', d.sq ? `${d.sq}${d.alert ? `  ${d.alert}` : ''}` : null, d.alert ? 'red' : ''),
        fact('ALTITUDE', d.ground ? 'ON THE GROUND' : d.alt === null ? null : `${d.alt.toLocaleString('en')} FT${d.alt >= 18000 ? ` (FL${Math.round(d.alt / 100)})` : ''}  ${Math.round(d.alt * 0.3048).toLocaleString('en')} M`),
        fact('VERTICAL', vr),
        fact('SPEED', d.gs ? `${Math.round(d.gs)} KN GROUND SPEED (${Math.round(d.gs * 1.852)} KM/H)` : null),
        fact('TRACK', d.trk !== null && d.trk !== undefined ? `${Math.round(d.trk)}°` : null),
        fact('POSITION', fmtPos(pt, 4)),
        fact('SOURCE', SOURCE[d.src] || (d.src ? d.src.toUpperCase() : null)),
        fact('GPS QUALITY', integ && integ.text, integ && integ.poor ? 'amber' : ''),
        fact('LAST POSITION', `${stamp(d.t * 1000)}  ${ago(d.age)}`),
        fact('HEARD VIA', FEEDS[d.feed] || d.feed),
        fact('TRAIL', d.trail.length > 1 ? `${d.trail.length} POINTS OVER ${Math.max(1, Math.round(mins))} MIN (RECORDED BY THIS BOARD)` : 'NONE RECORDED YET')),
      h('div', { class: 'links', style: { padding: '0 10px 8px' } },
        h('a', { href: `https://globe.adsb.fi/?icao=${d.hex}`, target: '_blank', rel: 'noopener noreferrer' }, 'ADSB.FI'),
        h('a', { href: `https://globe.adsbexchange.com/?icao=${d.hex}`, target: '_blank', rel: 'noopener noreferrer' }, 'ADS-B EXCHANGE'),
        h('a', { href: `https://www.planespotters.net/hex/${d.hex.toUpperCase()}`, target: '_blank', rel: 'noopener noreferrer' }, 'PLANESPOTTERS')),
      h('div', { class: 'i-note' }, 'POSITIONS ARE BROADCAST BY THE AIRCRAFT. MANY MILITARY AND STATE AIRCRAFT FLY WITH THEIR TRANSPONDER OFF OR WITHOUT A POSITION, AND GPS JAMMING CAN CORRUPT REPORTS.')),
    h('div', { class: 'btnrow' },
      h('button', { class: adsb.follow ? 'on' : '', title: 'Keep the map centred on this aircraft (dragging the map stops it)', onclick: () => {
        adsb.follow = !adsb.follow; closePicker(); draw();
        toast(adsb.follow ? `FOLLOWING ${d.flight || d.reg || d.hex.toUpperCase()}` : 'STOPPED FOLLOWING');
      } }, adsb.follow ? 'STOP FOLLOWING' : 'FOLLOW'),
      h('button', { class: 'primary', title: 'Search imagery of this position with the selected fleet', onclick: () => { closePicker(); setTarget(pt); toast(`FOCUS DESIGNATED ${fmtPos(pt, 3)}`); } }, 'DESIGNATE FOCUS'),
      d.trail.length > 1 ? h('button', { title: 'Fit the recorded trail in view', onclick: () => {
        const lons = d.trail.map((p) => p[2]), lats = d.trail.map((p) => p[1]);
        closePicker();
        adsb.follow = false;
        map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 120, maxZoom: 11, duration: 1200 });
      } }, 'SHOW TRAIL') : ''),
  );
  placePicker(x, y);
}

/** Flies to an aircraft from a list and opens its card. */
function goTo(a) {
  const p = now(a, Date.now() / 1000 + skew);
  map.easeTo({ center: p, zoom: Math.max(map.getZoom(), 8), duration: 900 });
  map.once('moveend', () => {
    const r = map.getCanvas().getBoundingClientRect(), q = map.project(p);
    openAircraft(a.x, r.left + q.x, r.top + q.y);
  });
}

// ---------------------------------------------------------------- search

const find = { busy: false, res: null, error: null };
let headSlot = null, findBox = null, findOut = null, restSlot = null;

async function runFind(q) {
  q = q.trim();
  if (!q) { find.res = null; find.error = null; renderFind(); return; }
  find.busy = true; find.error = null;
  renderFind();
  try {
    const res = await getJSON(`/api/adsb/find?q=${encodeURIComponent(q)}`);
    if (!res || !Array.isArray(res.results)) throw new Error('the server is out of date: restart it (./run.sh) to search');
    find.res = res;
    if (res.results.length === 1) goTo(res.results[0]);
  } catch (e) {
    find.res = null; find.error = e.message;
  }
  find.busy = false;
  renderFind();
}

function renderFind() {
  if (!findOut) return;
  const r = find.res;
  const note = (text, cls) => h('div', { class: `ov-note ${cls || ''}` }, text);
  if (find.busy) { findOut.replaceChildren(note('SEARCHING…', 'amber')); return; }
  if (find.error) { findOut.replaceChildren(note(find.error.toUpperCase(), 'red')); return; }
  if (!r) { findOut.replaceChildren(); return; }
  const out = [];
  if (r.converted) out.push(note(`FLIGHT ${r.query} SEARCHED AS CALLSIGN ${r.converted} AS WELL.`));
  out.push(rows('FOUND', r.results, '', 8));
  if (r.noPosition.length) {
    out.push(h('div', { class: 'ad-list' }, h('div', { class: 'grp-head' }, h('b', null, 'HEARD WITHOUT A POSITION'), h('span', null, String(r.noPosition.length))),
      r.noPosition.slice(0, 5).map((a) => h('div', { class: 'ad-row', title: 'Received, but the aircraft is not broadcasting a position (often military aircraft replying to radar)' },
        h('i', { style: { background: a.mil ? CLASSES[0][1] : CLASSES[7][1] } }), h('span', { class: 'nm' }, a.n), h('span', { class: 'ty' }, a.ty || ''), h('span', { class: 'al' }, a.reg || '')))));
  }
  if (!r.results.length && r.similar.length) out.push(note(`NO AIRCRAFT CALLED ${r.query}. ALREADY HEARD, STARTING THE SAME:`));
  out.push(rows(r.results.length ? 'SIMILAR, ALREADY HEARD' : 'STARTING THE SAME', r.similar, '', 6));
  if (!r.results.length && !r.noPosition.length && !r.similar.length) {
    const flightLike = /^[A-Z0-9]{2}\d{1,4}[A-Z]?$/.test(r.query) && !r.converted;
    out.push(note(`NOTHING IN THE AIR MATCHES ${r.tried.join(', ')}. ${flightLike ? `AIRLINE CODE ${r.query.slice(0, 2)} IS NOT IN THE BOARD'S LIST: TRY THE AIRLINE'S THREE-LETTER CALLSIGN. ` : ''}AIRLINES OFTEN FLY UNDER A CALLSIGN THAT DIFFERS FROM THE FLIGHT NUMBER (FR1234 MAY BE RYR5JK), SO TRY THE CALLSIGN OR REGISTRATION. AIRCRAFT ON THE GROUND, OUT OF COVERAGE OR NOT BROADCASTING CANNOT BE FOUND.`, 'amber'));
  }
  if (r.error) out.push(note(`FEED: ${r.error}`, 'red'));
  out.push(h('button', { class: 'linkish', type: 'button', onclick: () => { find.res = null; renderFind(); } }, 'CLEAR SEARCH'));
  findOut.replaceChildren(...out);
}

function buildFind() {
  const input = h('input', { type: 'text', placeholder: 'CALLSIGN, FLIGHT, REG OR HEX', 'aria-label': 'Find an aircraft by callsign, flight number, registration or ICAO address',
    spellcheck: 'false', autocomplete: 'off', maxlength: '14' });
  findOut = h('div', { class: 'ad-found' });
  findBox = h('form', { class: 'ad-find', title: 'Find an aircraft anywhere in coverage: callsign (BAW462), flight number (BA462), registration (G-EUXC) or ICAO address (4CA2B1)',
    onsubmit: (e) => { e.preventDefault(); runFind(input.value); } },
  h('div', { class: 'row' }, input, h('button', { type: 'submit' }, 'FIND')), findOut);
}

// ---------------------------------------------------------------- control block

function seg(options) {
  return h('div', { class: 'seg' }, options.map(([on, label, title, fn]) => h('button', { class: on ? 'on' : '', title, onclick: fn }, label)));
}

function rows(title, items, cls, max = 5) {
  if (!items.length) return '';
  return h('div', { class: `ad-list ${cls || ''}` },
    h('div', { class: 'grp-head' }, h('b', null, title), h('span', null, String(items.length))),
    items.slice(0, max).map((a) => h('a', { href: '#', class: 'ad-row', title: 'Go to this aircraft', onclick: (e) => { e.preventDefault(); goTo(a); } },
      h('i', { style: { background: CLASSES[a.k][1] } }),
      h('span', { class: 'nm' }, a.n),
      h('span', { class: 'ty' }, a.e || a.ty || ''),
      h('span', { class: 'al' }, fl(a)))),
    items.length > max ? h('div', { class: 'ov-note' }, `AND ${items.length - max} MORE`) : '');
}

function statusLine() {
  const m = adsb.meta;
  const n = (v) => v.toLocaleString('en-US');
  if (adsb.error) return h('div', { class: 'ov-note red' }, `UNAVAILABLE: ${adsb.error}`.toUpperCase());
  if (!m) return h('div', { class: 'ov-note amber' }, 'CONNECTING…');
  const out = [];
  if (m.error) out.push(h('div', { class: 'ov-note red' }, m.error));
  else if (m.status !== 'RECEIVING') out.push(h('div', { class: 'ov-note amber' }, 'CONNECTING…'));
  else out.push(h('div', { class: 'ov-note' }, `${n(m.inView)} IN VIEW  ${m.mil ? `${n(m.mil)} MILITARY  ` : ''}${n(m.tracked)} TRACKED`));
  if (m.mode === 'WIDE') out.push(h('div', { class: 'ov-note amber' }, `VIEW TOO WIDE TO FETCH EVERY AIRCRAFT (MORE THAN ${m.maxCircles} CIRCLES OF ${m.radiusNm} NM): SHOWING MILITARY AIRCRAFT WORLDWIDE AND ANY ALREADY HEARD. ZOOM IN FOR ALL AIRCRAFT.`));
  out.push(h('div', { class: 'ais-src' }, m.feeds.map((f) => {
    const state = f.status === 'RECEIVING' ? 'ok' : f.status === 'FALLBACK' || f.status === 'STANDBY' ? 'off' : f.error ? 'bad' : 'wait';
    const detail = f.error || (f.status === 'FALLBACK' ? 'STANDS IN IF ADSB.FI FAILS' : f.status) + (f.remaining !== undefined ? `, ${f.remaining} LEFT TODAY` : '');
    return h('div', { class: `src ${state}`, title: f.error || f.status }, h('i'), h('span', { class: 'nm' }, f.label), h('span', { class: 'st' }, detail));
  })));
  const alerts = list.filter((a) => a.e);
  const mil = list.filter((a) => a.k === 0).sort((a, b) => (b.a || 0) - (a.a || 0));
  out.push(rows('EMERGENCY SQUAWKS', alerts, 'red', 3), rows('MILITARY IN VIEW', mil));
  out.push(h('div', { class: 'ov-note attrib' }, 'DATA: ',
    ...(m.attribution.length ? m.attribution : [{ text: 'adsb.fi', href: 'https://adsb.fi' }]).flatMap((a, i) => [i ? ', ' : '', h('a', { href: a.href, target: '_blank', rel: 'noopener noreferrer' }, a.text.toUpperCase())]),
    ' (COMMUNITY RECEIVERS, NON-COMMERCIAL USE)'));
  return out;
}

function render() {
  const el = $('#adsb-block');
  if (!el) return;
  // The search box is built once and never replaced, so typing survives the panel's refreshes.
  if (!headSlot) {
    headSlot = h('div'); restSlot = h('div');
    buildFind();
    el.replaceChildren(headSlot, findBox, restSlot);
  }
  findBox.hidden = !adsb.on;
  const toggle = (key, label, title) => [adsb[key], label, title, () => setAdsb({ [key]: !adsb[key] })];
  headSlot.replaceChildren(
    h('div', { class: 'row-c ov-head' + (adsb.on ? '' : ' off'), style: { '--c': '#7d8cff' }, title: 'Live aircraft positions (ADS-B) from community receivers', onclick: () => setAdsb({ on: !adsb.on }) },
      h('button', { class: 'lampbtn' + (adsb.on ? ' lit' : ''), 'aria-pressed': String(adsb.on), title: adsb.on ? 'Hide aircraft' : 'Show aircraft',
        onclick: (e) => { e.stopPropagation(); setAdsb({ on: !adsb.on }); } }),
      h('span', { class: 'nm' }, 'AIRCRAFT (ADS-B)'),
      h('span', { class: 'tag' }, 'LIVE')));
  restSlot.replaceChildren(
    adsb.on ? h('div', { class: 'ov-body' },
      h('div', { class: 'ctl' },
        h('span', { class: 'k' }, 'SHOW'),
        seg([toggle('trails', 'TRAILS', 'Each aircraft\'s path over the last ten minutes'), toggle('ground', 'ON GROUND', 'Aircraft on the ground at airports')]),
        h('span', { class: 'k' }, 'COLOUR'),
        seg([[adsb.colour === 'type', 'TYPE', 'Colour by kind of aircraft', () => setAdsb({ colour: 'type' })],
          [adsb.colour === 'alt', 'ALTITUDE', 'Colour by altitude', () => setAdsb({ colour: 'alt' })]]),
        h('span', { class: 'k' }, 'TYPES'),
        h('div', { class: 'i-cats' }, CLASSES.map(([label], k) => h('button', {
          class: adsb.hidden.has(k) ? 'off' : '', title: `${label}. Click to ${adsb.hidden.has(k) ? 'show' : 'hide'}.`,
          onclick: () => { if (adsb.hidden.has(k)) adsb.hidden.delete(k); else adsb.hidden.add(k); applyStyle(); render(); },
        }, h('img', { src: classIcons[k], alt: label, style: { width: '16px', height: '16px' } }))))),
      adsb.colour === 'alt' ? h('div', { class: 'ad-scale' },
        h('i', { style: { background: `linear-gradient(90deg, ${ALT_STOPS.map(([a, c]) => `${c} ${(a / 40000) * 100}%`).join(', ')})` } }),
        h('div', null, ...['0', '10K', '20K', '30K', '40K FT'].map((t) => h('span', null, t)))) : '',
      statusLine())
      : '',
  );
}

/** For the Layers tab and share cards. */
export function adsbSummary() {
  if (!adsb.on) return null;
  const m = adsb.meta || {};
  return { inView: m.inView, mil: m.mil, alerts: m.alerts, feeds: (m.feeds || []).filter((f) => f.status === 'RECEIVING').map((f) => f.label) };
}

export function initAdsb() {
  addLayers();
  render();
  map.on('dragstart', () => { if (adsb.follow) { adsb.follow = false; toast('STOPPED FOLLOWING'); } });
  map.on('moveend', () => {
    if (!adsb.on || adsb.follow) return;
    clearTimeout(moveTimer);
    moveTimer = setTimeout(load, 500);
  });
  // emergency rings pulse
  setInterval(() => { if (adsb.on && map.getLayer('cy-adsb-alert')) map.setPaintProperty('cy-adsb-alert', 'circle-stroke-opacity', Date.now() % 2000 < 1000 ? 1 : 0.35); }, 500);
}
