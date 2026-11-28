// DRAW: lines and polygons drawn on the globe, used for focus areas, ship-detection, burn and AIS
// recording areas, the ruler and annotations. Click to add corners; double-click, Enter or a click
// on the first corner (polygons) finishes; Backspace removes the last corner; Escape cancels.

import { S } from './state.js';
import { map, setData } from './globe.js';
import { h, toast, distanceKm, bearing, D2R, R2D } from './util.js';

const AMBER = '#ffb300';
let active = null;

export function initDraw() {
  map.addSource('cy-draw', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'cy-draw-fill', type: 'fill', source: 'cy-draw', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': AMBER, 'fill-opacity': 0.1 } });
  map.addLayer({ id: 'cy-draw-line', type: 'line', source: 'cy-draw', filter: ['!=', ['geometry-type'], 'Point'],
    paint: { 'line-color': AMBER, 'line-width': 1.6, 'line-dasharray': [3, 2] } });
  map.addLayer({ id: 'cy-draw-pt', type: 'circle', source: 'cy-draw', filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['has', 'label']]],
    paint: { 'circle-radius': ['case', ['get', 'first'], 6, 4], 'circle-color': '#010608', 'circle-stroke-color': AMBER, 'circle-stroke-width': 1.6 } });
  map.addLayer({ id: 'cy-draw-label', type: 'symbol', source: 'cy-draw', filter: ['has', 'label'],
    layout: { 'text-field': ['get', 'label'], 'text-font': ['Noto Sans Bold'], 'text-size': 11, 'text-allow-overlap': true, 'text-ignore-placement': true, 'text-offset': [0, -1] },
    paint: { 'text-color': AMBER, 'text-halo-color': '#010608', 'text-halo-width': 1.8 } });
}

// ---------------------------------------------------------------- geometry helpers

/** Bounding box [w, s, e, n] of a ring or line of [lon, lat] points. */
export function ringBox(ring) {
  return [Math.min(...ring.map((p) => p[0])), Math.min(...ring.map((p) => p[1])), Math.max(...ring.map((p) => p[0])), Math.max(...ring.map((p) => p[1]))];
}

/** Area of a ring in km² (flat-earth approximation, fine for areas up to a few hundred km across). */
export function ringAreaKm2(ring) {
  const b = ringBox(ring), lat0 = (b[1] + b[3]) / 2, kx = 111.32 * Math.cos(lat0 * D2R), ky = 110.57;
  let a = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) a += (ring[j][0] * kx) * (ring[i][1] * ky) - (ring[i][0] * kx) * (ring[j][1] * ky);
  return Math.abs(a / 2);
}

export function ringWidthKm(ring) {
  const [w, s, e, n] = ringBox(ring);
  return Math.max(distanceKm([w, (s + n) / 2], [e, (s + n) / 2]), distanceKm([w, s], [w, n]));
}

/** Area-weighted centre of a ring. */
export function ringCentroid(ring) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const f = ring[j][0] * ring[i][1] - ring[i][0] * ring[j][1];
    a += f; cx += (ring[j][0] + ring[i][0]) * f; cy += (ring[j][1] + ring[i][1]) * f;
  }
  if (Math.abs(a) < 1e-12) return [ring.reduce((s, p) => s + p[0], 0) / ring.length, ring.reduce((s, p) => s + p[1], 0) / ring.length];
  return [cx / (3 * a), cy / (3 * a)];
}

/** Length of a line in km, along great circles. */
export function lineKm(pts) {
  let d = 0;
  for (let i = 1; i < pts.length; i++) d += distanceKm(pts[i - 1], pts[i]);
  return d;
}

/** Points along the great circle from a to b, so long lines follow the globe. */
export function greatCircle(a, b) {
  const d = distanceKm(a, b);
  const n = Math.min(64, Math.ceil(d / 50));
  if (n <= 1) return [a, b];
  const [l1, p1, l2, p2] = [a[0] * D2R, a[1] * D2R, b[0] * D2R, b[1] * D2R];
  const delta = d / 6371.0088, out = [];
  for (let i = 0; i <= n; i++) {
    const f = i / n, A = Math.sin((1 - f) * delta) / Math.sin(delta), B = Math.sin(f * delta) / Math.sin(delta);
    const x = A * Math.cos(p1) * Math.cos(l1) + B * Math.cos(p2) * Math.cos(l2);
    const y = A * Math.cos(p1) * Math.sin(l1) + B * Math.cos(p2) * Math.sin(l2);
    const z = A * Math.sin(p1) + B * Math.sin(p2);
    out.push([Math.atan2(y, x) * R2D, Math.atan2(z, Math.hypot(x, y)) * R2D]);
  }
  for (let i = 1; i < out.length; i++) {                     // keep longitudes continuous
    while (out[i][0] - out[i - 1][0] > 180) out[i][0] -= 360;
    while (out[i][0] - out[i - 1][0] < -180) out[i][0] += 360;
  }
  return out;
}

export function densify(pts) {
  const out = [pts[0]];
  for (let i = 1; i < pts.length; i++) out.push(...greatCircle(pts[i - 1], pts[i]).slice(1));
  return out;
}

export const fmtKm = (km) => (km < 1 ? `${Math.round(km * 1000)} M` : `${km < 10 ? km.toFixed(2) : km < 100 ? km.toFixed(1) : Math.round(km).toLocaleString('en')} KM`);
export const fmtNm = (km) => `${(km / 1.852).toFixed(km / 1.852 < 10 ? 2 : 1)} NM`;
export const fmtBearing = (a, b) => `${String(Math.round((bearing(a, b) + 360) % 360)).padStart(3, '0')}°`;

/** The middle of a leg, along the great circle. */
export function midPoint(a, b) {
  const gc = greatCircle(a, b);
  if (gc.length > 2) return gc[Math.floor(gc.length / 2)];
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
}

/** The middle of a line of several legs, by length. */
export function lineMiddle(pts) {
  const half = lineKm(pts) / 2;
  let run = 0;
  for (let i = 1; i < pts.length; i++) {
    const d = distanceKm(pts[i - 1], pts[i]);
    if (run + d >= half) {
      const f = d ? (half - run) / d : 0;
      return [pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * f, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * f];
    }
    run += d;
  }
  return pts[pts.length - 1];
}

/** Segment labels for a measured line: the length of each leg at its middle, and the total at the end. */
export function measureLabels(pts) {
  const out = [];
  for (let i = 1; i < pts.length; i++) {
    if (pts.length > 2) out.push({ at: midPoint(pts[i - 1], pts[i]), text: fmtKm(distanceKm(pts[i - 1], pts[i])) });
  }
  if (pts.length > 1) out.push({ at: pts[pts.length - 1], text: `${fmtKm(lineKm(pts))}  ${fmtNm(lineKm(pts))}` });
  return out;
}

// ---------------------------------------------------------------- drawing

function paint(kind, pts, hover, measure) {
  const f = [];
  const line = hover ? [...pts, hover] : pts;
  if (kind === 'polygon' && line.length >= 3) f.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [[...line, line[0]]] }, properties: {} });
  else if (line.length >= 2) f.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: densify(line) }, properties: {} });
  pts.forEach((p, i) => f.push({ type: 'Feature', geometry: { type: 'Point', coordinates: p }, properties: { first: i === 0 && kind === 'polygon' } }));
  if (measure) for (const l of measureLabels(line)) f.push({ type: 'Feature', geometry: { type: 'Point', coordinates: l.at }, properties: { label: l.text } });
  setData('cy-draw', f);
}

/**
 * Lets the user draw a line or polygon. Resolves with the points ([lon, lat]; a polygon's ring is
 * closed), or null if cancelled. Options: `kind` 'polygon' | 'line', `maxKm` (widest polygon),
 * `seed` (first corner, for drawing from a right-click), `measure` (show distances).
 */
export function drawGeometry({ kind = 'polygon', title, maxKm = Infinity, seed = null, measure = false }) {
  if (active) active.cancel();
  return new Promise((resolve) => {
    const pts = seed ? [seed] : [];
    let hover = null;
    const canvas = map.getCanvas();
    const help = kind === 'polygon' ? 'CLICK TO ADD CORNERS · DOUBLE-CLICK OR ENTER TO FINISH · BACKSPACE UNDO · ESC CANCEL'
      : 'CLICK TO ADD POINTS · DOUBLE-CLICK OR ENTER TO FINISH · BACKSPACE UNDO · ESC CANCEL';
    const bar = h('div', { id: 'drawbar', class: 'panel' },
      h('span', { class: 'db-title' }, title), h('span', { class: 'db-help' }, help), h('span', { class: 'db-size' }),
      h('button', { class: 'primary', onclick: () => finish() }, 'FINISH'), h('button', { onclick: () => cancel() }, 'CANCEL'));
    document.body.append(bar);
    const size = bar.querySelector('.db-size');
    const update = () => {
      paint(kind, pts, hover, measure);
      // the pointer resting on the last point adds no leg
      const line = hover && !(pts.length && distanceKm(pts[pts.length - 1], hover) < 0.001) ? [...pts, hover] : pts;
      if (kind === 'polygon') {
        size.textContent = line.length >= 3 ? `${ringAreaKm2(line).toFixed(ringAreaKm2(line) < 10 ? 1 : 0)} KM²  ${ringWidthKm(line).toFixed(0)} KM ACROSS` : `${pts.length} CORNER${pts.length === 1 ? '' : 'S'}`;
        size.classList.toggle('amber', line.length >= 3 && ringWidthKm(line) > maxKm);
      } else {
        size.textContent = line.length >= 2 ? `${fmtKm(lineKm(line))}  ${fmtNm(lineKm(line))}  BEARING ${fmtBearing(line[line.length - 2], line[line.length - 1])}` : 'CLICK THE FIRST POINT';
      }
    };
    const near = (e, p) => { const q = map.project(p); return Math.hypot(q.x - e.point.x, q.y - e.point.y) < 10; };
    const onClick = (e) => {
      if (kind === 'polygon' && pts.length >= 3 && near(e, pts[0])) { finish(); return; }
      if (pts.length && near(e, pts[pts.length - 1])) return;             // the second click of a double-click
      pts.push([+e.lngLat.lng.toFixed(6), +e.lngLat.lat.toFixed(6)]);
      update();
    };
    const onDbl = (e) => { e.preventDefault(); finish(); };
    const onMove = (e) => { hover = pts.length ? [e.lngLat.lng, e.lngLat.lat] : null; update(); };
    const onKey = (e) => {
      if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); cancel(); }
      else if (e.key === 'Enter') { e.preventDefault(); finish(); }
      else if (e.key === 'Backspace') { e.preventDefault(); pts.pop(); update(); }
    };
    const cleanup = () => {
      map.off('click', onClick); map.off('dblclick', onDbl); map.off('mousemove', onMove);
      document.removeEventListener('keydown', onKey, true);
      map.doubleClickZoom.enable();
      canvas.style.cursor = '';
      bar.remove();
      setData('cy-draw', []);
      S.drawing = false;
      active = null;
    };
    function finish() {
      const need = kind === 'polygon' ? 3 : 2;
      if (pts.length < need) { toast(kind === 'polygon' ? 'A POLYGON NEEDS AT LEAST THREE CORNERS' : 'A LINE NEEDS AT LEAST TWO POINTS', true); return; }
      if (kind === 'polygon' && ringWidthKm(pts) > maxKm) { toast(`TOO LARGE: AT MOST ${maxKm} KM ACROSS. BACKSPACE TO MOVE CORNERS IN.`, true, 4000); return; }
      cleanup();
      resolve(kind === 'polygon' ? [...pts, pts[0]] : [...pts]);
    }
    function cancel() { cleanup(); resolve(null); }
    active = { cancel };
    S.drawing = true;
    map.doubleClickZoom.disable();
    canvas.style.cursor = 'crosshair';
    map.on('click', onClick); map.on('dblclick', onDbl); map.on('mousemove', onMove);
    document.addEventListener('keydown', onKey, true);
    update();
  });
}

/** Waits for one click on the globe. Resolves with [lon, lat], or null if cancelled. */
export function pickPoint(title) {
  if (active) active.cancel();
  return new Promise((resolve) => {
    const canvas = map.getCanvas();
    const bar = h('div', { id: 'drawbar', class: 'panel' },
      h('span', { class: 'db-title' }, title), h('span', { class: 'db-help' }, 'CLICK THE GLOBE · ESC CANCELS'),
      h('button', { onclick: () => done(null) }, 'CANCEL'));
    document.body.append(bar);
    const onClick = (e) => done([+e.lngLat.lng.toFixed(6), +e.lngLat.lat.toFixed(6)]);
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); done(null); } };
    function done(pt) {
      map.off('click', onClick);
      document.removeEventListener('keydown', onKey, true);
      canvas.style.cursor = '';
      bar.remove();
      S.drawing = false;
      active = null;
      resolve(pt);
    }
    active = { cancel: () => done(null) };
    S.drawing = true;
    canvas.style.cursor = 'crosshair';
    map.on('click', onClick);
    document.addEventListener('keydown', onKey, true);
  });
}

/** Draw a polygon (kept for the callers that only need one). */
export function drawPolygon(title, maxKm = Infinity, seed = null) {
  return drawGeometry({ kind: 'polygon', title, maxKm, seed });
}

/** True while a shape is being drawn (other map clicks are ignored). */
export const isDrawing = () => !!active;
