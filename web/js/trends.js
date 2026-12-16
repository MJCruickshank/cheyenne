// TRENDS: graphs of one area over time, from NASA's daily and 16-day global products.
//
//  NIGHT LIGHTS (in the VIIRS panel). The mean radiance of the area on each night, from NASA's
//  Black Marble nightly product (VNP46A2 and its NOAA-20 / NOAA-21 equivalents): the Day/Night
//  Band corrected for moonlight, atmosphere and viewing angle, with cloudy nights filled from
//  the last clear one. A fall in the line is lights going out: a blackout, damage,
//  displacement, curfew; a rise is reconstruction, a new camp, gas flaring. Periods longer
//  than MAX_SAMPLES nights are sampled evenly, and get a monthly mean as well.
//
//  VEGETATION (in the MODIS panel). The mean NDVI of the area in each 16-day MODIS composite
//  (MOD13 / MYD13), against what is normal for that time of year: the mean of the same
//  composite over the baseline years before the period shown. The anomaly is the difference.
//  Negative anomalies mark drought, crop failure, land left unplanted, clearing or fire;
//  positive ones a wetter season or regrowth.
//
// Both read values back out of NASA GIBS map tiles (see gibsdata.js for how, and for what that
// costs in precision). No key is needed and nothing passes through the local server. The
// period ends at the board time, so winding the clock back graphs an earlier period.

import { S, emit, clock } from './state.js';
import { map, setData, fitTo } from './globe.js';
import { ANCHOR_OVERLAY } from './basemap.js';
import { gridOver, seriesOver } from './gibsdata.js';
import { trendChart, trendPng } from './trendchart.js';
import { startJob } from './jobs.js';
import { boxAround } from './frames.js';
import { drawPolygon, ringBox, ringAreaKm2, ringWidthKm } from './draw.js';
import { h, toast, isoDay, dmy, fmtPos, DAY } from './util.js';
import { traceButton } from './investigations.js';

const AREAS = [[5, '10 KM'], [10, '20 KM'], [25, '50 KM'], [50, '100 KM'], ['poly', 'DRAWN']];
const MAX_POLY_KM = 2000;
const MIN_PIXELS = 9;                // fewer than this is not a mean worth graphing
const MIN_VALID = 0.5;               // a date with less of the area holding values is left out
const MAX_SAMPLES = 400;             // nights read for one night-lights graph

// Night lights: the Black Marble nightly layers.
const SATS = {
  n20: { label: 'NOAA-20', layer: 'VIIRS_NOAA20_GapFilled_BRDF_Corrected_DayNightBand_Radiance', from: '2018-01-05' },
  npp: { label: 'SUOMI NPP', layer: 'VIIRS_SNPP_GapFilled_BRDF_Corrected_DayNightBand_Radiance', from: '2012-01-19' },
  n21: { label: 'NOAA-21', layer: 'VIIRS_NOAA21_GapFilled_BRDF_Corrected_DayNightBand_Radiance', from: '2023-02-10' },
};
const LIGHT_LEVEL = 8, LIGHT_MAP = 'VIIRS_DayNightBand_At_Sensor_Radiance', LIGHT_UNIT = 'NW/CM²/SR';
const SPANS = [['90d', '90 D', 90], ['1y', '1 Y', 365], ['3y', '3 Y', 1096], ['all', 'ALL', Infinity]];
const LIGHT_COLOUR = '#ffe08a';

// Vegetation: the MODIS 16-day composites. Each year's first composite starts on day `doy0`.
const SOURCES = {
  terra: { label: 'TERRA', layer: 'MODIS_Terra_L3_NDVI_16Day', first: '2000-03-05', fullFrom: 2001, doy0: 1 },
  aqua: { label: 'AQUA', layer: 'MODIS_Aqua_L3_NDVI_16Day', first: '2002-07-04', fullFrom: 2003, doy0: 9 },
};
const NDVI_LEVEL = 9, NDVI_MAP = 'MODIS_L3_NDVI', PERIOD = 16 * DAY;
const SHOWN = [[1, '1 Y'], [2, '2 Y'], [5, '5 Y']];
const BASE = [[5, '5 Y'], [10, '10 Y'], [20, '20 Y']];
const MIN_BASE_YEARS = 3;            // fewer years than this is not a "normal"
const NDVI_COLOUR = '#7ddc6e', BELOW = '#d9843d';

export const lights = { sat: 'n20', span: '1y', half: null, poly: null, job: null, progress: 0, note: '', res: null };
export const ndvi = { src: 'terra', years: 2, base: 10, half: null, poly: null, job: null, progress: 0, note: '', res: null };

const mean = (list) => (list.length ? list.reduce((a, v) => a + v, 0) / list.length : null);
const signed = (v, dp) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(dp)}`;
const pct = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(Math.abs(v) < 0.1 ? 1 : 0)}%`;
const rad = (v) => v.toFixed(v < 10 ? 2 : 1);
const boardEnd = () => Math.min(Date.now(), clock.now());
const count = (n, word) => `${n} ${word}${n === 1 ? '' : 'S'}`;

// ---------------------------------------------------------------- area

/** The area a graph covers: the focus area, a drawn one, or a square around the focus or the view. */
function areaOf(st) {
  let half = st.half === null ? (S.targetArea ? 'focus' : 10) : st.half;
  if (half === 'focus' && !S.targetArea) half = 10;
  if (half === 'poly' && !st.poly) half = 10;
  if (half === 'focus' || half === 'poly') {
    const ring = half === 'focus' ? S.targetArea : st.poly;
    const box = ringBox(ring), mid = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
    return { half, ring, box, mid, text: `THE ${half === 'focus' ? 'FOCUS' : 'DRAWN'} AREA, ${Math.round(ringAreaKm2(ring)).toLocaleString('en')} KM², ${ringWidthKm(ring).toFixed(0)} KM ACROSS`,
      short: `${Math.round(ringAreaKm2(ring)).toLocaleString('en')} KM² AROUND ${fmtPos(mid, 2)}` };
  }
  const mid = S.target || [map.getCenter().lng, map.getCenter().lat];
  return { half, ring: null, box: boxAround(mid[0], mid[1], half, 1), mid,
    text: `${half * 2} × ${half * 2} KM AROUND ${S.target ? 'THE FOCUS' : 'THE MIDDLE OF THE VIEW'}`, short: `${half * 2} × ${half * 2} KM AROUND ${fmtPos(mid, 2)}` };
}

function outline() {
  const feats = [];
  for (const [st, c] of [[lights, LIGHT_COLOUR], [ndvi, NDVI_COLOUR]]) {
    const a = st.running || (st.res && st.res.area);
    if (!a) continue;
    const [w, s, e, n] = a.box;
    feats.push({ type: 'Feature', properties: { c }, geometry: { type: 'Polygon', coordinates: [a.ring || [[w, s], [e, s], [e, n], [w, n], [w, s]]] } });
  }
  setData('cy-trend-area', feats);
}

export function initTrends() {
  map.addSource('cy-trend-area', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'cy-trend-area', type: 'line', source: 'cy-trend-area',
    paint: { 'line-color': ['get', 'c'], 'line-width': 1.2, 'line-dasharray': [4, 3], 'line-opacity': 0.85 } }, ANCHOR_OVERLAY);
}

function clear(st) {
  if (st.job) { st.job.abort(); st.job = null; }
  st.res = null; st.note = ''; st.running = null;
  outline();
  emit('layers');
}
export const clearLights = () => clear(lights);
export const clearNdvi = () => clear(ndvi);

async function drawArea(st, title, rerender) {
  const ring = await drawPolygon(title, MAX_POLY_KM);
  if (ring) { st.poly = ring; st.half = 'poly'; }
  rerender();
}

// ---------------------------------------------------------------- running a graph

/** Runs `work(signal, tell)` as a background job with the section's progress bar and note. */
async function execute(st, title, area, work, rerender) {
  if (st.job) st.job.abort();
  const ctrl = new AbortController();
  Object.assign(st, { job: ctrl, progress: 0, note: 'STARTING…', running: area });
  const job = startJob(title, () => ctrl.abort());
  const mine = () => st.job === ctrl;
  rerender();
  outline();
  const tell = (f, note) => {
    job.update(f, note);
    if (!mine()) return;
    st.progress = f; st.note = note;
    if (st.progEl) st.progEl.style.width = `${Math.round(f * 100)}%`;
    if (st.noteEl) st.noteEl.textContent = note;
  };
  try {
    const { res, note } = await work(ctrl.signal, tell);
    job.done(note);
    if (mine()) { st.res = res; st.note = note; }
  } catch (e) {
    const note = ctrl.signal.aborted ? 'CANCELLED.' : String(e.message || e).toUpperCase();
    if (ctrl.signal.aborted) job.cancelled(); else job.fail(note);
    if (mine()) st.note = note;
  }
  if (!mine()) return;
  st.job = null; st.running = null;
  outline();
  emit('layers');
  rerender();
}

/** Why a read came back with too little to graph. */
function emptyReason(rows, what) {
  const failed = rows.filter((r) => r && r.failed).length;
  if (failed > rows.length / 2) return 'NASA GIBS COULD NOT BE REACHED. TRY AGAIN IN A MOMENT.';
  if (rows.some((r) => r && !r.failed)) return `TOO LITTLE OF THE AREA HOLDS ${what} VALUES (OPEN WATER, SNOW OR NO DATA).`;
  return `NASA GIBS HAS NO ${what} DATA FOR THIS PERIOD.`;
}

function save(blob, name) {
  const a = h('a', { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
const saveCsv = (rows, name) => save(new Blob([rows.map((r) => r.join(',')).join('\n')], { type: 'text/csv' }), name);
const place = (a) => fmtPos(a.mid, 2).replace(' ', '_');

// ---------------------------------------------------------------- night lights

/** The nights to read: the span ending the night before `end`, thinned evenly to MAX_SAMPLES. */
export function lightPlan(satKey, spanKey, end) {
  const sat = SATS[satKey], spanDays = SPANS.find((s) => s[0] === spanKey)[2];
  const last = Math.floor(end / DAY) * DAY - DAY;                 // today's night is not processed yet
  const first = Math.max(Date.parse(sat.from), spanDays === Infinity ? 0 : last - (spanDays - 1) * DAY);
  const days = Math.round((last - first) / DAY) + 1;
  if (days < 2) return { dates: [], step: 1, first, last };
  const step = Math.max(1, Math.ceil(days / MAX_SAMPLES));
  const dates = [];
  for (let t = last; t >= first; t -= step * DAY) dates.unshift(isoDay(t));
  return { dates, step, first, last };
}

/** Turns the nights read into the graph's numbers. Returns null when there is too little. */
export function lightResult(rows, step) {
  const samples = rows.filter((r) => r && !r.failed && r.mean !== null && r.valid >= MIN_VALID)
    .map((r) => ({ t: Date.parse(r.date), date: r.date, mean: r.mean, valid: r.valid, capped: r.capped }));
  if (samples.length < 2) return null;
  const a = samples[0], z = samples[samples.length - 1];
  const within = (t0, t1) => samples.filter((s) => s.t >= t0 && s.t <= t1).map((s) => s.mean);
  const long = z.t - a.t > 120 * DAY;
  const byMonth = new Map();
  for (const s of samples) { const k = s.date.slice(0, 7); if (!byMonth.has(k)) byMonth.set(k, []); byMonth.get(k).push(s.mean); }
  const monthly = long ? [...byMonth.entries()].filter(([, v]) => v.length >= 2)
    .map(([k, v]) => [Date.UTC(+k.slice(0, 4), +k.slice(5) - 1, 15), mean(v)]) : [];
  const latest = mean(within(z.t - 29 * DAY, z.t)), first = mean(within(a.t, a.t + 29 * DAY));
  const yearAgoList = within(z.t - 394 * DAY, z.t - 365 * DAY);
  const yearAgo = yearAgoList.length >= Math.min(3, Math.ceil(30 / step)) ? mean(yearAgoList) : null;
  const low = samples.reduce((m, s) => (s.mean < m.mean ? s : m)), high = samples.reduce((m, s) => (s.mean > m.mean ? s : m));
  return {
    samples, monthly, step, long, latest, first, yearAgo, low, high,
    separate: z.t - a.t > 45 * DAY,                               // the first and latest 30 nights do not overlap much
    capMax: Math.max(...samples.map((s) => s.capped)),
    missing: rows.filter((r) => r === null).length, failed: rows.filter((r) => r && r.failed).length,
    sparse: rows.filter((r) => r && !r.failed && (r.mean === null || r.valid < MIN_VALID)).length,
  };
}

function lightSpec(r, hooks) {
  const faint = 'rgba(255, 224, 138, 0.42)';
  const nightly = r.samples.map((s) => [s.t, s.mean]);
  const by = new Map(r.samples.map((s) => [s.t, s]));
  const each = r.step > 1 ? `EVERY ${r.step} NIGHTS` : 'EACH NIGHT';
  return {
    t0: r.samples[0].t - DAY, t1: r.samples[r.samples.length - 1].t + DAY,
    label: `Mean night-light radiance, ${r.samples[0].date} to ${r.samples[r.samples.length - 1].date}`,
    panels: [{ weight: 1, unit: LIGHT_UNIT, from0: true, series: [
      { kind: 'line', pts: nightly, color: r.long ? faint : LIGHT_COLOUR, width: r.long ? 1 : 1.6, breakMs: Math.max(6, r.step * 4) * DAY },
      ...(r.long ? [{ kind: 'line', pts: r.monthly, color: LIGHT_COLOUR, width: 2 }] : []),
    ] }],
    legend: r.long ? [[LIGHT_COLOUR, 'MONTHLY MEAN', 'line'], [faint, each, 'line']] : [[LIGHT_COLOUR, each, 'line']],
    snap: r.samples.map((s) => s.t),
    read: (t) => { const s = by.get(t); return `${dmy(t)}  ${rad(s.mean)} ${LIGHT_UNIT}${s.capped > 0.005 ? `  ${(s.capped * 100).toFixed(0)}% AT THE TOP VALUE` : ''}${s.valid < 0.9 ? `  ${(s.valid * 100).toFixed(0)}% OF THE AREA` : ''}`; },
    pick: hooks.mosaic ? (t) => hooks.mosaic({ id: `${r.sat}-bm`, label: `${SATS[r.sat].label} BLACK MARBLE`, layer: SATS[r.sat].layer, level: LIGHT_LEVEL, ext: 'png' }, isoDay(t)) : null,
  };
}

function runLights(rerender) {
  const st = lights, a = areaOf(st), sat = SATS[st.sat];
  const grid = gridOver(a.ring, a.box, LIGHT_LEVEL);
  if (grid.pixels < MIN_PIXELS) { toast('THE AREA IS TOO SMALL FOR 500 M NIGHT-LIGHT PIXELS: USE AT LEAST A FEW KM', true, 5000); return; }
  const plan = lightPlan(st.sat, st.span, boardEnd());
  if (!plan.dates.length) { toast(`${sat.label} NIGHT LIGHTS START ON ${dmy(Date.parse(sat.from))}: THE BOARD TIME IS EARLIER`, true, 5000); return; }
  const satKey = st.sat;
  fitTo(a.box, { maxZoom: 11, padding: 80 });
  execute(st, `NIGHT LIGHTS  ${plan.dates[0]} TO ${plan.dates[plan.dates.length - 1]}`, a, async (signal, tell) => {
    const rows = await seriesOver({ layer: sat.layer, level: LIGHT_LEVEL }, LIGHT_MAP, plan.dates, grid,
      { signal, onProgress: (f) => tell(f, `READING ${Math.round(f * plan.dates.length)} OF ${plan.dates.length} NIGHTS…`) });
    const r = lightResult(rows, plan.step);
    if (!r) throw new Error(emptyReason(rows, 'NIGHT-LIGHT'));
    const res = { ...r, sat: satKey, area: a, pxKm: grid.pxKm, pixels: grid.pixels };
    const vs = r.separate && r.first ? `, ${pct(r.latest / r.first - 1)} ON THE FIRST 30 NIGHTS` : '';
    return { res, note: `MEAN ${rad(r.latest)} ${LIGHT_UNIT} OVER THE 30 NIGHTS TO ${dmy(r.samples[r.samples.length - 1].t)}${vs}.` };
  }, rerender);
}

function lightCsv(r) {
  saveCsv([['date', 'mean_radiance_nW_cm2_sr', 'area_with_values_pct', 'at_top_value_pct'],
    ...r.samples.map((s) => [s.date, s.mean.toFixed(3), (s.valid * 100).toFixed(1), (s.capped * 100).toFixed(1)])],
  `cheyenne_night_lights_${place(r.area)}_${r.samples[0].date}_${r.samples[r.samples.length - 1].date}.csv`);
}

/** The night-lights graph as a picture: { blob, name, title, detail }. */
async function lightPicture(r) {
  const a = r.samples[0], z = r.samples[r.samples.length - 1];
  const blob = await trendPng(lightSpec(r, {}), {
    title: `NIGHT LIGHTS  ${fmtPos(r.area.mid, 3)}`,
    lines: [`MEAN RADIANCE OF ${r.area.short}`, `${dmy(a.t)} TO ${dmy(z.t)}   ${SATS[r.sat].label} VIIRS DAY/NIGHT BAND`],
    credit: 'NASA BLACK MARBLE NIGHTLY RADIANCE (MOONLIGHT-CORRECTED, GAP-FILLED) VIA NASA GIBS',
  });
  return { blob, name: `cheyenne_night_lights_${place(r.area)}_${a.date}_${z.date}.png`, kind: 'graph', title: 'NIGHT LIGHTS OVER TIME', detail: `${r.area.short}, ${dmy(a.t)} TO ${dmy(z.t)}` };
}
const lightImage = async (r) => { const p = await lightPicture(r); save(p.blob, p.name); };

function seg(options, current, onPick) {
  return h('div', { class: 'seg' }, options.map(([val, label, title]) => h('button', { class: val === current ? 'on' : '', title, onclick: () => onPick(val) }, label)));
}

/** Controls shared by both sections: the area, and the progress and note of a run. */
function areaControl(st, a, title, rerender) {
  return [h('span', { class: 'k' }, 'AREA'),
    seg(S.targetArea ? [...AREAS, ['focus', 'FOCUS AREA']] : AREAS, a.half, (v) => { if (v === 'poly' && !st.poly) drawArea(st, title, rerender); else { st.half = v; rerender(); } })];
}

function fact(k, v, cls) {
  return [h('span', { class: 'k' }, k), h('span', { class: 'v' + (cls ? ` ${cls}` : '') }, v)];
}

/** The NIGHT LIGHTS OVER TIME section of the VIIRS panel. `hooks.mosaic(layer, date)` shows a night on the map. */
export function lightsSection(con, rerender, hooks = {}) {
  if (con.id !== 'viirs') return null;
  const st = lights, a = areaOf(st), busy = !!st.job, r = st.res;
  const grid = gridOver(a.ring, a.box, LIGHT_LEVEL);
  const plan = lightPlan(st.sat, st.span, boardEnd());
  st.progEl = h('i', { style: { width: `${Math.round(st.progress * 100)}%` } });
  st.noteEl = h('div', { class: 'note' + (busy ? ' amber' : ''), style: { padding: '6px 0 0' } }, st.note);
  return h('div', { class: 'sect', id: 'sect-lights' },
    h('h3', null, 'NIGHT LIGHTS OVER TIME', h('span', null, 'BLACK MARBLE')),
    h('div', { class: 'ctl' },
      areaControl(st, a, 'NIGHT LIGHTS AREA', rerender),
      h('span', { class: 'k' }, 'SATELLITE'), seg(Object.entries(SATS).map(([k, v]) => [k, v.label, `From ${dmy(Date.parse(v.from))}`]), st.sat, (v) => { st.sat = v; rerender(); }),
      h('span', { class: 'k' }, 'PERIOD'), seg(SPANS.map(([k, label]) => [k, label]), st.span, (v) => { st.span = v; rerender(); })),
    h('div', { class: 'aoi-note', style: { marginTop: '6px' } },
      `${a.text}: ${grid.pixels.toLocaleString('en')} PIXELS OF ABOUT ${Math.round(grid.pxKm * 1000)} M. `
      + (plan.dates.length ? `${plan.dates.length} NIGHTS TO READ${plan.step > 1 ? `, ONE IN EVERY ${plan.step}` : ''}, FROM ${plan.dates[0]}.` : `${SATS[st.sat].label} STARTS ON ${SATS[st.sat].from}.`),
      a.half === 'poly' ? [' ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); drawArea(st, 'NIGHT LIGHTS AREA', rerender); } }, 'REDRAW')] : null),
    h('div', { class: 'btnrow' },
      busy ? h('button', { class: 'wide', onclick: () => st.job.abort() }, 'CANCEL')
        : h('button', { class: 'primary wide', disabled: !plan.dates.length, onclick: () => runLights(rerender) }, r ? 'GRAPH AGAIN' : 'GRAPH NIGHT LIGHTS')),
    busy ? h('div', { class: 'tl-prog' }, st.progEl) : null,
    st.note ? st.noteEl : null,
    r && !busy ? [
      trendChart(lightSpec(r, hooks), 170),
      h('div', { class: 'tr-facts' },
        fact(`30 NIGHTS TO ${dmy(r.samples[r.samples.length - 1].t)}`, `${rad(r.latest)} ${LIGHT_UNIT}`),
        r.separate ? fact(`30 NIGHTS FROM ${dmy(r.samples[0].t)}`, `${rad(r.first)}  (${pct(r.latest / r.first - 1)} SINCE)`, r.latest < r.first * 0.85 ? 'amber' : '') : null,
        r.yearAgo ? fact('SAME NIGHTS A YEAR EARLIER', `${rad(r.yearAgo)}  (${pct(r.latest / r.yearAgo - 1)} SINCE)`, r.latest < r.yearAgo * 0.85 ? 'amber' : '') : null,
        fact('DIMMEST', `${rad(r.low.mean)} ON ${dmy(r.low.t)}`),
        fact('BRIGHTEST', `${rad(r.high.mean)} ON ${dmy(r.high.t)}`)),
      r.capMax > 0.02 ? h('div', { class: 'note warn', style: { padding: '4px 0' } },
        `UP TO ${(r.capMax * 100).toFixed(0)}% OF THE AREA IS BRIGHTER THAN THE LAYER’S TOP VALUE AND IS COUNTED AS 38.2: THE MEAN UNDERSTATES THE BRIGHTEST CENTRES, AND CHANGES INSIDE THEM.`) : null,
      r.missing + r.failed + r.sparse > 0 ? h('div', { class: 'note', style: { padding: '4px 0' } },
        [r.missing ? `${count(r.missing, 'NIGHT')} WITH NO DATA` : null, r.sparse ? `${count(r.sparse, 'NIGHT')} WITH VALUES FOR UNDER HALF THE AREA` : null, r.failed ? `${count(r.failed, 'NIGHT')} THAT COULD NOT BE FETCHED` : null].filter(Boolean).join(', ') + ': LEFT OUT.') : null,
      h('div', { class: 'btnrow' },
        h('button', { onclick: () => lightCsv(r) }, 'SAVE CSV'),
        h('button', { onclick: () => lightImage(r) }, 'SAVE PNG'),
        h('button', { onclick: () => { clearLights(); rerender(); } }, 'CLEAR')),
      h('div', { class: 'btnrow' }, traceButton(() => lightPicture(r), { class: 'wide' })),
      h('div', { class: 'note', style: { padding: '6px 0 0' } },
        'NASA BLACK MARBLE: MOONLIGHT, ATMOSPHERE AND VIEWING ANGLE CORRECTED; A CLOUDY NIGHT REPEATS THE LAST CLEAR ONE, SO CHANGES CAN SHOW A FEW DAYS LATE. SNOW COVER AND FIRES BRIGHTEN A NIGHT. COMPARE LIKE SEASONS, AND CHECK A FALL AGAINST THE IMAGERY.'),
    ] : null,
  );
}

// ---------------------------------------------------------------- vegetation

/** The 16-day composites that start in a year: [{ t, k, year, date }]. */
function composites(src, year) {
  const out = [];
  for (let k = 0; k < 23; k++) {
    const t = Date.UTC(year, 0, src.doy0) + k * PERIOD;
    if (new Date(t).getUTCFullYear() === year && t >= Date.parse(src.first)) out.push({ t, k, year, date: isoDay(t) });
  }
  return out;
}

/** The composites to show, ending at `end`, and the same composites of the baseline years before them. */
export function ndviPlan(srcKey, years, baseYears, end, now = Date.now()) {
  const src = SOURCES[srcKey], from = end - years * 365.25 * DAY;
  const shown = [];
  // A composite is published once its 16 days are over, so one still running is not asked for.
  for (let y = new Date(from).getUTCFullYear(); y <= new Date(end).getUTCFullYear(); y++) shown.push(...composites(src, y).filter((c) => c.t >= from && c.t <= end && c.t + PERIOD <= now));
  if (!shown.length) return { shown, base: [], y0: null, y1: null };
  const y1 = shown[0].year - 1, y0 = Math.max(src.fullFrom, y1 - baseYears + 1);
  const ks = new Set(shown.map((c) => c.k)), base = [];
  for (let y = y0; y <= y1; y++) base.push(...composites(src, y).filter((c) => ks.has(c.k)));
  return { shown, base, y0: y1 >= y0 ? y0 : null, y1: y1 >= y0 ? y1 : null };
}

/** Turns the composites read into the graph's numbers. `byDate` maps a date to its row. Null when too little. */
export function ndviResult(plan, byDate) {
  const ok = (r) => r && !r.failed && r.mean !== null && r.valid >= MIN_VALID;
  const normal = new Map();                                       // composite number -> values of the baseline years
  for (const c of plan.base) { const r = byDate.get(c.date); if (ok(r)) { if (!normal.has(c.k)) normal.set(c.k, []); normal.get(c.k).push(r.mean); } }
  const points = [];
  for (const c of plan.shown) {
    const r = byDate.get(c.date);
    if (!ok(r)) continue;
    const list = normal.get(c.k) || [], p = { t: c.t, mid: c.t + PERIOD / 2, date: c.date, k: c.k, ndvi: r.mean, valid: r.valid, n: list.length, norm: null, lo: null, hi: null, sd: null, anom: null, z: null };
    if (list.length >= MIN_BASE_YEARS) {
      p.norm = mean(list); p.lo = Math.min(...list); p.hi = Math.max(...list);
      p.sd = Math.sqrt(mean(list.map((v) => (v - p.norm) ** 2)) * (list.length / (list.length - 1)));
      p.anom = p.ndvi - p.norm;
      p.z = list.length >= 5 && p.sd > 0.003 ? p.anom / p.sd : null;
    }
    points.push(p);
  }
  if (points.length < 2) return null;
  const withAnom = points.filter((p) => p.anom !== null);
  const rows = [...plan.shown, ...plan.base].map((c) => byDate.get(c.date));
  return {
    points, hasNormal: withAnom.length > 0, y0: plan.y0, y1: plan.y1,
    latest: points[points.length - 1],
    lowest: withAnom.length ? withAnom.reduce((m, p) => (p.anom < m.anom ? p : m)) : null,
    highest: withAnom.length ? withAnom.reduce((m, p) => (p.anom > m.anom ? p : m)) : null,
    below: withAnom.filter((p) => p.anom < 0).length, compared: withAnom.length,
    failed: rows.filter((r) => r && r.failed).length,
    missing: plan.shown.filter((c) => byDate.get(c.date) === null).length,
    sparse: plan.shown.filter((c) => { const r = byDate.get(c.date); return r && !r.failed && !ok(r); }).length,
  };
}

function ndviSpec(r, hooks) {
  const by = new Map(r.points.map((p) => [p.mid, p]));
  const withNorm = r.points.filter((p) => p.norm !== null);
  const panels = [{ weight: 3, unit: 'NDVI', series: [
    ...(r.hasNormal ? [{ kind: 'band', pts: withNorm.map((p) => [p.mid, p.lo, p.hi]), color: 'rgba(125, 220, 110, 0.16)' },
      { kind: 'line', pts: withNorm.map((p) => [p.mid, p.norm]), color: '#5fae58', width: 1.2, dash: [4, 3], breakMs: PERIOD * 2.5 }] : []),
    { kind: 'line', pts: r.points.map((p) => [p.mid, p.ndvi]), color: '#e2fff7', width: 1.7, breakMs: PERIOD * 2.5 },
    { kind: 'dots', pts: r.points.map((p) => [p.mid, p.ndvi]), color: '#e2fff7', r: 1.4 },
  ] }];
  if (r.hasNormal) panels.push({ weight: 2, unit: 'ANOMALY', symmetric: true, series: [{ kind: 'bars', pts: withNorm.map((p) => [p.mid, p.anom]), widthMs: PERIOD, pos: NDVI_COLOUR, neg: BELOW }] });
  return {
    t0: r.points[0].t - PERIOD / 2, t1: r.points[r.points.length - 1].t + PERIOD * 1.5,
    label: `Mean NDVI and its anomaly, ${r.points[0].date} to ${r.points[r.points.length - 1].date}`,
    panels,
    legend: r.hasNormal ? [['#e2fff7', 'NDVI', 'line'], ['#5fae58', `NORMAL ${r.y0}-${String(r.y1).slice(2)}`, 'dash'], ['rgba(125, 220, 110, 0.4)', 'RANGE', 'band'], [NDVI_COLOUR, 'ABOVE', 'bar'], [BELOW, 'BELOW', 'bar']]
      : [['#e2fff7', 'NDVI', 'line']],
    snap: r.points.map((p) => p.mid),
    read: (t) => {
      const p = by.get(t);
      return `${dmy(p.t)} +16 D  NDVI ${p.ndvi.toFixed(3)}` + (p.anom !== null ? `  NORMAL ${p.norm.toFixed(3)}  ${signed(p.anom, 3)} (${pct(p.anom / p.norm)})${p.z !== null ? `  Z ${signed(p.z, 1)}` : ''}` : '')
        + (p.valid < 0.9 ? `  ${(p.valid * 100).toFixed(0)}% OF THE AREA` : '');
    },
    pick: hooks.mosaic ? (t) => hooks.mosaic({ id: `${r.src}-ndvi`, label: `${SOURCES[r.src].label} NDVI (16-DAY)`, layer: SOURCES[r.src].layer, level: NDVI_LEVEL, ext: 'png' }, by.get(t).date) : null,
  };
}

function runNdvi(rerender) {
  const st = ndvi, a = areaOf(st), src = SOURCES[st.src];
  const grid = gridOver(a.ring, a.box, NDVI_LEVEL);
  if (grid.pixels < MIN_PIXELS) { toast('THE AREA IS TOO SMALL FOR 250 M NDVI PIXELS: USE AT LEAST A KM OR TWO', true, 5000); return; }
  const plan = ndviPlan(st.src, st.years, st.base, boardEnd());
  if (plan.shown.length < 2) { toast(`${src.label} NDVI STARTS ON ${dmy(Date.parse(src.first))}: THE BOARD TIME IS TOO EARLY`, true, 5000); return; }
  const srcKey = st.src, all = [...plan.base, ...plan.shown], dates = all.map((c) => c.date);
  fitTo(a.box, { maxZoom: 11, padding: 80 });
  execute(st, `NDVI  ${plan.shown[0].date} TO ${plan.shown[plan.shown.length - 1].date}`, a, async (signal, tell) => {
    const rows = await seriesOver({ layer: src.layer, level: NDVI_LEVEL }, NDVI_MAP, dates, grid,
      { signal, onProgress: (f) => tell(f, `READING ${Math.round(f * dates.length)} OF ${dates.length} COMPOSITES (${plan.base.length} FOR THE NORMAL)…`) });
    const byDate = new Map(dates.map((d, i) => [d, rows[i]]));
    const r = ndviResult(plan, byDate);
    if (!r) throw new Error(emptyReason(plan.shown.map((c) => byDate.get(c.date)), 'NDVI'));
    const p = r.latest;
    return { res: { ...r, src: srcKey, area: a, pxKm: grid.pxKm, pixels: grid.pixels },
      note: `NDVI ${p.ndvi.toFixed(2)} IN THE 16 DAYS FROM ${dmy(p.t)}` + (p.anom !== null ? `, ${signed(p.anom, 2)} ${p.anom < 0 ? 'BELOW' : 'ABOVE'} NORMAL FOR THE DATE.` : '.') };
  }, rerender);
}

function ndviCsv(r) {
  const f = (v, dp = 4) => (v === null ? '' : v.toFixed(dp));
  saveCsv([['composite_start', 'days', 'ndvi', 'normal_mean', 'normal_min', 'normal_max', 'normal_sd', 'normal_years', 'anomaly', 'anomaly_pct', 'z_score', 'area_with_values_pct'],
    ...r.points.map((p) => [p.date, 16, f(p.ndvi), f(p.norm), f(p.lo), f(p.hi), f(p.sd), p.n, f(p.anom), p.anom === null ? '' : ((p.anom / p.norm) * 100).toFixed(1), f(p.z, 2), (p.valid * 100).toFixed(1)])],
  `cheyenne_ndvi_${place(r.area)}_${r.points[0].date}_${r.points[r.points.length - 1].date}.csv`);
}

/** The NDVI graph as a picture: { blob, name, title, detail }. */
async function ndviPicture(r) {
  const a = r.points[0], z = r.points[r.points.length - 1];
  const blob = await trendPng(ndviSpec(r, {}), {
    title: `VEGETATION (NDVI)  ${fmtPos(r.area.mid, 3)}`,
    lines: [`MEAN NDVI OF ${r.area.short}`, `${dmy(a.t)} TO ${dmy(z.t + PERIOD)}   ${SOURCES[r.src].label} MODIS 16-DAY COMPOSITES` + (r.hasNormal ? `   NORMAL: THE SAME COMPOSITE IN ${r.y0}-${r.y1}` : '')],
    credit: `NASA MODIS VEGETATION INDICES (${r.src === 'terra' ? 'MOD13' : 'MYD13'}, 16-DAY, 250 M) VIA NASA GIBS`,
  });
  return { blob, name: `cheyenne_ndvi_${place(r.area)}_${a.date}_${z.date}.png`, kind: 'graph', title: r.hasNormal ? 'NDVI AND ITS ANOMALY' : 'NDVI OVER TIME', detail: `${r.area.short}, ${dmy(a.t)} TO ${dmy(z.t + PERIOD)}` };
}
const ndviImage = async (r) => { const p = await ndviPicture(r); save(p.blob, p.name); };

/** The VEGETATION OVER TIME section of the MODIS panel. `hooks.mosaic(layer, date)` shows a composite on the map. */
export function ndviSection(con, rerender, hooks = {}) {
  if (con.id !== 'modis') return null;
  const st = ndvi, a = areaOf(st), busy = !!st.job, r = st.res;
  const grid = gridOver(a.ring, a.box, NDVI_LEVEL);
  const plan = ndviPlan(st.src, st.years, st.base, boardEnd());
  const baseYears = plan.y0 === null ? 0 : plan.y1 - plan.y0 + 1;
  st.progEl = h('i', { style: { width: `${Math.round(st.progress * 100)}%` } });
  st.noteEl = h('div', { class: 'note' + (busy ? ' amber' : ''), style: { padding: '6px 0 0' } }, st.note);
  const p = r ? r.latest : null;
  return h('div', { class: 'sect', id: 'sect-ndvi' },
    h('h3', null, 'VEGETATION OVER TIME', h('span', null, 'NDVI AND ANOMALY')),
    h('div', { class: 'ctl' },
      areaControl(st, a, 'NDVI AREA', rerender),
      h('span', { class: 'k' }, 'SATELLITE'), seg(Object.entries(SOURCES).map(([k, v]) => [k, v.label, `From ${dmy(Date.parse(v.first))}`]), st.src, (v) => { st.src = v; rerender(); }),
      h('span', { class: 'k' }, 'SHOW'), seg(SHOWN.map(([k, label]) => [k, label, `The last ${k} year${k === 1 ? '' : 's'}`]), st.years, (v) => { st.years = v; rerender(); }),
      h('span', { class: 'k' }, 'NORMAL'), seg(BASE.map(([k, label]) => [k, label, `Normal is the mean of the ${k} years before the period shown`]), st.base, (v) => { st.base = v; rerender(); })),
    h('div', { class: 'aoi-note', style: { marginTop: '6px' } },
      `${a.text}: ${grid.pixels.toLocaleString('en')} PIXELS OF ABOUT ${Math.round(grid.pxKm * 1000)} M. `
      + (plan.shown.length ? `${plan.shown.length} COMPOSITES OF 16 DAYS FROM ${plan.shown[0].date}` : `${SOURCES[st.src].label} STARTS ON ${SOURCES[st.src].first}`)
      + (baseYears >= MIN_BASE_YEARS ? `, COMPARED WITH ${plan.y0}-${plan.y1} (${plan.base.length} MORE TO READ).` : plan.shown.length ? `. TOO FEW EARLIER YEARS FOR A NORMAL: NO ANOMALY.` : '.'),
      a.half === 'poly' ? [' ', h('a', { href: '#', onclick: (e) => { e.preventDefault(); drawArea(st, 'NDVI AREA', rerender); } }, 'REDRAW')] : null),
    h('div', { class: 'btnrow' },
      busy ? h('button', { class: 'wide', onclick: () => st.job.abort() }, 'CANCEL')
        : h('button', { class: 'primary wide', disabled: plan.shown.length < 2, onclick: () => runNdvi(rerender) }, r ? 'GRAPH AGAIN' : 'GRAPH NDVI')),
    busy ? h('div', { class: 'tl-prog' }, st.progEl) : null,
    st.note ? st.noteEl : null,
    r && !busy ? [
      trendChart(ndviSpec(r, hooks), r.hasNormal ? 250 : 170),
      h('div', { class: 'tr-facts' },
        fact(`LATEST, FROM ${dmy(p.t)}`, `NDVI ${p.ndvi.toFixed(3)}`),
        p.anom !== null ? fact('AGAINST NORMAL', `${signed(p.anom, 3)}  (${pct(p.anom / p.norm)}${p.z !== null ? `, Z ${signed(p.z, 1)}` : ''})`, p.anom < 0 && (p.z === null ? p.anom / p.norm < -0.1 : p.z < -1) ? 'amber' : '') : null,
        r.lowest ? fact('FURTHEST BELOW', `${signed(r.lowest.anom, 3)} FROM ${dmy(r.lowest.t)}`) : null,
        r.highest ? fact('FURTHEST ABOVE', `${signed(r.highest.anom, 3)} FROM ${dmy(r.highest.t)}`) : null,
        r.compared ? fact('BELOW NORMAL', `${r.below} OF ${r.compared} COMPOSITES`) : null),
      r.failed + r.sparse + r.missing > 0 ? h('div', { class: 'note', style: { padding: '4px 0' } },
        [r.missing ? `${count(r.missing, 'COMPOSITE')} WITH NO DATA` : null, r.sparse ? `${count(r.sparse, 'COMPOSITE')} WITH VALUES FOR UNDER HALF THE AREA (SNOW, WATER OR NO DATA)` : null, r.failed ? `${count(r.failed, 'COMPOSITE')} THAT COULD NOT BE FETCHED` : null].filter(Boolean).join(', ') + ': LEFT OUT.') : null,
      h('div', { class: 'btnrow' },
        h('button', { onclick: () => ndviCsv(r) }, 'SAVE CSV'),
        h('button', { onclick: () => ndviImage(r) }, 'SAVE PNG'),
        h('button', { onclick: () => { clearNdvi(); rerender(); } }, 'CLEAR')),
      h('div', { class: 'btnrow' }, traceButton(() => ndviPicture(r), { class: 'wide' })),
      h('div', { class: 'note', style: { padding: '6px 0 0' } },
        (r.hasNormal ? `NORMAL IS THE MEAN OF THE SAME 16-DAY COMPOSITE IN ${r.y0}-${r.y1}; THE BAND IS ITS RANGE; Z IS THE ANOMALY IN STANDARD DEVIATIONS OF THOSE YEARS. ` : '')
        + 'EACH COMPOSITE KEEPS THE BEST VIEW OF EVERY 250 M PIXEL IN 16 DAYS. SNOW AND PERSISTENT CLOUD STILL LOWER NDVI, SO WINTER VALUES IN SNOWY PLACES SAY LITTLE ABOUT PLANTS. PIXELS AT OR BELOW ZERO (WATER, SOME SNOW) ARE LEFT OUT OF THE MEAN.'),
    ] : null,
  );
}

/** For the Layers tab: what each graph covers, or null. */
export function trendInfo(st) {
  const r = st.res;
  if (!r) return null;
  const list = st === lights ? r.samples : r.points;
  return { box: r.area.box, detail: `${r.area.short}, ${list[0].date} TO ${list[list.length - 1].date}` };
}
