// LAYERS: the third tab of the left panel. Lists everything drawn on the map, each with a way
// to remove it (or all of them at once), holds the map tools (focus, ruler, annotations), and
// owns the right-click menu on the globe.

import { S, on, emit } from './state.js';
import { every } from './schedule.js';
import { map } from './globe.js';
import { presetsFor } from './viz.js';
import { setActive, setTarget, setTargetArea, unrenderScene, mosaicInfo, clearMosaic, revealSection, render as renderMission } from './mission.js';
import { firms, setFirms } from './firms.js';
import { ais, setAis } from './ais.js';
import { adsb, setAdsb } from './adsb.js';
import { quakes, setQuakes, quakeSummary } from './quakes.js';
import { cams, setCams, camSummary } from './ground.js';
import { METEO } from './meteo.js';
import { openWeather } from './weather.js';
import { intelLayerInfo, setIntelMarkers, showTab } from './intel.js';
import { det, clearDetections, CLS } from './ships.js';
import { burn, clearBurns } from './burns.js';
import { ccdSummary, clearCcd } from './ccd.js';
import { lights, ndvi, trendInfo, clearLights, clearNdvi } from './trends.js';
import { notes, COLOURS, startTool, openAnnotation, removeAnnotation, clearAnnotations, exportAnnotations, importAnnotations, annotationLabel, KINDS } from './annotations.js';
import { drawPolygon, pickPoint, ringAreaKm2, ringBox } from './draw.js';
import { $, h, toast, fmtPos, stamp, pointInGeom } from './util.js';

const BASEMAP = { vector: 'VECTOR BOARD', imagery: 'SATELLITE MOSAIC (ESRI)', meteo: 'METEO' };

// ---------------------------------------------------------------- tools

async function focusArea(seed = null) {
  const ring = await drawPolygon('FOCUS AREA', 2000, seed);
  if (ring) { setTargetArea(ring); toast(`FOCUS AREA SET: ${Math.round(ringAreaKm2(ring)).toLocaleString('en')} KM²`); }
}

/** Opens a graph-over-time section for a place: the focus area when the place is inside it, else a new focus point. */
function trendHere(pt, cid, sect) {
  if (!(S.targetArea && pointInGeom(pt, { type: 'Polygon', coordinates: [S.targetArea] }))) setTarget(pt);
  revealSection(cid, sect);
}

function focusPoint(pt) {
  setTarget(pt);
  toast(`FOCUS SET ${fmtPos(pt, 3)}`);
}

async function pickFocusPoint() {
  const pt = await pickPoint('FOCUS POINT');
  if (pt) focusPoint(pt);
}

const TOOLS = [
  ['FOCUS POINT', 'Click the globe to set the focus point', () => pickFocusPoint()],
  ['FOCUS AREA', 'Draw a polygon to search and analyse', () => focusArea()],
  ['RULER', 'Measure a distance along one or more legs', () => startTool('measure')],
  ['NOTE', 'Pin a text note to the globe', () => startTool('note')],
  ['LINE', 'Draw a line', () => startTool('line')],
  ['ARROW', 'Draw an arrow (it points at the last point)', () => startTool('arrow')],
  ['OUTLINE', 'Outline an area', () => startTool('area')],
];

// ---------------------------------------------------------------- what is on the map

function sceneLabel(r) {
  const preset = presetsFor(r.rec.collection, r.rec.props).find((p) => p.id === r.vizId);
  const c = S.cons.get(r.rec.cid);
  return [`${c ? c.name : ''} ${r.rec.platform || ''}`.trim(), `${preset ? preset.label : ''}  ${stamp(r.rec.time)}`];
}

/** Rows for every layer on the map: { group, label, detail, color, go, clear, toggle } */
function rows() {
  const out = [];
  const add = (group, label, detail, opts = {}) => out.push({ group, label, detail, ...opts });
  if (S.target) {
    if (S.targetArea) add('FOCUS', 'FOCUS AREA', `${Math.round(ringAreaKm2(S.targetArea)).toLocaleString('en')} KM² AROUND ${fmtPos(S.target, 3)}`,
      { color: '#ffb300', go: () => map.fitBounds([[ringBox(S.targetArea)[0], ringBox(S.targetArea)[1]], [ringBox(S.targetArea)[2], ringBox(S.targetArea)[3]]], { padding: 60, maxZoom: 12, duration: 1200 }), clear: () => setTarget(null) });
    else add('FOCUS', 'FOCUS POINT', fmtPos(S.target, 4), { color: '#ffb300', go: () => map.flyTo({ center: S.target, zoom: Math.max(map.getZoom(), 9), duration: 1200 }), clear: () => setTarget(null) });
  }
  if (S.active) {
    const c = S.cons.get(S.active);
    const n = S.results.length;
    add('SCAN', `${c.name} FOOTPRINTS`, n ? `${n} SCENE${n === 1 ? '' : 'S'} AND PASSES FROM THE LAST SCAN` : 'SCANNING OR NO RESULTS', { color: c.color, clear: () => setActive(null) });
  }
  for (const [id, r] of S.rendered) {
    const [a, b] = sceneLabel(r);
    add('IMAGERY', a, b, { color: (S.cons.get(r.rec.cid) || {}).color, go: () => map.fitBounds([[r.rec.bbox[0], r.rec.bbox[1]], [r.rec.bbox[2], r.rec.bbox[3]]], { padding: 60, maxZoom: 13, duration: 1200 }), clear: () => unrenderScene(id) });
  }
  const mosaic = mosaicInfo();
  if (mosaic) add('IMAGERY', `DAILY MOSAIC ${mosaic.label}`, mosaic.date, { color: '#b79bff', clear: clearMosaic });
  if (burn.res) {
    const r = burn.res;
    add('ANALYSIS', 'BURN SCARS', `${r.totalKm2.toFixed(r.totalKm2 < 10 ? 2 : 1)} KM² ${r.steps[0].day} TO ${r.steps[r.steps.length - 1].day}`,
      { color: '#ff7a1a', go: () => map.fitBounds([[r.box[0], r.box[1]], [r.box[2], r.box[3]]], { padding: 60, duration: 1200 }), clear: () => { clearBurns(); burn.poly = null; if (burn.half === 'poly') burn.half = 10; } });
  } else if (burn.poly) add('ANALYSIS', 'BURN MAPPING AREA (DRAWN)', `${Math.round(ringAreaKm2(burn.poly))} KM²`, { color: '#ff7a1a', clear: () => { burn.poly = null; if (burn.half === 'poly') burn.half = 10; clearBurns(); } });
  for (const [st, label, color, wipe, cid, sect] of [[lights, 'NIGHT LIGHTS GRAPH', '#ffe08a', clearLights, 'viirs', 'sect-lights'], [ndvi, 'NDVI GRAPH', '#7ddc6e', clearNdvi, 'modis', 'sect-ndvi']]) {
    const t = trendInfo(st);
    if (t) add('ANALYSIS', label, t.detail, { color, go: () => { map.fitBounds([[t.box[0], t.box[1]], [t.box[2], t.box[3]]], { padding: 80, maxZoom: 11, duration: 1200 }); revealSection(cid, sect); }, clear: () => { wipe(); renderMission(); } });
  }
  const cc = ccdSummary(null);
  if (cc) add('ANALYSIS', 'NISAR COHERENT CHANGE', cc.ref ? `${cc.changeKm2.toFixed(2)} KM² LOST ${cc.before} TO ${cc.after}` : `MEAN COHERENCE ${cc.meanEvt.toFixed(2)} ${cc.before} TO ${cc.after}`,
    { color: '#ff9ec4', go: () => map.fitBounds([[cc.box[0], cc.box[1]], [cc.box[2], cc.box[3]]], { padding: 60, duration: 1200 }), clear: clearCcd });
  if (det.res) {
    const r = det.res, dark = r.targets.filter((t) => t.cls === 'dark').length;
    add('ANALYSIS', 'SHIP DETECTION', `${r.targets.length} IN ${r.rec.platform} ${stamp(r.t)}${r.aisOk ? `, ${dark} DARK` : ''}`,
      { color: dark ? CLS.dark.color : CLS.match.color, go: () => map.fitBounds([[r.box[0], r.box[1]], [r.box[2], r.box[3]]], { padding: 60, duration: 1200 }), clear: () => { clearDetections(); det.poly = null; if (det.half === 'poly') det.half = 10; } });
  } else if (det.poly) add('ANALYSIS', 'SHIP DETECTION AREA (DRAWN)', `${Math.round(ringAreaKm2(det.poly))} KM²`, { color: '#ffb300', clear: () => { det.poly = null; if (det.half === 'poly') det.half = 10; clearDetections(); } });
  if (firms.on) add('OVERLAYS', `FIRMS FIRES, LAST ${firms.win.toUpperCase()}`, firms.meta ? `${firms.meta.count.toLocaleString('en')} DETECTIONS LOADED` : 'LOADING…', { color: '#ff5a2b', clear: () => setFirms({ on: false }) });
  if (quakes.on) {
    const qs = quakeSummary();
    add('OVERLAYS', `EARTHQUAKES, PAST ${quakes.win.toUpperCase()}`, qs.count ? `${qs.count.toLocaleString('en')} EVENTS, LARGEST M${qs.largest.m.toFixed(1)}` : 'LOADING…', { color: '#ff9f43', clear: () => setQuakes({ on: false }) });
  }
  if (cams.on) {
    const cs = camSummary();
    add('OVERLAYS', `LIVE CAMERAS${cams.show === 'all' ? '' : cams.show === 'live' ? ', LIVE VIDEO ONLY' : ', VIDEO ONLY'}`, cams.data ? `${cs.shown.toLocaleString('en')} FROM ${cs.sources.join(', ') || 'NO SOURCE'}` : 'LOADING…', { color: '#5ad1ff', clear: () => setCams({ on: false }) });
  }
  if (adsb.on) add('OVERLAYS', `AIRCRAFT (ADS-B)${adsb.trails ? ' AND TRAILS' : ''}`, adsb.meta && adsb.meta.inView !== undefined ? `${adsb.meta.inView.toLocaleString('en')} IN VIEW${adsb.meta.mil ? `, ${adsb.meta.mil} MILITARY` : ''}` : 'CONNECTING…', { color: '#7d8cff', clear: () => setAdsb({ on: false }) });
  if (ais.on) add('OVERLAYS', `AIS SHIPS${ais.cov ? ' AND COVERAGE' : ''}`, ais.meta && ais.meta.inView !== null && ais.meta.inView !== undefined ? `${ais.meta.inView.toLocaleString('en')} IN VIEW` : 'CONNECTING…', { color: '#5ac8fa', clear: () => setAis({ on: false }) });
  const il = intelLayerInfo();
  if (il.on) add('OVERLAYS', 'INTEL REPORTS', il.hidden ? 'HIDDEN (THE MONITOR KEEPS RUNNING)' : `${il.places} PLACE${il.places === 1 ? '' : 'S'}, ${il.posts} POSTS / 24 H`,
    { color: '#ff453a', toggle: { on: !il.hidden, flip: () => setIntelMarkers(il.hidden) }, clear: il.hidden ? null : () => setIntelMarkers(false) });
  const fleets = [...S.visible].filter((id) => id !== S.active);
  if (fleets.length) add('OVERLAYS', 'SATELLITE TRACKS AND SWATHS', `${fleets.length} FLEET${fleets.length === 1 ? '' : 'S'}${S.active ? ' PLUS THE SELECTED ONE' : ''}`,
    { color: '#8ff5dd', clear: () => { S.visible.clear(); if (S.active) S.visible.add(S.active); emit('visible'); emit('layers'); } });
  for (const a of notes.items) {
    add('ANNOTATIONS', annotationLabel(a), KINDS[a.kind], { color: a.color, go: () => {
      const b = ringBox(a.coords);
      if (a.kind === 'note') map.flyTo({ center: a.coords[0], zoom: Math.max(map.getZoom(), 8), duration: 1000 });
      else map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 80, maxZoom: 13, duration: 1000 });
      map.once('moveend', () => { const c = a.kind === 'note' ? a.coords[0] : [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; const p = map.project(c), r = map.getCanvas().getBoundingClientRect(); openAnnotation(a.id, r.left + p.x, r.top + p.y); });
    }, clear: () => removeAnnotation(a.id) });
  }
  return out;
}

function clearAll() {
  const list = rows().filter((r) => r.group !== 'ANNOTATIONS' && r.clear);
  if (!list.length) { toast('NOTHING TO CLEAR'); return; }
  if (!confirm(`Clear ${list.length} layer${list.length === 1 ? '' : 's'} from the map?\n\n${list.map((r) => `• ${r.label}`).join('\n')}\n\nAnnotations are kept (they have their own CLEAR).`)) return;
  for (const r of list) { try { r.clear(); } catch (e) { console.warn('clear', r.label, e); } }
  toast('MAP CLEARED');
  render();
}

// ---------------------------------------------------------------- tab

function render() {
  const pane = $('#pane-layers');
  if (!pane) return;
  const list = rows();
  const count = list.length;
  $('#layers-count').textContent = count ? String(count) : '';
  if (pane.hidden) return;
  const groups = [...new Set(list.map((r) => r.group))];
  const row = (r) => h('div', { class: 'ly-row' + (r.toggle && !r.toggle.on ? ' off' : ''), style: { '--c': r.color || '#8ff5dd' } },
    r.toggle ? h('button', { class: 'lampbtn' + (r.toggle.on ? ' lit' : ''), title: r.toggle.on ? 'Hide' : 'Show', 'aria-pressed': String(r.toggle.on), onclick: r.toggle.flip }) : h('i', { class: 'ly-dot' }),
    h('div', { class: 'ly-text', title: r.go ? 'Go to it' : '', onclick: r.go || null, style: { cursor: r.go ? 'pointer' : 'default' } },
      h('span', { class: 'ly-name' }, r.label), h('span', { class: 'ly-detail' }, r.detail)),
    r.clear ? h('button', { class: 'x', title: 'Remove from the map', onclick: () => { r.clear(); render(); } }, 'X') : h('span'));
  const swatches = h('div', { class: 'annot-sw' }, COLOURS.map(([c, n]) => h('button', { class: 'sw' + (notes.colour === c ? ' on' : ''), style: { '--c': c }, title: `New annotations in ${n.toLowerCase()}`, 'aria-label': n,
    onclick: () => { notes.colour = c; try { localStorage.setItem('cheyenne.annotations', JSON.stringify({ items: notes.items, colour: c })); } catch { /* private mode */ } render(); } })));
  $('#layers-body').replaceChildren(
    h('div', { class: 'sect ly-tools' },
      h('h3', null, 'MAP TOOLS', h('span', null, 'OR RIGHT-CLICK THE GLOBE')),
      h('div', { class: 'ly-toolgrid' }, TOOLS.map(([label, title, fn]) => h('button', { title, onclick: fn }, label))),
      h('div', { class: 'ly-colour' }, h('span', { class: 'k' }, 'COLOUR'), swatches)),
    h('div', { class: 'sect' },
      h('h3', null, 'ON THE MAP', h('span', null, `${count} LAYER${count === 1 ? '' : 'S'}`)),
      h('div', { class: 'ly-row info' },
        h('i', { class: 'ly-dot' }),
        h('div', { class: 'ly-text' }, h('span', { class: 'ly-name' }, 'BASEMAP'), h('span', { class: 'ly-detail' }, `${S.basemap === 'meteo' ? `METEO: ${METEO[S.meteo].label}` : BASEMAP[S.basemap] || S.basemap}; GRID, NIGHT AND CRT ARE UNDER OPTIONS`)), h('span')),
      groups.length ? groups.map((g) => [
        h('div', { class: 'ly-group' }, h('span', null, g),
          g === 'ANNOTATIONS' ? h('span', { class: 'ly-actions' },
            h('a', { href: '#', onclick: (e) => { e.preventDefault(); exportAnnotations(); } }, 'EXPORT'),
            h('a', { href: '#', onclick: (e) => { e.preventDefault(); if (confirm(`Delete all ${notes.items.length} annotations and measurements?`)) clearAnnotations(); } }, 'CLEAR')) : null),
        list.filter((r) => r.group === g).map(row)])
        : h('div', { class: 'note' }, 'NOTHING BUT THE BASEMAP.'),
      h('div', { class: 'btnrow' },
        h('button', { class: 'wide', disabled: !list.some((r) => r.group !== 'ANNOTATIONS' && r.clear), onclick: clearAll }, 'CLEAR ALL LAYERS'),
        h('button', { title: 'Add annotations from a GeoJSON file', onclick: importAnnotations }, 'IMPORT')),
      h('div', { class: 'note', style: { padding: '6px 0 0' } }, 'CLICK A NAME TO GO TO IT. ANNOTATIONS ARE KEPT IN THIS BROWSER AND APPEAR ON SHARE CARDS. AIS RECORDING AREAS ARE MANAGED IN THE AIS PANEL.')),
  );
}

// ---------------------------------------------------------------- right-click menu

let menu = null, downAt = null, touchOpenAt = 0;

function closeMenu() {
  if (menu) { menu.remove(); menu = null; }
}

function openMenu(e) {
  closeMenu();
  const pt = [+e.lngLat.lng.toFixed(6), +e.lngLat.lat.toFixed(6)];
  const { clientX: x0, clientY: y0 } = e.originalEvent;
  const touch = !(e.originalEvent instanceof MouseEvent);
  touchOpenAt = touch ? Date.now() : 0;
  // A finger lifting after press and hold can land as a click on an item under it: ignore that one.
  const item = (label, fn, cls = '') => h('button', { class: cls, onclick: () => { if (Date.now() - touchOpenAt < 700) return; closeMenu(); fn(); } }, label);
  menu = h('div', { id: 'ctxmenu', class: 'panel', role: 'menu' },
    h('div', { class: 'cm-head' }, fmtPos(pt, 4)),
    h('div', { class: 'cm-group' }, 'FOCUS'),
    item('SET FOCUS POINT HERE', () => focusPoint(pt), 'primary'),
    item('DRAW FOCUS AREA FROM HERE', () => focusArea(pt), 'primary'),
    S.target ? item('CLEAR THE FOCUS', () => setTarget(null)) : null,
    h('div', { class: 'cm-group' }, 'WEATHER'),
    item('WEATHER HERE: NOW AND FORECAST', () => openWeather(pt, x0, y0, 'now')),
    item('WEATHER HISTORY HERE', () => openWeather(pt, x0, y0, 'history')),
    h('div', { class: 'cm-group' }, 'CHANGE OVER TIME'),
    item('NIGHT LIGHTS GRAPH HERE', () => trendHere(pt, 'viirs', 'sect-lights')),
    item('VEGETATION (NDVI) GRAPH HERE', () => trendHere(pt, 'modis', 'sect-ndvi')),
    h('div', { class: 'cm-group' }, 'MEASURE AND ANNOTATE'),
    item('MEASURE FROM HERE', () => startTool('measure', pt)),
    item('NOTE HERE', () => startTool('note', pt)),
    item('LINE FROM HERE', () => startTool('line', pt)),
    item('ARROW FROM HERE', () => startTool('arrow', pt)),
    item('OUTLINE FROM HERE', () => startTool('area', pt)),
    h('hr'),
    item('COPY COORDINATES', () => navigator.clipboard.writeText(`${pt[1].toFixed(6)}, ${pt[0].toFixed(6)}`).then(() => toast('COORDINATES COPIED (LAT, LON)'))),
    item('ZOOM IN HERE', () => map.flyTo({ center: pt, zoom: Math.min(17, map.getZoom() + 2), duration: 800 })));
  document.body.append(menu);
  const { clientX: x, clientY: y } = e.originalEvent;
  const w = menu.offsetWidth, ht = menu.offsetHeight;
  menu.style.left = `${Math.min(window.innerWidth - w - 8, x + 2)}px`;
  menu.style.top = `${Math.min(window.innerHeight - ht - 8, y + 2)}px`;
  if (!touch) menu.querySelector('button').focus();
}

export function initLayers() {
  $('#tab-layers').addEventListener('click', () => { showTab('layers'); render(); });
  for (const ev of ['aoi', 'active', 'results', 'rendered', 'firms', 'ais', 'adsb', 'quakes', 'cams', 'intel', 'visible', 'layers', 'basemap']) on(ev, render);
  every(10000, render, { when: () => !$('#pane-layers').hidden });
  // Right-click (or ctrl-click) opens the menu; a right-drag rotates the globe instead.
  map.on('mousedown', (e) => { if (e.originalEvent.button === 2) downAt = [e.point.x, e.point.y]; });
  // On a touch screen, press and hold opens the same menu.
  let hold = null, heldAt = 0;
  const cancelHold = () => { if (hold) { clearTimeout(hold.timer); hold = null; } };
  map.on('touchstart', (e) => {
    cancelHold();
    const touches = e.originalEvent.touches;
    if (S.drawing || touches.length !== 1) return;
    const { clientX: x, clientY: y } = touches[0];
    hold = { x, y, timer: setTimeout(() => {
      hold = null;
      heldAt = Date.now();
      openMenu({ lngLat: e.lngLat, originalEvent: { clientX: x, clientY: y } });
    }, 550) };
  });
  map.on('touchmove', (e) => {
    const t = e.originalEvent.touches[0];
    if (hold && (!t || e.originalEvent.touches.length > 1 || Math.hypot(t.clientX - hold.x, t.clientY - hold.y) > 10)) cancelHold();
  });
  map.on('touchend', cancelHold);
  map.on('touchcancel', cancelHold);
  map.on('contextmenu', (e) => {
    if (S.drawing || Date.now() - heldAt < 1500) return;          // a long press already opened it
    if (downAt && Math.hypot(e.point.x - downAt[0], e.point.y - downAt[1]) > 5) { downAt = null; return; }
    downAt = null;
    e.originalEvent.preventDefault();
    openMenu(e);
  });
  map.on('movestart', () => { if (Date.now() - heldAt > 800) closeMenu(); });
  // After a press and hold, the browser may send a stand-in mouse press when the finger lifts: ignore it.
  document.addEventListener('mousedown', (e) => { if (menu && !menu.contains(e.target) && Date.now() - heldAt > 1500) closeMenu(); });
  document.addEventListener('touchstart', (e) => { if (menu && !menu.contains(e.target)) closeMenu(); }, { passive: true });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMenu(); });
  const ruler = $('#btn-ruler');
  if (ruler) ruler.addEventListener('click', () => startTool('measure'));
  render();
}
