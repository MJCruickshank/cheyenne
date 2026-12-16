// A time-series chart on a canvas, for the graphs of an area over time (trends.js): one or more
// stacked panels sharing a time axis, a hover readout, and the same drawing as a PNG to share.
//
// spec = {
//   t0, t1,                      the time axis, ms
//   panels: [{                   top to bottom
//     weight,                    relative height
//     unit,                      written at the top of the value axis
//     from0, symmetric,          start the value axis at zero / centre it on zero
//     series: [
//       { kind: 'line', pts: [[t, v], ...], color, width, dash, breakMs }   breakMs: lift the pen over longer gaps
//       { kind: 'dots', pts: [[t, v], ...], color, r }
//       { kind: 'band', pts: [[t, lo, hi], ...], color }
//       { kind: 'bars', pts: [[t, v], ...], widthMs, pos, neg }
//     ] }],
//   legend: [[colour, label, 'line' | 'dash' | 'band' | 'bar'], ...],
//   snap: [t, ...],              the times the hover snaps to
//   read: (t) => text,           the readout for a snapped time
//   pick: (t) => void,           a click on the chart (optional)
// }

import { h, DAY } from './util.js';

const MON = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const GRID = 'rgba(23, 86, 77, 0.6)', AXIS = '#3f9c8b', HI = '#e2fff7';

/** Round tick values covering [lo, hi]: about `want` of them. */
function niceTicks(lo, hi, want = 4) {
  const span = hi - lo || 1, raw = span / want, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => span / s <= want + 0.5) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return { ticks: out, step };
}

const fmtTick = (v, step) => (step >= 1 ? String(Math.round(v)) : v.toFixed(step >= 0.1 ? 1 : step >= 0.01 ? 2 : 3));

/** Time ticks at least `minPx` apart: [{ t, label }]. Days for short spans, then months, then years. */
function timeTicks(t0, t1, px, minPx) {
  const days = (t1 - t0) / DAY, pxDay = px / days, out = [];
  const everyDays = [1, 2, 7, 14].find((n) => n * pxDay >= minPx);
  if (everyDays) {
    for (let d = Math.ceil(t0 / DAY) * DAY; d <= t1; d += DAY) {
      if (Math.round(d / DAY) % everyDays) continue;
      const x = new Date(d);
      out.push({ t: d, label: `${x.getUTCDate()} ${MON[x.getUTCMonth()]}` });
    }
    return out;
  }
  const everyMonths = [1, 2, 3, 6, 12, 24, 60, 120].find((n) => n * 30.44 * pxDay >= minPx) || 120;
  const a = new Date(t0);
  for (let y = a.getUTCFullYear(), m = a.getUTCMonth(); ; m++) {
    if (m > 11) { m = 0; y++; }
    const t = Date.UTC(y, m, 1);
    if (t > t1) break;
    if (t < t0) continue;
    if (everyMonths >= 12 ? m === 0 && y % (everyMonths / 12) === 0 : m % everyMonths === 0) {
      out.push({ t, label: everyMonths >= 12 ? String(y) : m === 0 ? `${MON[m]} ${String(y).slice(2)}` : MON[m] });
    }
  }
  return out;
}

/** Value range of a panel, padded, as round ticks. */
function scaleOf(panel) {
  let lo = Infinity, hi = -Infinity;
  for (const s of panel.series) {
    for (const p of s.pts) {
      for (let i = 1; i < p.length; i++) if (p[i] !== null && Number.isFinite(p[i])) { lo = Math.min(lo, p[i]); hi = Math.max(hi, p[i]); }
    }
  }
  if (lo === Infinity) { lo = 0; hi = 1; }
  if (panel.symmetric) { const m = Math.max(Math.abs(lo), Math.abs(hi)) || 1; lo = -m; hi = m; }
  if (panel.from0) lo = Math.min(0, lo);
  if (hi - lo < 1e-9) { hi += Math.abs(hi) * 0.1 || 1; if (!panel.from0) lo -= Math.abs(lo) * 0.1 || 1; }
  const pad = (hi - lo) * 0.06;
  const { ticks, step } = niceTicks(panel.from0 && !panel.symmetric ? 0 : lo - pad, hi + pad);
  return { lo: Math.min(panel.from0 && !panel.symmetric ? 0 : lo - pad, ticks[0]), hi: Math.max(hi + pad, ticks[ticks.length - 1]), ticks, step };
}

/**
 * Draws the chart into a w x h box of a 2D context (already scaled and translated by the caller).
 * fs is the label size in the same units.
 */
function paint(g, w, h_, spec, hoverT, fs = 9) {
  const PL = fs * 3.9, PR = fs * 0.9, PT = fs * 1.3, PB = fs * 1.9, GAP = fs * 1.6;
  const { t0, t1, panels } = spec;
  const x = (t) => PL + ((t - t0) / (t1 - t0)) * (w - PL - PR);
  const total = panels.reduce((a, p) => a + (p.weight || 1), 0);
  const avail = h_ - PT - PB - GAP * (panels.length - 1);
  g.font = `${fs}px "IBM Plex Mono", monospace`;
  g.lineJoin = 'round';
  const ticksT = timeTicks(t0, t1, w - PL - PR, fs * 5.4);
  let top = PT;
  panels.forEach((panel, k) => {
    const ph = (avail * (panel.weight || 1)) / total, bottom = top + ph;
    const sc = scaleOf(panel);
    const y = (v) => bottom - ((v - sc.lo) / (sc.hi - sc.lo)) * ph;
    // value grid
    g.textBaseline = 'middle'; g.textAlign = 'right'; g.lineWidth = 1;
    for (const v of sc.ticks) {
      g.strokeStyle = v === 0 && sc.lo < 0 ? 'rgba(143, 245, 221, 0.55)' : GRID;
      g.beginPath(); g.moveTo(PL, Math.round(y(v)) + 0.5); g.lineTo(w - PR, Math.round(y(v)) + 0.5); g.stroke();
      g.fillStyle = AXIS; g.fillText(fmtTick(v, sc.step), PL - fs * 0.5, y(v));
    }
    // time grid
    g.strokeStyle = 'rgba(23, 86, 77, 0.45)';
    for (const tk of ticksT) { g.beginPath(); g.moveTo(Math.round(x(tk.t)) + 0.5, top); g.lineTo(Math.round(x(tk.t)) + 0.5, bottom); g.stroke(); }
    if (panel.unit) { g.textAlign = 'left'; g.textBaseline = 'top'; g.fillStyle = AXIS; g.fillText(panel.unit, PL + fs * 0.4, top + fs * 0.2); }
    g.save();
    g.beginPath(); g.rect(PL, top - 1, w - PL - PR, ph + 2); g.clip();
    for (const s of panel.series) {
      if (s.kind === 'band') {
        const pts = s.pts.filter((p) => p[1] !== null && p[2] !== null);
        if (pts.length > 1) {
          g.fillStyle = s.color; g.beginPath();
          pts.forEach((p, i) => { if (i) g.lineTo(x(p[0]), y(p[2])); else g.moveTo(x(p[0]), y(p[2])); });
          for (let i = pts.length - 1; i >= 0; i--) g.lineTo(x(pts[i][0]), y(pts[i][1]));
          g.closePath(); g.fill();
        }
      } else if (s.kind === 'bars') {
        const bw = Math.max(1, x(t0 + s.widthMs) - x(t0) - 1);
        for (const p of s.pts) {
          if (p[1] === null) continue;
          g.fillStyle = p[1] >= 0 ? s.pos : s.neg;
          const y0 = y(0), y1 = y(p[1]);
          g.fillRect(x(p[0]) - bw / 2, Math.min(y0, y1), bw, Math.max(1, Math.abs(y1 - y0)));
        }
      } else if (s.kind === 'dots') {
        g.fillStyle = s.color;
        for (const p of s.pts) if (p[1] !== null) { g.beginPath(); g.arc(x(p[0]), y(p[1]), s.r || fs * 0.2, 0, 6.2832); g.fill(); }
      } else {
        g.strokeStyle = s.color; g.lineWidth = (s.width || 1.4) * (fs / 9); g.setLineDash((s.dash || []).map((d) => d * (fs / 9)));
        g.beginPath();
        let pen = false, last = 0;
        for (const p of s.pts) {
          if (p[1] === null) { pen = false; continue; }
          if (pen && s.breakMs && p[0] - last > s.breakMs) pen = false;
          if (pen) g.lineTo(x(p[0]), y(p[1])); else g.moveTo(x(p[0]), y(p[1]));
          pen = true; last = p[0];
        }
        g.stroke(); g.setLineDash([]);
      }
    }
    g.restore();
    if (k === panels.length - 1) {
      g.textBaseline = 'top'; g.textAlign = 'left'; g.fillStyle = AXIS;
      let lastEnd = -Infinity;
      for (const tk of ticksT) {
        const px = x(tk.t) + fs * 0.3, wd = g.measureText(tk.label).width;
        if (px < lastEnd + fs * 0.6 || px + wd > w - PR) continue;
        g.fillText(tk.label, px, bottom + fs * 0.5); lastEnd = px + wd;
      }
    }
    top = bottom + GAP;
  });
  if (hoverT !== null && hoverT !== undefined) {
    g.strokeStyle = 'rgba(226, 255, 247, 0.7)'; g.lineWidth = 1;
    g.beginPath(); g.moveTo(Math.round(x(hoverT)) + 0.5, PT); g.lineTo(Math.round(x(hoverT)) + 0.5, h_ - PB); g.stroke();
  }
  return { PL, PR };
}

function nearest(list, t) {
  let best = null, d = Infinity;
  for (const v of list) { const e = Math.abs(v - t); if (e < d) { d = e; best = v; } }
  return best;
}

function legendRow(legend) {
  return h('div', { class: 'tr-legend' }, legend.map(([color, label, style]) => h('span', null,
    h('i', { class: style || 'line', style: { '--c': color } }), label)));
}

/** The chart as an element: canvas, legend and hover readout. `tall` is its height in px at 350 px wide. */
export function trendChart(spec, tall = 190) {
  const W = 350, H = tall;
  const cv = h('canvas', { class: 'tr-chart' + (spec.pick ? ' pick' : ''), width: W * 2, height: H * 2, role: 'img', 'aria-label': spec.label || 'Time series chart' });
  const idle = spec.pick ? 'HOVER FOR A DATE. CLICK TO PUT IT ON THE MAP.' : 'HOVER FOR A DATE';
  const readout = h('div', { class: 'tr-read' }, idle);
  const g = cv.getContext('2d');
  const draw = (t) => { g.setTransform(2, 0, 0, 2, 0, 0); g.clearRect(0, 0, W, H); return paint(g, W, H, spec, t); };
  const { PL, PR } = draw(null);
  const at = (e) => {
    const r = cv.getBoundingClientRect(), k = W / r.width;
    const t = spec.t0 + (((e.clientX - r.left) * k - PL) / (W - PL - PR)) * (spec.t1 - spec.t0);
    return spec.snap && spec.snap.length ? nearest(spec.snap, t) : null;
  };
  cv.addEventListener('mousemove', (e) => { const t = at(e); if (t === null) return; draw(t); readout.textContent = spec.read(t); });
  cv.addEventListener('mouseleave', () => { draw(null); readout.textContent = idle; });
  cv.addEventListener('click', (e) => { const t = at(e); if (t !== null) { draw(t); readout.textContent = spec.read(t); if (spec.pick) spec.pick(t); } });
  return h('div', { class: 'tr-box' }, cv, spec.legend ? legendRow(spec.legend) : null, readout);
}

/**
 * The chart as a PNG to share, drawn in the board's style with a heading.
 * head = { title, lines: [text, ...], credit }. Resolves to a Blob.
 */
export function trendPng(spec, head) {
  const W = 1600, H = 900, M = 56;
  const cv = document.createElement('canvas');
  cv.width = W; cv.height = H;
  const g = cv.getContext('2d');
  g.fillStyle = '#010608'; g.fillRect(0, 0, W, H);
  g.strokeStyle = 'rgba(23, 86, 77, 0.25)'; g.lineWidth = 1;
  for (let x = 0; x < W; x += 64) { g.beginPath(); g.moveTo(x + 0.5, 0); g.lineTo(x + 0.5, H); g.stroke(); }
  for (let y = 0; y < H; y += 64) { g.beginPath(); g.moveTo(0, y + 0.5); g.lineTo(W, y + 0.5); g.stroke(); }
  g.strokeStyle = '#17564d'; g.strokeRect(M / 2 + 0.5, M / 2 + 0.5, W - M, H - M);
  g.strokeStyle = '#8ff5dd'; g.lineWidth = 3;
  for (const [cx, cy, dx, dy] of [[M / 2, M / 2, 1, 1], [W - M / 2, H - M / 2, -1, -1]]) {
    g.beginPath(); g.moveTo(cx + 22 * dx, cy); g.lineTo(cx, cy); g.lineTo(cx, cy + 22 * dy); g.stroke();
  }
  g.textBaseline = 'top'; g.textAlign = 'left';
  g.fillStyle = '#ffb300'; g.fillRect(M, M + 4, 9, 30);
  g.fillStyle = HI; g.font = '34px "Share Tech Mono", "IBM Plex Mono", monospace';
  g.fillText(head.title, M + 22, M);
  g.font = '19px "IBM Plex Mono", monospace'; g.fillStyle = '#8ff5dd';
  (head.lines || []).forEach((line, i) => g.fillText(line, M, M + 52 + i * 28));
  const topY = M + 52 + (head.lines || []).length * 28 + 14;
  let lx = M;
  g.font = '17px "IBM Plex Mono", monospace';
  for (const [color, label, style] of spec.legend || []) {
    g.fillStyle = color; g.strokeStyle = color; g.lineWidth = 3; g.setLineDash(style === 'dash' ? [7, 5] : []);
    if (style === 'band' || style === 'bar') g.fillRect(lx, topY + 3, 26, 14);
    else { g.beginPath(); g.moveTo(lx, topY + 10); g.lineTo(lx + 26, topY + 10); g.stroke(); }
    g.setLineDash([]);
    g.fillStyle = HI; g.fillText(label, lx + 34, topY);
    lx += 34 + g.measureText(label).width + 30;
  }
  const chartTop = topY + 36, chartH = H - chartTop - M - 30;
  g.save();
  g.translate(M - 8, chartTop);
  paint(g, W - 2 * M + 8, chartH, spec, null, 17);
  g.restore();
  g.font = '15px "IBM Plex Mono", monospace'; g.fillStyle = AXIS; g.textBaseline = 'bottom';
  g.fillText(head.credit || '', M, H - M / 2 - 10);
  g.textAlign = 'right'; g.fillText('CHEYENNE', W - M, H - M / 2 - 10);
  return new Promise((done) => cv.toBlob(done, 'image/png'));
}
