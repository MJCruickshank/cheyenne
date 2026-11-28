// BURN SCARS: maps burnt ground with Sentinel-2 and follows it through several dates.
//
// For each chosen date the near-infrared (B08) and shortwave-infrared (B12) reflectance over the
// area is fetched as raw numbers from the Planetary Computer, with the scene classification
// (SCL) to mask cloud, cloud shadow, water and snow. The Normalized Burn Ratio is
// NBR = (B08 - B12) / (B08 + B12); fire drops it sharply. The first date is the baseline, and a
// pixel counts as burnt on a later date when:
//
//   dNBR = NBR(baseline) - NBR(date) is at least the severity threshold, and
//   NBR(date) is low and B08 is dark, as charred ground is. These two tests keep out fields
//   that were harvested or dried out between the dates, which also lower NBR.
//
// Each pixel keeps the first date it was seen burnt (the fire's progression) and its largest
// dNBR (severity, in the USGS classes). Patches under half a hectare are dropped as noise.

import { S, emit } from './state.js';
import { map, setData, fitTo } from './globe.js';
import { ANCHOR_OVERLAY } from './basemap.js';
import { PC } from './viz.js';
import { npy, dilate, sceneRing } from './ships.js';
import { startJob } from './jobs.js';
import { boxAround, widthKm, polyMask, mercY } from './frames.js';
import { drawPolygon, ringBox, ringAreaKm2, ringWidthKm } from './draw.js';
import { h, toast, isoDay } from './util.js';

const MAX_PX = 2048;                         // largest crop the imagery service returns
const FULL_PX = 2800;                        // a full tile's grid is at most this many pixels across
const MAX_DATES = 8;
const MAX_POLY_KM = 60;
const MIN_PATCH_M2 = 5000;                   // half a hectare
const CLOUD_BUFFER_PX = 2;
const GOOD_SCL = new Set([2, 4, 5, 7]);      // dark area, vegetation, bare soil, unclassified
const CLOUDY_SCL = new Set([3, 8, 9, 10]);   // cloud shadow, cloud (medium, high), thin cirrus
const AREAS = [[5, '10 KM'], [10, '20 KM'], [25, '50 KM'], ['poly', 'DRAWN'], ['scene', 'FULL TILE']];
export const SENS = {
  strict: { label: 'STRICT', d: 0.44, nbr: 0.0, nir: 0.15, hint: 'Moderate-high severity and above. Fewest false alarms.' },
  normal: { label: 'NORMAL', d: 0.27, nbr: 0.1, nir: 0.18, hint: 'Moderate-low severity and above.' },
  lenient: { label: 'LENIENT', d: 0.1, nbr: 0.2, nir: 0.22, hint: 'Includes low severity. Catches light burns, and more harvested or cleared fields.' },
};
export const SEVERITY = [
  { label: 'LOW', min: 0.1, color: '#ffe45c' },
  { label: 'MODERATE-LOW', min: 0.27, color: '#ffa630' },
  { label: 'MODERATE-HIGH', min: 0.44, color: '#f0463a' },
  { label: 'HIGH', min: 0.66, color: '#8a1f6b' },
];
const STEP_COLOURS = ['#ffe45c', '#ffb02e', '#ff7a1a', '#f0463a', '#c22a6b', '#8a2b8c', '#5a3a9e'];
const stepColour = (k, n) => STEP_COLOURS[n <= 1 ? 3 : Math.round((k / (n - 1)) * (STEP_COLOURS.length - 1))];

export const burn = { half: 10, poly: null, sens: 'normal', picks: null, job: null, progress: 0, note: '', res: null, mode: 'progress', opacity: 0.85 };

// ---------------------------------------------------------------- dates

function daysOf(scenes) {
  const by = new Map();
  for (const r of scenes) {
    const d = isoDay(r.time);
    if (!by.has(d)) by.set(d, []);
    by.get(d).push(r);
  }
  return [...by.entries()].map(([day, recs]) => ({ day, recs, cloud: Math.min(...recs.map((r) => r.cloud ?? 100)), t: recs[0].time }))
    .sort((a, b) => a.t - b.t);
}

/**
 * Default dates: the clearest early one as the baseline, the newest reasonably clear one (fires
 * are usually checked on the latest image), and the clearest of each stretch in between.
 */
function defaultPicks(days) {
  if (days.length < 2) return new Set(days.map((d) => d.day));
  const clearest = (list) => list.reduce((b, d) => (d.cloud < b.cloud - 3 ? d : b), list[0]);
  const third = Math.max(1, Math.floor(days.length / 3));
  const base = clearest(days.slice(0, third));
  const later = days.filter((d) => d.t > base.t);
  if (!later.length) return new Set([base.day]);
  const clearLater = later.filter((d) => d.cloud <= 30);
  const last = (clearLater.length ? clearLater : later).reduce((b, d) => (d.t > b.t ? d : b));
  const between = later.filter((d) => d.t < last.t);
  const picks = [base.day];
  const bins = Math.min(3, between.length);
  for (let b = 0; b < bins; b++) {
    const part = between.slice(Math.floor((b * between.length) / bins), Math.floor(((b + 1) * between.length) / bins));
    if (part.length) picks.push(clearest(part).day);
  }
  picks.push(last.day);
  return new Set(picks);
}

// ---------------------------------------------------------------- area and grid

/**
 * The Sentinel-2 tile for a full-tile run: the tile (MGRS square) of the chosen dates that holds
 * the focus or the middle of the view, outlined by its largest footprint among those dates.
 */
function tileRing(days) {
  const c = S.target || [map.getCenter().lng, map.getCenter().lat];
  const recs = days.filter((d) => burn.picks && burn.picks.has(d.day)).flatMap((d) => d.recs)
    .filter((r) => r.bbox[0] <= c[0] && c[0] <= r.bbox[2] && r.bbox[1] <= c[1] && c[1] <= r.bbox[3]);
  if (!recs.length) return null;
  const count = new Map();
  for (const r of recs) { const t = r.props['s2:mgrs_tile'] || r.id; count.set(t, (count.get(t) || 0) + 1); }
  const tile = [...count.entries()].sort((a, b) => b[1] - a[1])[0][0];
  const same = recs.filter((r) => (r.props['s2:mgrs_tile'] || r.id) === tile);
  const best = same.reduce((a, r) => (ringAreaKm2(sceneRing(r)) > ringAreaKm2(sceneRing(a)) ? r : a), same[0]);
  return { ring: sceneRing(best), tile };
}

function areaRing(days) {
  if (burn.half === 'focus' && !S.targetArea) burn.half = 10;
  if (burn.half === 'scene') { const t = tileRing(days); return t ? t.ring : null; }
  return burn.half === 'poly' ? burn.poly : burn.half === 'focus' ? S.targetArea : null;
}

function areaBox(days) {
  const ring = areaRing(days);
  if (ring) return ringBox(ring);
  const c = S.target || [map.getCenter().lng, map.getCenter().lat];
  return boxAround(c[0], c[1], typeof burn.half === 'number' ? burn.half : 10, 1);
}

/**
 * Pixel grid over the box: 20 m where the area fits in one crop, coarser for bigger areas (a
 * full 110 km tile is mapped at 40 m). Big grids are fetched in crops the service will return.
 */
function gridOf(box, full = false) {
  const wKm = widthKm(box), hKm = (box[3] - box[1]) * 110.57;
  const limit = full ? FULL_PX : MAX_PX;
  const pxm = Math.max(20, Math.ceil((Math.max(wKm, hKm) * 1000) / limit / 5) * 5);
  const W = Math.round((wKm * 1000) / pxm);
  const H = Math.round((W * (mercY(box[3]) - mercY(box[1]))) / (((box[2] - box[0]) * Math.PI) / 180));
  const nx = Math.ceil(W / MAX_PX), ny = Math.ceil(H / MAX_PX);
  const yTop = mercY(box[3]), yBot = mercY(box[1]);
  const lonAt = (x) => box[0] + (x / W) * (box[2] - box[0]);
  const latAt = (y) => (2 * Math.atan(Math.exp(yTop + (y / H) * (yBot - yTop))) - Math.PI / 2) * (180 / Math.PI);
  const chunks = [];
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const x0 = Math.round((i * W) / nx), x1 = Math.round(((i + 1) * W) / nx);
      const y0 = Math.round((j * H) / ny), y1 = Math.round(((j + 1) * H) / ny);
      chunks.push({ x0, y0, w: x1 - x0, h: y1 - y0, bbox: [lonAt(x0), latAt(y1), lonAt(x1), latAt(y0)] });
    }
  }
  return { W, H, pxm, chunks };
}

const cropUrl = (rec, assets, box, W, H, extra = '') =>
  `${PC}/data/v1/item/bbox/${box.map((v) => v.toFixed(6)).join(',')}/${W}x${H}.npy?collection=sentinel-2-l2a&item=${encodeURIComponent(rec.id)}`
  + `${assets.map((a) => `&assets=${a}`).join('')}&dst_crs=epsg:3857${extra}`;

/** NBR and B08 for one date over the grid (NaN where cloudy, water, snow or no data), stitching same-day tiles. */
async function fetchDay(day, box, g, signal, progress) {
  const N = g.W * g.H;
  const nbr = new Float32Array(N).fill(NaN), nir = new Float32Array(N).fill(NaN);
  const recs = day.recs.filter((r) => !(r.bbox[0] > box[2] || r.bbox[2] < box[0] || r.bbox[1] > box[3] || r.bbox[3] < box[1]))
    .sort((a, b) => (a.cloud ?? 100) - (b.cloud ?? 100));
  const jobs = [];
  for (const rec of recs) for (const c of g.chunks) {
    if (!(rec.bbox[0] > c.bbox[2] || rec.bbox[2] < c.bbox[0] || rec.bbox[1] > c.bbox[3] || rec.bbox[3] < c.bbox[1])) jobs.push([rec, c]);
  }
  for (const [i, [rec, c]] of jobs.entries()) {
    progress(i / jobs.length);
    const [bands, scl] = await Promise.all([
      npy(cropUrl(rec, ['B08', 'B12'], c.bbox, c.w, c.h), signal),
      npy(cropUrl(rec, ['SCL'], c.bbox, c.w, c.h, '&resampling=nearest'), signal),
    ]);
    const n = c.w * c.h;
    const off = parseFloat(rec.props['s2:processing_baseline'] || '0') >= 4 ? 1000 : 0;
    const b8 = bands.data.subarray(0, n), b12 = bands.data.subarray(n, 2 * n), ok = bands.data.subarray(2 * n, 3 * n);
    const cls = scl.data.subarray(0, n), sok = scl.data.subarray(n, 2 * n);
    const cloudy = new Uint8Array(n);
    for (let p = 0; p < n; p++) if (sok[p] && CLOUDY_SCL.has(cls[p])) cloudy[p] = 1;
    const nearCloud = dilate(cloudy, c.w, c.h, CLOUD_BUFFER_PX);
    for (let y = 0; y < c.h; y++) {
      for (let x = 0; x < c.w; x++) {
        const p = y * c.w + x, q = (c.y0 + y) * g.W + c.x0 + x;
        if (!Number.isNaN(nbr[q]) || !ok[p] || !sok[p] || !GOOD_SCL.has(cls[p]) || nearCloud[p]) continue;
        const a = Math.max(0, b8[p] - off) / 10000, b = Math.max(0, b12[p] - off) / 10000;
        if (a + b <= 0) continue;
        nbr[q] = (a - b) / (a + b);
        nir[q] = a;
      }
    }
  }
  return { nbr, nir, scenes: recs.map((r) => r.id) };
}

// ---------------------------------------------------------------- analysis

/** Removes burnt patches smaller than `minPx` (8-connected). */
function despeckle(first, W, H, minPx) {
  const N = W * H, seen = new Uint8Array(N), stack = new Int32Array(N), comp = [];
  for (let s = 0; s < N; s++) {
    if (first[s] < 0 || seen[s]) continue;
    let top = 0; comp.length = 0;
    stack[top++] = s; seen[s] = 1;
    while (top) {
      const i = stack[--top]; comp.push(i);
      const x = i % W, y = (i - x) / W;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx, yy = y + dy;
        if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const j = yy * W + xx;
        if (first[j] >= 0 && !seen[j]) { seen[j] = 1; stack[top++] = j; }
      }
    }
    if (comp.length < minPx) for (const i of comp) first[i] = -1;
  }
}

/**
 * Compares dates one at a time, so only the baseline and the current date are held in memory.
 * add(k, date) for k = 0 (the baseline), 1, 2, ...; then finish().
 */
function analyser(g, inside, sens, ndates) {
  const N = g.W * g.H, T = SENS[sens];
  const first = new Int8Array(N).fill(-1), maxD = new Float32Array(N), seen = new Uint8Array(N);
  const steps = [];
  let base = null;
  return {
    add(k, d) {
      const step = { day: d.day, scenes: d.scenes, valid: 0, newPx: 0 };
      steps.push(step);
      for (let p = 0; p < N; p++) {
        if (inside && !inside[p]) continue;
        const v = d.nbr[p];
        if (Number.isNaN(v)) continue;
        seen[p] = 1;
        if (k === 0) { step.valid++; continue; }
        const b = base[p];
        if (Number.isNaN(b)) continue;
        step.valid++;
        const dn = b - v;
        if (dn >= T.d && v < T.nbr && d.nir[p] < T.nir) {
          if (first[p] < 0) first[p] = k;
          if (dn > maxD[p]) maxD[p] = dn;
        }
      }
      if (k === 0) base = d.nbr;
    },
    finish() {
      despeckle(first, g.W, g.H, Math.max(2, Math.round(MIN_PATCH_M2 / (g.pxm * g.pxm))));
      let insidePx = 0, landPx = 0;
      const sev = SEVERITY.map(() => 0);
      for (let p = 0; p < N; p++) {
        if (inside && !inside[p]) continue;
        insidePx++;
        if (seen[p]) landPx++;                                         // land seen clear on at least one date
        if (first[p] < 0) continue;
        steps[first[p]].newPx++;
        let c = 0;
        for (let s = SEVERITY.length - 1; s >= 0; s--) if (maxD[p] >= SEVERITY[s].min) { c = s; break; }
        sev[c]++;
      }
      const km2 = (px) => (px * g.pxm * g.pxm) / 1e6;
      let cum = 0;
      for (const s of steps) {
        cum += s.newPx;
        Object.assign(s, { validPct: landPx ? Math.round((100 * s.valid) / landPx) : 0, newKm2: km2(s.newPx), cumKm2: km2(cum) });
      }
      return { first, maxD, steps, severity: sev.map((px, i) => ({ ...SEVERITY[i], km2: km2(px) })), totalKm2: km2(cum), areaKm2: km2(insidePx), landKm2: km2(landPx) };
    },
  };
}

// ---------------------------------------------------------------- map overlay

export function initBurns() {
  const empty = { type: 'FeatureCollection', features: [] };
  map.addSource('cy-burn-area', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-burn-area', type: 'line', source: 'cy-burn-area',
    paint: { 'line-color': '#ff7a1a', 'line-width': 1.2, 'line-dasharray': [4, 3], 'line-opacity': 0.8 } }, ANCHOR_OVERLAY);
}

function outline(ring, box) {
  const [w, s, e, n] = box;
  setData('cy-burn-area', ring || box ? [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [ring || [[w, s], [e, s], [e, n], [w, n], [w, s]]] } }] : []);
}

function overlayImage(r) {
  const { W, H } = r.g;
  const cv = document.createElement('canvas');
  cv.width = W; cv.height = H;
  const g = cv.getContext('2d');
  const img = g.createImageData(W, H);
  const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const stepRgb = r.steps.map((_, k) => (k ? rgb(stepColour(k - 1, r.steps.length - 1)) : [0, 0, 0]));
  const sevRgb = SEVERITY.map((s) => rgb(s.color));
  for (let p = 0; p < W * H; p++) {
    const k = r.first[p];
    if (k < 0) continue;
    let c;
    if (burn.mode === 'severity') {
      let s = 0;
      for (let q = SEVERITY.length - 1; q >= 0; q--) if (r.maxD[p] >= SEVERITY[q].min) { s = q; break; }
      c = sevRgb[s];
    } else c = stepRgb[k];
    img.data.set([c[0], c[1], c[2], 235], p * 4);
  }
  g.putImageData(img, 0, 0);
  return cv.toDataURL('image/png');
}

function plot() {
  const r = burn.res;
  if (map.getLayer('cy-burn')) map.removeLayer('cy-burn');
  if (map.getSource('cy-burn')) map.removeSource('cy-burn');
  if (!r) { outline(null, null); return; }
  const [w, s, e, n] = r.box;
  map.addSource('cy-burn', { type: 'image', url: overlayImage(r), coordinates: [[w, n], [e, n], [e, s], [w, s]] });
  map.addLayer({ id: 'cy-burn', type: 'raster', source: 'cy-burn', paint: { 'raster-opacity': burn.opacity, 'raster-resampling': 'nearest', 'raster-fade-duration': 0 } }, 'cy-burn-area');
  outline(r.ring, r.box);
}

export function clearBurns() {
  if (burn.job) burn.job.abort();
  burn.res = null; burn.note = '';
  plot();
  emit('layers');
}

// ---------------------------------------------------------------- run

let progEl = null, noteEl = null;
function paint() {
  if (progEl) progEl.style.width = `${Math.round(burn.progress * 100)}%`;
  if (noteEl) noteEl.textContent = burn.note;
}

async function run(days, rerender) {
  if (burn.job) burn.job.abort();
  if (burn.half === 'poly' && !burn.poly) { toast('DRAW THE AREA FIRST', true); return; }
  const chosen = days.filter((d) => burn.picks.has(d.day));
  if (chosen.length < 2) { toast('TICK AT LEAST TWO DATES: A BASELINE AND A LATER ONE', true, 4000); return; }
  const full = burn.half === 'scene';
  const ring = areaRing(days);
  if (full && !ring) { toast('NO TILE OF THE TICKED DATES COVERS THE FOCUS OR THE MIDDLE OF THE VIEW', true, 5000); return; }
  if (ring && !full && ringWidthKm(ring) > MAX_POLY_KM) { toast(`THE AREA IS TOO LARGE: AT MOST ${MAX_POLY_KM} KM ACROSS`, true, 5000); return; }
  const box = areaBox(days);
  const g = gridOf(box, full);
  const mb = (g.W * g.H * 8 * chosen.reduce((a, d) => a + Math.min(2, d.recs.length), 0)) / 1e6;
  if (mb > 400 && !confirm(`This fetches about ${(mb / 1000).toFixed(1)} GB of Sentinel-2 data for ${chosen.length} dates at ${g.pxm} m pixels and may take several minutes.\n\nIt runs in the background; progress is shown in the Active Processes bar. Continue?`)) return;
  const ctrl = new AbortController();
  Object.assign(burn, { job: ctrl, progress: 0, note: 'STARTING…' });
  const job = startJob(`BURN SCARS  ${chosen[0].day} TO ${chosen[chosen.length - 1].day}${full ? `  FULL TILE ${tileRing(days).tile}` : ''}`, () => ctrl.abort());
  rerender();
  fitTo(box, { maxZoom: 13, padding: 60 });
  outline(ring, box);
  try {
    const inside = polyMask(ring, box, g.W, g.H);
    const acc = analyser(g, inside, burn.sens, chosen.length);
    for (const [i, d] of chosen.entries()) {
      const r = await fetchDay(d, box, g, ctrl.signal, (f) => {
        burn.progress = (i + f) / chosen.length;
        burn.note = `FETCHING ${d.day} (${i + 1} OF ${chosen.length})…`;
        paint();
        job.update(burn.progress, burn.note);
      });
      await new Promise((res) => setTimeout(res, 0));
      acc.add(i, { day: d.day, ...r });
    }
    burn.note = 'COMPARING…'; paint();
    const a = acc.finish();
    burn.res = { box, ring, g, sens: burn.sens, ...a };
    plot();
    emit('layers');
    const last = a.steps[a.steps.length - 1];
    burn.note = `${a.totalKm2.toFixed(a.totalKm2 < 10 ? 2 : 1)} KM² BURNT BETWEEN ${a.steps[0].day} AND ${last.day}, IN ${a.landKm2.toFixed(0)} KM² OF LAND SEARCHED.`;
    job.done(burn.note);
  } catch (e) {
    burn.note = ctrl.signal.aborted ? 'CANCELLED.' : `BURN MAPPING FAILED: ${e.message}`.toUpperCase();
    if (ctrl.signal.aborted) job.cancelled(); else job.fail(burn.note);
  }
  burn.job = null;
  rerender();
}

async function drawArea(rerender) {
  const ring = await drawPolygon('BURN MAPPING AREA', MAX_POLY_KM);
  if (ring) { burn.poly = ring; burn.half = 'poly'; if (!burn.res) outline(ring, ringBox(ring)); }
  rerender();
}

// ---------------------------------------------------------------- panel

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([val, label, title]) => h('button', { class: val === current ? 'on' : '', title, onclick: () => onPick(val) }, label)));
}

function chart(r) {
  const steps = r.steps.slice(1), n = steps.length;
  const W = 300, H = 110, top = 16, bottom = 22, left = 4;
  const max = Math.max(...steps.map((s) => s.cumKm2), 0.01);
  const bw = Math.min(46, (W - left * 2) / n - 8);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('class', 'burn-chart');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `Burnt area by date: ${steps.map((s) => `${s.day} ${s.cumKm2.toFixed(1)} square km`).join(', ')}`);
  const el = (tag, attrs, text) => {
    const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    svg.append(e);
  };
  el('line', { x1: 0, x2: W, y1: H - bottom + 0.5, y2: H - bottom + 0.5, class: 'axis' });
  steps.forEach((s, i) => {
    const x = left + i * ((W - left * 2) / n) + ((W - left * 2) / n - bw) / 2;
    const hgt = ((H - top - bottom) * s.cumKm2) / max;
    const prev = ((H - top - bottom) * (s.cumKm2 - s.newKm2)) / max;
    el('rect', { x, y: H - bottom - prev, width: bw, height: prev, fill: 'rgba(143,245,221,0.18)' });
    el('rect', { x, y: H - bottom - hgt, width: bw, height: Math.max(0, hgt - prev), fill: stepColour(i, n) });
    el('text', { x: x + bw / 2, y: H - bottom - hgt - 4, class: 'val' }, s.cumKm2 < 10 ? s.cumKm2.toFixed(1) : Math.round(s.cumKm2));
    el('text', { x: x + bw / 2, y: H - 7, class: 'day' + (s.validPct < 50 ? ' warn' : '') }, s.day.slice(5));
  });
  return svg;
}

function saveCsv(r) {
  const rows = [['date', 'scenes', 'cloud_free_pct', 'new_burnt_km2', 'cumulative_burnt_km2'],
    ...r.steps.map((s, i) => [s.day, s.scenes.join(' '), s.validPct, i ? s.newKm2.toFixed(3) : '', i ? s.cumKm2.toFixed(3) : '']),
    [], ['severity', 'min_dNBR', 'km2'], ...r.severity.map((s) => [s.label, s.min, s.km2.toFixed(3)])];
  const a = h('a', { href: URL.createObjectURL(new Blob([rows.map((x) => x.join(',')).join('\n')], { type: 'text/csv' })), download: `cheyenne_burn_${r.steps[0].day}_${r.steps[r.steps.length - 1].day}.csv` });
  document.body.append(a); a.click(); a.remove();
}

/** The BURN SCARS section of a Sentinel-2 scan. `hooks.card` opens a map card. */
export function burnSection(con, scenes, rerender, hooks = {}) {
  if (con.id !== 'sentinel-2' || !scenes.length) return null;
  const days = daysOf(scenes);
  if (!burn.picks || ![...burn.picks].some((d) => days.some((x) => x.day === d))) burn.picks = defaultPicks(days);
  const chosen = days.filter((d) => burn.picks.has(d.day));
  const busy = !!burn.job, r = burn.res;
  const box = areaBox(days), g = gridOf(box, burn.half === 'scene');
  const mbRaw = (g.W * g.H * 8 * chosen.reduce((a, d) => a + Math.min(2, d.recs.length), 0)) / 1e6;
  const mb = mbRaw >= 1000 ? `${(mbRaw / 1000).toFixed(1)} GB` : `${Math.max(1, Math.round(mbRaw))} MB`;
  const tile = burn.half === 'scene' ? tileRing(days) : null;
  progEl = h('i');
  noteEl = h('div', { class: 'note' + (busy ? ' amber' : ''), style: { padding: '6px 0 0' } }, burn.note);
  const toggle = (d) => {
    if (burn.picks.has(d.day)) burn.picks.delete(d.day);
    else if (burn.picks.size >= MAX_DATES) { toast(`AT MOST ${MAX_DATES} DATES`, true); return; }
    else burn.picks.add(d.day);
    rerender();
  };
  return h('div', { class: 'sect' },
    h('h3', null, 'BURN SCARS', h('span', null, 'DNBR')),
    h('div', { class: 'ctl' },
      h('span', { class: 'k' }, 'AREA'), seg(S.targetArea ? [...AREAS, ['focus', 'FOCUS AREA']] : AREAS, burn.half, (v) => { if (v === 'poly' && !burn.poly) drawArea(rerender); else { burn.half = v; rerender(); } }),
      h('span', { class: 'k' }, 'SENSITIVITY'), seg(Object.entries(SENS).map(([k, v]) => [k, v.label, v.hint]), burn.sens, (v) => { burn.sens = v; rerender(); })),
    h('div', { class: 'aoi-note', style: { marginTop: '6px' } },
      `${burn.half === 'scene' ? (tile ? `THE WHOLE TILE ${tile.tile}, ${Math.round(ringAreaKm2(tile.ring)).toLocaleString('en')} KM²` : 'NO TICKED DATE HAS A TILE OVER THE FOCUS OR THE MIDDLE OF THE VIEW')
        : areaRing(days) ? `THE ${burn.half === 'focus' ? 'FOCUS' : 'DRAWN'} AREA, ${ringAreaKm2(areaRing(days)).toFixed(0)} KM², ${ringWidthKm(areaRing(days)).toFixed(0)} KM ACROSS${ringWidthKm(areaRing(days)) > MAX_POLY_KM ? ` (TOO LARGE: AT MOST ${MAX_POLY_KM} KM)` : ''}`
        : `${(typeof burn.half === 'number' ? burn.half : 10) * 2} × ${(typeof burn.half === 'number' ? burn.half : 10) * 2} KM AROUND ${S.target ? 'THE FOCUS' : 'THE MIDDLE OF THE VIEW'}`}, `
      + `${g.pxm} M PIXELS. ABOUT ${mb} TO FETCH.`,
      burn.half === 'poly' ? [' ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); drawArea(rerender); } }, 'REDRAW')] : null),
    h('div', { class: 'burn-dates' },
      h('div', { class: 'bd-head' }, h('span', null, 'DATES'), h('span', null, `${chosen.length} OF ${days.length} TICKED`)),
      h('div', { class: 'bd-list' }, days.map((d) => {
        const on = burn.picks.has(d.day), isBase = chosen[0] && chosen[0].day === d.day;
        return h('label', { class: 'bd-row' + (on ? ' on' : '') },
          h('input', { type: 'checkbox', checked: on, onchange: () => toggle(d) }),
          h('span', { class: 'bd-day' }, d.day),
          h('span', { class: 'bd-cloud' + (d.cloud > 40 ? ' amber' : '') }, `${Math.round(d.cloud)}% CLD`),
          h('span', { class: 'bd-tag' }, isBase ? 'BASELINE' : on ? 'COMPARE' : ''));
      }))),
    h('div', { class: 'aoi-note', style: { marginTop: '6px' } }, 'THE EARLIEST TICKED DATE IS THE BASELINE, BEFORE THE FIRE. EACH LATER DATE IS COMPARED WITH IT. CLOUD % IS FOR THE WHOLE SCENE, NOT THE AREA.'),
    h('div', { class: 'btnrow' },
      busy ? h('button', { class: 'wide', onclick: () => burn.job.abort() }, 'CANCEL')
        : h('button', { class: 'primary wide', disabled: chosen.length < 2, onclick: () => run(days, rerender) }, r ? 'MAP AGAIN' : 'MAP BURN SCARS')),
    busy ? h('div', { class: 'tl-prog' }, progEl) : null,
    burn.note ? noteEl : null,
    r && !busy ? [
      chart(r),
      h('table', { class: 'burn-table' },
        h('thead', null, h('tr', null, h('th', null, 'DATE'), h('th', null, 'CLEAR'), h('th', null, 'NEW KM²'), h('th', null, 'TOTAL KM²'))),
        h('tbody', null, r.steps.map((s, i) => h('tr', { class: s.validPct < 50 ? 'warn' : '' },
          h('td', null, h('i', { style: { background: i ? stepColour(i - 1, r.steps.length - 1) : 'transparent' } }), s.day, i ? '' : ' (BASE)'),
          h('td', null, `${s.validPct}%`), h('td', null, i ? s.newKm2.toFixed(2) : ''), h('td', null, i ? s.cumKm2.toFixed(2) : ''))))),
      r.steps.some((s) => s.validPct < 50) ? h('div', { class: 'note warn', style: { padding: '4px 0' } }, 'DATES IN AMBER HAD LESS THAN HALF THE LAND CLEAR OF CLOUD: BURNS UNDER CLOUD THEN SHOW UP ON THE NEXT CLEAR DATE.') : null,
      h('div', { class: 'ctl', style: { marginTop: '6px' } },
        h('span', { class: 'k' }, 'COLOUR BY'),
        seg([['progress', 'DATE FIRST SEEN'], ['severity', 'SEVERITY']], burn.mode, (v) => { burn.mode = v; plot(); rerender(); }),
        h('label', { for: 'burn-op' }, 'OPACITY'),
        h('div', { class: 'inline' }, h('input', { id: 'burn-op', type: 'range', min: 0.2, max: 1, step: 0.05, value: burn.opacity,
          oninput: (e) => { burn.opacity = +e.target.value; if (map.getLayer('cy-burn')) map.setPaintProperty('cy-burn', 'raster-opacity', burn.opacity); } }))),
      h('div', { class: 'burn-legend' }, burn.mode === 'severity'
        ? r.severity.map((s) => h('span', null, h('i', { style: { background: s.color } }), `${s.label} ${s.km2.toFixed(1)}`))
        : r.steps.slice(1).map((s, i) => h('span', null, h('i', { style: { background: stepColour(i, r.steps.length - 1) } }), s.day))),
      h('div', { class: 'btnrow' },
        h('button', { onclick: () => saveCsv(r) }, 'SAVE CSV'),
        hooks.card ? h('button', { onclick: hooks.card }, 'SHARE CARD') : null,
        h('button', { onclick: () => { clearBurns(); rerender(); } }, 'CLEAR')),
      h('div', { class: 'note', style: { padding: '6px 0 0' } },
        `${SENS[r.sens].label}: DNBR ≥ ${SENS[r.sens].d}, WITH DARK, LOW-NBR GROUND AFTERWARDS. HARVEST, CLEARING AND FLOODING CAN STILL LOOK LIKE BURNS; CHECK AGAINST THE IMAGERY (SWIR VISUALISATION) AND FIRMS.`),
    ] : null,
  );
}

/** For share cards: the burn map inside `bounds`. */
export function burnSummary(bounds) {
  const r = burn.res;
  if (!r) return null;
  const [w, s, e, n] = r.box;
  if (w > bounds[2] || e < bounds[0] || s > bounds[3] || n < bounds[1]) return null;
  const steps = r.steps.slice(1);
  return {
    base: r.steps[0].day, last: steps[steps.length - 1].day, totalKm2: r.totalKm2, mode: burn.mode,
    legend: burn.mode === 'severity' ? r.severity.filter((x) => x.km2 > 0).map((x) => [x.label, x.color])
      : steps.map((x, i) => [x.day, stepColour(i, steps.length)]),
    steps: steps.map((x) => [x.day, x.cumKm2]),
  };
}

