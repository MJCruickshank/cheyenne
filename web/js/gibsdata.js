// Reads numbers back out of NASA GIBS map tiles, for graphs of an area over time.
//
// GIBS draws its science layers (night-light radiance, NDVI) as 256-pixel PNG tiles with a
// colour palette, and publishes a colour map for each layer saying which range of values every
// palette colour stands for. A tile is therefore the data itself, at reduced precision. This
// module fetches the tiles that cover an area on a given date, decodes the PNG directly (no
// canvas, so the palette is read exactly in every browser), turns each pixel back into a value
// and returns the mean over the area, weighted by the ground each pixel covers.
//
// What reading tiles costs:
//   - precision is the width of one colour's range (0.1 to 0.6 nW for night lights, 0.005 to
//     0.01 for NDVI);
//   - values beyond the last colour are clipped to it (night lights stop at 38.2 nW);
//   - pixels the layer leaves transparent are left out: missing data and, for NDVI, water, snow
//     and anything else at or below zero.
// Nothing needs a key, and nothing passes through the local server.
//
// GIBS answers 404 for a date it has no data for. It also, about once in a thousand requests,
// answers 404 for a tile it does have, so a 404 is never believed the first time.

import { mercY, polyMask } from './frames.js';

const GIBS = 'https://gibs.earthdata.nasa.gov';
const TILE = 256;
const POOL = 12;                  // requests in flight at once
const MAX_TILES = 4;              // per date: a larger area is read at a lower zoom
const RETRIES = 2;
const RECHECKS = 2;               // times a 404 is asked for again before it is believed
const FRESH_MS = 60 * 86400000;   // a recent date with no data may still be filled in: do not remember it
const maps = new Map();           // colour map name -> promise
const memo = new Map();           // layer | date | grid -> result (null: no data that date)

// ---------------------------------------------------------------- colour maps

/**
 * A layer's colour map: { byRgb: Map(rgb -> { v, cap, skip }), units, top }.
 * v is the middle of the colour's range. An open-ended range ("38.2 and above") gives its bound,
 * with cap set; skip marks colours that carry no value (no data, or drawn transparent).
 */
export function colourMap(name) {
  if (!maps.has(name)) maps.set(name, loadMap(name).catch((e) => { maps.delete(name); throw e; }));
  return maps.get(name);
}

async function loadMap(name) {
  const r = await fetch(`${GIBS}/colormaps/v1.3/${name}.xml`);
  if (!r.ok) throw new Error(`NASA GIBS colour map: HTTP ${r.status}`);
  return parseColourMap(await r.text());
}

export function parseColourMap(xml) {
  const doc = new DOMParser().parseFromString(xml, 'text/xml');
  const num = (s) => (/INF/i.test(s) ? (s.trim().startsWith('-') ? -Infinity : Infinity) : parseFloat(s));
  const rows = [];
  let units = '';
  for (const cm of doc.querySelectorAll('ColorMap')) {
    if (cm.getAttribute('units')) units = cm.getAttribute('units');
    for (const e of cm.querySelectorAll('ColorMapEntry')) {
      const [r, g, b] = (e.getAttribute('rgb') || '').split(',').map(Number);
      const parts = (e.getAttribute('value') || '').replace(/[[\]()]/g, '').split(',').map(num);
      const lo = parts[0], hi = parts.length > 1 ? parts[1] : parts[0];
      const skip = e.getAttribute('nodata') === 'true' || e.getAttribute('transparent') === 'true' || Number.isNaN(lo);
      rows.push({ rgb: (r << 16) | (g << 8) | b, lo, hi, skip });
    }
  }
  const widths = rows.filter((x) => !x.skip && Number.isFinite(x.hi - x.lo)).map((x) => x.hi - x.lo).sort((a, b) => a - b);
  const usual = widths.length ? widths[widths.length >> 1] : 0;
  const byRgb = new Map();
  let top = null;
  for (const x of rows) {
    // A range far wider than the rest ("38.2 to 999999") is an open end, not a measurement.
    const open = !x.skip && (!Number.isFinite(x.hi - x.lo) || (usual > 0 && x.hi - x.lo > 50 * usual));
    const v = x.skip ? NaN : open ? (Number.isFinite(x.lo) ? x.lo : x.hi) : (x.lo + x.hi) / 2;
    if (open && Number.isFinite(x.lo)) top = x.lo;
    byRgb.set(x.rgb, { v, cap: open, skip: x.skip });
  }
  if (![...byRgb.values()].some((x) => !x.skip)) throw new Error('NASA GIBS colour map has no values');
  return { byRgb, units, top };
}

// ---------------------------------------------------------------- PNG

/**
 * Decodes an 8-bit palette PNG, the form GIBS serves value layers in.
 * Returns { w, h, idx: palette index per pixel, rgb: colour of each palette entry, alpha }.
 */
export async function decodePalettePng(buf) {
  const b = new Uint8Array(buf), dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  if (b.length < 33 || dv.getUint32(0) !== 0x89504e47 || dv.getUint32(4) !== 0x0d0a1a0a) throw new Error('not a PNG');
  let w = 0, h = 0, plte = null, trns = null;
  const idat = [];
  for (let p = 8; p + 12 <= b.length;) {
    const n = dv.getUint32(p), type = String.fromCharCode(b[p + 4], b[p + 5], b[p + 6], b[p + 7]), d = b.subarray(p + 8, p + 8 + n);
    if (type === 'IHDR') {
      w = dv.getUint32(p + 8); h = dv.getUint32(p + 12);
      if (b[p + 16] !== 8 || b[p + 17] !== 3 || b[p + 20] !== 0) throw new Error('not an 8-bit palette PNG');
    } else if (type === 'PLTE') plte = d;
    else if (type === 'tRNS') trns = d;
    else if (type === 'IDAT') idat.push(d);
    else if (type === 'IEND') break;
    p += 12 + n;
  }
  if (!w || !h || !plte || !idat.length) throw new Error('incomplete PNG');
  const raw = new Uint8Array(await new Response(new Blob(idat).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
  if (raw.length < h * (w + 1)) throw new Error('truncated PNG');
  const idx = new Uint8Array(w * h);
  for (let y = 0, s = 0; y < h; y++) {
    const f = raw[s++], o = y * w;
    if (f === 0) { idx.set(raw.subarray(s, s + w), o); s += w; continue; }
    for (let x = 0; x < w; x++) {
      const a = x ? idx[o + x - 1] : 0, up = y ? idx[o - w + x] : 0, c = x && y ? idx[o - w + x - 1] : 0;
      let v = raw[s++];
      if (f === 1) v += a;
      else if (f === 2) v += up;
      else if (f === 3) v += (a + up) >> 1;
      else if (f === 4) { const pa = Math.abs(up - c), pb = Math.abs(a - c), pc = Math.abs(a + up - 2 * c); v += pa <= pb && pa <= pc ? a : pb <= pc ? up : c; }
      else throw new Error('bad PNG filter');
      idx[o + x] = v;                                  // a Uint8Array keeps the low eight bits
    }
  }
  const n = plte.length / 3, rgb = new Int32Array(256).fill(-1), alpha = new Uint8Array(256).fill(255);
  for (let i = 0; i < n; i++) rgb[i] = (plte[i * 3] << 16) | (plte[i * 3 + 1] << 8) | plte[i * 3 + 2];
  if (trns) alpha.set(trns.subarray(0, 256));
  return { w, h, idx, rgb, alpha };
}

// ---------------------------------------------------------------- the grid over an area

const world = (z) => TILE * 2 ** z;
const lonX = (lon, z) => ((lon + 180) / 360) * world(z);
const latY = (lat, z) => ((1 - mercY(Math.max(-85.05, Math.min(85.05, lat))) / Math.PI) / 2) * world(z);
const xLon = (x, z) => (x / world(z)) * 360 - 180;
const yLat = (y, z) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / world(z)))) * 180) / Math.PI;

/**
 * The pixels of a layer that fall in an area: a [lon, lat] ring, or the whole [w, s, e, n] box
 * when there is no ring. The deepest zoom up to the layer's own that needs at most MAX_TILES
 * tiles is used, so a large area is sampled more coarsely instead of fetching more.
 * Returns { z, X0, Y0, W, H, tiles, wgt (ground weight per pixel, 0 outside), total, pixels, pxKm, key }.
 */
export function gridOver(ring, box, level) {
  let z = level, X0, X1, Y0, Y1, tx0, tx1, ty0, ty1;
  for (; z >= 0; z--) {
    X0 = Math.floor(lonX(box[0], z)); X1 = Math.max(X0 + 1, Math.ceil(lonX(box[2], z)));
    Y0 = Math.floor(latY(box[3], z)); Y1 = Math.max(Y0 + 1, Math.ceil(latY(box[1], z)));
    tx0 = Math.floor(X0 / TILE); tx1 = Math.floor((X1 - 1) / TILE); ty0 = Math.floor(Y0 / TILE); ty1 = Math.floor((Y1 - 1) / TILE);
    if ((tx1 - tx0 + 1) * (ty1 - ty0 + 1) <= MAX_TILES) break;
  }
  z = Math.max(0, z);
  const W = X1 - X0, H = Y1 - Y0;
  const mask = polyMask(ring, [xLon(X0, z), yLat(Y1, z), xLon(X1, z), yLat(Y0, z)], W, H);
  const wgt = new Float32Array(W * H);
  let total = 0, pixels = 0;
  for (let y = 0; y < H; y++) {
    const k = Math.fround(Math.cos((yLat(Y0 + y + 0.5, z) * Math.PI) / 180) ** 2);      // Web Mercator stretches both ways
    for (let x = 0; x < W; x++) {
      if (mask && !mask[y * W + x]) continue;
      wgt[y * W + x] = k; total += k; pixels++;
    }
  }
  const tiles = [];
  const n = 2 ** z;
  for (let ty = Math.max(0, ty0); ty <= Math.min(n - 1, ty1); ty++) for (let tx = tx0; tx <= tx1; tx++) tiles.push({ tx, ty, col: ((tx % n) + n) % n });
  const mid = (box[1] + box[3]) / 2;
  let hash = 0;
  for (const p of ring || []) hash = (Math.imul(hash, 31) + Math.round(p[0] * 1e4) * 7 + Math.round(p[1] * 1e4)) | 0;
  return { z, X0, Y0, W, H, tiles, wgt, total, pixels, pxKm: (40075.017 * Math.cos((mid * Math.PI) / 180)) / world(z), key: `${z}/${X0}/${Y0}/${W}/${H}/${hash}` };
}

// ---------------------------------------------------------------- reading

let inFlight = 0;
const waiting = [];
async function slot(fn) {
  if (inFlight >= POOL) await new Promise((go) => waiting.push(go));
  inFlight++;
  try { return await fn(); } finally { inFlight--; const next = waiting.shift(); if (next) next(); }
}

/** One tile as { png, actual }, or null when GIBS answers 404 (see readDate for what that is worth). Retries failures. */
async function fetchTile(layer, date, z, t, signal) {
  const url = `${GIBS}/wmts/epsg3857/best/${layer.layer}/default/${date}/GoogleMapsCompatible_Level${layer.level}/${z}/${t.ty}/${t.col}.png`;
  for (let attempt = 0; ; attempt++) {
    try {
      const r = await slot(() => fetch(url, { signal }));
      if (r.status === 404) return null;
      if (!r.ok) throw new Error(`NASA GIBS: HTTP ${r.status}`);
      return { png: await decodePalettePng(await r.arrayBuffer()), actual: (r.headers.get('layer-time-actual') || '').slice(0, 10) };
    } catch (e) {
      if (signal && signal.aborted) throw e;
      if (attempt >= RETRIES) throw e;
      await new Promise((go) => setTimeout(go, 600 * (attempt + 1)));
    }
  }
}

/**
 * The area's mean on one date: { mean, valid, capped, actual } or null when the layer has
 * nothing that date. valid is the share of the area with a value; capped is the share of
 * those values at the layer's open top colour; actual is the date GIBS answered with.
 */
async function readDate(layer, date, grid, cmap, signal) {
  let got = await Promise.all(grid.tiles.map((t) => fetchTile(layer, date, grid.z, t, signal)));
  // A date GIBS has nothing for answers 404, but now and then so does a tile that exists. So a
  // 404 is asked for again, and counts as "no data" only when every tile of the date keeps
  // saying it. If part of the area arrives and part never does, the date is not used at all:
  // a mean over the tiles that happened to arrive would be a different area's mean.
  for (let again = 1; again <= RECHECKS && got.some((x) => !x); again++) {
    await new Promise((go) => setTimeout(go, 400 * again));
    if (signal && signal.aborted) throw new DOMException('Aborted', 'AbortError');
    got = await Promise.all(got.map((x, k) => x || fetchTile(layer, date, grid.z, grid.tiles[k], signal)));
  }
  if (got.every((x) => !x)) return null;
  if (got.some((x) => !x)) throw new Error('NASA GIBS returned only part of the area');
  let sum = 0, sw = 0, capw = 0, actual = '';
  got.forEach((res, k) => {
    actual = actual || res.actual;
    const { idx, rgb, alpha } = res.png, t = grid.tiles[k];
    const val = new Float32Array(256).fill(NaN), cap = new Uint8Array(256);
    for (let i = 0; i < 256; i++) {
      const e = alpha[i] ? cmap.byRgb.get(rgb[i]) : null;
      if (e && !e.skip) { val[i] = e.v; cap[i] = e.cap ? 1 : 0; }
    }
    const x0 = Math.max(grid.X0, t.tx * TILE), x1 = Math.min(grid.X0 + grid.W, (t.tx + 1) * TILE);
    const y0 = Math.max(grid.Y0, t.ty * TILE), y1 = Math.min(grid.Y0 + grid.H, (t.ty + 1) * TILE);
    for (let y = y0; y < y1; y++) {
      const row = (y - grid.Y0) * grid.W - grid.X0, src = (y - t.ty * TILE) * TILE - t.tx * TILE;
      for (let x = x0; x < x1; x++) {
        const w = grid.wgt[row + x];
        if (!w) continue;
        const i = idx[src + x], v = val[i];
        if (v !== v) continue;                          // NaN: no value here
        sum += w * v; sw += w;
        if (cap[i]) capw += w;
      }
    }
  });
  return { mean: sw ? sum / sw : null, valid: grid.total ? Math.min(1, sw / grid.total) : 0, capped: sw ? capw / sw : 0, actual };
}

/**
 * The area's mean on each of `dates` (YYYY-MM-DD). Returns one entry per date, in order:
 * { date, mean, valid, capped, actual }, null where the layer has no data, or { date, failed }
 * where the tiles could not be fetched. onProgress is called with the share done.
 */
export async function seriesOver(layer, cmapName, dates, grid, { signal, onProgress } = {}) {
  const cmap = await colourMap(cmapName);
  const out = new Array(dates.length);
  let next = 0, done = 0;
  const worker = async () => {
    while (next < dates.length) {
      const i = next++, date = dates[i], key = `${layer.layer}|${date}|${grid.key}`;
      if (signal && signal.aborted) throw new DOMException('Aborted', 'AbortError');
      if (memo.has(key)) out[i] = memo.get(key);
      else {
        try {
          const r = await readDate(layer, date, grid, cmap, signal);
          out[i] = r ? { date, ...r } : null;
          if (r || Date.now() - Date.parse(date) > FRESH_MS) {
            if (memo.size > 20000) memo.clear();
            memo.set(key, out[i]);
          }
        } catch (e) {
          if (signal && signal.aborted) throw e;
          out[i] = { date, failed: true };
        }
      }
      done++;
      if (onProgress) onProgress(done / dates.length);
    }
  };
  await Promise.all(Array.from({ length: Math.min(POOL, dates.length) }, worker));
  return out;
}
