// CCD: coherent change detection between NISAR geocoded SLC (GSLC) scenes.
//
// Coherence measures how much the fine radar "texture" (phase) of the ground stayed the same
// between two dates, from 0 (nothing in common) to 1 (unchanged). Buildings, roads and bare
// ground stay coherent for months; anything that disturbs the surface (vehicles, digging,
// demolition, ploughing, fire, flooding) destroys coherence even when the change is too small
// to see in the imagery. NISAR GSLC products from the same track and frame share one grid, and
// their phase is referenced to the terrain, so coherence is computed directly here:
//
//   gamma = |sum(a * conj(b))| / sqrt(sum|a|^2 * sum|b|^2)   over a window of about 50 m.
//
// With two scenes (before, after) the map shows their coherence: low values mark change, but
// also vegetation, water and anything else that never holds coherence. With a third, earlier
// reference scene, the reference pair shows what is normally coherent, and coherence loss is
// what was coherent then (>= 0.5) and dropped by at least 0.3 in the before/after pair. That is
// the classic CCD product.
//
// The server reads only the HDF5 chunks covering the area (nisar.py); the products need a free
// NASA Earthdata login, through a token set on the server.

import { S, emit } from './state.js';
import { map, setData, fitTo } from './globe.js';
import { ANCHOR_OVERLAY } from './basemap.js';
import { currentAOI } from './archive.js';
import { boxAround } from './frames.js';
import { ringBox, ringAreaKm2, ringWidthKm } from './draw.js';
import { startJob } from './jobs.js';
import { h, toast, getJSON, isoDay, stamp, DAY } from './util.js';

const ASF = 'https://api.daac.asf.alaska.edu/services/search/param';
const AREAS = [[2.5, '5 KM'], [5, '10 KM'], [10, '20 KM']];
const MAX_POLY_KM = 30;
const LOSS = 0.3, STABLE = 0.5, LOW = 0.3;
export const CCD_COLOURS = { loss: '#ff453a', low: '#ffb300' };

export const ccd = { half: 5, pol: 'HH', key: null, picks: {}, scenes: null, searching: false, searchKey: null, searchErr: null,
  status: null, job: null, progress: 0, note: '', res: null, mode: 'change', opacity: 0.85 };

// ---------------------------------------------------------------- scenes

const trackOf = (r) => `${r.props.pathNumber}/${r.props.frameNumber}/${(r.props.flightDirection || '').slice(0, 1)}`;
const trackLabel = (k) => { const [p, f, d] = k.split('/'); return `TRACK ${p} FRAME ${f} ${d === 'A' ? 'ASC' : d === 'D' ? 'DESC' : ''}`; };

function aoiQuery(aoi) {
  const q = new URLSearchParams();
  if (aoi.type === 'point') q.set('intersectsWith', `POINT(${aoi.lon.toFixed(5)} ${aoi.lat.toFixed(5)})`);
  else if (aoi.type === 'poly') q.set('intersectsWith', `POINT(${aoi.lon.toFixed(5)} ${aoi.lat.toFixed(5)})`);
  else if (aoi.type === 'box') q.set('bbox', aoi.bbox.join(','));
  return q;
}

async function search(rerender) {
  const aoi = S.resultMeta.aoi || currentAOI();
  if (!aoi || aoi.type === 'global') return;
  const t1 = S.custom && S.to ? Date.parse(`${S.to}T23:59:59Z`) : Date.now();
  const t0 = S.custom && S.from ? Date.parse(`${S.from}T00:00:00Z`) : Date.now() - Math.max(60, S.pastDays) * DAY;
  const key = JSON.stringify([aoi, isoDay(t0), isoDay(t1)]);
  if (ccd.searchKey === key && (ccd.scenes || ccd.searching)) return;
  Object.assign(ccd, { searchKey: key, searching: true, searchErr: null });
  const q = aoiQuery(aoi);
  q.set('dataset', 'NISAR'); q.set('processingLevel', 'GSLC'); q.set('maxResults', '250'); q.set('output', 'geojson');
  q.set('start', new Date(t0).toISOString().replace(/\.\d+Z$/, 'Z')); q.set('end', new Date(Math.min(t1, Date.now())).toISOString().replace(/\.\d+Z$/, 'Z'));
  try {
    const res = await getJSON(`${ASF}?${q}`);
    const best = new Map();
    for (const f of res.features || []) {
      const p = f.properties;
      const k = `${p.pathNumber}/${p.frameNumber}/${p.startTime}`;
      const prev = best.get(k);
      if (!prev || (p.processingDate || '') > (prev.props.processingDate || '')) {
        best.set(k, { id: p.sceneName, time: Date.parse(p.startTime), url: p.url, props: p, geometry: f.geometry, gb: (Object.entries(p.bytes || {}).find(([n]) => n.endsWith('.h5')) || [0, { bytes: 0 }])[1].bytes / 1e9 });
      }
    }
    if (ccd.searchKey !== key) return;
    ccd.scenes = [...best.values()].filter((r) => r.url).sort((a, b) => b.time - a.time);
    ccd.picks = {};
  } catch (e) {
    ccd.searchErr = e.message;
  }
  ccd.searching = false;
  rerender();
}

function groups() {
  const by = new Map();
  for (const r of ccd.scenes || []) {
    const k = trackOf(r);
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(r);
  }
  return [...by.entries()].sort((a, b) => b[1].length - a[1].length || b[1][0].time - a[1][0].time);
}

/** Default picks in a track: the newest scene as AFTER, the one before as BEFORE, and the one before that as REFERENCE. */
function defaults(list) {
  return { after: list[0] && list[0].id, before: list[1] && list[1].id, ref: list[2] ? list[2].id : '' };
}

// ---------------------------------------------------------------- area

function areaRing() {
  if (ccd.half === 'focus' && !S.targetArea) ccd.half = 5;
  return ccd.half === 'focus' ? S.targetArea : null;
}

function areaBox() {
  const ring = areaRing();
  if (ring) return ringBox(ring);
  const c = S.target || [map.getCenter().lng, map.getCenter().lat];
  return boxAround(c[0], c[1], typeof ccd.half === 'number' ? ccd.half : 5, 1);
}

// ---------------------------------------------------------------- data

async function fetchWindow(url, params, signal) {
  const q = new URLSearchParams({ url, pol: ccd.pol, ...params });
  const res = await fetch(`/api/nisar/window?${q}`, { signal });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try { msg = (await res.json()).error || msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  const buf = await res.arrayBuffer();
  const hl = new DataView(buf).getUint32(0, true);
  const hdr = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
  const raw = buf.slice(4 + hl);
  const n = hdr.cols * hdr.rows;
  let data;
  if (hdr.kind === 'c8') data = new Float32Array(raw);
  else if (hdr.kind === 'c4') data = halfToFloat(new Uint16Array(raw));
  else throw new Error(`unsupported data type ${hdr.kind}`);
  if (data.length < 2 * n) throw new Error('short window from the server');
  return { hdr, data };
}

let HALF = null;
function halfToFloat(u16) {
  if (!HALF) {
    HALF = new Float32Array(65536);
    for (let i = 0; i < 65536; i++) {
      const s = i & 0x8000 ? -1 : 1, e = (i >> 10) & 0x1f, m = i & 0x3ff;
      HALF[i] = e === 0 ? s * 2 ** -14 * (m / 1024) : e === 31 ? (m ? NaN : s * Infinity) : s * 2 ** (e - 15) * (1 + m / 1024);
    }
  }
  const out = new Float32Array(u16.length);
  for (let i = 0; i < u16.length; i++) out[i] = HALF[u16[i]];
  return out;
}

/** Sum over an L x L window around each pixel (separable running sums; edges use the part inside). */
function boxSum(src, W, H, L) {
  const r = (L - 1) >> 1, tmp = new Float32Array(W * H), out = new Float32Array(W * H);
  for (let y = 0; y < H; y++) {
    const o = y * W;
    let acc = 0;
    for (let x = 0; x <= Math.min(r, W - 1); x++) acc += src[o + x];
    for (let x = 0; x < W; x++) {
      tmp[o + x] = acc;
      const add = x + r + 1, sub = x - r;
      if (add < W) acc += src[o + add];
      if (sub >= 0) acc -= src[o + sub];
    }
  }
  for (let x = 0; x < W; x++) {
    let acc = 0;
    for (let y = 0; y <= Math.min(r, H - 1); y++) acc += tmp[y * W + x];
    for (let y = 0; y < H; y++) {
      out[y * W + x] = acc;
      const add = y + r + 1, sub = y - r;
      if (add < H) acc += tmp[add * W + x];
      if (sub >= 0) acc -= tmp[sub * W + x];
    }
  }
  return out;
}

/**
 * Coherence of two complex images (interleaved re, im) over an L x L window, and their mean intensity.
 * Products mark pixels without data as NaN. Those count as zero in the window sums, as the running
 * sums would otherwise carry one NaN along its whole row and column, and their own coherence is NaN.
 */
export function coherence(a, b, W, H, L) {
  const N = W * H;
  const re = new Float32Array(N), im = new Float32Array(N), pa = new Float32Array(N), pb = new Float32Array(N);
  const gap = new Uint8Array(N);
  for (let i = 0; i < N; i++) {
    const ar = a[2 * i], ai = a[2 * i + 1], br = b[2 * i], bi = b[2 * i + 1];
    if (!(Number.isFinite(ar) && Number.isFinite(ai) && Number.isFinite(br) && Number.isFinite(bi))) { gap[i] = 1; continue; }
    re[i] = ar * br + ai * bi;
    im[i] = ai * br - ar * bi;
    pa[i] = ar * ar + ai * ai;
    pb[i] = br * br + bi * bi;
  }
  const sr = boxSum(re, W, H, L), si = boxSum(im, W, H, L), sa = boxSum(pa, W, H, L), sb = boxSum(pb, W, H, L);
  const gamma = new Float32Array(N), power = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    const d = Math.sqrt(sa[i] * sb[i]);
    gamma[i] = !gap[i] && d > 0 && Number.isFinite(d) ? Math.min(1, Math.hypot(sr[i], si[i]) / d) : NaN;
    power[i] = (sa[i] + sb[i]) / 2;
  }
  return { gamma, power };
}

function despeckle(mask, W, H, minPx) {
  const N = W * H, seen = new Uint8Array(N), stack = new Int32Array(N), comp = [];
  for (let s = 0; s < N; s++) {
    if (!mask[s] || seen[s]) continue;
    let top = 0; comp.length = 0;
    stack[top++] = s; seen[s] = 1;
    while (top) {
      const i = stack[--top]; comp.push(i);
      const x = i % W, y = (i - x) / W;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx, yy = y + dy;
        if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const j = yy * W + xx;
        if (mask[j] && !seen[j]) { seen[j] = 1; stack[top++] = j; }
      }
    }
    if (comp.length < minPx) for (const i of comp) mask[i] = 0;
  }
}

const median = (arr, step = 7) => {
  const s = [];
  for (let i = 0; i < arr.length; i += step) if (arr[i] > 0 && Number.isFinite(arr[i])) s.push(arr[i]);
  s.sort((x, y) => x - y);
  return s.length ? s[s.length >> 1] : 0;
};

// ---------------------------------------------------------------- run

let progEl = null, noteEl = null;
function paint() {
  if (progEl) progEl.style.width = `${Math.round(ccd.progress * 100)}%`;
  if (noteEl) noteEl.textContent = ccd.note;
}

async function run(list, rerender) {
  if (ccd.job) ccd.job.abort();
  const pick = (id) => list.find((r) => r.id === id);
  const after = pick(ccd.picks.after), before = pick(ccd.picks.before), ref = ccd.picks.ref ? pick(ccd.picks.ref) : null;
  if (!after || !before || after.id === before.id) { toast('PICK TWO DIFFERENT SCENES', true); return; }
  if (before.time > after.time) { toast('BEFORE MUST BE EARLIER THAN AFTER', true); return; }
  if (ref && ref.time >= before.time) { toast('THE REFERENCE MUST BE EARLIER THAN BEFORE', true); return; }
  const ring = areaRing();
  if (ring && ringWidthKm(ring) > MAX_POLY_KM) {
    toast(`THE FOCUS AREA IS TOO LARGE FOR CCD: AT MOST ${MAX_POLY_KM} KM ACROSS`, true, 5000); return;
  }
  const box = areaBox();
  const ctrl = new AbortController();
  Object.assign(ccd, { job: ctrl, progress: 0, note: 'STARTING…' });
  const job = startJob(`NISAR CCD  ${isoDay(before.time)} TO ${isoDay(after.time)}${ref ? `  REF ${isoDay(ref.time)}` : ''}`, () => ctrl.abort());
  const progress = (f, t) => { ccd.progress = f; ccd.note = t; paint(); job.update(f, t); };
  rerender();
  fitTo(box, { maxZoom: 13, padding: 60 });
  try {
    const scenes = [after, before, ...(ref ? [ref] : [])];
    const got = [];
    let first = null;
    for (const [i, r] of scenes.entries()) {
      progress(i / (scenes.length + 1), `READING ${isoDay(r.time)} (${i + 1} OF ${scenes.length}) FROM NASA EARTHDATA…`);
      const params = first ? { grid: [first.x0, first.y0, first.cols, first.rows].join(','), epsg: first.epsg } : { bbox: box.map((v) => v.toFixed(5)).join(',') };
      const w = await fetchWindow(r.url, params, ctrl.signal);
      first = first || w.hdr;
      got.push(w);
    }
    progress(scenes.length / (scenes.length + 1), 'COMPUTING COHERENCE…');
    await new Promise((res) => setTimeout(res, 0));
    const { cols: W, rows: H, dx, dy } = first;
    const px = Math.abs(dx), L = 2 * Math.max(1, Math.round(25 / px)) + 1;
    const evt = coherence(got[1].data, got[0].data, W, H, L);
    const refc = ref ? coherence(got[2].data, got[1].data, W, H, L) : null;
    // pixels with too little signal (calm water, radar shadow, no data) say nothing about coherence
    const floor = median(evt.power) * 0.03;
    const N = W * H, ok = new Uint8Array(N), change = new Uint8Array(N);
    let nOk = 0, sumEvt = 0, sumRef = 0;
    for (let i = 0; i < N; i++) {
      if (!(evt.power[i] > floor) || Number.isNaN(evt.gamma[i]) || (refc && Number.isNaN(refc.gamma[i]))) continue;
      ok[i] = 1; nOk++; sumEvt += evt.gamma[i];
      if (refc) {
        sumRef += refc.gamma[i];
        if (refc.gamma[i] >= STABLE && refc.gamma[i] - evt.gamma[i] >= LOSS) change[i] = 1;
      } else if (evt.gamma[i] < LOW) change[i] = 1;
    }
    if (!nOk) throw new Error('no part of the area has radar signal in all the scenes: try a larger area or another track');
    despeckle(change, W, H, Math.max(4, Math.round(2000 / (px * Math.abs(dy)))));
    let nChange = 0;
    for (let i = 0; i < N; i++) nChange += change[i];
    const km2 = (n) => (n * px * Math.abs(dy)) / 1e6;
    ccd.res = { box, ring, hdr: first, W, H, L, after, before, ref, evt: evt.gamma, refc: refc && refc.gamma, ok, change,
      stats: { meanEvt: nOk ? sumEvt / nOk : 0, meanRef: refc && nOk ? sumRef / nOk : null, changeKm2: km2(nChange), areaKm2: km2(nOk), pct: nOk ? (100 * nChange) / nOk : 0 } };
    plot();
    emit('layers');
    const s = ccd.res.stats;
    ccd.note = ref ? `COHERENCE LOSS OVER ${s.changeKm2.toFixed(2)} KM² (${s.pct.toFixed(1)}% OF ${s.areaKm2.toFixed(0)} KM² WITH SIGNAL). MEAN COHERENCE ${s.meanRef.toFixed(2)} BEFORE, ${s.meanEvt.toFixed(2)} ACROSS THE CHANGE.`
      : `MEAN COHERENCE ${s.meanEvt.toFixed(2)}; ${s.changeKm2.toFixed(2)} KM² BELOW ${LOW}. ADD A REFERENCE SCENE TO TELL CHANGE FROM GROUND THAT IS NEVER COHERENT.`;
    job.done(ref ? `${s.changeKm2.toFixed(2)} KM² OF COHERENCE LOSS` : `MEAN COHERENCE ${s.meanEvt.toFixed(2)}`);
  } catch (e) {
    ccd.note = ctrl.signal.aborted ? 'CANCELLED.' : `CCD FAILED: ${e.message}`.toUpperCase();
    if (ctrl.signal.aborted) job.cancelled(); else job.fail(ccd.note);
  }
  ccd.job = null;
  rerender();
}

// ---------------------------------------------------------------- map

export function initCcd() {
  map.addSource('cy-ccd-area', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'cy-ccd-area', type: 'line', source: 'cy-ccd-area', paint: { 'line-color': '#ff9ec4', 'line-width': 1.2, 'line-dasharray': [4, 3] } }, ANCHOR_OVERLAY);
}

function image(r) {
  const cv = document.createElement('canvas');
  cv.width = r.W; cv.height = r.H;
  const g = cv.getContext('2d');
  const img = g.createImageData(r.W, r.H);
  const d = img.data;
  const lossCol = [255, 69, 58], lowCol = [255, 179, 0];
  for (let i = 0; i < r.W * r.H; i++) {
    if (!r.ok[i]) continue;
    const o = i * 4;
    if (ccd.mode === 'change') {
      if (!r.change[i]) continue;
      const c = r.ref ? lossCol : lowCol;
      d[o] = c[0]; d[o + 1] = c[1]; d[o + 2] = c[2]; d[o + 3] = 235;
    } else {
      const v = Math.round(255 * Math.max(0, Math.min(1, (ccd.mode === 'reference' && r.refc ? r.refc : r.evt)[i])));
      d[o] = v; d[o + 1] = v; d[o + 2] = v; d[o + 3] = 255;
    }
  }
  g.putImageData(img, 0, 0);
  return cv.toDataURL('image/png');
}

function plot() {
  if (map.getLayer('cy-ccd')) map.removeLayer('cy-ccd');
  if (map.getSource('cy-ccd')) map.removeSource('cy-ccd');
  const r = ccd.res;
  if (!r) { setData('cy-ccd-area', []); return; }
  map.addSource('cy-ccd', { type: 'image', url: image(r), coordinates: r.hdr.corners });
  map.addLayer({ id: 'cy-ccd', type: 'raster', source: 'cy-ccd', paint: { 'raster-opacity': ccd.opacity, 'raster-resampling': 'nearest', 'raster-fade-duration': 0 } }, 'cy-ccd-area');
  setData('cy-ccd-area', [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[...r.hdr.corners, r.hdr.corners[0]]] } }]);
}

export function clearCcd() {
  if (ccd.job) ccd.job.abort();
  ccd.res = null; ccd.note = '';
  plot();
  emit('layers');
}

/** For share cards and the Layers tab. */
export function ccdSummary(bounds) {
  const r = ccd.res;
  if (!r) return null;
  const [w, s, e, n] = r.box;
  if (bounds && (w > bounds[2] || e < bounds[0] || s > bounds[3] || n < bounds[1])) return null;
  return { before: isoDay(r.before.time), after: isoDay(r.after.time), ref: r.ref ? isoDay(r.ref.time) : null, ...r.stats, mode: ccd.mode, box: r.box };
}

// ---------------------------------------------------------------- panel

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([val, label, title]) => h('button', { class: val === current ? 'on' : '', title, onclick: () => onPick(val) }, label)));
}

function savePng() {
  const r = ccd.res;
  const a = h('a', { href: image(r), download: `cheyenne_nisar_ccd_${isoDay(r.before.time)}_${isoDay(r.after.time)}_${ccd.mode}.png` });
  document.body.append(a); a.click(); a.remove();
}

/** The COHERENT CHANGE section for NISAR scans. `hooks.card` opens a map card. */
export function ccdSection(con, rerender, hooks = {}) {
  if (!con.archive || con.archive.provider !== 'asf') return null;
  if (ccd.status === null) {
    ccd.status = 'loading';
    getJSON('/api/nisar/status').then((s) => { ccd.status = s && typeof s.token === 'boolean' ? s : { token: false, old: true }; rerender(); }, () => { ccd.status = { token: false, old: true }; rerender(); });
  }
  const aoi = S.resultMeta.aoi || currentAOI();
  if (!aoi || aoi.type === 'global') {
    return h('div', { class: 'sect' }, h('h3', null, 'COHERENT CHANGE', h('span', null, 'NISAR CCD')),
      h('div', { class: 'note', style: { padding: '0' } }, 'ZOOM IN OR SET A FOCUS TO LOOK FOR NISAR SLC SCENES.'));
  }
  search(rerender);
  const st = ccd.status && ccd.status !== 'loading' ? ccd.status : null;
  const busy = !!ccd.job, r = ccd.res;
  const gs = groups();
  if (gs.length && (!ccd.key || !gs.some(([k]) => k === ccd.key))) { ccd.key = gs[0][0]; ccd.picks = {}; }
  const list = (gs.find(([k]) => k === ccd.key) || [null, []])[1];
  if (list.length && !list.some((x) => x.id === ccd.picks.after)) ccd.picks = defaults(list);
  const pols = [...new Set(list.flatMap((x) => x.props.mainBandPolarization || []))].filter((p) => /^(HH|VV|HV|VH)$/.test(p));
  if (pols.length && !pols.includes(ccd.pol)) ccd.pol = pols.includes('HH') ? 'HH' : pols[0];
  const opt = (r0) => h('option', { value: r0.id }, `${stamp(r0.time)}`);
  const select = (which, allowNone) => h('select', { 'aria-label': which, onchange: (e) => { ccd.picks[which] = e.target.value; rerender(); } },
    allowNone ? h('option', { value: '', selected: !ccd.picks[which] }, 'NONE (TWO-SCENE COHERENCE)') : null,
    list.map((x) => { const o = opt(x); if (ccd.picks[which] === x.id) o.selected = true; return o; }));
  progEl = h('i');
  noteEl = h('div', { class: 'note' + (busy ? ' amber' : ''), style: { padding: '6px 0 0' } }, ccd.note);
  const ready = st && st.token && list.length >= 2;
  return h('div', { class: 'sect' },
    h('h3', null, 'COHERENT CHANGE', h('span', null, 'NISAR CCD')),
    !st ? h('div', { class: 'note', style: { padding: '0' } }, 'CHECKING EARTHDATA ACCESS…')
      : !st.token ? h('div', { class: 'note warn', style: { padding: '0 0 6px' } }, st.old
        ? 'THE SERVER IS OLDER THAN THIS PAGE: RESTART IT (./RUN.SH) TO USE CCD.'
        : 'CCD READS NISAR SLC PRODUCTS, WHICH NEED A FREE NASA EARTHDATA LOGIN. CREATE A TOKEN AT URS.EARTHDATA.NASA.GOV (GENERATE TOKEN), SET IT AS EARTHDATA_TOKEN AND RESTART THE SERVER (SEE README).') : null,
    ccd.searching ? h('div', { class: 'note', style: { padding: '0' } }, 'FINDING NISAR SLC SCENES…')
      : ccd.searchErr ? h('div', { class: 'note err', style: { padding: '0' } }, `SCENE SEARCH FAILED: ${ccd.searchErr}`.toUpperCase())
        : !gs.length ? h('div', { class: 'note', style: { padding: '0' } }, 'NO NISAR SLC SCENES IN THIS WINDOW. WIDEN THE LOOKBACK (CCD LOOKS BACK AT LEAST 60 DAYS).')
          : [
            h('div', { class: 'ctl' },
              h('span', { class: 'k' }, 'TRACK'),
              h('select', { 'aria-label': 'Track and frame', onchange: (e) => { ccd.key = e.target.value; ccd.picks = {}; rerender(); } },
                gs.map(([k, l]) => h('option', { value: k, selected: k === ccd.key }, `${trackLabel(k)}: ${l.length} SCENE${l.length === 1 ? '' : 'S'}`))),
              h('span', { class: 'k' }, 'AFTER'), select('after'),
              h('span', { class: 'k' }, 'BEFORE'), select('before'),
              h('span', { class: 'k' }, 'REFERENCE'), select('ref', true),
              pols.length > 1 ? [h('span', { class: 'k' }, 'POL'), seg(pols.map((p) => [p, p]), ccd.pol, (v) => { ccd.pol = v; rerender(); })] : null,
              h('span', { class: 'k' }, 'AREA'), seg(S.targetArea ? [...AREAS, ['focus', 'FOCUS AREA']] : AREAS, ccd.half, (v) => { ccd.half = v; rerender(); })),
            h('div', { class: 'aoi-note', style: { marginTop: '6px' } },
              `${areaRing() ? `THE FOCUS AREA, ${Math.round(ringAreaKm2(areaRing()))} KM²` : `${(typeof ccd.half === 'number' ? ccd.half : 5) * 2} KM SQUARE AROUND ${S.target ? 'THE FOCUS' : 'THE MIDDLE OF THE VIEW'}`}. `
              + 'THE SCENES MUST SHARE A TRACK AND FRAME. ONLY THE PARTS OF EACH PRODUCT (12-13 GB) COVERING THE AREA ARE READ: ROUGHLY 20-100 MB A SCENE.'),
          ],
    h('div', { class: 'btnrow' },
      busy ? h('button', { class: 'wide', onclick: () => ccd.job.abort() }, 'CANCEL')
        : h('button', { class: 'primary wide', disabled: !ready, onclick: () => run(list, rerender) }, r ? 'RUN AGAIN' : 'DETECT CHANGE')),
    busy ? h('div', { class: 'tl-prog' }, progEl) : null,
    ccd.note ? noteEl : null,
    r && !busy ? [
      h('div', { class: 'ctl', style: { marginTop: '6px' } },
        h('span', { class: 'k' }, 'SHOW'),
        seg([['change', r.ref ? 'COHERENCE LOSS' : 'LOW COHERENCE'], ['coherence', 'COHERENCE'], ...(r.ref ? [['reference', 'REFERENCE PAIR']] : [])], ccd.mode, (v) => { ccd.mode = v; plot(); rerender(); }),
        h('label', { for: 'ccd-op' }, 'OPACITY'),
        h('div', { class: 'inline' }, h('input', { id: 'ccd-op', type: 'range', min: 0.2, max: 1, step: 0.05, value: ccd.opacity,
          oninput: (e) => { ccd.opacity = +e.target.value; if (map.getLayer('cy-ccd')) map.setPaintProperty('cy-ccd', 'raster-opacity', ccd.opacity); } }))),
      h('div', { class: 'burn-legend' }, ccd.mode === 'change'
        ? h('span', null, h('i', { style: { background: r.ref ? CCD_COLOURS.loss : CCD_COLOURS.low } }), r.ref ? `COHERENT ON ${isoDay(r.ref.time)}–${isoDay(r.before.time)}, LOST BY ${isoDay(r.after.time)}` : `COHERENCE BELOW ${LOW}`)
        : [h('span', null, h('i', { style: { background: '#000', outline: '1px solid #3f9c8b' } }), '0 CHANGED'), h('span', null, h('i', { style: { background: '#fff' } }), '1 UNCHANGED')]),
      h('dl', { class: 'facts', style: { marginTop: '6px' } },
        h('dt', null, 'PIXELS'), h('dd', null, `${r.W} × ${r.H} AT ${Math.abs(r.hdr.dx)} × ${Math.abs(r.hdr.dy)} M, ${r.L} × ${r.L} WINDOW`),
        h('dt', null, 'COHERENCE'), h('dd', null, `${r.stats.meanEvt.toFixed(2)} ${isoDay(r.before.time)} TO ${isoDay(r.after.time)}${r.ref ? `; ${r.stats.meanRef.toFixed(2)} ${isoDay(r.ref.time)} TO ${isoDay(r.before.time)}` : ''}`),
        h('dt', null, r.ref ? 'LOSS' : 'LOW'), h('dd', null, `${r.stats.changeKm2.toFixed(2)} KM² (${r.stats.pct.toFixed(1)}%)`)),
      h('div', { class: 'btnrow' },
        h('button', { onclick: savePng }, 'SAVE PNG'),
        hooks.card ? h('button', { onclick: hooks.card }, 'SHARE CARD') : null,
        h('button', { onclick: () => { clearCcd(); rerender(); } }, 'CLEAR')),
      h('div', { class: 'note', style: { padding: '6px 0 0' } }, r.ref
        ? 'COHERENCE LOSS MARKS GROUND THAT WAS STABLE AND THEN DISTURBED: CONSTRUCTION, DEMOLITION, VEHICLES, CRATERING, PLOUGHING, FIRE OR FLOODING. RAIN, SNOW AND WIND ON VEGETATION CAN ALSO CAUSE IT.'
        : 'LOW COHERENCE MARKS CHANGE, BUT ALSO WATER, FORESTS AND FIELDS, WHICH ARE NEVER COHERENT FOR LONG. A REFERENCE SCENE SEPARATES THE TWO.'),
    ] : null,
  );
}

