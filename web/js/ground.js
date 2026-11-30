// GROUND: open traffic and road-weather cameras on the globe. The local server gathers the lists
// that operators publish (see ground.py); clicking a camera plays it in a floating viewer, or in
// a page of its own (cam.html). Video and images load straight from each operator.

import { emit, on, clock } from './state.js';
import { map, setData } from './globe.js';
import { ANCHOR_OVERLAY, INK } from './basemap.js';
import { setLamp } from './hud.js';
import { mountPlayer, getCam, kindOf, KIND_LABEL, KIND_COLOUR } from './camplayer.js';
import { $, h, getJSON, fmtPos, clamp } from './util.js';

const SHOW = [['all', 'ALL', 'Every camera, including stills'], ['video', 'VIDEO', 'Live streams and short clips'], ['live', 'LIVE', 'Live video streams only']];
const EMPTY = { type: 'FeatureCollection', features: [] };

export const cams = { on: false, show: 'all', off: new Set(), busy: false, error: null, data: null, shown: 0 };

let viewer = null;            // { id, player, el }
let drawn = [];               // the features on the map now
let request = 0;

// ---------------------------------------------------------------- data

async function load() {
  if (cams.data || cams.busy) return;
  const mine = ++request;
  cams.busy = true; cams.error = null;
  setLamp('cams', 'busy', 'loading the camera list');
  render();
  try {
    const d = await getJSON('/api/cams');
    if (mine !== request) return;
    cams.data = d;
    const bad = d.sources.filter((s) => s.error);
    setLamp('cams', bad.length ? 'warn' : 'ok', bad.length ? `${bad.map((s) => s.name).join(', ')} did not answer` : `${d.cams.length} cameras`);
  } catch (e) {
    if (mine !== request) return;
    cams.error = e.message;
    setLamp('cams', 'down', e.message);
  } finally {
    if (mine === request) { cams.busy = false; draw(); render(); emit('cams'); }
  }
}

function passes(c) {
  const k = c[4];
  if (cams.show === 'live' && k !== 0) return false;
  if (cams.show === 'video' && k === 2) return false;
  return true;
}

function draw() {
  if (!cams.on || !cams.data) { drawn = []; setData('cy-cams', []); cams.shown = 0; return; }
  const src = new Map(cams.data.sources.map((s) => [s.id, s]));
  const off = new Set([...cams.off].filter((k) => src.has(k)));
  const feats = [];
  for (const c of cams.data.cams) {
    const s = sourceOf(c[0]);
    if (off.has(s) || !passes(c)) continue;
    feats.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [c[1], c[2]] }, properties: { id: c[0], nm: c[3], k: c[4] } });
  }
  cams.shown = feats.length;
  drawn = feats;
  setData('cy-cams', feats);
}

const PREFIX = { ct: 'caltrans', tfl: 'tfl', fi: 'fintraffic', sg: 'lta', hk: 'hktd' };
const sourceOf = (id) => PREFIX[id.slice(0, id.indexOf('-')).replace(/\d+$/, '')] || '';
const sourceName = (id) => (cams.data && (cams.data.sources.find((s) => s.id === sourceOf(id)) || {}).name) || '';

// ---------------------------------------------------------------- map layers

function addLayers() {
  map.addSource('cy-cams', { type: 'geojson', data: EMPTY, cluster: true, clusterRadius: 38, clusterMaxZoom: 9,
    clusterProperties: { live: ['+', ['case', ['==', ['get', 'k'], 0], 1, 0]] } });
  map.addSource('cy-cams-sel', { type: 'geojson', data: EMPTY });
  const vis = { visibility: 'none' };
  map.addLayer({ id: 'cy-cams-cluster', type: 'circle', source: 'cy-cams', filter: ['has', 'point_count'], layout: vis, paint: {
    'circle-radius': ['step', ['get', 'point_count'], 9, 25, 12, 100, 15, 500, 19],
    'circle-color': 'rgba(2, 20, 28, 0.82)',
    'circle-stroke-color': ['case', ['>', ['get', 'live'], 0], KIND_COLOUR[0], KIND_COLOUR[2]],
    'circle-stroke-width': 1.2,
  } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-cams-count', type: 'symbol', source: 'cy-cams', filter: ['has', 'point_count'], layout: {
    ...vis, 'text-field': ['get', 'point_count_abbreviated'], 'text-font': ['Noto Sans Regular'], 'text-size': 9.5, 'text-allow-overlap': true,
  }, paint: { 'text-color': INK.white } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-cams', type: 'circle', source: 'cy-cams', filter: ['!', ['has', 'point_count']], layout: vis, paint: {
    'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, ['match', ['get', 'k'], 2, 2.6, 3.4], 12, ['match', ['get', 'k'], 2, 4.5, 5.6]],
    'circle-color': ['match', ['get', 'k'], 0, KIND_COLOUR[0], 1, KIND_COLOUR[1], KIND_COLOUR[2]],
    'circle-stroke-color': 'rgba(1, 6, 8, 0.9)', 'circle-stroke-width': 1,
  } }, ANCHOR_OVERLAY);
  map.addLayer({ id: 'cy-cams-sel', type: 'circle', source: 'cy-cams-sel', layout: vis, paint: {
    'circle-radius': 10, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ffb300', 'circle-stroke-width': 1.6,
  } }, ANCHOR_OVERLAY);
}

const LAYERS = ['cy-cams-cluster', 'cy-cams-count', 'cy-cams', 'cy-cams-sel'];
function setVisible(v) {
  for (const id of LAYERS) map.setLayoutProperty(id, 'visibility', v ? 'visible' : 'none');
}

export function setCams(patch) {
  Object.assign(cams, patch);
  setVisible(cams.on);
  if (cams.on) {
    if (!cams.data) load();
    else draw();
  } else {
    draw();
    setLamp('cams', '');
  }
  render();
  emit('cams');
}

// ---------------------------------------------------------------- globe interaction

export function camAt(point) {
  if (!cams.on || !cams.data) return null;
  const pad = 5;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]], { layers: ['cy-cams', 'cy-cams-cluster'] });
  return hit.find((f) => !f.properties.cluster) || hit[0] || null;
}

export function describeCam(f) {
  const p = f.properties;
  if (p.cluster) return { title: `${p.point_count.toLocaleString('en')} CAMERAS`, sub: `${p.live ? `${p.live.toLocaleString('en')} WITH LIVE VIDEO. ` : ''}CLICK TO ZOOM IN` };
  return { title: p.nm, sub: `${sourceName(p.id)}  ${KIND_LABEL[p.k]}  CLICK TO WATCH` };
}

export async function clickCam(f, x, y) {
  const p = f.properties;
  if (p.cluster) {
    try {
      const z = await map.getSource('cy-cams').getClusterExpansionZoom(p.cluster_id);
      map.easeTo({ center: f.geometry.coordinates, zoom: Math.min(z + 0.3, 16) });
    } catch { map.easeTo({ center: f.geometry.coordinates, zoom: map.getZoom() + 2 }); }
    return;
  }
  openCam(p.id, x, y);
}

// ---------------------------------------------------------------- the viewer

export function closeCam() {
  if (!viewer) return;
  viewer.player && viewer.player.destroy();
  viewer.el.hidden = true;
  viewer = null;
  setData('cy-cams-sel', []);
}

function place(el, x, y) {
  const w = el.offsetWidth, ht = el.offsetHeight;
  const left = x === undefined ? window.innerWidth - w - 400 : x + 18;
  el.style.left = `${clamp(left, 10, window.innerWidth - w - 10)}px`;
  el.style.top = `${clamp(y === undefined ? 80 : y - 60, 66, window.innerHeight - ht - 10)}px`;
}

function draggable(el, handle) {
  handle.addEventListener('pointerdown', (e) => {
    if (e.target.closest('button')) return;
    const r = el.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    handle.setPointerCapture(e.pointerId);
    const move = (ev) => {
      el.style.left = `${clamp(ev.clientX - dx, 0, window.innerWidth - r.width)}px`;
      el.style.top = `${clamp(ev.clientY - dy, 0, window.innerHeight - 40)}px`;
    };
    const up = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', up); };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', up);
  });
}

export async function openCam(id, x, y) {
  const el = $('#camview');
  const fresh = !viewer || el.hidden;
  if (viewer) { viewer.player && viewer.player.destroy(); }
  viewer = { id, player: null, el };
  el.hidden = false;
  el.replaceChildren(h('div', { class: 'panel-head' }, h('span', null, 'CAMERA'), h('button', { class: 'x', title: 'Close (Esc)', onclick: closeCam }, 'X')),
    h('div', { class: 'cv-body' }, h('div', { class: 'cv-media' }, h('div', { class: 'cv-veil soft' }, 'LOOKING UP THE CAMERA…'))));
  if (fresh) place(el, x, y);
  let cam;
  try {
    cam = await getCam(id);
  } catch (e) {
    if (!viewer || viewer.id !== id) return;
    el.querySelector('.cv-veil').textContent = `CAMERA UNAVAILABLE: ${e.message}`.toUpperCase();
    return;
  }
  if (!viewer || viewer.id !== id) return;
  setData('cy-cams-sel', [{ type: 'Feature', geometry: { type: 'Point', coordinates: [cam.lon, cam.lat] }, properties: {} }]);
  renderViewer(cam);
}

function renderViewer(cam) {
  const el = viewer.el;
  const kind = kindOf(cam);
  const media = h('div', { class: 'cv-media' });
  const statusEl = h('div', { class: 'cv-status' });
  const ctl = h('div', { class: 'cv-ctl' });
  const head = h('div', { class: 'panel-head' },
    h('span', { title: cam.name }, cam.name),
    h('button', { class: 'x', title: 'Close (Esc)', onclick: closeCam }, 'X'));
  el.replaceChildren(head,
    h('div', { class: 'cv-body' },
      h('div', { class: 'cv-sub' },
        h('span', { class: 'tag', style: { color: KIND_COLOUR[kind] } }, KIND_LABEL[kind]),
        h('span', null, [cam.source, cam.sub, cam.facing && `FACING ${cam.facing}`].filter(Boolean).join('  ·  '))),
      media, ctl, statusEl,
      clock.live ? '' : h('div', { class: 'cv-status warn' }, 'CAMERAS ARE LIVE ONLY: THIS SHOWS NOW, NOT THE BOARD TIME.'),
      h('div', { class: 'cv-actions' },
        h('button', { class: 'primary', title: 'Open this camera in a page of its own', onclick: () => window.open(`cam.html#${encodeURIComponent(cam.id)}`, '_blank', 'noopener') }, 'OPEN IN NEW TAB'),
        h('button', { title: 'Centre the globe on this camera', onclick: () => map.easeTo({ center: [cam.lon, cam.lat], zoom: Math.max(map.getZoom(), 11) }) }, 'CENTRE'),
        h('a', { href: cam.home, target: '_blank', rel: 'noopener noreferrer', title: `${cam.source}: the operator's own camera page` }, 'OPERATOR SITE')),
      h('div', { class: 'cv-foot' }, `${fmtPos([cam.lon, cam.lat], 4)}  ·  ${cam.credit}  ·  ${cam.licence}`)));
  draggable(el, head);
  const paintStatus = (text, level) => { statusEl.textContent = text; statusEl.className = `cv-status ${level || ''}`.trim(); };
  let paintCtl = () => {};
  const player = mountPlayer(media, cam, paintStatus, () => paintCtl());
  viewer.player = player;
  paintCtl = () => {
    const rows = [];
    if (player.modes.length > 1) {
      rows.push(h('div', { class: 'seg' }, player.modes.map((m) => h('button', { class: player.mode === m ? 'on' : '',
        onclick: () => { player.setMode(m); paintCtl(); } }, m === 'video' ? KIND_LABEL[kind] : 'STILL'))));
    }
    if (cam.views && cam.views.length > 1) {
      rows.push(h('div', { class: 'seg' }, cam.views.map((v, i) => h('button', { class: player.view === i ? 'on' : '', title: v.name,
        onclick: () => { player.setView(i); paintCtl(); } }, v.name.length > 14 ? `VIEW ${i + 1}` : v.name))));
    }
    ctl.replaceChildren(...rows);
    ctl.hidden = !rows.length;
  };
  paintCtl();
}

// ---------------------------------------------------------------- the Ground block

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([v, label, title]) => h('button', { class: v === current ? 'on' : '', title, onclick: () => onPick(v) }, label)));
}

function render() {
  const el = $('#ground-block');
  if (!el) return;
  const d = cams.data;
  const kids = [
    h('div', { class: 'row-c ov-head' + (cams.on ? '' : ' off'), style: { '--c': KIND_COLOUR[0] }, title: 'Open traffic and road-weather cameras', onclick: () => setCams({ on: !cams.on }) },
      h('button', { class: 'lampbtn' + (cams.on ? ' lit' : ''), 'aria-pressed': String(cams.on), title: cams.on ? 'Hide cameras' : 'Show cameras',
        onclick: (e) => { e.stopPropagation(); setCams({ on: !cams.on }); } }),
      h('span', { class: 'nm' }, 'LIVE CAMERAS'),
      h('span', { class: 'tag' }, 'OPEN FEEDS')),
  ];
  if (cams.on) {
    const body = [h('div', { class: 'ctl' }, h('span', { class: 'k' }, 'SHOW'), seg(SHOW, cams.show, (v) => { setCams({ show: v }); }))];
    if (d) {
      body.push(h('div', { class: 'ais-src cam-src' }, d.sources.map((s) => {
        const off = cams.off.has(s.id);
        return h('button', { class: `src ${s.error && !s.count ? 'bad' : off ? 'off' : 'ok'}`, 'aria-pressed': String(!off),
          title: `${off ? 'Show' : 'Hide'} ${s.name} cameras. ${s.credit}, ${s.licence}`,
          onclick: () => { const next = new Set(cams.off); if (off) next.delete(s.id); else next.add(s.id); setCams({ off: next }); } },
        h('i'), h('span', { class: 'nm' }, s.name), h('span', { class: 'st' }, s.error && !s.count ? 'NOT ANSWERING' : `${s.region}  ${s.count.toLocaleString('en')}`));
      })));
      body.push(h('div', { class: 'q-key' }, KIND_LABEL.map((t, i) => h('span', null, h('i', { style: { background: KIND_COLOUR[i] } }), t))));
    }
    body.push(h('div', { class: 'ov-note' + (cams.error ? ' red' : '') },
      cams.busy ? 'GATHERING THE CAMERA LISTS. THE FIRST TIME TAKES ABOUT 20 S…'
        : cams.error ? `CAMERAS UNAVAILABLE: ${cams.error}`.toUpperCase()
          : `${cams.shown.toLocaleString('en')} CAMERAS SHOWN. CLICK ONE TO WATCH; CLICK A CLUSTER TO ZOOM IN.`));
    if (!clock.live) body.push(h('div', { class: 'ov-note amber' }, 'LIVE ONLY: CAMERAS SHOW NOW, NOT THE BOARD TIME.'));
    body.push(h('div', { class: 'ov-note attrib' }, 'Public cameras published by road operators without a key. Video and images load directly from each operator, under its terms; hover a source for its credit.'));
    kids.push(h('div', { class: 'ov-body' }, body));
  }
  el.replaceChildren(...kids);
}

/** For the Layers tab and share cards. */
export function camSummary() {
  if (!cams.on) return null;
  return { shown: cams.shown, show: cams.show, sources: camCredits() };
}

const within = (box) => {
  if (!box) return drawn;
  const [w, s, e, n] = box;
  const inLon = w <= e ? (x) => x >= w && x <= e : (x) => x >= w || x <= e;
  return drawn.filter((f) => { const [x, y] = f.geometry.coordinates; return y >= s && y <= n && inLon(x); });
};

/** How many cameras on the map fall inside [west, south, east, north]. */
export const camsIn = (box) => within(box).length;

/** The sources with a camera on the map now (inside `box`, when given). */
export function camCredits(box) {
  if (!cams.on || !cams.data) return [];
  const used = new Set(within(box).map((f) => sourceOf(f.properties.id)));
  return cams.data.sources.filter((s) => used.has(s.id)).map((s) => s.name);
}

export function initGround() {
  addLayers();
  document.body.append(h('section', { id: 'camview', class: 'panel', 'aria-label': 'Camera viewer', hidden: true }));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && viewer && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) closeCam();
  });
  on('clock', () => { if (cams.on) render(); });
  render();
}
