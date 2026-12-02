// METEO view: the weather on the globe at the board time.
//
// Satellite variants drape full-disc imagery from the geostationary weather satellites:
// GOES-East and GOES-West from NASA GIBS; Meteosat and the multi-satellite "geostationary
// ring" mosaics from EUMETSAT's EUMETView. Model variants draw NOAA GFS fields served by
// /api/meteo: wind as animated streaks over a speed ramp (at the surface or at jet-stream
// height), and air temperature.
//
// The view follows the board clock back in time. Each layer shows its newest frame at or
// before the board time. A new frame loads above the old one, and the old one is removed
// only once the new tiles are in, so stepping through time does not flash.

import { S, on, emit, clock } from './state.js';
import { every, stop } from './schedule.js';
import { $, h, getJSON, hms, dmy, toast } from './util.js';

const EUM = 'https://view.eumetsat.int/geoserver/ows';
const GIBS = 'https://gibs.earthdata.nasa.gov/wmts/epsg3857/best';
const MIN = 60000, HOUR = 3600000;
const REFRESH_MS = 5 * MIN;
const SETTLE_MS = 8000;               // give up waiting for a frame's tiles after this
const MERC_LAT = 85.051129;

const LAYERS = {
  ir: { kind: 'eum', layer: 'mumi:worldcloudmap_ir108', format: 'image/jpeg', label: 'GEO RING IR', step: 3 * HOUR },
  nat: { kind: 'eum', layer: 'mumi:wideareacoverage_rgb_natural', format: 'image/jpeg', label: 'GEO RING COLOUR', step: 3 * HOUR },
  mtg: { kind: 'eum', layer: 'mtg_fd:rgb_geocolour', format: 'image/png', label: 'METEOSAT-12', step: 10 * MIN },
  // `bounds` keep tile requests inside each satellite's disc. GOES-West straddles the antimeridian, so it has two.
  gw: { kind: 'gibs', layer: 'GOES-West_ABI_GeoColor', level: 7, label: 'GOES-WEST', step: 10 * MIN,
    bounds: [[-180, -81, -57, 81], [143, -81, 180, 81]] },
  ge: { kind: 'gibs', layer: 'GOES-East_ABI_GeoColor', level: 7, label: 'GOES-EAST', step: 10 * MIN,
    bounds: [[-155, -81, 5, 81]] },
};

/** Variants of the view. Satellite ones list a `stack` drawn bottom to top; model ones name a GFS `field`. */
export const METEO = {
  geocolour: {
    label: 'GEOCOLOUR', kind: 'sat', stack: ['ir', 'gw', 'ge', 'mtg'],
    name: 'True colour by day, infrared with city lights by night. Americas, Atlantic, Europe and Africa every 10 minutes; infrared elsewhere every 3 hours.',
  },
  natural: {
    label: 'NATURAL', kind: 'sat', stack: ['nat'],
    name: 'Daylight colour from every geostationary satellite, every 3 hours. Ice cloud cyan, vegetation green; the night side is black.',
  },
  infrared: {
    label: 'INFRARED', kind: 'sat', stack: ['ir'],
    name: 'Thermal infrared from every geostationary satellite, every 3 hours. Whole globe, day and night; cold cloud tops bright.',
  },
  wind: {
    label: 'WIND', kind: 'model', field: 'wind10', ramp: 'wind', maxSpeed: 30, pxPerMs: 0.11,
    name: 'Wind 10 m above the ground from the NOAA GFS model, every 3 hours. Streaks flow with the wind; colour shows its speed.',
  },
  jet: {
    label: 'JET STREAM', kind: 'model', field: 'wind250', ramp: 'wind', maxSpeed: 80, pxPerMs: 0.045,
    name: 'Wind at 250 hPa, about 10 km up, where the jet streams run (NOAA GFS model, every 3 hours).',
  },
  temp: {
    label: 'TEMPERATURE', kind: 'model', field: 't2m', ramp: 'temp',
    name: 'Air temperature 2 m above the ground from the NOAA GFS model, every 3 hours.',
  },
};

// ---------------------------------------------------------------- colour ramps

const RAMPS = {
  // degrees C
  temp: [[-50, '#2a0a40'], [-35, '#5a2a8c'], [-25, '#3b4fc0'], [-15, '#2f8bdc'], [-5, '#59d0ea'], [0, '#d6f6ff'],
    [5, '#62d692'], [12, '#b5e35a'], [18, '#f5df58'], [24, '#f5a23a'], [30, '#e6552c'], [38, '#b41f3c'], [48, '#5c0b2a']],
  // fraction of the variant's top speed
  wind: [[0, '#0a2733'], [0.1, '#12566b'], [0.2, '#1a8f88'], [0.3, '#47bf6c'], [0.42, '#c9d74a'], [0.55, '#f2a13a'],
    [0.7, '#e3543a'], [0.85, '#b4246c'], [1, '#6e1aa0']],
};

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

/** 256-entry lookup table over [lo, hi]. */
function lut(stops) {
  const lo = stops[0][0], hi = stops[stops.length - 1][0];
  const out = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const v = lo + (i / 255) * (hi - lo);
    let k = 1;
    while (k < stops.length - 1 && stops[k][0] < v) k++;
    const [a, ca] = stops[k - 1], [b, cb] = stops[k];
    const f = Math.max(0, Math.min(1, (v - a) / (b - a)));
    const A = rgb(ca), B = rgb(cb);
    for (let c = 0; c < 3; c++) out[i * 3 + c] = A[c] + (B[c] - A[c]) * f;
  }
  return { lo, hi, table: out };
}

const LUTS = { temp: lut(RAMPS.temp), wind: lut(RAMPS.wind) };

// ---------------------------------------------------------------- state

let map = null;
let current = null;                   // variant id while the view is on
let newest = {};                      // satellite layer key -> ms of the newest frame known
let newestAt = 0;
const shown = {};                     // layer key -> { time, ids, at } on the map
const pending = {};                   // layer key -> frame loading above it
const want = {};                      // layer key -> frame wanted next
let gen = 0;
let refreshTimer = null;
let lastFollow = 0;

/** The board time the view shows: never later than now. */
const boardTime = () => Math.min(clock.now(), Date.now());
const iso = (ms) => new Date(ms).toISOString().replace('.000Z', 'Z');

// ---------------------------------------------------------------- geostationary frames

function tilesFor(key, time) {
  const def = LAYERS[key];
  if (def.kind === 'gibs') {
    // "default" resolves to the newest complete frame; the query string only defeats stale caches.
    return [`${GIBS}/${def.layer}/default/${time || 'default'}/GoogleMapsCompatible_Level${def.level}/{z}/{y}/{x}.png${time ? '' : `?frame=${Math.floor(Date.now() / 600000)}`}`];
  }
  const q = `service=WMS&request=GetMap&version=1.3.0&layers=${def.layer}&styles=&format=${def.format}&transparent=true&crs=EPSG:3857&width=512&height=512`;
  return [`${EUM}?${q}&bbox={bbox-epsg-3857}${time ? `&time=${encodeURIComponent(time)}` : `&frame=${Math.floor(Date.now() / 600000)}`}`];
}

/** The frame a layer should show at board time `t`: its newest at or before `t`. null means "the latest". */
function frameFor(key, t) {
  const top = newest[key];
  if (clock.live || (top && t >= top)) return top ? iso(top) : null;
  return iso(Math.floor(t / LAYERS[key].step) * LAYERS[key].step);
}

async function fetchNewest() {
  try {
    const res = await getJSON('/api/geo');
    for (const [key, def] of Object.entries(LAYERS)) {
      const t = (def.kind === 'gibs' ? res.gibs : res.eumetview)[def.layer];
      if (t) newest[key] = Date.parse(t);
    }
  } catch { /* the imagery still loads; only the timestamps are lost */ }
  newestAt = Date.now();
}

/** The map layer that frames of `key` must sit below, keeping the variant's stacking order. */
function beforeFor(key) {
  const stack = METEO[current].stack;
  for (const k of stack.slice(stack.indexOf(key) + 1)) {
    const f = shown[k] || pending[k];
    if (f) return f.ids[0];
  }
  return 'water';
}

function addFrame(key, time) {
  const def = LAYERS[key];
  const g = ++gen;
  const before = beforeFor(key);
  const ids = (def.bounds || [null]).map((_, i) => `meteo-${key}-${g}-${i}`);
  ids.forEach((id, i) => {
    const source = {
      type: 'raster', tiles: tilesFor(key, time),
      tileSize: def.kind === 'gibs' ? 256 : 512, maxzoom: def.kind === 'gibs' ? def.level : 6,
      attribution: def.kind === 'gibs' ? 'NOAA / NASA GIBS' : 'EUMETSAT',
    };
    if (def.bounds) source.bounds = def.bounds[i];
    map.addSource(id, source);
    map.addLayer({ id, type: 'raster', source: id, paint: { 'raster-fade-duration': 0 } }, before);
  });
  return { time, ids, at: performance.now(), tiles: false };
}

function dropFrame(f) {
  if (!f) return;
  for (const id of f.ids) {
    if (map.getLayer(id)) map.removeLayer(id);
    if (map.getSource(id)) map.removeSource(id);
  }
}

function pump(key) {
  const time = want[key];
  const p = pending[key];
  if (p) {
    if (p.time === time) return;
    if (performance.now() - p.at < SETTLE_MS) return;     // let it land; pump runs again when it does
    dropFrame(p); pending[key] = null;
  }
  if (shown[key] && shown[key].time === time) return;
  const f = addFrame(key, time);
  if (!shown[key]) { shown[key] = f; emit('meteo'); return; }
  pending[key] = f;
  emit('meteo');
}

function settle(force) {
  for (const key of Object.keys(pending)) {
    const p = pending[key];
    if (!p) continue;
    const ready = p.ids.every((id) => map.getSource(id) && map.isSourceLoaded(id));
    if ((ready && (p.tiles || force === 'idle')) || performance.now() - p.at > SETTLE_MS) {
      dropFrame(shown[key]);
      shown[key] = p; pending[key] = null;
      emit('meteo');
      pump(key);
    }
  }
}

function followSatellites(force) {
  if (!current || METEO[current].kind !== 'sat' || !newestAt) return;   // wait for the first frame times
  const t = boardTime();
  for (const key of METEO[current].stack) {
    const time = frameFor(key, t);
    if (force || want[key] !== time) { want[key] = time; pump(key); }
  }
}

function clearSatellites() {
  for (const key of Object.keys(LAYERS)) {
    dropFrame(shown[key]); dropFrame(pending[key]);
    shown[key] = pending[key] = null; delete want[key];
  }
}

// ---------------------------------------------------------------- model fields

const fields = new Map();             // request key -> Promise of decoded field
let field = null;                     // decoded field on screen
let fieldKey = null;                  // request key wanted
let fieldError = null;
let fieldBusy = false;
let imageUrl = null;

function decode(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Int16Array(bytes.buffer);
}

function requestKey(variant) {
  const f = METEO[variant].field;
  // Live: refresh as each 3-hourly step comes round. Past: one key per model step.
  return clock.live ? `${f}|live|${Math.floor(Date.now() / (90 * MIN))}` : `${f}|${Math.round(boardTime() / (3 * HOUR))}`;
}

function loadField(variant, key) {
  if (!fields.has(key)) {
    const f = METEO[variant].field;
    const t = clock.live ? '' : `&t=${Math.round(boardTime())}`;
    const p = getJSON(`/api/meteo?field=${f}${t}`).then((d) => ({
      ...d, field: f,
      u: d.u ? decode(d.u) : null, v: d.v ? decode(d.v) : null, t: d.t ? decode(d.t) : null,
    }));
    p.catch(() => fields.delete(key));
    fields.set(key, p);
    if (fields.size > 16) fields.delete(fields.keys().next().value);
  }
  return fields.get(key);
}

/** Bilinear sample of a field array at a point; values come back in the field's units. */
function sample(d, arr, lon, lat) {
  const x = ((((lon - d.lon0) % 360) + 360) % 360) / d.d;
  const y = Math.max(0, Math.min(d.ny - 1.001, (d.lat0 - lat) / d.d));
  const x0 = Math.floor(x), y0 = Math.floor(y);
  const x1 = (x0 + 1) % d.nx, y1 = y0 + 1;
  const fx = x - x0, fy = y - y0;
  const a = arr[y0 * d.nx + x0], b = arr[y0 * d.nx + x1], c = arr[y1 * d.nx + x0], e = arr[y1 * d.nx + x1];
  return ((a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + e * fx) * fy) * d.scale;
}

/** Paint the field as a Web Mercator image for the globe. */
function fieldImage(d, variant) {
  const W = 1024, H = 1024;
  const cv = document.createElement('canvas');
  cv.width = W; cv.height = H;
  const g = cv.getContext('2d');
  const img = g.createImageData(W, H);
  const px = img.data;
  const v = METEO[variant];
  const L = LUTS[v.ramp];
  const span = L.hi - L.lo;
  const alpha = v.ramp === 'temp' ? 200 : 190;
  for (let y = 0; y < H; y++) {
    const lat = (Math.atan(Math.sinh(Math.PI * (1 - (2 * (y + 0.5)) / H))) * 180) / Math.PI;
    for (let x = 0; x < W; x++) {
      const lon = -180 + (360 * (x + 0.5)) / W;
      let val;
      if (d.t) val = sample(d, d.t, lon, lat);
      else {
        const u = sample(d, d.u, lon, lat), w = sample(d, d.v, lon, lat);
        val = Math.hypot(u, w) / v.maxSpeed;
      }
      const i = Math.max(0, Math.min(255, Math.round(((val - L.lo) / span) * 255))) * 3;
      const o = (y * W + x) * 4;
      px[o] = L.table[i]; px[o + 1] = L.table[i + 1]; px[o + 2] = L.table[i + 2]; px[o + 3] = alpha;
    }
  }
  g.putImageData(img, 0, 0);
  return cv;
}

async function showField(variant) {
  const key = requestKey(variant);
  if (key === fieldKey) return;
  fieldKey = key;
  fieldBusy = true; fieldError = null;
  emit('meteo');
  let d;
  try {
    d = await loadField(variant, key);
  } catch (e) {
    if (fieldKey === key) { fieldBusy = false; fieldError = e.message; fieldKey = null; emit('meteo'); }
    return;
  }
  if (fieldKey !== key || current !== variant) return;
  const cv = fieldImage(d, variant);
  const blob = await new Promise((res) => cv.toBlob(res, 'image/png'));
  if (fieldKey !== key || current !== variant) return;
  const url = URL.createObjectURL(blob);
  const coordinates = [[-180, MERC_LAT], [180, MERC_LAT], [180, -MERC_LAT], [-180, -MERC_LAT]];
  const src = map.getSource('meteo-field');
  if (src) src.updateImage({ url, coordinates });
  else {
    map.addSource('meteo-field', { type: 'image', url, coordinates });
    map.addLayer({ id: 'meteo-field', type: 'raster', source: 'meteo-field', paint: { 'raster-fade-duration': 0, 'raster-resampling': 'linear' } }, 'water');
  }
  if (imageUrl) setTimeout(((old) => () => URL.revokeObjectURL(old))(imageUrl), 3000);
  imageUrl = url;
  field = d; fieldBusy = false;
  particles.reset();
  emit('meteo');
}

function clearField() {
  if (map.getLayer('meteo-field')) map.removeLayer('meteo-field');
  if (map.getSource('meteo-field')) map.removeSource('meteo-field');
  field = null; fieldKey = null; fieldBusy = false; fieldError = null;
  particles.stop();
}

// ---------------------------------------------------------------- wind particles

const particles = (() => {
  let cv = null, g = null, raf = 0, list = [], lastFrame = 0, moving = false, dpr = 1;
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function size() {
    const box = map.getContainer();
    dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = box.clientWidth * dpr; cv.height = box.clientHeight * dpr;
    cv.style.width = `${box.clientWidth}px`; cv.style.height = `${box.clientHeight}px`;
  }

  function ensure() {
    if (cv) return;
    cv = h('canvas', { id: 'wind-canvas', 'aria-hidden': 'true' });
    map.getContainer().append(cv);
    g = cv.getContext('2d');
    size();
    window.addEventListener('resize', () => { size(); reset(); });
    map.on('movestart', () => { moving = true; });
    map.on('move', () => g && g.clearRect(0, 0, cv.width, cv.height));
    map.on('moveend', () => { moving = false; reset(); });
  }

  const occluded = (lon, lat) => {
    const tr = map.transform;
    return tr && tr.isLocationOccluded ? tr.isLocationOccluded({ lng: lon, lat }) : false;
  };

  function spawn(p) {
    const W = cv.width / dpr, H = cv.height / dpr;
    for (let k = 0; k < 6; k++) {
      const x = Math.random() * W, y = Math.random() * H;
      const ll = map.unproject([x, y]);
      if (!ll || Math.abs(ll.lat) > 84) continue;
      const back = map.project(ll);
      if (Math.abs(back.x - x) > 2 || Math.abs(back.y - y) > 2 || occluded(ll.lng, ll.lat)) continue;
      p.lon = ll.lng; p.lat = ll.lat; p.x = x; p.y = y;
      p.age = 0; p.life = 40 + Math.random() * 70;
      return;
    }
    p.lon = Math.random() * 360 - 180; p.lat = Math.random() * 160 - 80; p.x = null;
    p.age = 0; p.life = 10;
  }

  function reset() {
    if (!cv || !field || !field.u) return;
    const W = cv.width / dpr, H = cv.height / dpr;
    const n = Math.round(Math.min(5000, Math.max(800, (W * H) / 320)));
    list = Array.from({ length: n }, () => {
      const p = {};
      spawn(p);
      p.age = Math.random() * p.life;               // stagger so they do not all respawn together
      return p;
    });
    g.clearRect(0, 0, cv.width, cv.height);
  }

  function frame(ts) {
    raf = requestAnimationFrame(frame);
    if (!field || !field.u || document.hidden || moving) return;
    if (ts - lastFrame < 30) return;                // about 30 frames a second is plenty
    lastFrame = ts;
    const v = METEO[current];
    if (!v || v.kind !== 'model' || !v.maxSpeed) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.globalCompositeOperation = 'destination-in';
    g.fillStyle = 'rgba(0,0,0,0.92)';
    g.fillRect(0, 0, cv.width, cv.height);
    g.globalCompositeOperation = 'source-over';
    // degrees per (m/s) per frame, so streaks move at a steady pace on screen at any zoom
    const degPerMs = v.pxPerMs / ((512 * 2 ** map.getZoom()) / 360);
    const buckets = [[], [], [], []];
    for (const p of list) {
      if (++p.age > p.life) { spawn(p); continue; }
      const u = sample(field, field.u, p.lon, p.lat), w = sample(field, field.v, p.lon, p.lat);
      const cos = Math.max(0.2, Math.cos((p.lat * Math.PI) / 180));
      p.lon += (u * degPerMs) / cos;
      p.lat += w * degPerMs;
      if (p.lon > 180) p.lon -= 360; else if (p.lon < -180) p.lon += 360;
      if (Math.abs(p.lat) > 84 || occluded(p.lon, p.lat)) { spawn(p); continue; }
      const q = map.project([p.lon, p.lat]);
      if (p.x !== null && Math.abs(q.x - p.x) < 40 && Math.abs(q.y - p.y) < 40) {
        const s = Math.hypot(u, w) / v.maxSpeed;
        buckets[s < 0.15 ? 0 : s < 0.35 ? 1 : s < 0.6 ? 2 : 3].push(p.x, p.y, q.x, q.y);
      }
      p.x = q.x; p.y = q.y;
    }
    const styles = ['rgba(226,255,247,0.38)', 'rgba(226,255,247,0.6)', 'rgba(255,255,255,0.8)', 'rgba(255,255,255,0.95)'];
    g.lineWidth = 1.1;
    buckets.forEach((seg, i) => {
      if (!seg.length) return;
      g.strokeStyle = styles[i];
      g.beginPath();
      for (let k = 0; k < seg.length; k += 4) { g.moveTo(seg[k], seg[k + 1]); g.lineTo(seg[k + 2], seg[k + 3]); }
      g.stroke();
    });
  }

  return {
    reset() {
      const v = current && METEO[current];
      if (!v || !v.maxSpeed || reduced) { this.stop(); return; }
      ensure();
      cv.hidden = false;
      reset();
      if (!raf) raf = requestAnimationFrame(frame);
    },
    stop() {
      cancelAnimationFrame(raf); raf = 0; list = [];
      if (cv) { g.clearRect(0, 0, cv.width, cv.height); cv.hidden = true; }
    },
  };
})();

// ---------------------------------------------------------------- cursor probe and legend

const compass = (deg) => ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(deg / 22.5) % 16];

/** What the model says at a point, as text, or null. */
export function meteoValueAt(lon, lat) {
  if (!field || !current || METEO[current].kind !== 'model') return null;
  if (field.t) {
    const c = sample(field, field.t, lon, lat);
    return `${c.toFixed(1)}°C  ${Math.round(c * 1.8 + 32)}°F`;
  }
  const u = sample(field, field.u, lon, lat), w = sample(field, field.v, lon, lat);
  const s = Math.hypot(u, w);
  const from = ((Math.atan2(-u, -w) * 180) / Math.PI + 360) % 360;
  return `${Math.round(s * 3.6)} KM/H  ${Math.round(s * 1.944)} KT  FROM ${compass(from)} ${String(Math.round(from)).padStart(3, '0')}°`;
}

function initProbe() {
  const el = h('div', { id: 'wx-probe', hidden: true });
  document.body.append(el);
  map.on('mousemove', (e) => {
    const text = meteoValueAt(e.lngLat.lng, e.lngLat.lat);
    if (!text || !$('#tooltip').hidden || S.drawing) { el.hidden = true; return; }
    el.textContent = text;
    el.hidden = false;
    const { clientX: x, clientY: y } = e.originalEvent;
    el.style.left = `${Math.min(window.innerWidth - el.offsetWidth - 8, x + 16)}px`;
    el.style.top = `${y + 16}px`;
  });
  map.on('mouseout', () => { el.hidden = true; });
  map.on('movestart', () => { el.hidden = true; });
}

const hhmm = (ms) => `${hms(ms).slice(0, 5)}Z`;

function legendTicks(v) {
  if (v.ramp === 'temp') return [-40, -20, 0, 20, 40].map((c) => [c, `${c}°`]);
  const kmh = v.maxSpeed * 3.6;
  const step = kmh > 200 ? 50 : 20;
  const out = [];
  for (let k = 0; k <= kmh; k += step) out.push([k / 3.6 / v.maxSpeed, String(k)]);
  return out;
}

function paintLegend() {
  const el = $('#wx-legend');
  if (!current) { el.hidden = true; return; }
  const v = METEO[current];
  const kids = [h('div', { class: 'wl-head' }, h('b', null, v.label), h('button', { class: 'x', title: 'What is this?', onclick: () => toast(v.name.toUpperCase(), false, 7000) }, '?'))];
  if (v.kind === 'sat') {
    for (const key of [...v.stack].reverse()) {
      const f = shown[key];
      const t = f && f.time ? Date.parse(f.time) : newest[key];
      kids.push(h('div', { class: 'wl-row' + (pending[key] ? ' busy' : '') },
        h('span', null, LAYERS[key].label),
        h('span', null, pending[key] ? 'LOADING' : t ? `${dmy(t).slice(0, 6)} ${hhmm(t)}` : 'LATEST')));
    }
  } else {
    const L = LUTS[v.ramp];
    const bar = h('div', { class: 'wl-bar', style: { background: `linear-gradient(90deg, ${RAMPS[v.ramp].map(([s, c]) => `${c} ${(((s - L.lo) / (L.hi - L.lo)) * 100).toFixed(1)}%`).join(', ')})` } });
    const ticks = h('div', { class: 'wl-ticks' }, legendTicks(v).map(([val, label]) =>
      h('span', { style: { left: `${(((val - L.lo) / (L.hi - L.lo)) * 100).toFixed(1)}%` } }, label)));
    kids.push(bar, ticks, h('div', { class: 'wl-unit' }, v.ramp === 'temp' ? 'AIR TEMPERATURE, °C' : 'WIND SPEED, KM/H'));
    const when = field && Date.parse(field.valid);
    kids.push(h('div', { class: 'wl-row' + (fieldBusy ? ' busy' : '') },
      h('span', null, fieldError ? 'NO DATA' : fieldBusy ? 'LOADING' : 'VALID'),
      h('span', { class: fieldError ? 'red' : '' }, fieldError || (when ? `${dmy(when).slice(0, 6)} ${hhmm(when)}` : '...'))));
    if (field && !fieldError) {
      const run = Date.parse(field.run);
      kids.push(h('div', { class: 'wl-src' }, `GFS RUN ${dmy(run).slice(0, 6)} ${hms(run).slice(0, 2)}Z +${field.step}H · HOVER FOR VALUES`));
    }
  }
  el.replaceChildren(...kids);
  el.hidden = false;
}

// ---------------------------------------------------------------- public

/** Human summary of what is on screen, for the readout. */
export function meteoStatus() {
  if (!current) return null;
  const v = METEO[current];
  if (v.kind === 'model') {
    const t = field && Date.parse(field.valid);
    return { label: v.label, when: t || null, detail: v.name };
  }
  const stamps = v.stack.map((k) => (shown[k] && shown[k].time ? Date.parse(shown[k].time) : newest[k])).filter(Boolean);
  return {
    label: v.label, when: stamps.length ? Math.max(...stamps) : null,
    detail: v.stack.map((k) => `${LAYERS[k].label}: ${shown[k] && shown[k].time ? `${hhmm(Date.parse(shown[k].time))}` : 'LATEST'} (EVERY ${LAYERS[k].step >= HOUR ? `${LAYERS[k].step / HOUR} H` : `${LAYERS[k].step / MIN} MIN`})`).join('\n'),
  };
}

async function refresh() {
  if (!current) return;
  if (METEO[current].kind === 'sat') {
    await fetchNewest();
    followSatellites();
  } else {
    showField(current);
  }
}

export async function enableMeteo(m, variant) {
  map = m;
  const was = current;
  current = variant;
  // The view never runs ahead of real time.
  if (!clock.live && clock.now() > Date.now()) clock.goLive();
  if (!was || METEO[was].kind !== METEO[variant].kind || METEO[variant].kind === 'sat') clearSatellites();
  if (METEO[variant].kind === 'sat') {
    clearField();
    if (Date.now() - newestAt > REFRESH_MS) await fetchNewest();
    if (current !== variant) return;
    followSatellites(true);
  } else {
    if (!was || METEO[was].field !== METEO[variant].field) { if (map.getLayer('meteo-field')) clearField(); }
    if (!field) particles.stop();
    showField(variant);
    if (field) particles.reset();
  }
  stop(refreshTimer);
  refreshTimer = every(REFRESH_MS, refresh);
  emit('meteo');
}

export function disableMeteo(m) {
  map = m;
  current = null;
  stop(refreshTimer);
  refreshTimer = null;
  clearSatellites();
  clearField();
  emit('meteo');
}

export function initMeteo(m) {
  map = m;
  // METEO's section of the map key (legend.js shows or hides the key around it).
  ($('#legend-body') || document.body).prepend(h('div', { id: 'wx-legend', class: 'lg-sec', hidden: true, 'aria-live': 'polite' }));
  initProbe();
  map.on('sourcedata', (e) => {
    if (!e.sourceId || !e.sourceId.startsWith('meteo-') || !e.tile) return;
    for (const p of Object.values(pending)) if (p && p.ids.includes(e.sourceId)) p.tiles = true;
    settle();
  });
  map.on('idle', () => settle('idle'));
  every(1000, settle, { when: () => Object.values(pending).some(Boolean) });
  on('meteo', paintLegend);
  // Follow the board clock: on a jump straight away, while it runs at most once a second.
  const follow = () => {
    if (!current) return;
    if (!clock.live && clock.now() > Date.now() + 1000) { clock.goLive(); return; }
    if (METEO[current].kind === 'sat') followSatellites();
    else showField(current);
  };
  on('clock', follow);
  on('tick', () => {
    if (!current || performance.now() - lastFollow < 1000) return;
    lastFollow = performance.now();
    follow();
  });
}
