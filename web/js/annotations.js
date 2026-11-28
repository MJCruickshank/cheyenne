// ANNOTATIONS: notes, lines, arrows, areas and ruler measurements drawn on the globe. They are
// kept in this browser (localStorage), drawn above everything else (so they appear on share
// cards), listed in the Layers tab, and can be exported and imported as GeoJSON.

import { emit } from './state.js';
import { map, setData } from './globe.js';
import { placePicker, closePicker } from './hud.js';
import { drawGeometry, pickPoint, lineMiddle, densify, measureLabels, ringAreaKm2, ringCentroid, lineKm, fmtKm, fmtNm, fmtBearing } from './draw.js';
import { $, h, toast, fmtPos, bearing, distanceKm } from './util.js';

export const COLOURS = [['#ffb300', 'AMBER'], ['#ff453a', 'RED'], ['#8ff5dd', 'PHOSPHOR'], ['#64d2ff', 'SKY'], ['#c6ff5c', 'LIME'], ['#e2fff7', 'WHITE']];
const KEY = 'cheyenne.annotations';
const KINDS = { note: 'NOTE', line: 'LINE', arrow: 'ARROW', area: 'OUTLINE', measure: 'MEASUREMENT' };

export const notes = { items: [], colour: COLOURS[0][0] };
let nextId = 1;

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (Array.isArray(saved.items)) notes.items = saved.items.filter((a) => a && KINDS[a.kind] && Array.isArray(a.coords));
    if (saved.colour) notes.colour = saved.colour;
  } catch { /* nothing saved, or private mode */ }
  nextId = Math.max(0, ...notes.items.map((a) => a.id || 0)) + 1;
}

function save() {
  try { localStorage.setItem(KEY, JSON.stringify({ items: notes.items, colour: notes.colour })); } catch { /* private mode */ }
}

// ---------------------------------------------------------------- map layers

function arrowHead() {
  const s = 48, cv = document.createElement('canvas');
  cv.width = cv.height = s;
  const g = cv.getContext('2d');
  g.fillStyle = '#fff';
  g.beginPath(); g.moveTo(s / 2, 4); g.lineTo(s - 8, s - 6); g.lineTo(s / 2, s - 16); g.lineTo(8, s - 6); g.closePath(); g.fill();
  return { width: s, height: s, data: g.getImageData(0, 0, s, s).data };
}

export function initAnnotations() {
  load();
  map.addImage('cy-arrowhead', arrowHead(), { sdf: true, pixelRatio: 2 });
  map.addSource('cy-annot', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  const col = ['get', 'color'];
  map.addLayer({ id: 'cy-annot-fill', type: 'fill', source: 'cy-annot', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': col, 'fill-opacity': 0.13 } });
  map.addLayer({ id: 'cy-annot-line', type: 'line', source: 'cy-annot', filter: ['all', ['!=', ['geometry-type'], 'Point'], ['!=', ['get', 'kind'], 'measure']],
    layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': col, 'line-width': 2.2 } });
  map.addLayer({ id: 'cy-annot-measure', type: 'line', source: 'cy-annot', filter: ['all', ['!=', ['geometry-type'], 'Point'], ['==', ['get', 'kind'], 'measure']],
    paint: { 'line-color': col, 'line-width': 1.8, 'line-dasharray': [4, 2] } });
  map.addLayer({ id: 'cy-annot-head', type: 'symbol', source: 'cy-annot', filter: ['==', ['get', 'role'], 'head'],
    layout: { 'icon-image': 'cy-arrowhead', 'icon-size': 0.62, 'icon-rotate': ['get', 'rot'], 'icon-rotation-alignment': 'map', 'icon-allow-overlap': true, 'icon-ignore-placement': true },
    paint: { 'icon-color': col } });
  map.addLayer({ id: 'cy-annot-vx', type: 'circle', source: 'cy-annot', filter: ['==', ['get', 'role'], 'vertex'],
    paint: { 'circle-radius': 3, 'circle-color': '#010608', 'circle-stroke-color': col, 'circle-stroke-width': 1.5 } });
  map.addLayer({ id: 'cy-annot-pt', type: 'circle', source: 'cy-annot', filter: ['==', ['get', 'role'], 'note'],
    paint: { 'circle-radius': 6, 'circle-color': col, 'circle-stroke-color': '#010608', 'circle-stroke-width': 2 } });
  map.addLayer({ id: 'cy-annot-text', type: 'symbol', source: 'cy-annot', filter: ['has', 'label'],
    layout: {
      'text-field': ['get', 'label'], 'text-font': ['Noto Sans Bold'], 'text-size': ['case', ['==', ['get', 'role'], 'note'], 13, 11.5],
      'text-anchor': ['case', ['==', ['get', 'role'], 'note'], 'left', 'center'], 'text-offset': ['case', ['==', ['get', 'role'], 'note'], ['literal', [0.9, 0]], ['literal', [0, -0.9]]],
      'text-max-width': 18, 'text-allow-overlap': true, 'text-ignore-placement': true,
    },
    paint: { 'text-color': col, 'text-halo-color': '#010608', 'text-halo-width': 2 } });
  plot();
}

function features(a) {
  const p = { id: a.id, kind: a.kind, color: a.color };
  const f = [];
  const pt = (coords, extra) => f.push({ type: 'Feature', geometry: { type: 'Point', coordinates: coords }, properties: { ...p, ...extra } });
  if (a.kind === 'note') pt(a.coords[0], { role: 'note', label: a.text || '' });
  else if (a.kind === 'area') {
    f.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [a.coords] }, properties: p });
    pt(ringCentroid(a.coords), { role: 'label', label: [a.text, fmtArea(a.coords)].filter(Boolean).join('\n') });
  } else {
    f.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: densify(a.coords) }, properties: p });
    const n = a.coords.length;
    if (a.kind === 'arrow') {
      const tip = a.coords[n - 1], prev = densify(a.coords).slice(-2)[0];
      pt(tip, { role: 'head', rot: bearing(prev, tip) });
    }
    if (a.kind === 'measure') {
      a.coords.forEach((c) => pt(c, { role: 'vertex' }));
      measureLabels(a.coords).forEach((l, i, all) => pt(l.at, { role: 'label', label: i === all.length - 1 && a.text ? `${a.text}\n${l.text}` : l.text }));
    } else if (a.text) pt(lineMiddle(a.coords), { role: 'label', label: a.text });
  }
  return f;
}

const fmtArea = (ring) => { const k = ringAreaKm2(ring); return k < 1 ? `${Math.round(k * 100)} HA` : `${k < 100 ? k.toFixed(1) : Math.round(k).toLocaleString('en')} KM²`; };

function plot() {
  setData('cy-annot', notes.items.flatMap(features));
}

function changed() {
  save();
  plot();
  emit('layers');
}

// ---------------------------------------------------------------- creating

/** Starts a tool: 'note', 'line', 'arrow', 'area' or 'measure'. `seed` is a first point (from a right-click). */
export async function startTool(kind, seed = null) {
  closePicker();
  if (kind === 'note') {
    if (seed) return editNote(null, seed);
    const pt = await pickPoint('NOTE');
    return pt && editNote(null, pt);
  }
  const titles = { line: 'LINE', arrow: 'ARROW (POINTS AT THE LAST POINT)', area: 'OUTLINE', measure: 'RULER' };
  const coords = await drawGeometry({ kind: kind === 'area' ? 'polygon' : 'line', title: titles[kind], seed, measure: kind === 'measure' });
  if (!coords) return;
  const a = { id: nextId++, kind, coords, color: notes.colour, text: '', created: Date.now() };
  notes.items.push(a);
  changed();
  if (kind === 'measure') toast(`MEASURED ${fmtKm(lineKm(coords))} (${fmtNm(lineKm(coords))}). CLICK IT TO LABEL OR DELETE IT.`, false, 5000);
  else {
    const q = map.project(kind === 'area' ? ringCentroid(coords) : coords[coords.length - 1]);
    const r = map.getCanvas().getBoundingClientRect();
    openAnnotation(a.id, r.left + q.x, r.top + q.y, true);
  }
}

function editNote(existing, pt) {
  const a = existing || { id: nextId++, kind: 'note', coords: [pt], color: notes.colour, text: '', created: Date.now() };
  if (!existing) { notes.items.push(a); changed(); }
  const q = map.project(a.coords[0]), r = map.getCanvas().getBoundingClientRect();
  openAnnotation(a.id, r.left + q.x, r.top + q.y, true);
}

// ---------------------------------------------------------------- editing

export function annotationAt(point) {
  const pad = 6;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]],
    { layers: ['cy-annot-pt', 'cy-annot-text', 'cy-annot-head', 'cy-annot-line', 'cy-annot-measure', 'cy-annot-vx', 'cy-annot-fill'] });
  return hit.length ? notes.items.find((a) => a.id === hit[0].properties.id) || null : null;
}

export function describeAnnotation(a) {
  const what = KINDS[a.kind];
  if (a.kind === 'measure') return { title: `${what}  ${fmtKm(lineKm(a.coords))}`, sub: `${fmtNm(lineKm(a.coords))}  ${a.coords.length - 1} LEG${a.coords.length > 2 ? 'S' : ''}  CLICK TO EDIT` };
  return { title: `${what}${a.text ? `  ${a.text.slice(0, 40)}` : ''}`, sub: a.kind === 'area' ? `${fmtArea(a.coords)}  CLICK TO EDIT` : 'CLICK TO EDIT' };
}

export function removeAnnotation(id) {
  notes.items = notes.items.filter((a) => a.id !== id);
  changed();
}

export function clearAnnotations() {
  notes.items = [];
  changed();
}

let pickerWatch = null;

/** The editor card for one annotation: its text, colour and details. */
export function openAnnotation(id, x, y, focusText = false) {
  const a = notes.items.find((n) => n.id === id);
  if (!a) return;
  const input = h('textarea', { rows: a.kind === 'note' ? 3 : 2, maxlength: 200, placeholder: a.kind === 'note' ? 'NOTE TEXT' : 'LABEL (OPTIONAL)', 'aria-label': 'Annotation text',
    oninput: (e) => { a.text = e.target.value.toUpperCase(); changed(); } }, a.text || '');
  input.value = a.text || '';
  const swatch = (c, name) => h('button', { class: 'sw' + (a.color === c ? ' on' : ''), style: { '--c': c }, title: name, 'aria-label': name,
    onclick: (e) => { a.color = c; notes.colour = c; changed(); for (const b of e.currentTarget.parentNode.children) b.classList.toggle('on', b === e.currentTarget); } });
  let facts = [];
  if (a.kind === 'measure' || a.kind === 'line' || a.kind === 'arrow') {
    facts = [['LENGTH', `${fmtKm(lineKm(a.coords))}  ${fmtNm(lineKm(a.coords))}`]];
    a.coords.slice(1).forEach((c, i) => facts.push([`LEG ${i + 1}`, `${fmtKm(distanceKm(a.coords[i], c))}  BEARING ${fmtBearing(a.coords[i], c)}`]));
    facts = facts.slice(0, 9);
  } else if (a.kind === 'area') facts = [['AREA', fmtArea(a.coords)], ['CENTRE', fmtPos(ringCentroid(a.coords), 4)]];
  else facts = [['POSITION', fmtPos(a.coords[0], 4)]];
  const el = $('#picker');
  const close = () => { closePicker(); if (a.kind === 'note' && !(a.text || '').trim()) removeAnnotation(a.id); };
  if (pickerWatch) pickerWatch.disconnect();
  pickerWatch = new MutationObserver(() => { if (el.hidden) { pickerWatch.disconnect(); pickerWatch = null; if (a.kind === 'note' && !(a.text || '').trim() && notes.items.includes(a)) removeAnnotation(a.id); } });
  pickerWatch.observe(el, { attributes: true, attributeFilter: ['hidden'] });
  el.classList.add('wide');
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('span', { style: { color: a.color } }, KINDS[a.kind]), h('button', { class: 'x', onclick: close }, 'X')),
    h('div', { class: 'panel-body annot-edit' },
      input,
      h('div', { class: 'annot-sw' }, COLOURS.map(([c, n]) => swatch(c, n))),
      h('dl', { class: 'facts' }, facts.map(([k, v]) => [h('dt', null, k), h('dd', null, v)]))),
    h('div', { class: 'btnrow' },
      h('button', { class: 'primary', onclick: close }, 'DONE'),
      h('button', { onclick: () => { navigator.clipboard.writeText(JSON.stringify(toFeature(a))).then(() => toast('COPIED AS GEOJSON')); } }, 'COPY'),
      h('button', { onclick: () => { removeAnnotation(a.id); closePicker(); } }, 'DELETE')));
  placePicker(x, y);
  if (focusText) setTimeout(() => input.focus(), 30);
}

// ---------------------------------------------------------------- export and import

function toFeature(a) {
  const geometry = a.kind === 'note' ? { type: 'Point', coordinates: a.coords[0] }
    : a.kind === 'area' ? { type: 'Polygon', coordinates: [a.coords] } : { type: 'LineString', coordinates: a.coords };
  const props = { kind: a.kind, text: a.text || '', color: a.color, created: new Date(a.created || Date.now()).toISOString() };
  if (a.kind === 'measure' || a.kind === 'line' || a.kind === 'arrow') props.length_km = +lineKm(a.coords).toFixed(3);
  if (a.kind === 'area') props.area_km2 = +ringAreaKm2(a.coords).toFixed(4);
  return { type: 'Feature', geometry, properties: props };
}

export function exportAnnotations() {
  const fc = { type: 'FeatureCollection', features: notes.items.map(toFeature) };
  const a = h('a', { href: URL.createObjectURL(new Blob([JSON.stringify(fc, null, 1)], { type: 'application/geo+json' })), download: `cheyenne_annotations_${new Date().toISOString().slice(0, 10)}.geojson` });
  document.body.append(a); a.click(); a.remove();
}

export function importAnnotations() {
  const input = h('input', { type: 'file', accept: '.geojson,.json,application/geo+json,application/json', onchange: async () => {
    try {
      const fc = JSON.parse(await input.files[0].text());
      let n = 0;
      for (const f of fc.features || []) {
        const g = f.geometry || {}, p = f.properties || {};
        const color = /^#[0-9a-f]{6}$/i.test(p.color || '') ? p.color : notes.colour;
        const text = String(p.text || p.name || p.title || '').slice(0, 200);
        let item = null;
        if (g.type === 'Point') item = { kind: 'note', coords: [g.coordinates.slice(0, 2)] };
        else if (g.type === 'LineString') item = { kind: KINDS[p.kind] && p.kind !== 'note' && p.kind !== 'area' ? p.kind : 'line', coords: g.coordinates.map((c) => c.slice(0, 2)) };
        else if (g.type === 'Polygon') item = { kind: 'area', coords: g.coordinates[0].map((c) => c.slice(0, 2)) };
        if (item && item.coords.every((c) => c.length === 2 && c.every(Number.isFinite))) { notes.items.push({ ...item, id: nextId++, color, text, created: Date.now() }); n++; }
      }
      changed();
      toast(n ? `IMPORTED ${n} ANNOTATION${n > 1 ? 'S' : ''}` : 'NOTHING TO IMPORT: POINTS, LINES AND POLYGONS ONLY', !n);
    } catch (e) { toast(`IMPORT FAILED: ${e.message}`.toUpperCase(), true, 5000); }
  } });
  input.click();
}

export function annotationLabel(a) {
  if (a.kind === 'measure') return `${fmtKm(lineKm(a.coords))}${a.text ? `  ${a.text}` : ''}`;
  if (a.kind === 'area') return `${a.text || 'OUTLINE'}  ${fmtArea(a.coords)}`;
  if (a.kind === 'note') return a.text || '(EMPTY NOTE)';
  return `${a.text || KINDS[a.kind]}  ${fmtKm(lineKm(a.coords))}`;
}

export { KINDS };
