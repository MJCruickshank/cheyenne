// Exports of an investigation (investigations.js), drawn with the share cards' kit (cardkit.js):
//
//  SERIES   a numbered set of images to post in order: the question, one image per trace with
//           its note, and the conclusions. Saved together as a ZIP of PNGs.
//  SINGLE   one tall image of the whole line of inquiry, the traces in a grid that snakes from
//           the question to the conclusions as it does on screen.
//  PDF      the series as pages of one document.
//
// Every image carries the investigation's title, the author's handle and picture, and a track
// along the bottom with one node per step, so a reader always sees where in the inquiry they are.
// The PDF and ZIP are written here, byte by byte, so no library is needed: the PDF holds each
// page as a JPEG, and the ZIP stores the PNGs without recompressing them.

import { $, h, toast, isoDay, dmy } from './util.js';
import { pictureOf } from './invstore.js';
import {
  T, INK, INK_HI, INK_DIM, LINE, LINE_HI, AMBER, BG, PANEL, useTheme, setFont, text, wrap, background, brandMark, brackets, tag,
} from './cardkit.js';

const FORMATS = {
  wide: { W: 1600, H: 900, u: 1, label: '16:9', hint: 'X, Bluesky, LinkedIn, Telegram' },
  square: { W: 1080, H: 1080, u: 0.86, label: '1:1', hint: 'Instagram, Mastodon' },
  tall: { W: 1080, H: 1350, u: 0.86, label: '4:5', hint: 'Instagram portrait' },
};
const POSTERS = {
  wide: { W: 1600, u: 1, cols: 3, label: '3 ACROSS', hint: '1600 px wide' },
  narrow: { W: 1080, u: 0.86, cols: 2, label: '2 ACROSS', hint: '1080 px wide, for phones' },
};
const p2 = (n) => String(n).padStart(2, '0');

// ---------------------------------------------------------------- text

/** `str` as lines no wider than `w`, keeping the writer's paragraph breaks as an empty line. */
function linesOf(g, str, w, size, opts) {
  const out = [];
  for (const para of String(str || '').split(/\n+/)) {
    if (!para.trim()) continue;
    if (out.length) out.push('');
    out.push(...wrap(g, para, w, 999, size, opts));
  }
  return out;
}

/** The largest of `sizes` at which `str` fits in w by hMax; at the smallest, it is cut to fit. */
function fit(g, str, w, hMax, sizes, opts = {}, lead = 1.42) {
  for (const size of sizes) {
    const ls = linesOf(g, str, w, size, opts);
    if (ls.length * size * lead <= hMax) return { ls, size, lh: size * lead, opts };
  }
  const size = sizes[sizes.length - 1], max = Math.max(1, Math.floor(hMax / (size * lead)));
  const all = linesOf(g, str, w, size, opts), ls = all.slice(0, max);
  if (all.length > max) ls[max - 1] = `${ls[max - 1].replace(/\s*\S*$/, '')}…`;
  return { ls, size, lh: size * lead, opts };
}

/** Draws fitted text with its first line's top at y. Returns the y below the last line. */
function block(g, f, x, y, color) {
  f.ls.forEach((l, i) => text(g, l, x, y + f.size + i * f.lh, f.size, color, f.opts));
  return y + f.ls.length * f.lh;
}

// ---------------------------------------------------------------- shared pieces

async function fontsReady() {
  try {
    await Promise.all(['400 20px "Share Tech Mono"', '400 20px "IBM Plex Mono"', '500 20px "IBM Plex Mono"', '600 20px "IBM Plex Mono"'].map((f) => document.fonts.load(f)));
  } catch { /* system fallback fonts are fine */ }
}

/** The pictures an export draws: each trace's image and the author's logo. */
async function assets(inv, traces) {
  const imgs = new Map();
  for (const t of traces) {
    const blob = await pictureOf(t.id);
    if (!blob) throw new Error(`the picture of “${t.title}” is missing`);
    imgs.set(t.id, await createImageBitmap(blob));
  }
  let logo = null;
  if (inv.logo) {
    logo = new Image();
    logo.src = inv.logo;
    try { await logo.decode(); } catch { logo = null; }
  }
  return { imgs, logo };
}

/** The author's picture (in a circle) and handle, left-aligned at x and centred on y. Returns the width used. */
function byline(g, inv, a, x, y, r, size) {
  let cx = x;
  if (a.logo) {
    g.save();
    g.beginPath(); g.arc(x + r, y, r, 0, Math.PI * 2); g.clip();
    g.drawImage(a.logo, x, y - r, r * 2, r * 2);
    g.restore();
    g.strokeStyle = LINE_HI; g.lineWidth = Math.max(1, r / 14);
    g.beginPath(); g.arc(x + r, y, r, 0, Math.PI * 2); g.stroke();
    cx += r * 2 + r * 0.6;
  }
  if (inv.handle) cx += text(g, inv.handle, cx, y + size * 0.36, size, INK_HI, { weight: 500, ls: 0.04 });
  return cx - x;
}

/** A picture drawn as large as fits in a box, centred, on a panel with corner brackets. */
function figure(g, img, x, y, w, hgt, u) {
  const k = Math.min(w / img.width, hgt / img.height), dw = img.width * k, dh = img.height * k;
  const dx = x + (w - dw) / 2, dy = y + (hgt - dh) / 2;
  g.fillStyle = PANEL; g.fillRect(dx, dy, dw, dh);
  g.drawImage(img, dx, dy, dw, dh);
  g.strokeStyle = LINE; g.lineWidth = 1; g.strokeRect(dx + 0.5, dy + 0.5, dw - 1, dh - 1);
  brackets(g, dx - 5 * u, dy - 5 * u, dw + 10 * u, dh + 10 * u, u * 0.8, INK);
}

function arrow(g, x, y, angle, s, color) {
  g.save(); g.translate(x, y); g.rotate(angle);
  g.fillStyle = color;
  g.beginPath(); g.moveTo(-s, -s * 1.1); g.lineTo(s, 0); g.lineTo(-s, s * 1.1); g.closePath(); g.fill();
  g.restore();
}

// ---------------------------------------------------------------- the series

/** What every slide shares: title, counter, the track of steps with this one lit, the byline. Returns the content box. */
function chrome(g, fmt, inv, a, i, n) {
  const { W, H, u } = fmt, M = 40 * u;
  background(g, W, H);
  const counter = `${p2(i + 1)} / ${p2(n)}`;
  setFont(g, 15 * u, { weight: 600, ls: 0.12 });
  const cw = g.measureText(counter).width + 20 * u;
  g.fillStyle = AMBER; g.fillRect(W - M - cw, 30 * u, cw, 28 * u);
  text(g, counter, W - M - cw + 10 * u, 49.5 * u, 15 * u, BG, { weight: 600, ls: 0.12 });
  const title = wrap(g, (inv.title || 'INVESTIGATION').toUpperCase(), W - 2 * M - cw - 30 * u, 1, 22 * u, { display: true, ls: 0.14 })[0];
  g.fillStyle = AMBER; g.fillRect(M, 33 * u, 6 * u, 22 * u);
  text(g, title, M + 18 * u, 52 * u, 22 * u, INK_HI, { display: true, ls: 0.14, glow: T.GLOW });
  g.fillStyle = LINE; g.fillRect(M, 74 * u, W - 2 * M, 1);

  // The line of inquiry: one node a slide, lit as far as this one.
  const ty = H - 96 * u, x0 = M + 10 * u, x1 = W - M - 10 * u, at = (k) => (n > 1 ? x0 + (k * (x1 - x0)) / (n - 1) : x0);
  g.fillStyle = LINE; g.fillRect(x0, ty - u, x1 - x0, 2 * u);
  g.fillStyle = INK; g.fillRect(x0, ty - u, at(i) - x0, 2 * u);
  for (let k = 0; k < n; k++) {
    const x = at(k), here = k === i;
    g.beginPath(); g.arc(x, ty, (here ? 8 : 4.5) * u, 0, Math.PI * 2);
    g.fillStyle = here ? AMBER : k < i ? INK : BG; g.fill();
    if (k > i) { g.strokeStyle = LINE_HI; g.lineWidth = 1.5 * u; g.stroke(); }
    if (n <= 18 || here) text(g, k === 0 ? 'Q' : k === n - 1 ? 'C' : String(k), x, ty + 24 * u, 11 * u, here ? AMBER : INK_DIM, { align: 'center', weight: here ? 600 : 400, ls: 0.06 });
  }

  const fy = H - 34 * u;
  byline(g, inv, a, M, fy, 13 * u, 14 * u);
  const made = 'MADE WITH CHEYENNE';
  brandMark(g, W - M - 9 * u, fy, 9 * u);
  text(g, made, W - M - 26 * u, fy + 4 * u, 10.5 * u, INK_DIM, { align: 'right', ls: 0.16 });
  return { x: M, y: 98 * u, w: W - 2 * M, h: ty - 26 * u - 98 * u };
}

function slide(fmt, draw) {
  const cv = h('canvas', { width: fmt.W, height: fmt.H });
  draw(cv.getContext('2d'));
  return cv;
}

/** Big words in the middle of a slide, under a tag: the question and the conclusions. */
function statement(g, fmt, box, label, str, empty, sizes, after) {
  const { u } = fmt, w = Math.min(box.w, 1240 * u), extra = after ? 70 * u : 0;
  const f = fit(g, str || empty, w, box.h - 60 * u - extra, sizes.map((s) => s * u), { weight: 500, ls: 0.01 }, 1.34);
  const total = 46 * u + f.ls.length * f.lh + extra, y = box.y + Math.max(0, (box.h - total) / 2);
  tag(g, box.x, y, label, u * 1.15, AMBER);
  const end = block(g, f, box.x, y + 46 * u, str ? INK_HI : INK_DIM);
  if (after) after(box.x, end + 44 * u);
}

/** The investigation as slides: the question, each trace on the line, the conclusions. Returns canvases. */
export function drawSeries(inv, traces, a, fmt) {
  const n = traces.length + 2, { u } = fmt, out = [];
  out.push(slide(fmt, (g) => {
    const box = chrome(g, fmt, inv, a, 0, n);
    statement(g, fmt, box, 'THE QUESTION', inv.question, 'NO QUESTION WRITTEN YET', [58, 50, 42, 36, 30, 25, 21],
      (x, y) => text(g, `${traces.length} ${traces.length === 1 ? 'TRACE' : 'TRACES'}  ·  ${dmy(inv.updated || Date.now())}`, x, y, 13 * u, INK_DIM, { ls: 0.14 }));
  }));
  traces.forEach((t, k) => out.push(slide(fmt, (g) => {
    const box = chrome(g, fmt, inv, a, k + 1, n), img = a.imgs.get(t.id);
    const side = fmt.W > fmt.H * 1.2;                          // room for the note beside the picture
    const gap = 34 * u;
    // Beside the note the picture has the full height; above it, only the height its shape needs.
    const pic = side ? { x: box.x, y: box.y, w: box.w * 0.66, h: box.h }
      : { x: box.x, y: box.y, w: box.w, h: Math.min(box.h * 0.62, ((box.w - 12 * u) * img.height) / img.width + 12 * u) };
    figure(g, img, pic.x + 6 * u, pic.y + 6 * u, pic.w - 12 * u, pic.h - 12 * u, u);
    const tx = side ? pic.x + pic.w + gap : box.x, tw = side ? box.w - pic.w - gap : box.w;
    let y = side ? box.y + 4 * u : pic.y + pic.h + 22 * u;
    const bottom = box.y + box.h;
    text(g, `TRACE ${p2(k + 1)} OF ${p2(traces.length)}`, tx, y + 13 * u, 13 * u, AMBER, { weight: 600, ls: 0.14 });
    y += 26 * u;
    const head = fit(g, (t.title || 'UNTITLED').toUpperCase(), tw, 64 * u, [24 * u, 20 * u], { display: true, ls: 0.1 }, 1.28);
    y = block(g, head, tx, y, INK_HI) + 6 * u;
    if (t.detail) y = block(g, fit(g, t.detail.toUpperCase(), tw, 34 * u, [11.5 * u], { ls: 0.08 }, 1.45), tx, y, INK_DIM) + 4 * u;
    g.fillStyle = LINE; g.fillRect(tx, y + 6 * u, tw, 1);
    y += 22 * u;
    if (t.text) block(g, fit(g, t.text, tw, bottom - y, [23, 20, 18, 16, 14.5, 13, 12].map((s) => s * u), { ls: 0.01 }, 1.5), tx, y, INK_HI);
  })));
  out.push(slide(fmt, (g) => {
    const box = chrome(g, fmt, inv, a, n - 1, n);
    statement(g, fmt, box, 'CONCLUSIONS', inv.conclusions, 'NO CONCLUSIONS WRITTEN YET', [42, 36, 31, 27, 23, 20, 17.5, 15.5, 14],
      inv.handle || a.logo ? (x, y) => byline(g, inv, a, x, y, 24 * u, 22 * u) : null);
  }));
  return out;
}

// ---------------------------------------------------------------- the single image

/** The whole line of inquiry as one image, as tall as it needs to be. Returns a canvas. */
export function drawPoster(inv, traces, a, P) {
  const { W, u } = P, M = 44 * u, gap = 46 * u, lead = 40 * u;
  const cols = Math.min(P.cols, Math.max(2, traces.length));               // a short line gets larger pictures, not empty columns
  const m = h('canvas', { width: 8, height: 8 }).getContext('2d');             // for measuring text
  const inner = W - 2 * M;
  const titleF = fit(m, (inv.title || 'INVESTIGATION').toUpperCase(), inner - 320 * u, 100 * u, [38 * u, 30 * u], { display: true, ls: 0.14 }, 1.25);
  const topH = 44 * u + titleF.ls.length * titleF.lh + 22 * u;
  const pad = 26 * u;
  const qF = fit(m, inv.question || 'NO QUESTION WRITTEN YET', inner - 2 * pad, 9999, [30 * u], { weight: 500, ls: 0.01 }, 1.36);
  const qH = pad + 34 * u + qF.ls.length * qF.lh + pad;
  const cF = fit(m, inv.conclusions || 'NO CONCLUSIONS WRITTEN YET', inner - 2 * pad, 9999, [22 * u], { ls: 0.01 }, 1.46);
  const cH = pad + 34 * u + cF.ls.length * cF.lh + pad;

  const tw = (inner - (cols - 1) * gap) / cols, headH = 36 * u, imgH = (tw * 9) / 16;
  const tiles = traces.map((t) => {
    const cap = t.text ? fit(m, t.text, tw - 24 * u, 12 * 20 * u, [13.5 * u], { ls: 0.01 }, 1.48) : null;
    return { t, cap, h: headH + imgH + (cap ? 14 * u + cap.ls.length * cap.lh + 14 * u : 0) };
  });
  const rows = [];
  for (let i = 0; i < tiles.length; i += cols) rows.push(tiles.slice(i, i + cols));
  const gridTop = topH + qH + lead;
  let y = gridTop;
  rows.forEach((row, r) => {
    const rh = Math.max(...row.map((x) => x.h));
    row.forEach((tile, c) => { tile.x = M + (r % 2 ? cols - 1 - c : c) * (tw + gap); tile.y = y; });
    y += rh + (r < rows.length - 1 ? gap : 0);
  });
  const cTop = y + lead, footH = 64 * u, H = Math.ceil(cTop + cH + footH);

  const cv = h('canvas', { width: W, height: H }), g = cv.getContext('2d');
  background(g, W, H);
  g.fillStyle = AMBER; g.fillRect(M, 44 * u, 7 * u, titleF.size);
  block(g, titleF, M + 22 * u, 40 * u, INK_HI);
  if (inv.handle || a.logo) {
    setFont(g, 18 * u, { weight: 500, ls: 0.04 });
    const bw = (a.logo ? 22 * u * 2.6 : 0) + (inv.handle ? g.measureText(inv.handle).width : 0);
    byline(g, inv, a, W - M - bw, 40 * u + titleF.size * 0.55, 22 * u, 18 * u);
  }

  const panelBox = (top, hgt, label, f, color) => {
    g.fillStyle = PANEL; g.fillRect(M, top, inner, hgt);
    g.strokeStyle = LINE_HI; g.lineWidth = 1; g.strokeRect(M + 0.5, top + 0.5, inner - 1, hgt - 1);
    tag(g, M + pad, top + pad - 4 * u, label, u * 1.05, AMBER);
    block(g, f, M + pad, top + pad + 30 * u, color);
  };

  // The line first, so the panels and tiles sit on top of it.
  const mid = tiles.map((tile) => [tile.x + tw / 2, tile.y + headH + imgH / 2]);
  const pts = mid.length ? [[mid[0][0], topH + qH], ...mid, [mid[mid.length - 1][0], cTop]] : [[W / 2, topH + qH], [W / 2, cTop]];
  g.strokeStyle = INK; g.lineWidth = 3 * u; g.lineJoin = 'round';
  if (T.GLOW) { g.shadowColor = T.GLOW; g.shadowBlur = 10 * u; }
  g.beginPath(); pts.forEach(([x, py], i) => (i ? g.lineTo(x, py) : g.moveTo(x, py))); g.stroke();
  g.shadowBlur = 0;

  panelBox(topH, qH, 'THE QUESTION', qF, inv.question ? INK_HI : INK_DIM);
  tiles.forEach((tile, i) => {
    const { t, cap, x } = tile, ty = tile.y;
    g.fillStyle = PANEL; g.fillRect(x, ty, tw, tile.h);
    g.fillStyle = BG; g.fillRect(x, ty + headH, tw, imgH);
    const img = a.imgs.get(t.id), k = Math.min(tw / img.width, imgH / img.height), dw = img.width * k, dh = img.height * k;
    g.drawImage(img, x + (tw - dw) / 2, ty + headH + (imgH - dh) / 2, dw, dh);
    g.strokeStyle = LINE_HI; g.lineWidth = 1; g.strokeRect(x + 0.5, ty + 0.5, tw - 1, tile.h - 1);
    setFont(g, 14 * u, { weight: 600, ls: 0.08 });
    const nw = g.measureText(p2(i + 1)).width + 16 * u;
    g.fillStyle = AMBER; g.fillRect(x, ty, nw, headH);
    text(g, p2(i + 1), x + 8 * u, ty + 24 * u, 14 * u, BG, { weight: 600, ls: 0.08 });
    const name = wrap(g, (t.title || 'UNTITLED').toUpperCase(), tw - nw - 22 * u, 1, 15 * u, { display: true, ls: 0.1 })[0];
    text(g, name, x + nw + 10 * u, ty + 24 * u, 15 * u, INK_HI, { display: true, ls: 0.1 });
    if (cap) block(g, cap, x + 12 * u, ty + headH + imgH + 12 * u, INK_HI);
  });
  panelBox(cTop, cH, 'CONCLUSIONS', cF, inv.conclusions ? INK_HI : INK_DIM);

  // Arrowheads in the gaps, over everything, to show the direction.
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1], [bx, by] = pts[i];
    let mx = (ax + bx) / 2, my = (ay + by) / 2;
    if (mid.length && i === 1) my = topH + qH + lead / 2;
    else if (mid.length && i === pts.length - 1) my = cTop - lead / 2;
    else if (mid.length && Math.abs(ax - bx) < 1) my = (tiles[i - 2].y + tiles[i - 2].h + tiles[i - 1].y) / 2;       // between rows: the gap under the upper tile
    arrow(g, mx, my, Math.atan2(by - ay, bx - ax), 7 * u, AMBER);
  }

  const fy = H - footH / 2;
  g.fillStyle = LINE; g.fillRect(M, H - footH, inner, 1);
  text(g, `${traces.length} ${traces.length === 1 ? 'TRACE' : 'TRACES'}  ·  ${dmy(inv.updated || Date.now())}`, M, fy + 4 * u, 11.5 * u, INK_DIM, { ls: 0.14 });
  brandMark(g, W - M - 10 * u, fy, 10 * u);
  text(g, 'MADE WITH CHEYENNE', W - M - 28 * u, fy + 4 * u, 11 * u, INK_DIM, { align: 'right', ls: 0.16 });
  return cv;
}

// ---------------------------------------------------------------- files

const CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; }
  return t;
})();
function crc32(b) {
  let c = 0xffffffff;
  for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** A ZIP of [{ name, bytes: Uint8Array }], stored without compression. Returns a Blob. */
export function zipOf(files) {
  const enc = new TextEncoder(), parts = [], central = [];
  const d = new Date(), time = (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1), date = ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
  let at = 0;
  for (const f of files) {
    const name = enc.encode(f.name), crc = crc32(f.bytes), n = f.bytes.length;
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true); local.setUint16(4, 20, true); local.setUint16(6, 0x0800, true); local.setUint16(8, 0, true);
    local.setUint16(10, time, true); local.setUint16(12, date, true); local.setUint32(14, crc, true); local.setUint32(18, n, true); local.setUint32(22, n, true);
    local.setUint16(26, name.length, true); local.setUint16(28, 0, true);
    const cd = new DataView(new ArrayBuffer(46));
    cd.setUint32(0, 0x02014b50, true); cd.setUint16(4, 20, true); cd.setUint16(6, 20, true); cd.setUint16(8, 0x0800, true); cd.setUint16(10, 0, true);
    cd.setUint16(12, time, true); cd.setUint16(14, date, true); cd.setUint32(16, crc, true); cd.setUint32(20, n, true); cd.setUint32(24, n, true);
    cd.setUint16(28, name.length, true); cd.setUint32(42, at, true);
    parts.push(local, name, f.bytes);
    central.push(cd, name);
    at += 30 + name.length + n;
  }
  const size = central.reduce((s, x) => s + x.byteLength, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true); end.setUint32(12, size, true); end.setUint32(16, at, true);
  return new Blob([...parts, ...central, end], { type: 'application/zip' });
}

/** A PDF with one page per picture: [{ jpeg: Uint8Array, w, h }] in pixels. Returns a Blob. */
export function pdfOf(pages, title) {
  const enc = new TextEncoder(), parts = [], offsets = [];
  let at = 0;
  const put = (x) => { const b = typeof x === 'string' ? enc.encode(x) : x; parts.push(b); at += b.length; };
  const obj = (n, head, stream) => {
    offsets[n] = at;
    put(`${n} 0 obj\n${head}\n`);
    if (stream) { put('stream\n'); put(stream); put('\nendstream\n'); }
    put('endobj\n');
  };
  const hex = (s) => `<FEFF${[...String(s)].map((c) => c.charCodeAt(0).toString(16).padStart(4, '0')).join('')}>`;
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
  put('%PDF-1.4\n%âãÏÓ\n');
  const first = 4, kids = pages.map((_, i) => `${first + i * 3} 0 R`).join(' ');
  obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
  obj(2, `<< /Type /Pages /Count ${pages.length} /Kids [${kids}] >>`);
  obj(3, `<< /Title ${hex(title)} /Creator ${hex('Cheyenne')} /Producer ${hex('Cheyenne')} /CreationDate (D:${stamp}Z) >>`);
  pages.forEach((p, i) => {
    const n = first + i * 3, pw = +(p.w * 0.6).toFixed(2), ph = +(p.h * 0.6).toFixed(2);        // 0.6 pt a pixel: 16:9 is 960 x 540 pt
    const content = enc.encode(`q ${pw} 0 0 ${ph} 0 0 cm /Im0 Do Q`);
    obj(n, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pw} ${ph}] /Resources << /XObject << /Im0 ${n + 2} 0 R >> >> /Contents ${n + 1} 0 R >>`);
    obj(n + 1, `<< /Length ${content.length} >>`, content);
    obj(n + 2, `<< /Type /XObject /Subtype /Image /Width ${p.w} /Height ${p.h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${p.jpeg.length} >>`, p.jpeg);
  });
  const count = first + pages.length * 3, xref = at;
  put(`xref\n0 ${count}\n0000000000 65535 f \n`);
  for (let n = 1; n < count; n++) put(`${String(offsets[n]).padStart(10, '0')} 00000 n \n`);
  put(`trailer\n<< /Size ${count} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  return new Blob(parts, { type: 'application/pdf' });
}

const bytesOf = async (cv, type, q) => new Uint8Array(await (await new Promise((r) => cv.toBlob(r, type, q))).arrayBuffer());

function download(blob, name) {
  const a = h('a', { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

// ---------------------------------------------------------------- the dialog

let last = { kind: 'series', fmt: 'wide', poster: 'wide', theme: 'dark' };      // choices carried to the next export

/** Opens the export dialog for an investigation and the traces on its line, in order. */
export async function openExport(inv, traces) {
  await fontsReady();
  const state = { ...last };
  const slug = (inv.title || 'investigation').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'investigation';
  const base = `cheyenne_${slug}_${isoDay(Date.now())}`;
  const names = () => ['question', ...traces.map((_, i) => `trace-${p2(i + 1)}`), 'conclusions'].map((s, i) => `${base}_${p2(i + 1)}_${s}.png`);
  const preview = h('div', { class: 'ix-preview', tabindex: 0, 'aria-label': 'Preview of the export' });
  const status = h('div', { class: 'c-status' }, 'COMPOSING…');
  const side = h('div', { class: 'c-side' });
  const saveBtn = h('button', { class: 'primary', disabled: true });
  const shareBtn = h('button', { disabled: true, hidden: true }, 'SHARE…');
  let canvases = [], urls = [], run = 0, a = null, keys = null;

  const seg = (options, current, onPick) => h('div', { class: 'seg' }, options.map(([val, label, title]) => h('button', { class: val === current ? 'on' : '', title, onclick: () => { onPick(val); redraw(); } }, label)));
  const controls = () => {
    side.replaceChildren(...[
      h('div', { class: 'ctl' },
        h('span', { class: 'k' }, 'EXPORT'), seg([['series', 'SERIES', 'Numbered images to post in order'], ['single', 'SINGLE', 'One tall image of the whole line'], ['pdf', 'PDF', 'The series as pages of one document']], state.kind, (v) => { state.kind = v; }),
        state.kind === 'single'
          ? [h('span', { class: 'k' }, 'WIDTH'), seg(Object.entries(POSTERS).map(([k, f]) => [k, f.label, f.hint]), state.poster, (v) => { state.poster = v; })]
          : [h('span', { class: 'k' }, 'FORMAT'), seg(Object.entries(FORMATS).map(([k, f]) => [k, f.label, f.hint]), state.fmt, (v) => { state.fmt = v; })],
        h('span', { class: 'k' }, 'LOOK'), seg([['dark', 'DARK BOARD', 'The board as it looks on screen'], ['light', 'LIGHT PAPER', 'Dark text on a light page, for reports and print']], state.theme, (v) => { state.theme = v; })),
      h('div', { class: 'aoi-note', style: { marginTop: '8px' } },
        state.kind === 'series' ? `${traces.length + 2} IMAGES: THE QUESTION, ${traces.length} ${traces.length === 1 ? 'TRACE' : 'TRACES'} AND THE CONCLUSIONS, NUMBERED IN ORDER AND SAVED TOGETHER AS A ZIP.`
          : state.kind === 'pdf' ? `${traces.length + 2} PAGES. EACH PAGE IS A PICTURE, SO ITS TEXT CANNOT BE SELECTED OR SEARCHED.`
            : 'ONE IMAGE, AS TALL AS THE LINE NEEDS. LONG IMAGES ARE CROPPED IN SOME FEEDS: THE SERIES SUITS THOSE BETTER.'),
      traces.length ? null : h('div', { class: 'aoi-note warn', style: { marginTop: '6px' } }, 'NO TRACES ARE ON THE LINE YET: ONLY THE QUESTION AND CONCLUSIONS WILL SHOW.'),
    ].filter(Boolean));
  };

  const redraw = async () => {
    const mine = ++run;
    last = { ...state };
    controls();
    saveBtn.disabled = shareBtn.disabled = true;
    saveBtn.textContent = state.kind === 'series' ? 'SAVE IMAGES (ZIP)' : state.kind === 'pdf' ? 'SAVE PDF' : 'SAVE PNG';
    status.className = 'c-status'; status.textContent = 'COMPOSING…';
    try {
      a = a || await assets(inv, traces);
      if (mine !== run) return;
      useTheme(state.theme);
      canvases = state.kind === 'single' ? [drawPoster(inv, traces, a, POSTERS[state.poster])] : drawSeries(inv, traces, a, FORMATS[state.fmt]);
      useTheme('dark');
      const blobs = await Promise.all(canvases.map((cv) => new Promise((r) => cv.toBlob(r, 'image/jpeg', 0.85))));
      if (mine !== run) return;
      urls.forEach((u) => URL.revokeObjectURL(u));
      urls = blobs.map((b) => URL.createObjectURL(b));
      preview.replaceChildren(...urls.map((u, i) => h('img', { src: u, alt: state.kind === 'single' ? 'The whole investigation' : `Image ${i + 1} of ${urls.length}` })));
      preview.scrollTop = 0;
      const cv = canvases[0];
      status.textContent = state.kind === 'single' ? `${cv.width} × ${cv.height} PNG` : `${canvases.length} ${state.kind === 'pdf' ? 'PAGES' : 'IMAGES'}, ${cv.width} × ${cv.height}`;
      status.className = 'c-status done';
      saveBtn.disabled = false;
      shareBtn.disabled = false;
    } catch (e) {
      useTheme('dark');
      if (mine !== run) return;
      status.textContent = `COULD NOT COMPOSE: ${e.message}`.toUpperCase(); status.className = 'c-status err';
    }
  };

  const pngFiles = async () => {
    const list = state.kind === 'single' ? [`${base}.png`] : names();
    return Promise.all(canvases.map(async (cv, i) => ({ name: list[i], bytes: await bytesOf(cv, 'image/png') })));
  };
  const save = async () => {
    saveBtn.disabled = true;
    try {
      if (state.kind === 'pdf') {
        const pages = await Promise.all(canvases.map(async (cv) => ({ jpeg: await bytesOf(cv, 'image/jpeg', 0.92), w: cv.width, h: cv.height })));
        download(pdfOf(pages, inv.title || 'Investigation'), `${base}.pdf`);
      } else {
        const files = await pngFiles();
        if (files.length === 1) download(new Blob([files[0].bytes], { type: 'image/png' }), files[0].name);
        else download(zipOf(files), `${base}.zip`);
      }
      toast('SAVED');
    } catch (e) { toast(`COULD NOT SAVE: ${e.message}`.toUpperCase(), true, 4000); }
    saveBtn.disabled = false;
  };
  const share = async () => {
    try {
      const files = (await pngFiles()).map((f) => new File([f.bytes], f.name, { type: 'image/png' }));
      await navigator.share({ files, title: inv.title });
    } catch (e) { if (e.name !== 'AbortError') toast(`SHARE FAILED: ${e.message}`.toUpperCase(), true, 4000); }
  };
  saveBtn.addEventListener('click', save);
  shareBtn.addEventListener('click', share);
  shareBtn.hidden = !(navigator.canShare && navigator.canShare({ files: [new File([new Blob()], 'x.png', { type: 'image/png' })] }));

  const box = $('#modal');
  const close = () => {
    run++;
    urls.forEach((u) => URL.revokeObjectURL(u));
    if (a) for (const img of a.imgs.values()) img.close();
    box.hidden = true;
    box.replaceChildren();
    document.removeEventListener('keydown', keys);
  };
  keys = (e) => { if (e.key === 'Escape') close(); };
  box.replaceChildren(h('div', { class: 'modal-box panel card-box', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'ix-title' },
    h('div', { class: 'panel-head' }, h('span', { id: 'ix-title' }, 'EXPORT INVESTIGATION'), h('button', { class: 'x', title: 'Close', onclick: close }, 'X')),
    h('div', { class: 'panel-body c-body' }, h('div', { class: 'c-preview' }, preview, status), side),
    h('div', { class: 'g-foot' }, h('div', { class: 'g-actions' }, saveBtn, shareBtn, h('button', { onclick: close }, 'CLOSE')))));
  box.hidden = false;
  document.addEventListener('keydown', keys);
  redraw();
}
