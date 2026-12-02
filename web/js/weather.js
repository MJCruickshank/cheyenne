// Weather at a point, opened from the right-click menu: conditions now (or at the board time
// when the clock has been wound back), the week ahead, and history for any dates since 1940.
//
// Data: Open-Meteo (open-meteo.com, CC BY 4.0, free for non-commercial use, no key). Recent days
// and forecasts come from its forecast API (national weather-service models); older dates from
// its archive API (ECMWF ERA5 reanalysis).

import { clock } from './state.js';
import { anchor, makeMovable, release } from './tether.js';
import { map, setData } from './globe.js';
import { ANCHOR_OVERLAY } from './basemap.js';
import { h, fmtPos, DAY } from './util.js';

const FORECAST = 'https://api.open-meteo.com/v1/forecast';
const ARCHIVE = 'https://archive-api.open-meteo.com/v1/archive';
const FIRST_DAY = '1940-01-01';
const MAX_SPAN = 366;                 // days of history in one request
const HOURLY_SPAN = 16;               // longer ranges are charted by day

const WMO = {
  0: 'CLEAR', 1: 'MAINLY CLEAR', 2: 'PARTLY CLOUDY', 3: 'OVERCAST', 45: 'FOG', 48: 'RIME FOG',
  51: 'LIGHT DRIZZLE', 53: 'DRIZZLE', 55: 'HEAVY DRIZZLE', 56: 'FREEZING DRIZZLE', 57: 'FREEZING DRIZZLE',
  61: 'LIGHT RAIN', 63: 'RAIN', 65: 'HEAVY RAIN', 66: 'FREEZING RAIN', 67: 'FREEZING RAIN',
  71: 'LIGHT SNOW', 73: 'SNOW', 75: 'HEAVY SNOW', 77: 'SNOW GRAINS',
  80: 'LIGHT SHOWERS', 81: 'SHOWERS', 82: 'VIOLENT SHOWERS', 85: 'SNOW SHOWERS', 86: 'HEAVY SNOW SHOWERS',
  95: 'THUNDERSTORM', 96: 'THUNDERSTORM, HAIL', 99: 'THUNDERSTORM, HEAVY HAIL',
};
const wmo = (c) => (c === null || c === undefined ? '---' : WMO[c] || `CODE ${c}`);
const COMPASS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
const compass = (deg) => COMPASS[Math.round(deg / 22.5) % 16];
const MON = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const WD = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

const num = (v, dp = 0) => (v === null || v === undefined || Number.isNaN(v) ? '---' : v.toFixed(dp));
const deg = (v) => `${num(v, 1)}°C`;
const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
const utcDay = (ms) => { const d = new Date(ms); return `${String(d.getUTCDate()).padStart(2, '0')} ${MON[d.getUTCMonth()]}`; };
const utcHm = (ms) => new Date(ms).toISOString().slice(11, 16);

let card = null;                      // { pt, tab, el, data, hist }
let token = 0;

// ---------------------------------------------------------------- data

const HOURLY = 'temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m';
const DAILY = 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant';
const CURRENT = 'temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m';

/** Open-Meteo answers errors as { error: true, reason }. */
async function getJSON(url) {
  const r = await fetch(url);
  let body = null;
  try { body = await r.json(); } catch { /* not JSON */ }
  if (!r.ok || !body || body.error) throw new Error((body && body.reason) || `HTTP ${r.status}`);
  return body;
}

const where = (pt) => `latitude=${pt[1].toFixed(4)}&longitude=${pt[0].toFixed(4)}`;

/** Unix-second arrays to ms; a few series in place. */
function tidy(block) {
  if (block && block.time) block.time = block.time.map((t) => t * 1000);
  return block;
}

async function fetchForecast(pt) {
  const d = await getJSON(`${FORECAST}?${where(pt)}&current=${CURRENT}&hourly=${HOURLY}&daily=${DAILY}&past_days=3&forecast_days=8&timezone=auto&timeformat=unixtime`);
  tidy(d.hourly); tidy(d.daily);
  if (d.current) d.current.time *= 1000;
  return d;
}

/** History for [from, to] (YYYY-MM-DD). Recent ranges use the forecast API, older ones ERA5. */
async function fetchHistory(pt, from, to) {
  const today = Date.parse(iso(Date.now()));
  const recent = Date.parse(to) >= today - 7 * DAY && Date.parse(from) >= today - 85 * DAY;
  const days = Math.round((Date.parse(to) - Date.parse(from)) / DAY) + 1;
  const hourly = days <= HOURLY_SPAN ? `&hourly=temperature_2m,precipitation,wind_speed_10m,wind_gusts_10m,weather_code` : '';
  const daily = `${DAILY},temperature_2m_mean`;
  const base = recent ? FORECAST : ARCHIVE;
  const d = await getJSON(`${base}?${where(pt)}&start_date=${from}&end_date=${to}${hourly}&daily=${daily}&timezone=auto&timeformat=unixtime`);
  tidy(d.hourly); tidy(d.daily);
  d.source = recent ? 'FORECAST-MODEL ANALYSIS (RECENT DAYS)' : 'ECMWF ERA5 REANALYSIS';
  // The reanalysis runs a few days behind: drop the empty tail rather than chart a gap.
  const dly = d.daily;
  let n = dly.time.length;
  while (n > 0 && dly.temperature_2m_max[n - 1] === null) n--;
  d.trimmed = n < dly.time.length;
  if (d.trimmed) for (const k of Object.keys(dly)) if (Array.isArray(dly[k])) dly[k] = dly[k].slice(0, n);
  if (d.hourly) {
    const last = n ? dly.time[n - 1] + DAY : 0;
    let m = d.hourly.time.length;
    while (m > 0 && (d.hourly.temperature_2m[m - 1] === null || d.hourly.time[m - 1] >= last)) m--;
    for (const k of Object.keys(d.hourly)) if (Array.isArray(d.hourly[k])) d.hourly[k] = d.hourly[k].slice(0, m);
  }
  return d;
}

// ---------------------------------------------------------------- chart

/**
 * Temperature line (or a daily max/min band) with precipitation bars beneath.
 * opts: { t, temp } or { t, hi, lo, daily: true }, plus precip, marks [{ t, color, label, dash }].
 */
function chart(opts) {
  const W = 396, H = 150, PL = 30, PR = 30, PT = 14, PB = 18;
  const cv = h('canvas', { class: 'wx-chart', width: W * 2, height: H * 2, style: { width: `${W}px`, height: `${H}px` } });
  const readout = h('div', { class: 'wx-read' }, opts.daily ? 'HOVER FOR A DAY' : 'HOVER FOR AN HOUR');
  const g = cv.getContext('2d');
  const { t } = opts;
  if (!t.length) return h('div', { class: 'note' }, 'NO DATA FOR THIS RANGE.');
  const step = opts.daily ? DAY : 3600000;
  const t0 = t[0], t1 = t[t.length - 1] + step;
  const temps = (opts.daily ? [...opts.hi, ...opts.lo] : opts.temp).filter((v) => v !== null);
  let lo = Math.floor(Math.min(...temps) / 5) * 5, hi = Math.ceil(Math.max(...temps) / 5) * 5;
  if (hi - lo < 10) { hi += 5; lo -= 5; }
  const pmax = Math.max(2, ...opts.precip.filter((v) => v !== null));
  const x = (ms) => PL + ((ms - t0) / (t1 - t0)) * (W - PL - PR);
  const y = (c) => PT + (1 - (c - lo) / (hi - lo)) * (H - PT - PB);
  const yp = (mm) => H - PB - (mm / pmax) * (H - PT - PB) * 0.45;

  const paint = (hover) => {
    g.setTransform(2, 0, 0, 2, 0, 0);
    g.clearRect(0, 0, W, H);
    g.font = '9px "IBM Plex Mono", monospace';
    g.textBaseline = 'middle';
    // grid and axes
    for (let c = lo; c <= hi; c += hi - lo > 30 ? 10 : 5) {
      g.strokeStyle = c === 0 ? 'rgba(122, 200, 255, 0.45)' : 'rgba(23, 86, 77, 0.6)';
      g.beginPath(); g.moveTo(PL, Math.round(y(c)) + 0.5); g.lineTo(W - PR, Math.round(y(c)) + 0.5); g.stroke();
      g.fillStyle = '#3f9c8b'; g.textAlign = 'right'; g.fillText(`${c}°`, PL - 4, y(c));
    }
    g.textAlign = 'left'; g.fillStyle = '#4aa3ff'; g.fillText(`${Math.ceil(pmax)} MM`, W - PR + 3, yp(pmax));
    const days = (t1 - t0) / DAY;
    const pxDay = (W - PL - PR) / days;
    const every = [1, 2, 3, 7, 14].find((n) => n * pxDay >= 44) || 0;     // 0: label months instead
    const months = days > 250 ? 2 : 1;
    g.fillStyle = '#3f9c8b';
    for (let d = Math.ceil(t0 / DAY) * DAY; d < t1; d += DAY) {
      const date = new Date(d);
      const major = every ? Math.round(d / DAY) % every === 0 : date.getUTCDate() === 1 && date.getUTCMonth() % months === 0;
      g.strokeStyle = 'rgba(23, 86, 77, 0.45)';
      if (pxDay >= 6 || major) { g.beginPath(); g.moveTo(Math.round(x(d)) + 0.5, PT); g.lineTo(Math.round(x(d)) + 0.5, H - PB); g.stroke(); }
      if (major) {
        g.textAlign = 'left';
        const label = every === 1 && pxDay >= 56 ? `${WD[date.getUTCDay()]} ${date.getUTCDate()}` : every ? utcDay(d) : MON[date.getUTCMonth()];
        if (x(d) + 3 < W - PR - 14) g.fillText(label, x(d) + 3, H - PB / 2 + 1);
      }
    }
    // precipitation
    g.fillStyle = 'rgba(74, 163, 255, 0.55)';
    const bw = Math.max(1, (x(t0 + step) - x(t0)) - (opts.daily ? 1 : 0));
    opts.precip.forEach((mm, i) => { if (mm) g.fillRect(x(t[i]), yp(mm), bw, H - PB - yp(mm)); });
    // temperature
    if (opts.daily) {
      g.fillStyle = 'rgba(255, 179, 0, 0.22)';
      g.beginPath();
      t.forEach((ms, i) => { const px = x(ms + step / 2); if (i) g.lineTo(px, y(opts.hi[i])); else g.moveTo(px, y(opts.hi[i])); });
      for (let i = t.length - 1; i >= 0; i--) g.lineTo(x(t[i] + step / 2), y(opts.lo[i]));
      g.closePath(); g.fill();
      for (const [arr, col] of [[opts.hi, '#ffb300'], [opts.lo, '#8ff5dd']]) {
        g.strokeStyle = col; g.lineWidth = 1.3; g.beginPath();
        let pen = false;
        t.forEach((ms, i) => { if (arr[i] === null) { pen = false; return; } const px = x(ms + step / 2); if (pen) g.lineTo(px, y(arr[i])); else g.moveTo(px, y(arr[i])); pen = true; });
        g.stroke();
      }
    } else {
      g.strokeStyle = '#8ff5dd'; g.lineWidth = 1.5; g.shadowColor = 'rgba(143, 245, 221, 0.6)'; g.shadowBlur = 4;
      g.beginPath();
      let pen = false;
      t.forEach((ms, i) => { const v = opts.temp[i]; if (v === null) { pen = false; return; } if (pen) g.lineTo(x(ms), y(v)); else g.moveTo(x(ms), y(v)); pen = true; });
      g.stroke(); g.shadowBlur = 0;
    }
    // marks: now, board time
    for (const m of opts.marks || []) {
      if (m.t < t0 || m.t > t1) continue;
      g.strokeStyle = m.color; g.lineWidth = 1; g.setLineDash(m.dash ? [3, 3] : []);
      g.beginPath(); g.moveTo(Math.round(x(m.t)) + 0.5, 4); g.lineTo(Math.round(x(m.t)) + 0.5, H - PB); g.stroke();
      g.setLineDash([]);
      g.fillStyle = m.color; g.textAlign = x(m.t) > W - 70 ? 'right' : 'left';
      g.fillText(m.label, x(m.t) + (x(m.t) > W - 70 ? -3 : 3), 7);
    }
    if (hover !== null) {
      const px = opts.daily ? x(t[hover] + step / 2) : x(t[hover]);
      g.strokeStyle = 'rgba(226, 255, 247, 0.7)'; g.lineWidth = 1;
      g.beginPath(); g.moveTo(Math.round(px) + 0.5, PT); g.lineTo(Math.round(px) + 0.5, H - PB); g.stroke();
    }
  };
  paint(null);
  cv.addEventListener('mousemove', (e) => {
    const r = cv.getBoundingClientRect();
    const ms = t0 + ((e.clientX - r.left - PL) / (W - PL - PR)) * (t1 - t0);
    let i = Math.floor((ms - t0) / step);
    i = Math.max(0, Math.min(t.length - 1, i));
    paint(i);
    readout.textContent = opts.daily
      ? `${utcDay(t[i])} ${new Date(t[i]).getUTCFullYear()}  HIGH ${deg(opts.hi[i])}  LOW ${deg(opts.lo[i])}  ${num(opts.precip[i], 1)} MM`
      : `${utcDay(t[i])} ${utcHm(t[i])}Z  ${deg(opts.temp[i])}  ${num(opts.precip[i], 1)} MM${opts.wind ? `  WIND ${num(opts.wind[i])} KM/H` : ''}`;
  });
  cv.addEventListener('mouseleave', () => { paint(null); readout.textContent = opts.daily ? 'HOVER FOR A DAY' : 'HOVER FOR AN HOUR'; });
  return h('div', { class: 'wx-chart-box' }, cv, readout);
}

// ---------------------------------------------------------------- views

const fact = (k, v, cls) => [h('dt', null, k), h('dd', { class: cls || '' }, v)];
const windText = (s, dir, gust) => `${num(s)} KM/H${dir !== null && dir !== undefined ? ` FROM ${compass(dir)}` : ''}${gust ? `, GUSTS ${num(gust)}` : ''}`;

function utcLabel(offset) {
  const m = Math.round(offset / 60), sign = m < 0 ? '-' : '+', a = Math.abs(m);
  return `UTC${sign}${Math.floor(a / 60)}${a % 60 ? `:${String(a % 60).padStart(2, '0')}` : ''}`;
}

function nowView(d) {
  const hr = d.hourly, c = d.current;
  const boardT = clock.now();
  const past = !clock.live && boardT < Date.now() - 1800000;
  let block;
  // Board clock wound back into the last few days: show conditions at that hour.
  const i = past ? hr.time.findIndex((t) => t > boardT) - 1 : -1;
  if (past && i >= 0) {
    block = {
      label: `AT BOARD TIME ${utcDay(hr.time[i])} ${utcHm(hr.time[i])}Z`, temp: hr.temperature_2m[i], code: hr.weather_code[i],
      feels: hr.apparent_temperature[i], hum: hr.relative_humidity_2m[i], wind: hr.wind_speed_10m[i], dir: hr.wind_direction_10m[i],
      gust: hr.wind_gusts_10m[i], pres: hr.pressure_msl[i], cloud: hr.cloud_cover[i], precip: hr.precipitation[i], amber: true,
    };
  } else {
    block = {
      label: `NOW, MODEL TIME ${utcHm(c.time)}Z`, temp: c.temperature_2m, code: c.weather_code, feels: c.apparent_temperature,
      hum: c.relative_humidity_2m, wind: c.wind_speed_10m, dir: c.wind_direction_10m, gust: c.wind_gusts_10m,
      pres: c.pressure_msl, cloud: c.cloud_cover, precip: c.precipitation,
    };
  }
  const marks = [{ t: Date.now(), color: '#ffb300', label: 'NOW' }];
  if (past) marks.push({ t: boardT, color: '#e2fff7', label: 'BOARD', dash: true });
  const dl = d.daily;
  const today = iso(Date.now() + d.utc_offset_seconds * 1000);
  const rows = dl.time.map((t, k) => {
    const day = iso(t + d.utc_offset_seconds * 1000);
    if (day < today) return null;                                    // today onward
    const date = new Date(t + d.utc_offset_seconds * 1000);
    return h('div', { class: 'wx-day' + (day === today ? ' today' : '') },
      h('span', { class: 'd' }, day === today ? 'TODAY' : `${WD[date.getUTCDay()]} ${date.getUTCDate()}`),
      h('span', { class: 'c' }, wmo(dl.weather_code[k])),
      h('span', { class: 't' }, h('b', null, `${num(dl.temperature_2m_max[k])}°`), ` / ${num(dl.temperature_2m_min[k])}°`),
      h('span', { class: 'p' }, dl.precipitation_sum[k] ? `${num(dl.precipitation_sum[k], 1)} MM` : '-'),
      h('span', { class: 'w' }, `${num(dl.wind_gusts_10m_max[k])} KM/H`));
  }).filter(Boolean);
  return [
    h('div', { class: 'wx-now' },
      h('div', { class: 'wx-big' }, h('span', { class: 'num' }, `${num(block.temp, 1)}°C`), h('span', { class: 'wx-cond' }, wmo(block.code))),
      h('div', { class: 'wx-when' + (block.amber ? ' amber' : '') }, block.label)),
    h('dl', { class: 'facts wx-facts' },
      fact('FEELS LIKE', deg(block.feels)),
      fact('WIND', windText(block.wind, block.dir, block.gust)),
      fact('HUMIDITY', `${num(block.hum)}%`),
      fact('PRESSURE', `${num(block.pres)} HPA`),
      fact('CLOUD', `${num(block.cloud)}%`),
      fact('PRECIP', `${num(block.precip, 1)} MM IN THE HOUR`)),
    h('div', { class: 'wx-sub' }, 'TEMPERATURE AND PRECIPITATION, PAST 3 DAYS AND NEXT 7 (UTC)'),
    chart({ t: hr.time, temp: hr.temperature_2m, precip: hr.precipitation, wind: hr.wind_speed_10m, marks }),
    h('div', { class: 'wx-sub' }, 'DAILY (LOCAL DAYS): CONDITIONS, HIGH / LOW, PRECIPITATION, STRONGEST GUST'),
    h('div', { class: 'wx-days' }, rows),
  ];
}

function historyForm() {
  const today = iso(Date.now());
  const boardDay = !clock.live && clock.now() < Date.now() - DAY ? iso(clock.now()) : null;
  const h0 = card.hist || {};
  const from = h('input', { type: 'date', min: FIRST_DAY, max: today, value: h0.from || iso(Date.now() - 7 * DAY) });
  const to = h('input', { type: 'date', min: FIRST_DAY, max: today, value: h0.to || iso(Date.now() - DAY) });
  const run = (f, t) => { from.value = f; to.value = t; loadHistory(f, t); };
  const yearAgo = new Date(); yearAgo.setUTCFullYear(yearAgo.getUTCFullYear() - 1);
  const preset = (label, f, t, title) => h('button', { title, onclick: () => run(f, t) }, label);
  return h('div', { class: 'wx-form' },
    h('div', { class: 'wx-presets' },
      boardDay ? preset('BOARD DAY', boardDay, boardDay, 'The day the board clock is set to') : null,
      preset('YESTERDAY', iso(Date.now() - DAY), iso(Date.now() - DAY)),
      preset('7 DAYS', iso(Date.now() - 7 * DAY), iso(Date.now() - DAY)),
      preset('30 DAYS', iso(Date.now() - 30 * DAY), iso(Date.now() - DAY)),
      preset('12 MONTHS', iso(Date.now() - 365 * DAY), iso(Date.now() - DAY)),
      preset('A YEAR AGO', iso(yearAgo.getTime() - 3 * DAY), iso(yearAgo.getTime() + 3 * DAY), 'The week around this date last year')),
    h('div', { class: 'wx-range' },
      h('label', null, 'FROM'), from, h('label', null, 'TO'), to,
      h('button', { class: 'primary', onclick: () => loadHistory(from.value, to.value) }, 'SHOW')));
}

function historyView(d, from, to) {
  const dl = d.daily;
  const vals = (k) => dl[k].map((v, i) => [v, i]).filter(([v]) => v !== null);
  if (!dl.time.length) return [h('div', { class: 'note' }, 'NO DATA YET FOR THESE DATES. THE REANALYSIS RUNS A FEW DAYS BEHIND.')];
  const maxT = vals('temperature_2m_max').reduce((a, b) => (b[0] > a[0] ? b : a));
  const minT = vals('temperature_2m_min').reduce((a, b) => (b[0] < a[0] ? b : a));
  const means = vals('temperature_2m_mean').map(([v]) => v);
  const rain = vals('precipitation_sum');
  const total = rain.reduce((a, [v]) => a + v, 0);
  const wettest = rain.length ? rain.reduce((a, b) => (b[0] > a[0] ? b : a)) : [0, 0];
  const gusts = vals('wind_gusts_10m_max');
  const gust = gusts.length ? gusts.reduce((a, b) => (b[0] > a[0] ? b : a)) : null;
  const dayOf = (i) => { const t = new Date(dl.time[i] + d.utc_offset_seconds * 1000); return `${t.getUTCDate()} ${MON[t.getUTCMonth()]} ${t.getUTCFullYear()}`; };
  const rainyDays = rain.filter(([v]) => v >= 1).length;
  const out = [
    h('dl', { class: 'facts wx-facts' },
      fact('HIGHEST', `${deg(maxT[0])}  ${dayOf(maxT[1])}`, 'amber'),
      fact('LOWEST', `${deg(minT[0])}  ${dayOf(minT[1])}`),
      means.length ? fact('MEAN', deg(means.reduce((a, b) => a + b, 0) / means.length)) : null,
      fact('PRECIP', `${num(total, 1)} MM IN TOTAL; ${rainyDays} OF ${dl.time.length} DAYS WITH 1 MM OR MORE`),
      wettest[0] ? fact('WETTEST', `${num(wettest[0], 1)} MM  ${dayOf(wettest[1])}`) : null,
      gust ? fact('STRONGEST GUST', `${num(gust[0])} KM/H  ${dayOf(gust[1])}`) : null),
  ];
  if (d.hourly && d.hourly.time.length) {
    const hr = d.hourly;
    out.push(h('div', { class: 'wx-sub' }, 'HOURLY TEMPERATURE AND PRECIPITATION (UTC)'),
      chart({ t: hr.time, temp: hr.temperature_2m, precip: hr.precipitation, wind: hr.wind_speed_10m, marks: [] }));
  } else {
    out.push(h('div', { class: 'wx-sub' }, 'DAILY HIGH AND LOW, AND PRECIPITATION'),
      chart({ t: dl.time.map((t) => t + d.utc_offset_seconds * 1000), hi: dl.temperature_2m_max, lo: dl.temperature_2m_min, precip: dl.precipitation_sum, daily: true, marks: [] }));
  }
  if (dl.time.length <= 62) {
    out.push(h('div', { class: 'wx-sub' }, 'BY DAY (LOCAL DAYS)'),
      h('div', { class: 'wx-days' }, dl.time.map((t, k) => {
        const date = new Date(t + d.utc_offset_seconds * 1000);
        return h('div', { class: 'wx-day' },
          h('span', { class: 'd' }, `${WD[date.getUTCDay()]} ${date.getUTCDate()} ${MON[date.getUTCMonth()]}`),
          h('span', { class: 'c' }, wmo(dl.weather_code[k])),
          h('span', { class: 't' }, h('b', null, `${num(dl.temperature_2m_max[k])}°`), ` / ${num(dl.temperature_2m_min[k])}°`),
          h('span', { class: 'p' }, dl.precipitation_sum[k] ? `${num(dl.precipitation_sum[k], 1)} MM` : '-'),
          h('span', { class: 'w' }, `${num(dl.wind_gusts_10m_max[k])} KM/H`));
      })));
  }
  out.push(h('div', { class: 'wx-src' }, `${d.source}${d.trimmed ? '. THE LATEST DAYS ARE NOT IN THE REANALYSIS YET' : ''}. ${from === to ? from : `${from} TO ${to}`}.`));
  return out;
}

// ---------------------------------------------------------------- card

function render() {
  if (!card) return;
  const { el, pt, tab } = card;
  const d = card.data;
  const head = h('div', { class: 'panel-head' },
    h('span', null, `WEATHER  ${fmtPos(pt, 3)}`),
    h('button', { class: 'x', title: 'Close', onclick: closeWeather }, 'X'));
  const sub = h('div', { class: 'wx-meta' }, d
    ? `ELEVATION ${num(d.elevation)} M  ·  LOCAL TIME ${utcHm(Date.now() + d.utc_offset_seconds * 1000)} ${utcLabel(d.utc_offset_seconds)}`
    : card.error ? '' : 'CONTACTING OPEN-METEO...');
  const tabs = h('div', { class: 'tabs' },
    h('button', { class: tab === 'now' ? 'on' : '', onclick: () => { card.tab = 'now'; render(); } }, 'NOW AND FORECAST'),
    h('button', { class: tab === 'history' ? 'on' : '', onclick: () => { card.tab = 'history'; render(); if (!card.histData && !card.histBusy) loadHistory(card.hist.from, card.hist.to); } }, 'HISTORY'));
  let body;
  if (tab === 'now') {
    body = card.error ? [h('div', { class: 'note red' }, `WEATHER UNAVAILABLE: ${card.error}`)] : d ? nowView(d) : [h('div', { class: 'note' }, 'LOADING...')];
  } else {
    body = [historyForm(),
      card.histError ? h('div', { class: 'note red' }, card.histError)
        : card.histBusy ? h('div', { class: 'note' }, 'LOADING HISTORY...')
          : card.histData ? historyView(card.histData, card.hist.from, card.hist.to) : null];
  }
  const keep = el.querySelector('.panel-body');
  const scroll = keep ? keep.scrollTop : 0;
  el.replaceChildren(head, sub, tabs,
    h('div', { class: 'panel-body' }, body),
    h('div', { class: 'panel-foot' }, 'WEATHER DATA ', h('a', { href: 'https://open-meteo.com/', target: '_blank', rel: 'noopener' }, 'OPEN-METEO.COM'), ' (CC BY 4.0)'));
  if (keep && card.keepScroll) el.querySelector('.panel-body').scrollTop = scroll;
  card.keepScroll = false;
}

async function loadHistory(from, to) {
  if (!card) return;
  const today = iso(Date.now());
  if (!from || !to) return;
  if (from > to) [from, to] = [to, from];
  if (from < FIRST_DAY) from = FIRST_DAY;
  if (to > today) to = today;
  let note = '';
  if ((Date.parse(to) - Date.parse(from)) / DAY + 1 > MAX_SPAN) { from = iso(Date.parse(to) - (MAX_SPAN - 1) * DAY); note = 'RANGE CUT TO A YEAR. '; }
  card.hist = { from, to };
  card.histBusy = true; card.histError = null; card.histData = null;
  render();
  const mine = card;
  try {
    const d = await fetchHistory(card.pt, from, to);
    if (card !== mine) return;
    if (note) d.source = note + d.source;
    card.histData = d;
  } catch (e) {
    if (card !== mine) return;
    card.histError = `HISTORY UNAVAILABLE: ${String(e.message || e).toUpperCase()}`;
  }
  card.histBusy = false;
  render();
}

function pin(pt) {
  if (!map.getSource('cy-wx-pin')) {
    map.addSource('cy-wx-pin', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: 'cy-wx-pin', type: 'circle', source: 'cy-wx-pin',
      paint: { 'circle-radius': 7, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ffb300', 'circle-stroke-width': 2 } }, ANCHOR_OVERLAY);
    map.addLayer({ id: 'cy-wx-pin-dot', type: 'circle', source: 'cy-wx-pin', paint: { 'circle-radius': 2, 'circle-color': '#ffb300' } }, ANCHOR_OVERLAY);
  }
  setData('cy-wx-pin', pt ? [{ type: 'Feature', geometry: { type: 'Point', coordinates: pt }, properties: {} }] : []);
}

export function closeWeather() {
  if (!card) return;
  release(card.el);
  card.el.remove();
  card = null;
  pin(null);
}

/** Open the weather card for a point. tab: 'now' | 'history'. */
export async function openWeather(pt, x, y, tab = 'now') {
  closeWeather();
  const el = h('section', { id: 'wxcard', class: 'panel', 'aria-label': 'Weather at a point' });
  document.body.append(el);
  const boardDay = !clock.live && clock.now() < Date.now() - DAY ? iso(clock.now()) : null;
  card = { pt, tab, el, data: null, error: null, hist: boardDay ? { from: boardDay, to: boardDay } : { from: iso(Date.now() - 7 * DAY), to: iso(Date.now() - DAY) } };
  render();
  const w = el.offsetWidth;
  const top = document.getElementById('topbar').offsetHeight + 10;
  el.style.left = `${Math.max(10, Math.min(window.innerWidth - w - 10, x + 16))}px`;
  el.style.top = `${top}px`;
  makeMovable(el);
  anchor(el, pt);
  pin(pt);
  if (tab === 'history') loadHistory(card.hist.from, card.hist.to);
  const mine = card;
  const t = ++token;
  try {
    const d = await fetchForecast(pt);
    if (card !== mine || t !== token) return;
    card.data = d;
  } catch (e) {
    if (card !== mine) return;
    card.error = String(e.message || e).toUpperCase();
  }
  card.keepScroll = true;
  render();
}

export function initWeather() {
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && card && !document.querySelector('#ctxmenu')) closeWeather(); });
}
