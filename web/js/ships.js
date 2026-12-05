// SHIP DETECTION: finds ships in a Sentinel-1 radar scene and compares them with AIS from the
// moment the image was taken, to pick out vessels that were not broadcasting ("dark" candidates).
//
//  1. The co-polarised backscatter (VV or HH) over the chosen area is fetched at 10 m as raw
//     numbers from the Planetary Computer, with ESA WorldCover as the land mask. Only open water
//     at least SHORE_PX pixels from land is searched.
//  2. Sea clutter is estimated in 32-pixel blocks (outliers clipped, then a 5 x 5 block median so
//     big ships do not hide themselves); pixels far above it are targets. Neighbouring target
//     pixels are grouped into objects, and each object's size gives a rough length.
//  3. Optionally, two earlier passes over the same area are searched too: an object found at the
//     same spot every time is most likely a fixed structure (platform, turbine, buoy) or a ship
//     at long-term anchor, and is not counted as dark.
//  4. AIS positions at the image time come from the server's recording areas (aisarchive.py).
//     Each detection is matched to the nearest AIS ship within a tolerance that grows with the
//     ship's speed, because moving ships appear displaced along the satellite track in radar
//     images (about 120 m for every metre per second of speed towards or away from it).
//
// A detection with no AIS match where AIS was being recorded is a dark candidate: a vessel not
// transmitting, transmitting a false position, or not heard by the feeds. A candidate is a lead
// for investigation, not a finding.

import { S, emit } from './state.js';
import { map, setData, fitTo } from './globe.js';
import { ANCHOR_OVERLAY } from './basemap.js';
import { PC } from './viz.js';
import { placePicker, closePicker } from './hud.js';
import { setTarget } from './mission.js';
import { mercY, boxAround, widthKm, polyMask } from './frames.js';
import { drawPolygon, ringBox, ringAreaKm2, ringWidthKm } from './draw.js';
import { $, h, toast, getJSON, stamp, fmtPos, isoDay, clamp, distanceKm } from './util.js';
import { startJob } from './jobs.js';

const CHUNK = 2048;              // largest crop the imagery service returns, pixels
const PX_M = 10;                 // Sentinel-1 GRD pixel spacing
const BLOCK = 32;                // clutter estimation block, pixels
const SHORE_PX = 6;              // buffer from land, pixels (60 m)
const NEAR_SHORE_PX = 15;        // objects this close to land (150 m) are often piers or moored ships
const CORE_DB = 10;              // size is measured on pixels within this of the object's peak
const MERGE_PX = 2;              // target pixels this close are one object
const MIN_PX = 3, MAX_PX = 8000;
const PERSIST_M = 60;            // same spot on other dates
const AREAS = [[5, '10 KM'], [10, '20 KM'], [20, '40 KM'], ['poly', 'DRAWN'], ['scene', 'FULL SCENE']];
const SCENE_PX = [[10, '10 M (FULL DETAIL)'], [20, '20 M (4× LESS DATA)']];
const CONFIRM_MB = 400;
const MAX_POLY_KM = 50;
const SENS = { low: { k: 6, floor: 10, label: 'LOW' }, normal: { k: 5, floor: 9, label: 'NORMAL' }, high: { k: 4, floor: 8, label: 'HIGH' } };

export const CLS = {
  dark: { label: 'DARK CANDIDATE', color: '#ff453a', hint: 'No AIS ship near this detection although AIS was being recorded here at the time.' },
  shore: { label: 'NEAR SHORE', color: '#b79bff', hint: 'Within 150 m of land with no AIS match: often a pier, breakwater, buoy or moored craft, so not counted as dark.' },
  noais: { label: 'NOT COMPARED', color: '#ffb300', hint: 'No AIS was recorded here at the image time, so this detection could not be checked.' },
  fixed: { label: 'PERSISTENT', color: '#9aa9ab', hint: 'Found at the same spot on earlier passes: probably a fixed structure or a ship at long-term anchor.' },
  match: { label: 'AIS MATCH', color: '#8ff5dd', hint: 'An AIS ship reported being here at the image time.' },
  aisonly: { label: 'AIS, NO RADAR RETURN', color: '#64d2ff', hint: 'An AIS ship reported being here, but nothing was detected. Small craft are often too small to see; a large ship may have reported a false position.' },
};

export const det = { half: 10, poly: null, scenePx: 20, sens: 'normal', persist: true, job: null, progress: 0, note: '', res: null };

const latOf = (y) => (2 * Math.atan(Math.exp(y)) - Math.PI / 2) * (180 / Math.PI);
const tick = () => new Promise((r) => setTimeout(r, 0));

// ---------------------------------------------------------------- data access

/** Fetches bytes, giving up on a stalled request after `ms` and retrying twice. */
async function fetchBytes(url, signal, ms = 90000) {
  for (let attempt = 0; ; attempt++) {
    const ctrl = new AbortController();
    const stop = () => ctrl.abort();
    signal.addEventListener('abort', stop);
    const timer = setTimeout(stop, ms);
    try {
      const res = await fetch(url, { signal: ctrl.signal });
      if (!res.ok) {
        if (res.status >= 500 && attempt < 2) throw new TypeError(`HTTP ${res.status}`);
        throw new Error(`imagery service: HTTP ${res.status}`);
      }
      return await res.arrayBuffer();
    } catch (e) {
      if (signal.aborted) throw e;
      if (attempt >= 2 || !(e instanceof TypeError || e.name === 'AbortError')) throw e.name === 'AbortError' ? new Error('imagery service not responding') : e;
      await new Promise((r) => setTimeout(r, 2000 * (attempt + 1)));
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', stop);
    }
  }
}

/** A NumPy .npy file as a typed array with its shape. */
export async function npy(url, signal) {
  const buf = await fetchBytes(url, signal);
  const u8 = new Uint8Array(buf);
  if (u8[0] !== 0x93 || String.fromCharCode(...u8.subarray(1, 6)) !== 'NUMPY') throw new Error('imagery service: unexpected reply');
  const v1 = u8[6] === 1;
  const hl = v1 ? u8[8] | (u8[9] << 8) : new DataView(buf).getUint32(8, true);
  const start = v1 ? 10 : 12;
  const header = new TextDecoder().decode(u8.subarray(start, start + hl));
  const descr = /'descr':\s*'([^']+)'/.exec(header)[1];
  const shape = /'shape':\s*\(([^)]*)\)/.exec(header)[1].split(',').map((s) => s.trim()).filter(Boolean).map(Number);
  const T = { '<u2': Uint16Array, '|u1': Uint8Array, '<u1': Uint8Array, '<i2': Int16Array, '<f4': Float32Array }[descr];
  if (!T) throw new Error(`imagery service: unsupported ${descr}`);
  const count = shape.reduce((a, b) => a * b, 1);
  const data = (start + hl) % T.BYTES_PER_ELEMENT ? new T(buf.slice(start + hl)) : new T(buf, start + hl, count);
  return { data, shape };
}

const cropUrl = (collection, item, asset, c, extra = '') =>
  `${PC}/data/v1/item/bbox/${c.bbox.map((v) => v.toFixed(6)).join(',')}/${c.w}x${c.h}.npy?collection=${collection}&item=${encodeURIComponent(item)}&assets=${asset}&dst_crs=epsg:3857${extra}`;

/** ESA WorldCover tiles over the box (newest version). Open sea has none, and counts as water. */
async function landItems(box, signal) {
  const res = await getJSON(`${PC}/stac/v1/search`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({ collections: ['esa-worldcover'], bbox: box, limit: 40, fields: { include: ['id'] } }),
  });
  const ids = (res.features || []).map((f) => f.id);
  const v2 = ids.filter((id) => /_2021_/.test(id));
  return v2.length ? v2 : ids;
}

/** The pixel grid over a box: about 10 m per pixel, split into crops the service will return. */
function gridOf(box, pxm = PX_M) {
  const W = Math.round((widthKm(box) * 1000) / pxm);
  const H = Math.round((W * (mercY(box[3]) - mercY(box[1]))) / (((box[2] - box[0]) * Math.PI) / 180));
  const nx = Math.ceil(W / CHUNK), ny = Math.ceil(H / CHUNK);
  const yTop = mercY(box[3]), yBot = mercY(box[1]);
  const lonAt = (x) => box[0] + (x / W) * (box[2] - box[0]);
  const latAt = (y) => latOf(yTop + (y / H) * (yBot - yTop));
  const chunks = [];
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const x0 = Math.round((i * W) / nx), x1 = Math.round(((i + 1) * W) / nx);
      const y0 = Math.round((j * H) / ny), y1 = Math.round(((j + 1) * H) / ny);
      chunks.push({ x0, y0, w: x1 - x0, h: y1 - y0, bbox: [lonAt(x0), latAt(y1), lonAt(x1), latAt(y0)] });
    }
  }
  return { W, H, chunks, lonAt, latAt };
}

// ---------------------------------------------------------------- detection core

/** Square dilation of a 0/1 mask by r pixels (separable running sums). */
export function dilate(src, W, H, r) {
  const tmp = new Uint8Array(W * H), out = new Uint8Array(W * H);
  const pre = new Int32Array(Math.max(W, H) + 1);
  for (let y = 0; y < H; y++) {
    const o = y * W;
    for (let x = 0; x < W; x++) pre[x + 1] = pre[x] + src[o + x];
    for (let x = 0; x < W; x++) tmp[o + x] = pre[Math.min(W, x + r + 1)] - pre[Math.max(0, x - r)] > 0 ? 1 : 0;
  }
  for (let x = 0; x < W; x++) {
    for (let y = 0; y < H; y++) pre[y + 1] = pre[y] + tmp[y * W + x];
    for (let y = 0; y < H; y++) out[y * W + x] = pre[Math.min(H, y + r + 1)] - pre[Math.max(0, y - r)] > 0 ? 1 : 0;
  }
  return out;
}

function fillNearest(a, gx, gy) {
  if (a.every(Number.isNaN)) return false;
  let todo = a.some(Number.isNaN);
  while (todo) {
    todo = false;
    const b = a.slice();
    for (let j = 0; j < gy; j++) {
      for (let i = 0; i < gx; i++) {
        if (!Number.isNaN(a[j * gx + i])) continue;
        let s = 0, n = 0;
        for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const ii = i + di, jj = j + dj;
          if (ii >= 0 && ii < gx && jj >= 0 && jj < gy && !Number.isNaN(a[jj * gx + ii])) { s += a[jj * gx + ii]; n++; }
        }
        if (n) b[j * gx + i] = s / n; else todo = true;
      }
    }
    a.set(b);
  }
  return true;
}

function median5(a, gx, gy) {
  const out = new Float32Array(a.length), win = [];
  for (let j = 0; j < gy; j++) {
    for (let i = 0; i < gx; i++) {
      win.length = 0;
      for (let dj = -2; dj <= 2; dj++) for (let di = -2; di <= 2; di++) {
        const ii = clamp(i + di, 0, gx - 1), jj = clamp(j + dj, 0, gy - 1);
        win.push(a[jj * gx + ii]);
      }
      win.sort((x, y) => x - y);
      out[j * gx + i] = win[12];
    }
  }
  return out;
}

/**
 * Targets in one crop. `dn`: backscatter amplitude, `valid`: data mask, `land`: 0/1 land mask,
 * all W x H. Returns objects in crop pixel coordinates, and the share of the crop searched.
 */
export function findTargets(dn, valid, land, W, H, sens, inside = null, pxm = PX_M) {
  const N = W * H;
  const k = PX_M / pxm;                               // the settings are tuned for 10 m pixels
  const near = dilate(land, W, H, Math.max(2, Math.round(SHORE_PX * k)));
  const shore = dilate(land, W, H, Math.max(3, Math.round(NEAR_SHORE_PX * k)));
  const minPx = pxm > PX_M ? 2 : MIN_PX;
  const db = new Float32Array(N), ok = new Uint8Array(N);
  let searched = 0;
  for (let i = 0; i < N; i++) {
    const v = dn[i];
    if (v > 0 && valid[i] && !near[i] && (!inside || inside[i])) { db[i] = 20 * Math.log10(v); ok[i] = 1; searched++; }
  }
  // Clutter per block, with bright outliers (ships) clipped.
  const gx = Math.ceil(W / BLOCK), gy = Math.ceil(H / BLOCK);
  let mu = new Float32Array(gx * gy).fill(NaN), sd = new Float32Array(gx * gy).fill(NaN);
  const vals = new Float32Array(BLOCK * BLOCK);
  for (let j = 0; j < gy; j++) {
    for (let i = 0; i < gx; i++) {
      let n = 0;
      for (let y = j * BLOCK; y < Math.min(H, (j + 1) * BLOCK); y++) {
        for (let x = i * BLOCK; x < Math.min(W, (i + 1) * BLOCK); x++) if (ok[y * W + x]) vals[n++] = db[y * W + x];
      }
      if (n < 0.3 * BLOCK * BLOCK) continue;
      let lim = Infinity, m = 0, s = 0;
      for (let pass = 0; pass < 3; pass++) {
        let a = 0, b = 0, c = 0;
        for (let k = 0; k < n; k++) if (vals[k] < lim) { a += vals[k]; b += vals[k] * vals[k]; c++; }
        m = a / c; s = Math.sqrt(Math.max(0.01, b / c - m * m));
        lim = m + 3 * s;
      }
      mu[j * gx + i] = m; sd[j * gx + i] = s;
    }
  }
  if (!fillNearest(mu, gx, gy) || !fillNearest(sd, gx, gy)) return { targets: [], searched: 0, clutter: null };
  mu = median5(mu, gx, gy); sd = median5(sd, gx, gy);
  // Threshold against the clutter, interpolated between block centres.
  const { k: kSigma, floor } = SENS[sens];
  const hit = new Uint8Array(N), excess = new Float32Array(N);
  for (let y = 0; y < H; y++) {
    const fy = (y + 0.5) / BLOCK - 0.5, j0 = clamp(Math.floor(fy), 0, gy - 1), j1 = Math.min(j0 + 1, gy - 1), ty = clamp(fy - j0, 0, 1);
    for (let x = 0; x < W; x++) {
      const i = y * W + x;
      if (!ok[i]) continue;
      const fx = (x + 0.5) / BLOCK - 0.5, i0 = clamp(Math.floor(fx), 0, gx - 1), i1 = Math.min(i0 + 1, gx - 1), tx = clamp(fx - i0, 0, 1);
      const m = (mu[j0 * gx + i0] * (1 - tx) + mu[j0 * gx + i1] * tx) * (1 - ty) + (mu[j1 * gx + i0] * (1 - tx) + mu[j1 * gx + i1] * tx) * ty;
      const s = (sd[j0 * gx + i0] * (1 - tx) + sd[j0 * gx + i1] * tx) * (1 - ty) + (sd[j1 * gx + i0] * (1 - tx) + sd[j1 * gx + i1] * tx) * ty;
      if (db[i] > m + kSigma * s && db[i] > m + floor) { hit[i] = 1; excess[i] = db[i] - m; }
    }
  }
  // Group nearby target pixels into objects.
  const joined = dilate(hit, W, H, Math.max(1, Math.round(MERGE_PX * k)));
  const seen = new Uint8Array(N), stack = new Int32Array(N);
  const targets = [];
  let pix = new Int32Array(4096);
  for (let start = 0; start < N; start++) {
    if (!joined[start] || seen[start]) continue;
    let top = 0, n = 0, peak = 0, sw = 0, wx = 0, wy = 0, coast = false;
    stack[top++] = start; seen[start] = 1;
    while (top) {
      const i = stack[--top], x = i % W, y = (i - x) / W;
      if (hit[i]) {
        if (n === pix.length) { const bigger = new Int32Array(n * 2); bigger.set(pix); pix = bigger; }
        pix[n++] = i;
        const w = 10 ** (excess[i] / 10);
        sw += w; wx += w * x; wy += w * y;
        if (excess[i] > peak) peak = excess[i];
        if (shore[i]) coast = true;
      }
      for (let dy = -1; dy <= 1; dy++) {
        const yy = y + dy;
        if (yy < 0 || yy >= H) continue;
        for (let dx = -1; dx <= 1; dx++) {
          const xx = x + dx;
          if (xx < 0 || xx >= W) continue;
          const jdx = yy * W + xx;
          if (joined[jdx] && !seen[jdx]) { seen[jdx] = 1; stack[top++] = jdx; }
        }
      }
    }
    if (n < minPx || n > MAX_PX) continue;
    // Size from the bright core: very bright ships bleed into the pixels around them.
    let m = 0, sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0;
    for (let q = 0; q < n; q++) {
      const i = pix[q];
      if (excess[i] < peak - CORE_DB && n - q + m > minPx) continue;
      const x = i % W, y = (i - x) / W;
      m++; sx += x; sy += y; sxx += x * x; syy += y * y; sxy += x * y;
    }
    n = Math.max(n, 1);
    const mx = sx / m, my = sy / m;
    const vx = sxx / m - mx * mx, vy = syy / m - my * my, cxy = sxy / m - mx * my;
    const root = Math.sqrt(((vx - vy) / 2) ** 2 + cxy * cxy);
    const lmax = (vx + vy) / 2 + root, lmin = Math.max(0, (vx + vy) / 2 - root);
    targets.push({
      x: wx / sw, y: wy / sw, px: n, peak, coast,
      len: Math.round((Math.sqrt(12 * lmax) + 1) * pxm), wid: Math.round((Math.sqrt(12 * lmin) + 1) * pxm),
      angle: Math.round(((Math.atan2(2 * cxy, vx - vy) / 2) * 180) / Math.PI),
    });
  }
  // Searched-water grid (one cell per block), for judging where AIS ships could have been seen.
  const cells = new Uint8Array(gx * gy);
  for (let j = 0; j < gy; j++) for (let i = 0; i < gx; i++) {
    let c = 0, t = 0;
    for (let y = j * BLOCK; y < Math.min(H, (j + 1) * BLOCK); y += 4) for (let x = i * BLOCK; x < Math.min(W, (i + 1) * BLOCK); x += 4) { t++; c += ok[y * W + x]; }
    cells[j * gx + i] = c > t * 0.6 ? 1 : 0;
  }
  let clutter = 0;
  for (let i = 0; i < mu.length; i++) clutter += mu[i];
  return { targets, searched: searched / N, clutter: clutter / mu.length, cells, gx, gy };
}

/**
 * Runs the detector over a box for one scene at `pxm` metres per pixel, two crops at a time.
 * Crops outside the polygon `ring`, or (for big areas) with no water on a coarse land map,
 * are skipped without fetching their radar. Calls `progress(fraction, text)`.
 */
async function detectScene(rec, box, items, sens, signal, progress, ring = null, pxm = PX_M) {
  const pol = (rec.props['sar:polarizations'] || ['VV']).map((p) => p.toLowerCase());
  const co = pol.includes('vv') ? 'vv' : pol.includes('hh') ? 'hh' : pol[0];
  const g = gridOf(box, pxm);
  const out = [], water = [];
  let searched = 0, clutter = 0, nClutter = 0, total = 0, done = 0, skipped = 0;
  let hasWater = () => true;
  if (g.chunks.length > 4) {
    progress(0, 'MAPPING WATER ACROSS THE AREA…');
    const cw = clamp(Math.round(g.W / 16), 64, 2048), ch = clamp(Math.round(g.H / 16), 64, 2048);
    const coarse = new Uint8Array(cw * ch);
    for (const id of items) {
      const wc = await npy(cropUrl('esa-worldcover', id, 'map', { bbox: box, w: cw, h: ch }), signal);
      for (let i = 0; i < cw * ch; i++) { const v = wc.data[i]; if (v && v !== 80) coarse[i] = 1; }
    }
    hasWater = (c) => {
      const x0 = Math.floor((c.x0 / g.W) * cw), x1 = Math.ceil(((c.x0 + c.w) / g.W) * cw);
      const y0 = Math.floor((c.y0 / g.H) * ch), y1 = Math.ceil(((c.y0 + c.h) / g.H) * ch);
      for (let y = y0; y < Math.min(ch, y1); y++) for (let x = x0; x < Math.min(cw, x1); x++) if (!coarse[y * cw + x]) return true;
      return false;
    };
  }
  const extra = pxm > PX_M ? '&resampling=rms' : '';
  const work = async (c) => {
    total += c.w * c.h;
    const inside = polyMask(ring, c.bbox, c.w, c.h);
    if ((inside && !inside.some((v) => v)) || !hasWater(c)) { skipped++; return; }   // outside the area, or all land
    const sar = await npy(cropUrl('sentinel-1-grd', rec.id, co, c, extra), signal);
    const [, hh, ww] = sar.shape;
    const mask = inside && (ww !== c.w || hh !== c.h) ? polyMask(ring, c.bbox, ww, hh) : inside;
    const land = new Uint8Array(ww * hh);
    for (const id of items) {
      const wc = await npy(cropUrl('esa-worldcover', id, 'map', { ...c, w: ww, h: hh }), signal);
      for (let i = 0; i < ww * hh; i++) { const v = wc.data[i]; if (v && v !== 80) land[i] = 1; }
    }
    await tick();
    const r = findTargets(sar.data.subarray(0, ww * hh), sar.data.subarray(ww * hh), land, ww, hh, sens, mask, pxm);
    searched += r.searched * ww * hh;
    if (r.clutter !== null) { clutter += r.clutter; nClutter++; }
    for (const t of r.targets) {
      const gxp = c.x0 + (t.x / ww) * c.w, gyp = c.y0 + (t.y / hh) * c.h;
      out.push({ ...t, lon: g.lonAt(gxp + 0.5), lat: g.latAt(gyp + 0.5) });
    }
    if (r.cells) water.push({ c, cells: r.cells, gx: r.gx, gy: r.gy, ww, hh });
  };
  let next = 0;
  const n = g.chunks.length;
  await Promise.all([0, 1].map(async () => {
    while (next < n) {
      const c = g.chunks[next++];
      if (signal.aborted) throw new DOMException('aborted', 'AbortError');
      await work(c);
      done++;
      progress(done / n, n > 1 ? `SEARCHED ${done} OF ${n} CROPS${skipped ? ` (${skipped} ALL LAND OR OUTSIDE)` : ''}, ${out.length} TARGETS SO FAR` : 'SEARCHING…');
    }
  }));
  // Objects split by a crop edge: merge those within 40 m.
  out.sort((a, b) => b.px - a.px);
  const kept = [];
  for (const t of out) if (!kept.some((k) => distanceKm([k.lon, k.lat], [t.lon, t.lat]) < 0.04)) kept.push(t);
  const isWater = (lon, lat) => {
    const x = ((lon - box[0]) / (box[2] - box[0])) * g.W;
    const y = ((mercY(box[3]) - mercY(lat)) / (mercY(box[3]) - mercY(box[1]))) * g.H;
    const w = water.find(({ c }) => x >= c.x0 && x < c.x0 + c.w && y >= c.y0 && y < c.y0 + c.h);
    if (!w) return false;
    const px = ((x - w.c.x0) / w.c.w) * w.ww, py = ((y - w.c.y0) / w.c.h) * w.hh;
    return !!w.cells[Math.floor(py / BLOCK) * w.gx + Math.floor(px / BLOCK)];
  };
  return { targets: kept, searched: searched / Math.max(1, total), clutter: nClutter ? clutter / nClutter : null, isWater, pixels: g.W * g.H };
}

// ---------------------------------------------------------------- AIS comparison

/** One-to-one matching of detections to AIS ships, nearest first, within a speed-dependent tolerance. */
function matchAis(targets, ships) {
  const pairs = [];
  targets.forEach((t, ti) => ships.forEach((s, si) => {
    const dist = distanceKm([t.lon, t.lat], [s.lon, s.lat]) * 1000;
    const v = (s.sog || 0) * 0.5144;
    const tol = clamp(400 + 130 * v, 400, 2500) + Math.min(1500, v * s.dt * 0.3);
    if (dist <= tol) pairs.push({ ti, si, dist, score: dist / tol });
  }));
  pairs.sort((a, b) => a.score - b.score);
  const usedT = new Set(), usedS = new Set();
  for (const p of pairs) {
    if (usedT.has(p.ti) || usedS.has(p.si)) continue;
    usedT.add(p.ti); usedS.add(p.si);
    targets[p.ti].match = { ...ships[p.si], dist: Math.round(p.dist) };
    ships[p.si].matched = true;
  }
}

function otherPasses(rec) {
  return S.results.filter((r) => r.kind === 'scene' && r.collection === 'sentinel-1-grd' && r.id !== rec.id
    && isoDay(r.time) !== isoDay(rec.time) && (r.props['sar:instrument_mode'] || '') === (rec.props['sar:instrument_mode'] || ''))
    .sort((a, b) => Math.abs(a.time - rec.time) - Math.abs(b.time - rec.time)).slice(0, 2);
}

/** The outer ring of a scene's footprint. */
export function sceneRing(rec) {
  const g = rec.geometry || {};
  if (g.type === 'Polygon') return g.coordinates[0];
  if (g.type === 'MultiPolygon') return g.coordinates.reduce((a, p) => (ringAreaKm2(p[0]) > ringAreaKm2(a) ? p[0] : a), g.coordinates[0][0]);
  const [w, s, e, n] = rec.bbox;
  return [[w, s], [e, s], [e, n], [w, n], [w, s]];
}

/** The polygon searched: drawn, the focus area or the whole scene; null for a square. */
function areaRing(rec) {
  if (det.half === 'focus' && !S.targetArea) det.half = 10;
  return det.half === 'poly' ? det.poly : det.half === 'focus' ? S.targetArea : det.half === 'scene' ? sceneRing(rec) : null;
}

function areaBox(rec) {
  const ring = areaRing(rec);
  if (ring) return ringBox(ring);
  const c = S.target || [map.getCenter().lng, map.getCenter().lat];
  return boxAround(c[0], c[1], typeof det.half === 'number' ? det.half : 10, 1);
}

const areaPxm = () => (det.half === 'scene' ? det.scenePx : PX_M);

/** Megabytes fetched per pass: radar (4 bytes a pixel) and land cover (2), over the polygon if there is one. */
function areaMB(rec) {
  const ring = areaRing(rec), pxm = areaPxm();
  const km2 = ring ? ringAreaKm2(ring) : (widthKm(areaBox(rec)) ** 2);
  return (km2 * 1e6 / (pxm * pxm)) * 6 / 1e6;
}

async function drawArea(rerender) {
  const ring = await drawPolygon('SHIP DETECTION AREA', MAX_POLY_KM);
  if (ring) {
    det.poly = ring; det.half = 'poly';
    if (!det.res) setData('cy-sd-area', [{ type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] }, properties: {} }]);
  }
  rerender();
}

async function run(rec, rerender, onRun) {
  if (det.job) det.job.abort();
  const ctrl = new AbortController();
  if (det.half === 'poly' && !det.poly) { toast('DRAW THE AREA FIRST', true); return; }
  const ring = areaRing(rec), pxm = areaPxm();
  if (ring && det.half !== 'scene' && ringWidthKm(ring) > MAX_POLY_KM) { toast(`THE AREA IS TOO LARGE: AT MOST ${MAX_POLY_KM} KM ACROSS`, true, 5000); return; }
  const box = areaBox(rec);
  const others0 = det.persist ? otherPasses(rec) : [];
  const mb = areaMB(rec) * (1 + others0.length);
  if (mb > CONFIRM_MB && !confirm(`This search fetches up to about ${(mb / 1000).toFixed(1)} GB of radar and land-cover data${others0.length ? ` (including ${others0.length} earlier pass${others0.length > 1 ? 'es' : ''})` : ''}, less where the scene is all land, and may take ${Math.max(2, Math.round(mb / 150))} minutes or more.\n\nIt runs in the background; progress is shown in the Active Processes bar. Continue?`)) return;
  const overlap = !(rec.bbox[0] > box[2] || rec.bbox[2] < box[0] || rec.bbox[1] > box[3] || rec.bbox[3] < box[1]);
  if (!overlap) { toast('THE DETECTION AREA IS OUTSIDE THIS SCENE: MOVE THE FOCUS POINT OR THE VIEW ONTO IT', true, 5000); return; }
  Object.assign(det, { job: ctrl, progress: 0, note: 'STARTING…' });
  const job = startJob(`SHIP DETECTION  ${rec.platform} ${stamp(rec.time)}${det.half === 'scene' ? `  FULL SCENE, ${pxm} M` : ''}`, () => ctrl.abort());
  rerender();
  if (onRun) onRun();
  fitTo(box, { maxZoom: 13, padding: 60 });
  const progress = (f, text) => { det.progress = f; det.note = text; paint(); job.update(f, text); };
  try {
    progress(0, 'FINDING LAND MASK TILES…');
    const items = await landItems(box, ctrl.signal);
    const others = others0;
    const steps = 1 + others.length;
    const main = await detectScene(rec, box, items, det.sens, ctrl.signal, (f, t) => progress(f / steps, t), ring, pxm);
    const earlier = [];
    for (const [i, o] of others.entries()) {
      const r = await detectScene(o, box, items, det.sens, ctrl.signal, (f, t) => progress((1 + i + f) / steps, `EARLIER PASS ${isoDay(o.time)}: ${t}`), ring, pxm);
      earlier.push({ rec: o, targets: r.targets, searched: r.searched });
    }
    progress(0.97, 'COMPARING WITH AIS…');
    let ais = null, aisErr = null;
    try {
      ais = await getJSON(`/api/ais/at?t=${rec.time}&bbox=${box.map((v) => v.toFixed(5)).join(',')}&win=1800`, { signal: ctrl.signal });
      if (!ais || !Array.isArray(ais.ships)) {
        ais = null;
        aisErr = 'the server is older than this page and cannot look up AIS by time: restart it (./run.sh) and run the detection again';
      }
    } catch (e) { if (ctrl.signal.aborted) throw e; aisErr = e.message; }
    // Every AIS ship can match a detection; only those over searched open water count as "no radar return".
    const ships = ais ? ais.ships : [];
    matchAis(main.targets, ships);
    const aisOk = !!(ais && (ais.recorded || ais.live));
    const usable = earlier.filter((e) => e.searched > 0.2);
    for (const t of main.targets) {
      t.seenOn = usable.filter((e) => e.targets.some((o) => distanceKm([o.lon, o.lat], [t.lon, t.lat]) * 1000 < PERSIST_M)).map((e) => isoDay(e.rec.time));
      const persistent = usable.length && t.seenOn.length === usable.length;
      t.cls = t.match ? 'match' : persistent ? 'fixed' : t.coast ? 'shore' : aisOk ? 'dark' : 'noais';
    }
    const order = { dark: 0, noais: 1, shore: 2, fixed: 3, match: 4 };
    main.targets.sort((a, b) => order[a.cls] - order[b.cls] || b.px - a.px);
    main.targets.forEach((t, i) => { t.id = i + 1; });
    det.res = { rec, box, ring, t: rec.time, targets: main.targets, searched: main.searched, clutter: main.clutter, ais, aisErr, aisOk,
      aisOnly: aisOk ? ships.filter((s) => !s.matched && main.isWater(s.lon, s.lat)) : [], earlier: usable.map((e) => isoDay(e.rec.time)), sens: det.sens };
    plot();
    emit('layers');
    const n = (c) => main.targets.filter((t) => t.cls === c).length;
    const searchedKm2 = main.searched * widthKm(box) * (box[3] - box[1]) * 110.57;
    det.note = `${main.targets.length} DETECTIONS IN ${searchedKm2.toFixed(0)} KM² OF OPEN WATER`
      + (aisOk ? `: ${n('match')} MATCHED TO AIS, ${n('dark')} DARK CANDIDATE${n('dark') === 1 ? '' : 'S'}` : '');
    job.done(det.note);
  } catch (e) {
    det.note = ctrl.signal.aborted ? 'CANCELLED.' : `DETECTION FAILED: ${e.message}`.toUpperCase();
    if (ctrl.signal.aborted) job.cancelled(); else job.fail(det.note);
  }
  det.job = null;
  rerender();
}

// ---------------------------------------------------------------- map layers

const EMPTY = { type: 'FeatureCollection', features: [] };

export function initShips() {
  map.addSource('cy-sd', { type: 'geojson', data: EMPTY });
  map.addSource('cy-sd-ais', { type: 'geojson', data: EMPTY });
  map.addSource('cy-sd-area', { type: 'geojson', data: EMPTY });
  const colour = ['match', ['get', 'cls'], ...Object.entries(CLS).flatMap(([k, v]) => [k, v.color]), '#ffffff'];
  map.addLayer({ id: 'cy-sd-area', type: 'line', source: 'cy-sd-area', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'line-color': '#ffb300', 'line-width': 1, 'line-dasharray': [4, 3], 'line-opacity': 0.7 } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-sd-link', type: 'line', source: 'cy-sd-area', filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': '#64d2ff', 'line-width': 1, 'line-opacity': 0.7 } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-sd-ais', type: 'circle', source: 'cy-sd-ais',
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 2.5, 12, 4.5], 'circle-color': 'rgba(0,0,0,0)',
      'circle-stroke-color': colour, 'circle-stroke-width': 1.4 } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-sd-glow', type: 'circle', source: 'cy-sd', filter: ['==', ['get', 'cls'], 'dark'],
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 9, 13, 20], 'circle-color': '#ff453a', 'circle-blur': 1, 'circle-opacity': 0.45 } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-sd', type: 'circle', source: 'cy-sd',
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 3.5, 10, 6, 13, 10], 'circle-color': colour, 'circle-opacity': 0.18,
      'circle-stroke-color': colour, 'circle-stroke-width': ['match', ['get', 'cls'], 'dark', 2.2, 1.5] } }, ANCHOR_OVERLAY);
}

function plot() {
  const r = det.res;
  if (!r) { setData('cy-sd', []); setData('cy-sd-ais', []); setData('cy-sd-area', []); return; }
  setData('cy-sd', r.targets.map((t) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [t.lon, t.lat] }, properties: { id: t.id, cls: t.cls } })));
  const ships = (r.ais ? r.ais.ships : []).filter((s) => s.matched || r.aisOnly.includes(s));
  setData('cy-sd-ais', ships.map((s) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [s.lon, s.lat] }, properties: { m: s.mmsi, cls: s.matched ? 'match' : 'aisonly' } })));
  const [w, s, e, n] = r.box;
  setData('cy-sd-area', [
    { type: 'Feature', geometry: { type: 'Polygon', coordinates: [r.ring || [[w, s], [e, s], [e, n], [w, n], [w, s]]] }, properties: {} },
    ...r.targets.filter((t) => t.match).map((t) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: [[t.lon, t.lat], [t.match.lon, t.match.lat]] }, properties: {} })),
  ]);
}

export function clearDetections() {
  if (det.job) det.job.abort();
  det.res = null; det.note = '';
  plot();
  emit('layers');
}

// ---------------------------------------------------------------- hover and click

export function detAt(point) {
  if (!det.res) return null;
  const pad = 7;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]], { layers: ['cy-sd', 'cy-sd-ais'] });
  return hit[0] || null;
}

const targetOf = (f) => det.res && det.res.targets.find((t) => t.id === f.properties.id);
const aisOf = (f) => det.res && det.res.ais && det.res.ais.ships.find((s) => s.mmsi === f.properties.m);

export function describeDet(f) {
  if (f.layer.id === 'cy-sd-ais') {
    const s = aisOf(f);
    return { title: `AIS AT IMAGE TIME  ${s ? s.name || s.mmsi : ''}`, sub: s ? `${s.category.toUpperCase()}${s.length ? `  ${s.length} M` : ''}  ${s.matched ? 'MATCHED' : 'NO RADAR RETURN'}` : '' };
  }
  const t = targetOf(f);
  return { title: `SAR DETECTION ${t ? t.id : ''}  ${CLS[f.properties.cls].label}`, sub: t ? `~${t.len} M  +${t.peak.toFixed(0)} DB OVER SEA` : '' };
}

function shipLine(s) {
  return `${s.name || 'UNNAMED'} (MMSI ${s.mmsi})${s.category ? `, ${s.category.toUpperCase()}` : ''}${s.length ? `, ${s.length} M` : ''}`;
}

function aisFacts(s) {
  return [
    ['AIS SHIP', shipLine(s)],
    ['AIS SPEED', s.sog !== null && s.sog !== undefined ? `${(+s.sog).toFixed(1)} KN${s.cog !== null && s.cog !== undefined ? `, COURSE ${s.cog}°` : ''}` : 'UNKNOWN'],
    ['AIS FIX', `${s.how.toUpperCase()}, ${s.dt} S FROM THE NEAREST REPORT`],
  ];
}

export function openDet(f, x, y) {
  const r = det.res;
  if (!r) return;
  let title, color, facts, notes = [], links = [], pt;
  if (f.layer.id === 'cy-sd-ais') {
    const s = aisOf(f);
    if (!s) return;
    pt = [s.lon, s.lat];
    title = s.matched ? 'AIS SHIP, MATCHED' : CLS.aisonly.label;
    color = s.matched ? CLS.match.color : CLS.aisonly.color;
    facts = [...aisFacts(s), ['POSITION', fmtPos(pt, 4)]];
    if (!s.matched) notes.push(s.length >= 60 ? 'A SHIP THIS SIZE IS NORMALLY VISIBLE TO SENTINEL-1. CHECK FOR A FALSE (SPOOFED) AIS POSITION, OR A REPORT FAR FROM THE IMAGE TIME.' : CLS.aisonly.hint.toUpperCase());
    links = [h('a', { href: `https://www.marinetraffic.com/en/ais/details/ships/mmsi:${s.mmsi}`, target: '_blank', rel: 'noopener noreferrer' }, 'MARINETRAFFIC')];
  } else {
    const t = targetOf(f);
    if (!t) return;
    pt = [t.lon, t.lat];
    title = `DETECTION ${t.id}  ${CLS[t.cls].label}`;
    color = CLS[t.cls].color;
    facts = [
      ['POSITION', fmtPos(pt, 4)],
      ['IMAGE', `${r.rec.platform}  ${stamp(r.t)}`],
      ['SIZE', `~${t.len} × ${t.wid} M (${t.px} PIXELS), AXIS ${((t.angle % 180) + 180) % 180}°`],
      ['BRIGHTNESS', `+${t.peak.toFixed(1)} DB ABOVE THE SEA AROUND IT`],
      t.match ? ['DISTANCE', `${t.match.dist} M FROM THE AIS POSITION`] : null,
      ...(t.match ? aisFacts(t.match) : []),
      r.earlier.length ? ['EARLIER PASSES', t.seenOn.length ? `ALSO AT THIS SPOT ON ${t.seenOn.join(', ')}` : `NOT SEEN HERE ON ${r.earlier.join(', ')}`] : null,
    ].filter(Boolean);
    notes.push(CLS[t.cls].hint.toUpperCase());
    if (t.cls === 'dark') notes.push('A LEAD, NOT A FINDING: AIS COVERAGE HAS GAPS, AND WAVES, ICE, WRECKS OR RADAR ARTEFACTS CAN LOOK LIKE SHIPS.');
    if (t.match) links = [h('a', { href: `https://www.marinetraffic.com/en/ais/details/ships/mmsi:${t.match.mmsi}`, target: '_blank', rel: 'noopener noreferrer' }, 'MARINETRAFFIC')];
  }
  const el = $('#picker');
  el.classList.add('wide');
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('span', { style: { color } }, title), h('button', { class: 'x', onclick: closePicker }, 'X')),
    h('div', { class: 'panel-body' },
      h('dl', { class: 'facts' }, facts.map(([k, v]) => [h('dt', null, k), h('dd', null, v)])),
      notes.map((n) => h('div', { class: 'i-note' }, n)),
      links.length ? h('div', { class: 'links', style: { padding: '0 10px 8px' } }, links) : null),
    h('div', { class: 'btnrow' },
      h('button', { class: 'primary', onclick: () => { closePicker(); setTarget(pt); } }, 'DESIGNATE FOCUS'),
      h('button', { onclick: () => { closePicker(); map.flyTo({ center: pt, zoom: Math.max(map.getZoom(), 13) }); } }, 'ZOOM IN')));
  placePicker(x, y);
}

// ---------------------------------------------------------------- panel section

let progEl = null, noteEl = null;
function paint() {
  if (progEl) progEl.style.width = `${Math.round(det.progress * 100)}%`;
  if (noteEl) noteEl.textContent = det.note;
}

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([val, label]) => h('button', { class: val === current ? 'on' : '', onclick: () => onPick(val) }, label)));
}

async function recordHere(box, rerender) {
  const [w, s, e, n] = box;
  const pad = 0.4;
  try {
    await getJSON('/api/ais', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'area-add', name: `S1 ${fmtPos([(w + e) / 2, (s + n) / 2], 2)}`, bbox: [w - pad, s - pad, e + pad, n + pad].map((v) => +v.toFixed(3)) }) });
    toast('RECORDING AIS HERE: FUTURE SENTINEL-1 PASSES CAN BE COMPARED');
    document.dispatchEvent(new CustomEvent('ais-areas'));
    rerender();
  } catch (err) { toast(`COULD NOT START RECORDING: ${err.message}`.toUpperCase(), true, 5000); }
}

/** What the AIS logger added to the comparison, or why it could not: only when one is configured. */
function loggerNotes(a) {
  if (!a) return null;
  return [
    a.loggerError ? h('div', { class: 'note warn', style: { padding: '2px 0 6px' } }, `AIS LOGGER NOT USED: ${a.loggerError}`.toUpperCase()) : null,
    a.loggerFrom ? h('div', { class: 'note', style: { padding: '2px 0 6px' } }, `THE PASS IS BEFORE THE AIS LOGGER'S RECORDS, WHICH START ${stamp(a.loggerFrom)}.`) : null,
    a.attribution && a.attribution.length ? h('div', { class: 'note attrib', style: { padding: '2px 0 6px' } }, `AIS CREDITS: ${a.attribution.join(' · ')}`) : null,
  ];
}

function aisLine(r, rerender) {
  if (r.aisErr) return h('div', { class: 'note err', style: { padding: '6px 0' } }, `AIS UNAVAILABLE: ${r.aisErr}`.toUpperCase());
  const a = r.ais;
  if (r.aisOk) {
    return [h('div', { class: 'note', style: { padding: '6px 0' } },
      `AIS ${a.recorded ? `RECORDED HERE AT THE PASS (${a.areas.join(', ')})` : 'FROM THIS BOARD\'S LIVE FEED AT THE PASS'}: `
      + `${a.ships.length} SHIP${a.ships.length === 1 ? '' : 'S'} IN THE AREA, ${a.heard} REPORTING WITHIN 15 MIN OF ${stamp(r.t).slice(-6)}.`),
    loggerNotes(a)];
  }
  const why = a && a.areas.length
    ? `AIS WAS BEING RECORDED HERE (${a.areas.join(', ')}), BUT ONLY ${a.areaShips} SHIP${a.areaShips === 1 ? '' : 'S'} REPORTED IN THE AREA AROUND ${stamp(r.t)}: THE RUNNING FEEDS PROBABLY DO NOT COVER IT (AISSTREAM, WITH A KEY, IS THE ONLY WORLDWIDE FEED). `
    : `NO AIS WAS RECORDED HERE AT ${stamp(r.t)}. FREE AIS FEEDS ARE LIVE ONLY: RECORD THIS AREA, AND COMPARE THE NEXT PASSES (LISTED UNDER TASKING). `;
  return [
    h('div', { class: 'note warn', style: { padding: '6px 0' } }, `${why}DARK VESSELS CANNOT BE PICKED OUT IN THIS PASS.`),
    loggerNotes(a),
    a && a.areas.length ? null : h('div', { class: 'btnrow' }, h('button', { class: 'wide', title: 'Keep receiving AIS here and archive it for a week', onclick: () => recordHere(r.box, rerender) }, 'RECORD AIS HERE')),
  ];
}

function row(t, onPick) {
  return h('div', { class: 'res sd-row', style: { '--c': CLS[t.cls].color }, onclick: onPick },
    h('span', { class: 'sd-dot' }),
    h('span', { class: 'sd-id' }, `#${t.id}`),
    h('span', { class: 'sd-cls' }, CLS[t.cls].label),
    h('span', { class: 'sd-len' }, `~${t.len} M`),
    h('span', { class: 'sd-who' }, t.match ? (t.match.name || `MMSI ${t.match.mmsi}`) : t.seenOn && t.seenOn.length ? `ALSO ${t.seenOn.join(', ')}` : fmtPos([t.lon, t.lat], 3)));
}

function focusTarget(t) {
  map.flyTo({ center: [t.lon, t.lat], zoom: Math.max(map.getZoom(), 12.5), duration: 900 });
  map.once('moveend', () => {
    const f = map.queryRenderedFeatures(map.project([t.lon, t.lat]), { layers: ['cy-sd'] })[0];
    const box = map.getCanvas().getBoundingClientRect(), p = map.project([t.lon, t.lat]);
    if (f) openDet(f, box.left + p.x, box.top + p.y);
  });
}

function saveGeoJSON(r) {
  const fc = { type: 'FeatureCollection', properties: { scene: r.rec.id, time: new Date(r.t).toISOString(), sensitivity: r.sens, aisCompared: r.aisOk, earlierPasses: r.earlier,
    ...(r.ais && r.ais.attribution && r.ais.attribution.length ? { aisCredits: r.ais.attribution } : {}) },
    features: [
      ...r.targets.map((t) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [+t.lon.toFixed(6), +t.lat.toFixed(6)] },
        properties: { id: t.id, class: CLS[t.cls].label, length_m: t.len, width_m: t.wid, pixels: t.px, db_above_sea: +t.peak.toFixed(1),
          ais_mmsi: t.match ? t.match.mmsi : null, ais_name: t.match ? t.match.name : null, ais_distance_m: t.match ? t.match.dist : null, also_seen_on: t.seenOn } })),
      ...r.aisOnly.map((s) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
        properties: { class: CLS.aisonly.label, ais_mmsi: s.mmsi, ais_name: s.name, length_m: s.length, sog: s.sog } })),
    ] };
  const a = h('a', { href: URL.createObjectURL(new Blob([JSON.stringify(fc, null, 1)], { type: 'application/geo+json' })), download: `cheyenne_ships_${r.rec.id}.geojson` });
  document.body.append(a); a.click(); a.remove();
}

const fmtMB = (mb) => (mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.max(1, Math.round(mb))} MB`);

/** The SHIP DETECTION section of a Sentinel-1 scene's detail. `hooks.onRun` puts the scene on the board; `hooks.card` opens a map card. */
export function shipSection(rec, rerender, hooks = {}) {
  if (rec.collection !== 'sentinel-1-grd') return null;
  const busy = !!det.job;
  const r = det.res && det.res.rec.id === rec.id ? det.res : null;
  const others = otherPasses(rec);
  progEl = h('i');
  noteEl = h('div', { class: 'note' + (busy ? ' amber' : ''), style: { padding: '6px 0 0' } }, det.note);
  const counts = r ? Object.fromEntries(Object.keys(CLS).map((k) => [k, k === 'aisonly' ? r.aisOnly.length : r.targets.filter((t) => t.cls === k).length])) : null;
  return h('div', { class: 'sect' },
    h('h3', null, 'SHIP DETECTION', h('span', null, 'SAR + AIS')),
    h('div', { class: 'ctl' },
      h('span', { class: 'k' }, 'AREA'), seg(S.targetArea ? [...AREAS, ['focus', 'FOCUS AREA']] : AREAS, det.half, (v) => { if (v === 'poly' && !det.poly) drawArea(rerender); else { det.half = v; rerender(); } }),
      det.half === 'scene' ? [h('span', { class: 'k' }, 'PIXELS'), seg(SCENE_PX, det.scenePx, (v) => { det.scenePx = v; rerender(); })] : null,
      h('span', { class: 'k' }, 'SENSITIVITY'), seg(Object.entries(SENS).map(([k, v]) => [k, v.label]), det.sens, (v) => { det.sens = v; rerender(); }),
      h('span', { class: 'k' }, 'FIXED'),
      h('label', { class: 'c-check', title: 'Search up to two earlier passes too; objects found at the same spot every time are probably structures' },
        h('input', { type: 'checkbox', checked: det.persist && others.length > 0, disabled: !others.length, onchange: (e) => { det.persist = e.target.checked; rerender(); } }),
        others.length ? `CHECK ${others.length} EARLIER PASS${others.length > 1 ? 'ES' : ''}` : 'NO EARLIER PASS IN THE RESULTS')),
    h('div', { class: 'aoi-note', style: { marginTop: '6px' } },
      `${det.half === 'scene' ? `THE WHOLE SCENE, ${Math.round(ringAreaKm2(sceneRing(rec))).toLocaleString('en')} KM² AT ${det.scenePx} M PIXELS${det.scenePx > PX_M ? ' (SHIPS UNDER ABOUT 40 M ARE OFTEN MISSED)' : ''}`
        : areaRing(rec) ? `THE ${det.half === 'focus' ? 'FOCUS' : 'DRAWN'} AREA, ${ringAreaKm2(areaRing(rec)).toFixed(0)} KM², ${ringWidthKm(areaRing(rec)).toFixed(0)} KM ACROSS${ringWidthKm(areaRing(rec)) > MAX_POLY_KM ? ` (TOO LARGE: AT MOST ${MAX_POLY_KM} KM)` : ''}`
        : `${(typeof det.half === 'number' ? det.half : 10) * 2} × ${(typeof det.half === 'number' ? det.half : 10) * 2} KM AROUND ${S.target ? 'THE FOCUS' : 'THE MIDDLE OF THE VIEW'}`}. `
      + `OPEN WATER ONLY (ESA WORLDCOVER LAND MASK, 60 M FROM SHORE). ${det.half === 'scene' ? 'UP TO' : 'ABOUT'} ${fmtMB(areaMB(rec) * (1 + (det.persist ? others.length : 0)))} TO FETCH${det.half === 'scene' ? ', LESS WHERE THE SCENE IS LAND' : ''}.`,
      det.half === 'poly' ? [' ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); drawArea(rerender); } }, 'REDRAW')] : null),
    h('div', { class: 'btnrow' },
      busy ? h('button', { class: 'wide', onclick: () => det.job.abort() }, 'CANCEL')
        : h('button', { class: 'primary wide', onclick: () => run(rec, rerender, hooks.onRun) }, r ? 'RUN AGAIN' : 'DETECT SHIPS')),
    busy ? h('div', { class: 'tl-prog' }, progEl) : null,
    det.note ? noteEl : null,
    r && !busy ? [
      h('div', { class: 'sd-counts' }, Object.entries(CLS).filter(([k]) => counts[k] || ['dark', 'match'].includes(k) && r.aisOk).map(([k, v]) =>
        h('span', { class: 'tag', style: { color: v.color }, title: v.hint }, `${counts[k]} ${v.label}`))),
      aisLine(r, rerender),
      r.targets.length ? h('div', { class: 'results sd-list' }, r.targets.slice(0, 200).map((t) => row(t, () => focusTarget(t)))) : null,
      r.aisOnly.length ? h('details', null, h('summary', null, `AIS SHIPS WITH NO RADAR RETURN (${r.aisOnly.length})`),
        h('div', { class: 'results sd-list' }, r.aisOnly.map((s) => h('div', { class: 'res sd-row', style: { '--c': CLS.aisonly.color },
          onclick: () => map.flyTo({ center: [s.lon, s.lat], zoom: Math.max(map.getZoom(), 12.5) }) },
        h('span', { class: 'sd-dot' }), h('span', { class: 'sd-id' }, ''), h('span', { class: 'sd-cls' }, s.length >= 60 ? 'CHECK POSITION' : 'NOT SEEN'),
        h('span', { class: 'sd-len' }, s.length ? `${s.length} M` : '?'), h('span', { class: 'sd-who' }, s.name || `MMSI ${s.mmsi}`))))) : null,
      h('div', { class: 'btnrow' },
        h('button', { onclick: () => saveGeoJSON(r) }, 'SAVE GEOJSON'),
        hooks.card ? h('button', { onclick: hooks.card }, 'SHARE CARD') : null,
        h('button', { onclick: () => { clearDetections(); rerender(); } }, 'CLEAR')),
      h('div', { class: 'note', style: { padding: '6px 0 0' } },
        'LENGTHS ARE ROUGH: MOVING SHIPS SMEAR AND BRIGHT ONES BLOOM. SHIPS UNDER ABOUT 15 M, AND SHIPS ALONGSIDE A QUAY, ARE USUALLY MISSED.'),
    ] : null,
  );
}

/** For share cards: what the detection layer shows inside `bounds`. */
export function detectionSummary(bounds) {
  const r = det.res;
  if (!r) return null;
  const inside = (lon, lat) => lon >= bounds[0] && lon <= bounds[2] && lat >= bounds[1] && lat <= bounds[3];
  const ts = r.targets.filter((t) => inside(t.lon, t.lat));
  if (!ts.length && !r.aisOnly.some((s) => inside(s.lon, s.lat))) return null;
  const n = (c) => ts.filter((t) => t.cls === c).length;
  return {
    rec: r.rec, t: r.t, total: ts.length, dark: n('dark'), match: n('match'), fixed: n('fixed'), noais: n('noais'), shore: n('shore'),
    aisOnly: r.aisOnly.filter((s) => inside(s.lon, s.lat)).length, aisOk: r.aisOk,
    aisLogger: !!(r.ais && r.ais.logger), aisCredits: (r.ais && r.ais.attribution) || [],
  };
}
