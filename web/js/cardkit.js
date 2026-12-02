// Drawing kit for the share cards (cards.js): the two looks, text and wrapping, and the board-style
// pieces every card uses (header, panels, tags, corner brackets, scale bar, north arrow, footer).

import { stamp } from './util.js';

// Two looks: the dark board, and light paper for reports and print. Labels drawn over the map image
// keep the board's own light-on-dark colours (ON_MAP) whichever is chosen.
export const THEMES = {
  dark: {
    INK: '#8ff5dd', INK_HI: '#e2fff7', INK_DIM: '#3f9c8b', INK_FAINT: '#1f5a50', LINE: '#17564d', LINE_HI: '#2a9482', AMBER: '#ffb300',
    BG: '#010608', PANEL: 'rgba(2, 12, 14, 0.92)', GLOW: 'rgba(143, 245, 221, 0.35)', GLOW_HI: 'rgba(143, 245, 221, 0.55)',
    HEAD: ['rgba(42, 148, 130, 0.24)', 'rgba(42, 148, 130, 0.03)'], HALO: ['rgba(18, 74, 66, 0.20)', 'rgba(4, 22, 22, 0.08)'],
    GRID: 'rgba(23, 86, 77, 0.10)', TINT: 'rgba(143, 245, 221, 0.04)', MARK: '143, 245, 221', dark: true,
  },
  light: {
    INK: '#0f6b5e', INK_HI: '#0b1c19', INK_DIM: '#4a6863', INK_FAINT: '#a9bdb8', LINE: '#c5d4cf', LINE_HI: '#7da39a', AMBER: '#a35c00',
    BG: '#f4f2ec', PANEL: '#ffffff', GLOW: null, GLOW_HI: null,
    HEAD: ['rgba(15, 107, 94, 0.13)', 'rgba(15, 107, 94, 0.02)'], HALO: ['rgba(15, 107, 94, 0.05)', 'rgba(15, 107, 94, 0.0)'],
    GRID: 'rgba(15, 107, 94, 0.07)', TINT: 'rgba(15, 107, 94, 0.05)', MARK: '15, 107, 94', dark: false,
  },
};
export const ON_MAP = '#e2fff7', ON_MAP_AMBER = '#ffb300';
// The colours of the look in use; useTheme() sets them, and importers see the change.
export let T, INK, INK_HI, INK_DIM, INK_FAINT, LINE, LINE_HI, AMBER, BG, PANEL;
export function useTheme(name) {
  T = THEMES[name] || THEMES.dark;
  ({ INK, INK_HI, INK_DIM, INK_FAINT, LINE, LINE_HI, AMBER, BG, PANEL } = T);
}
useTheme('dark');


/** A layer colour used as text: on paper, bright colours are darkened so they read. */
export function tone(c) {
  if (T.dark || !/^#[0-9a-f]{6}$/i.test(c)) return c;
  const n = parseInt(c.slice(1), 16), k = 0.58;
  const ch = (v) => Math.round(v * k).toString(16).padStart(2, '0');
  return `#${ch(n >> 16)}${ch((n >> 8) & 255)}${ch(n & 255)}`;
}
export const MONO = '"IBM Plex Mono", ui-monospace, monospace';
export const DISPLAY = '"Share Tech Mono", "IBM Plex Mono", ui-monospace, monospace';

// ---------------------------------------------------------------- drawing primitives

export function setFont(g, size, { weight = 400, display = false, ls = 0.04 } = {}) {
  g.font = `${weight} ${size}px ${display ? DISPLAY : MONO}`;
  if ('letterSpacing' in g) g.letterSpacing = `${(size * ls).toFixed(2)}px`;
}

export function text(g, str, x, y, size, color, opts = {}) {
  setFont(g, size, opts);
  g.fillStyle = color;
  g.textAlign = opts.align || 'left';
  g.textBaseline = opts.base || 'alphabetic';
  if (opts.glow) { g.shadowColor = opts.glow; g.shadowBlur = size * 0.45; }
  g.fillText(str, x, y);
  g.shadowBlur = 0;
  g.textAlign = 'left';
  return g.measureText(str).width;
}

/** Breaks `str` into lines no wider than `w`; the last allowed line ends in an ellipsis if cut. */
export function wrap(g, str, w, maxLines, size, opts = {}) {
  setFont(g, size, opts);
  const words = String(str).replace(/\s+/g, ' ').trim().split(' ');
  const lines = [];
  let cur = '';
  for (let i = 0; i < words.length; i++) {
    let word = words[i];
    while (g.measureText(word).width > w) {                     // a single over-long word: hard-break it
      let k = word.length - 1;
      while (k > 1 && g.measureText(word.slice(0, k)).width > w) k--;
      if (cur) { lines.push(cur); cur = ''; }
      lines.push(word.slice(0, k)); word = word.slice(k);
    }
    const next = cur ? `${cur} ${word}` : word;
    if (g.measureText(next).width <= w) cur = next;
    else { lines.push(cur); cur = word; }
  }
  if (cur) lines.push(cur);
  if (lines.length > maxLines) {
    const kept = lines.slice(0, maxLines);
    let last = kept[maxLines - 1];
    while (last && g.measureText(`${last}…`).width > w) last = last.slice(0, -1);
    kept[maxLines - 1] = `${last.trimEnd()}…`;
    return kept;
  }
  return lines;
}

export function background(g, W, H) {
  g.fillStyle = BG; g.fillRect(0, 0, W, H);
  const glow = g.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.max(W, H) * 0.62);
  glow.addColorStop(0, T.HALO[0]); glow.addColorStop(0.6, T.HALO[1]); glow.addColorStop(1, 'rgba(0, 0, 0, 0)');
  g.fillStyle = glow; g.fillRect(0, 0, W, H);
  g.fillStyle = T.GRID;
  for (let x = 47; x < W; x += 48) g.fillRect(x, 0, 1, H);
  for (let y = 47; y < H; y += 48) g.fillRect(0, y, W, 1);
}

export function brandMark(g, cx, cy, r) {
  g.save();
  g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.closePath();
  const fill = g.createRadialGradient(cx, cy, 0, cx, cy, r);
  fill.addColorStop(0, `rgba(${T.MARK}, 0.18)`); fill.addColorStop(1, `rgba(${T.MARK}, 0)`);
  g.fillStyle = fill; g.fill();
  g.clip();
  if (g.createConicGradient) {
    const sweep = g.createConicGradient(-Math.PI / 2 + 0.9, cx, cy);
    sweep.addColorStop(0, `rgba(${T.MARK}, 0.75)`); sweep.addColorStop(0.28, `rgba(${T.MARK}, 0)`); sweep.addColorStop(1, `rgba(${T.MARK}, 0)`);
    g.fillStyle = sweep; g.fillRect(cx - r, cy - r, r * 2, r * 2);
  }
  g.fillStyle = LINE_HI; g.fillRect(cx - 0.5, cy - r, 1, r * 2);
  g.restore();
  g.strokeStyle = INK; g.lineWidth = 1.5;
  g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke();
}

/** Top band: the board's brand on the left, the card kind and a time on the right. Returns its height. */
export function header(g, W, u, kind, when) {
  const M = 32 * u, hh = 84 * u;
  brandMark(g, M + 21 * u, hh / 2, 21 * u);
  text(g, 'CHEYENNE', M + 56 * u, hh / 2 + 4 * u, 32 * u, INK_HI, { display: true, ls: 0.3, glow: T.GLOW_HI });
  text(g, 'OSINT TRACKING BOARD', M + 57 * u, hh / 2 + 22 * u, 10.5 * u, INK_DIM, { ls: 0.22 });
  // Kind as a solid amber tag, time beneath it.
  setFont(g, 13 * u, { weight: 600, ls: 0.12 });
  const tw = g.measureText(kind).width + 16 * u;
  const tx = W - M - tw, ty = hh / 2 - 22 * u;
  g.fillStyle = AMBER; g.fillRect(tx, ty, tw, 22 * u);
  text(g, kind, tx + 8 * u, ty + 15.5 * u, 13 * u, BG, { weight: 600, ls: 0.12 });
  if (when) text(g, when, W - M, hh / 2 + 22 * u, 13 * u, INK, { align: 'right', ls: 0.1 });
  g.fillStyle = LINE; g.fillRect(M, hh, W - 2 * M, 1);
  return hh;
}

/** A board panel: dark fill, line border and the gradient head with an amber marker. Returns the head height. */
export function panel(g, x, y, w, hgt, u, title, { color = INK_HI, right = '', rightColor = INK } = {}) {
  g.fillStyle = PANEL; g.fillRect(x, y, w, hgt);
  const head = 38 * u;
  const grad = g.createLinearGradient(x, 0, x + w, 0);
  grad.addColorStop(0, T.HEAD[0]); grad.addColorStop(1, T.HEAD[1]);
  g.fillStyle = grad; g.fillRect(x, y, w, head);
  g.fillStyle = LINE; g.fillRect(x, y + head, w, 1);
  g.strokeStyle = LINE; g.lineWidth = 1; g.strokeRect(x + 0.5, y + 0.5, w - 1, hgt - 1);
  g.fillStyle = AMBER; g.fillRect(x + 12 * u, y + 12 * u, 6 * u, 14 * u);
  text(g, title, x + 28 * u, y + 25 * u, 17 * u, tone(color), { display: true, ls: 0.14 });
  if (right) text(g, right, x + w - 12 * u, y + 25 * u, 15 * u, rightColor, { display: true, ls: 0.1, align: 'right' });
  return head;
}

export function tag(g, x, y, str, u, color = INK) {
  setFont(g, 12 * u, { weight: 500, ls: 0.1 });
  const w = g.measureText(str).width + 12 * u;
  g.strokeStyle = color; g.lineWidth = 1; g.strokeRect(x + 0.5, y + 0.5, w, 20 * u);
  text(g, str, x + 6 * u, y + 15 * u, 12 * u, color, { weight: 500, ls: 0.1 });
  return w;
}

export function brackets(g, x, y, w, hgt, u, color = INK) {
  const L = 20 * u;
  g.strokeStyle = color; g.lineWidth = 2 * u;
  g.beginPath();
  for (const [cx, cy, dx, dy] of [[x, y, 1, 1], [x + w, y, -1, 1], [x, y + hgt, 1, -1], [x + w, y + hgt, -1, -1]]) {
    g.moveTo(cx, cy + dy * L); g.lineTo(cx, cy); g.lineTo(cx + dx * L, cy);
  }
  g.stroke();
}

/** Scale bar for `mPerPx` metres per card pixel, at bottom-left of the box. */
export function scaleBar(g, x, y, u, mPerPx) {
  if (!(mPerPx > 0)) return;
  const target = 150 * u * mPerPx;
  const pow = 10 ** Math.floor(Math.log10(target));
  const m = [1, 2, 5, 10].map((k) => k * pow).filter((v) => v <= target).pop() || pow;
  const len = m / mPerPx;
  const label = m >= 1000 ? `${m / 1000} KM` : `${m} M`;
  setFont(g, 13 * u, { weight: 500, ls: 0.08 });
  g.fillStyle = 'rgba(1, 6, 8, 0.72)'; g.fillRect(x - 8 * u, y - 24 * u, len + g.measureText(label).width + 26 * u, 34 * u);
  g.fillStyle = ON_MAP;
  g.fillRect(x, y, len, 2 * u); g.fillRect(x, y - 6 * u, 2 * u, 8 * u); g.fillRect(x + len - 2 * u, y - 6 * u, 2 * u, 8 * u);
  text(g, label, x + len + 8 * u, y + 3 * u, 13 * u, ON_MAP, { weight: 500, ls: 0.08 });
}

export function northArrow(g, x, y, u, bearing) {
  g.save(); g.translate(x, y); g.rotate((-bearing * Math.PI) / 180);
  g.fillStyle = 'rgba(1, 6, 8, 0.72)'; g.beginPath(); g.arc(0, 0, 17 * u, 0, Math.PI * 2); g.fill();
  g.fillStyle = ON_MAP; g.beginPath(); g.moveTo(0, -12 * u); g.lineTo(6 * u, 6 * u); g.lineTo(0, 2 * u); g.lineTo(-6 * u, 6 * u); g.closePath(); g.fill();
  g.restore();
  text(g, 'N', x, y - 21 * u, 11 * u, ON_MAP, { align: 'center', weight: 600 });
}

export function scanlines(g, W, H) {
  g.fillStyle = 'rgba(0, 0, 0, 0.09)';
  for (let y = 0; y < H; y += 3) g.fillRect(0, y, W, 1);
  const v = g.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.45, W / 2, H / 2, Math.max(W, H) * 0.75);
  v.addColorStop(0, 'rgba(0, 0, 0, 0)'); v.addColorStop(1, 'rgba(0, 0, 0, 0.35)');
  g.fillStyle = v; g.fillRect(0, 0, W, H);
}

/** Credits along the bottom: wrapped to two lines, with the generation time on the right. */
export function footer(g, W, H, u, credits, note) {
  const M = 32 * u, top = H - 58 * u;
  g.fillStyle = LINE; g.fillRect(M, top, W - 2 * M, 1);
  const right = `CHEYENNE // ${stamp(Date.now())}`;
  setFont(g, 11 * u, { ls: 0.08 });
  const rw = g.measureText(right).width;
  const lines = wrap(g, credits, W - 2 * M - rw - 30 * u, note ? 1 : 2, 11 * u, { ls: 0.08 });
  lines.forEach((l, i) => text(g, l, M, top + 22 * u + i * 17 * u, 11 * u, INK_DIM, { ls: 0.08 }));
  if (note) text(g, note, M, top + 39 * u, 11 * u, AMBER, { ls: 0.08 });
  text(g, right, W - M, top + 22 * u, 11 * u, INK_DIM, { align: 'right', ls: 0.08 });
}

/** Metres per pixel of Web Mercator at a latitude, for an image spanning `lonSpan` degrees over `px` pixels. */
export const mPerPx = (lonSpan, px, lat) => (lonSpan / 360) * 40075016.686 * Math.cos((lat * Math.PI) / 180) / px;
