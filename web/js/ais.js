// AIS: live ship positions merged from several free feeds by the local server (see ais.py),
// and a map of where free AIS coverage actually exists. With an AIS logger configured on the server
// (see aislog.py), ships also open from its history, and a board clock set back shows ships then.

import { emit, on, clock } from './state.js';
import { every, stop } from './schedule.js';
import { map, setData } from './globe.js';
import { ANCHOR_OVERLAY, INK } from './basemap.js';
import { setTarget } from './mission.js';
import { setLamp, placePicker, closePicker } from './hud.js';
import { $, h, getJSON, stamp, dmy, fmtPos, toast, clamp, wrapLon } from './util.js';
import { drawPolygon, ringBox, ringAreaKm2 } from './draw.js';

const REFRESH_MS = 10000;
const COVERAGE_REFRESH_MS = 120000;
const ICON_ZOOM = 6;                      // below this, ships are dots
const GLOBAL_BELOW_ZOOM = 3;
const PAST_AFTER_MS = 10 * 60000;         // with a logger, a board clock this far behind shows ships at that time
const PAST_MAX_SQ_DEG = 120;              // the largest view the logger is asked about at once
const TRACK_SPANS = [[6, '6 H'], [24, '24 H'], [168, '7 D'], [720, '30 D']];
const CATEGORY = ['cargo', 'tanker', 'passenger', 'fishing', 'military', 'service', 'leisure', 'other'];
const FEED_NAME = { aisstream: 'AISSTREAM', fintraffic: 'FINTRAFFIC', digitraffic: 'FINTRAFFIC', openwaters: 'OPEN WATERS', pelyr: 'PELYR', logger: 'AIS LOGGER' };
// The credit each feed asks for, for ships whose details came from the logger's recordings.
const FEED_CREDIT = {
  aisstream: 'AIS data from aisstream.io', openwaters: 'Open Waters AIS (https://openwaters.io/ais/)',
  pelyr: 'AIS data from Pelyr (pelyr.com), Pelyr Data Licence 2.0', digitraffic: 'Source: Fintraffic / digitraffic.fi, license CC 4.0 BY',
};

export const CATS = [
  ['CARGO', '#6fdc8c'], ['TANKER', '#ff6b6b'], ['PASSENGER', '#5ac8fa'], ['FISHING', '#ffb347'],
  ['MILITARY / LAW ENFORCEMENT', '#f4f4f4'], ['TUG / SERVICE', '#40e0d0'], ['LEISURE', '#c49cff'], ['OTHER / UNKNOWN', '#8a9ba8'],
];

// Coverage colour by log10 of reports per hour in each cell.
export const COV_STOPS = [[-1, '#123d38'], [0, '#1d6b62'], [1, '#2fa391'], [2, '#8ff5dd'], [3, '#ffd27a']];

const NAV = {
  0: 'UNDER WAY (ENGINE)', 1: 'AT ANCHOR', 2: 'NOT UNDER COMMAND', 3: 'RESTRICTED MANOEUVRABILITY', 4: 'CONSTRAINED BY DRAUGHT',
  5: 'MOORED', 6: 'AGROUND', 7: 'FISHING', 8: 'UNDER WAY (SAIL)', 11: 'TOWING ASTERN', 12: 'PUSHING / TOWING ALONGSIDE', 14: 'AIS-SART ACTIVE',
};

// Maritime Identification Digits: the first three digits of an MMSI give the flag the transponder was registered under.
const MID = (() => {
  const src = '201:ALBANIA|202:ANDORRA|203:AUSTRIA|204,255:PORTUGAL (AZORES/MADEIRA)|205:BELGIUM|206:BELARUS|207:BULGARIA|208:VATICAN|'
    + '209,210,212:CYPRUS|211,218:GERMANY|213:GEORGIA|214:MOLDOVA|215,229,248,249,256:MALTA|216:ARMENIA|219,220:DENMARK|224,225:SPAIN|'
    + '226,227,228:FRANCE|230:FINLAND|231:FAROE ISLANDS|232,233,234,235:UNITED KINGDOM|236:GIBRALTAR|237,239,240,241:GREECE|238:CROATIA|'
    + '242:MOROCCO|243:HUNGARY|244,245,246:NETHERLANDS|247:ITALY|250:IRELAND|251:ICELAND|252:LIECHTENSTEIN|253:LUXEMBOURG|254:MONACO|'
    + '257,258,259:NORWAY|261:POLAND|262:MONTENEGRO|263:PORTUGAL|264:ROMANIA|265,266:SWEDEN|267:SLOVAKIA|268:SAN MARINO|269:SWITZERLAND|'
    + '270:CZECHIA|271:TURKEY|272:UKRAINE|273:RUSSIA|274:NORTH MACEDONIA|275:LATVIA|276:ESTONIA|277:LITHUANIA|278:SLOVENIA|279:SERBIA|'
    + '301:ANGUILLA|303,338,366,367,368,369:UNITED STATES|304,305:ANTIGUA AND BARBUDA|306:CURACAO / SINT MAARTEN|307:ARUBA|308,309,311:BAHAMAS|'
    + '310:BERMUDA|312:BELIZE|314:BARBADOS|316:CANADA|319:CAYMAN ISLANDS|321:COSTA RICA|323:CUBA|325:DOMINICA|327:DOMINICAN REPUBLIC|'
    + '329:GUADELOUPE|330:GRENADA|331:GREENLAND|332:GUATEMALA|334:HONDURAS|336:HAITI|339:JAMAICA|341:ST KITTS AND NEVIS|343:ST LUCIA|'
    + '345:MEXICO|347:MARTINIQUE|348:MONTSERRAT|350:NICARAGUA|351,352,353,354,355,356,357,370,371,372,373,374:PANAMA|358:PUERTO RICO|'
    + '359:EL SALVADOR|361:ST PIERRE AND MIQUELON|362:TRINIDAD AND TOBAGO|364:TURKS AND CAICOS|375,376,377:ST VINCENT AND GRENADINES|'
    + '378:BRITISH VIRGIN ISLANDS|379:US VIRGIN ISLANDS|401:AFGHANISTAN|403:SAUDI ARABIA|405:BANGLADESH|408:BAHRAIN|410:BHUTAN|'
    + '412,413,414:CHINA|416:TAIWAN|417:SRI LANKA|419:INDIA|422:IRAN|423:AZERBAIJAN|425:IRAQ|428:ISRAEL|431,432:JAPAN|434:TURKMENISTAN|'
    + '436:KAZAKHSTAN|437:UZBEKISTAN|438:JORDAN|440,441:SOUTH KOREA|443:PALESTINE|445:NORTH KOREA|447:KUWAIT|450:LEBANON|451:KYRGYZSTAN|'
    + '453:MACAO|455:MALDIVES|457:MONGOLIA|459:NEPAL|461:OMAN|463:PAKISTAN|466:QATAR|468:SYRIA|470,471:UNITED ARAB EMIRATES|472:TAJIKISTAN|'
    + '473,475:YEMEN|477:HONG KONG|478:BOSNIA AND HERZEGOVINA|501:ADELIE LAND|503:AUSTRALIA|506:MYANMAR|508:BRUNEI|510:MICRONESIA|511:PALAU|'
    + '512:NEW ZEALAND|514,515:CAMBODIA|516:CHRISTMAS ISLAND|518:COOK ISLANDS|520:FIJI|523:COCOS ISLANDS|525:INDONESIA|529:KIRIBATI|531:LAOS|'
    + '533:MALAYSIA|536:NORTHERN MARIANA ISLANDS|538:MARSHALL ISLANDS|540:NEW CALEDONIA|542:NIUE|544:NAURU|546:FRENCH POLYNESIA|548:PHILIPPINES|'
    + '550:TIMOR-LESTE|553:PAPUA NEW GUINEA|555:PITCAIRN|557:SOLOMON ISLANDS|559:AMERICAN SAMOA|561:SAMOA|563,564,565,566:SINGAPORE|567:THAILAND|'
    + '570:TONGA|572:TUVALU|574:VIETNAM|576,577:VANUATU|578:WALLIS AND FUTUNA|601:SOUTH AFRICA|603:ANGOLA|605:ALGERIA|609:BURUNDI|610:BENIN|'
    + '611:BOTSWANA|612:CENTRAL AFRICAN REPUBLIC|613:CAMEROON|615:CONGO|616,620:COMOROS|617:CABO VERDE|619:COTE D\'IVOIRE|621:DJIBOUTI|622:EGYPT|'
    + '624:ETHIOPIA|625:ERITREA|626:GABON|627:GHANA|629:GAMBIA|630:GUINEA-BISSAU|631:EQUATORIAL GUINEA|632:GUINEA|633:BURKINA FASO|634:KENYA|'
    + '636,637:LIBERIA|638:SOUTH SUDAN|642:LIBYA|644:LESOTHO|645:MAURITIUS|647:MADAGASCAR|649:MALI|650:MOZAMBIQUE|654:MAURITANIA|655:MALAWI|'
    + '656:NIGER|657:NIGERIA|659:NAMIBIA|660:REUNION|661:RWANDA|662:SUDAN|663:SENEGAL|664:SEYCHELLES|665:ST HELENA|666:SOMALIA|667:SIERRA LEONE|'
    + '668:SAO TOME AND PRINCIPE|669:ESWATINI|670:CHAD|671:TOGO|672:TUNISIA|674,677:TANZANIA|675:UGANDA|676:DR CONGO|678:ZAMBIA|679:ZIMBABWE|'
    + '701:ARGENTINA|710:BRAZIL|720:BOLIVIA|725:CHILE|730:COLOMBIA|735:ECUADOR|740:FALKLAND ISLANDS|745:FRENCH GUIANA|750:GUYANA|755:PARAGUAY|'
    + '760:PERU|765:SURINAME|770:URUGUAY|775:VENEZUELA';
  const out = {};
  for (const part of src.split('|')) {
    const [codes, name] = part.split(':');
    for (const c of codes.split(',')) out[c] = name;
  }
  return out;
})();

function flagOf(mmsi) {
  const s = String(mmsi);
  if (s.length !== 9) return null;
  return MID[s.slice(0, 3)] || null;
}

function typeText(t) {
  if (!t) return 'NOT REPORTED';
  const hz = { 1: ' (HAZARDOUS CAT. X)', 2: ' (HAZARDOUS CAT. Y)', 3: ' (HAZARDOUS CAT. Z)', 4: ' (HAZARDOUS CAT. OS)' };
  const d = t % 10, tens = Math.floor(t / 10);
  const fixed = { 30: 'FISHING', 31: 'TOWING', 32: 'TOWING (LARGE)', 33: 'DREDGING / UNDERWATER OPS', 34: 'DIVING OPS', 35: 'MILITARY OPS',
    36: 'SAILING', 37: 'PLEASURE CRAFT', 50: 'PILOT', 51: 'SEARCH AND RESCUE', 52: 'TUG', 53: 'PORT TENDER', 54: 'ANTI-POLLUTION',
    55: 'LAW ENFORCEMENT', 58: 'MEDICAL TRANSPORT', 59: 'NONCOMBATANT' };
  if (fixed[t]) return fixed[t];
  const base = { 2: 'WING IN GROUND', 4: 'HIGH-SPEED CRAFT', 6: 'PASSENGER', 7: 'CARGO', 8: 'TANKER', 9: 'OTHER' }[tens];
  return base ? base + (hz[d] || '') : `CODE ${t}`;
}

export const ais = { on: false, ships: true, cov: false, hidden: new Set(), moving: false, meta: null, busy: false, error: null, sel: null, covMeta: null,
  past: null, pastNote: null, pastCredits: [], trackHours: null };     // past: the board time the ships are shown at, with a logger

let refreshTimer = null, covTimer = null, moveTimer = null, clockTimer = null, request = 0, lastBox = null, pastKey = null;

/** True while the server has an AIS logger it can reach. */
export function loggerOk() {
  const l = ais.meta && ais.meta.logger;
  return !!l && (l.state === 'ok' || l.state === 'idle');
}

// ---------------------------------------------------------------- icons and layers

function drawIcon(color, moving) {
  const size = moving ? 22 : 14, px = size * 2;
  const cv = document.createElement('canvas');
  cv.width = cv.height = px;
  const g = cv.getContext('2d');
  g.scale(2, 2);
  const c = size / 2;
  g.fillStyle = color; g.strokeStyle = 'rgba(1,6,8,0.9)'; g.lineWidth = 1.2; g.lineJoin = 'round';
  g.beginPath();
  if (moving) {
    g.moveTo(c, 1.5); g.lineTo(c + 5, c + 4); g.lineTo(c + 4, size - 2); g.lineTo(c - 4, size - 2); g.lineTo(c - 5, c + 4); g.closePath();
  } else {
    g.arc(c, c, 4, 0, Math.PI * 2);
  }
  g.fill(); g.stroke();
  return { width: px, height: px, data: g.getImageData(0, 0, px, px).data, url: cv.toDataURL() };
}

const iconUrl = {};
export const shipIcons = iconUrl;            // type icons, for the map key

function addLayers() {
  CATS.forEach(([, color], k) => {
    for (const mv of [true, false]) {
      const id = `ais-${k}${mv ? 'm' : 's'}`;
      const img = drawIcon(color, mv);
      if (mv) iconUrl[k] = img.url;
      if (map.hasImage(id)) map.removeImage(id);
      map.addImage(id, img, { pixelRatio: 2 });
    }
  });
  const empty = { type: 'FeatureCollection', features: [] };
  const colour = ['match', ['get', 'k'], ...CATS.flatMap(([, c], k) => [k, c]), '#8a9ba8'];
  const fade = ['interpolate', ['linear'], ['get', 'a'], 0, 1, 20, 0.75, 60, 0.4];

  const covColour = ['interpolate', ['linear'], ['log10', ['max', ['get', 'r'], 0.1]], ...COV_STOPS.flat()];
  // Half-degree cells are too small to see on the whole globe, so wide views draw each cell as a dot.
  map.addSource('cy-ais-cov-pt', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-ais-cov-pt', type: 'circle', source: 'cy-ais-cov-pt', maxzoom: 4, layout: { visibility: 'none' },
    paint: { 'circle-color': covColour, 'circle-radius': ['interpolate', ['linear'], ['zoom'], 1, 1.6, 4, 3.2], 'circle-opacity': 0.85, 'circle-blur': 0.3 } }, ANCHOR_OVERLAY);
  map.addSource('cy-ais-cov', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-ais-cov', type: 'fill', source: 'cy-ais-cov', minzoom: 4, layout: { visibility: 'none' },
    paint: {
      'fill-color': covColour,
      'fill-opacity': ['interpolate', ['linear'], ['get', 'ago'], 0, 0.55, 24, 0.35, 168, 0.2],
      'fill-antialias': false,
    } }, ANCHOR_OVERLAY);

  map.addSource('cy-ais-track', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-ais-track', type: 'line', source: 'cy-ais-track', filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': INK.amber, 'line-width': 1.4, 'line-opacity': 0.85, 'line-dasharray': [3, 2] } }, 'cy-target');
  map.addLayer({ id: 'cy-ais-track-pt', type: 'circle', source: 'cy-ais-track', filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 2, 'circle-color': INK.amber, 'circle-opacity': 0.8 } }, 'cy-target');

  map.addSource('cy-ais', { type: 'geojson', data: empty, buffer: 32 });
  map.addLayer({ id: 'cy-ais-dot', type: 'circle', source: 'cy-ais', maxzoom: ICON_ZOOM, layout: { visibility: 'none' },
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 1, 1, 4, 1.8, 6, 2.6], 'circle-color': colour, 'circle-opacity': fade } }, 'cy-target');
  map.addLayer({ id: 'cy-ais', type: 'symbol', source: 'cy-ais', minzoom: ICON_ZOOM,
    layout: {
      visibility: 'none',
      'icon-image': ['concat', 'ais-', ['to-string', ['get', 'k']], ['case', ['get', 'mv'], 'm', 's']],
      'icon-rotate': ['case', ['get', 'mv'], ['get', 'h'], 0], 'icon-rotation-alignment': 'map',
      'icon-allow-overlap': true, 'icon-ignore-placement': true,
      'icon-size': ['interpolate', ['linear'], ['zoom'], 6, 0.75, 10, 1, 14, 1.2],
      'text-field': ['step', ['zoom'], '', 10, ['get', 'n']], 'text-font': ['Noto Sans Regular'], 'text-size': 9.5,
      'text-offset': [0, 1.4], 'text-anchor': 'top', 'text-optional': true,
    },
    paint: { 'icon-opacity': fade, 'text-color': INK.white, 'text-halo-color': INK.halo, 'text-halo-width': 1.4, 'text-opacity': fade } }, 'cy-target');

  map.addSource('cy-ais-sel', { type: 'geojson', data: empty });
  map.addLayer({ id: 'cy-ais-sel', type: 'circle', source: 'cy-ais-sel',
    paint: { 'circle-radius': 13, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': INK.amber, 'circle-stroke-width': 1.6 } }, 'cy-target');
}

function applyVisibility() {
  const vis = (v) => (v ? 'visible' : 'none');
  if (map.getLayer('cy-ais-rec')) map.setLayoutProperty('cy-ais-rec', 'visibility', vis(ais.on));
  map.setLayoutProperty('cy-ais', 'visibility', vis(ais.on && ais.ships));
  map.setLayoutProperty('cy-ais-dot', 'visibility', vis(ais.on && ais.ships));
  map.setLayoutProperty('cy-ais-cov', 'visibility', vis(ais.on && ais.cov));
  map.setLayoutProperty('cy-ais-cov-pt', 'visibility', vis(ais.on && ais.cov));
  const filter = ['all', ['!', ['in', ['get', 'k'], ['literal', [...ais.hidden]]]], ais.moving ? ['get', 'mv'] : true];
  map.setFilter('cy-ais', filter);
  map.setFilter('cy-ais-dot', filter);
}

// ---------------------------------------------------------------- data

function viewBox() {
  if (map.getZoom() < GLOBAL_BELOW_ZOOM) return null;
  const b = map.getBounds();
  let w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
  const dx = (e - w) * 0.25, dy = (n - s) * 0.25;
  w -= dx; e += dx; s -= dy; n += dy;
  if (!(e > w) || e - w > 300) return null;
  return [wrapLon(w), clamp(s, -90, 90), wrapLon(e), clamp(n, -90, 90)].map((v) => +v.toFixed(3));
}

/** The visible area, sent so the feeds that cannot take the whole globe can follow it. */
function visibleArea() {
  const b = map.getBounds();
  let w = b.getWest(), e = b.getEast();
  if (e - w >= 360) { w = -180; e = 180; }
  return [wrapLon(w), clamp(b.getSouth(), -85, 85), wrapLon(e), clamp(b.getNorth(), -85, 85)].map((v) => +v.toFixed(3));
}

/** The board time to show ships at, or null for live: only with a logger, and the clock well behind. */
function pastTime() {
  if (clock.live || !loggerOk()) return null;
  const t = clock.now();
  return Date.now() - t > PAST_AFTER_MS ? Math.round(t / 1000) * 1000 : null;
}

const shipFeature = (s) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
  properties: { m: s.mmsi, n: s.name || '', k: Math.max(0, CATEGORY.indexOf(s.category)), h: s.cog || 0, s: s.sog || 0,
    mv: (s.sog || 0) >= 0.8, a: Math.round((s.dt || 0) / 60), p: 1 } });

/** Ships in view at board time t, from this board's records and the logger's. */
async function loadPast(t, mine) {
  const [w, s, e, n] = visibleArea();
  const width = e > w ? e - w : e - w + 360;
  const key = `${Math.round(t / 30000)}|${w},${s},${e},${n}`;
  if (key === pastKey) return;
  if (width * (n - s) > PAST_MAX_SQ_DEG) {
    pastKey = key;
    ais.pastNote = 'ZOOM IN TO SEE SHIPS AT THE BOARD TIME';
    ais.pastCredits = [];
    setData('cy-ais', []);
    return;
  }
  const res = await getJSON(`/api/ais/at?t=${t}&bbox=${[w, s, e, n].join(',')}&win=1800`);
  if (mine !== request || !ais.on) return;
  pastKey = key;
  ais.pastCredits = res.attribution || [];
  ais.pastNote = res.loggerError ? `AIS LOGGER: ${res.loggerError}`
    : res.loggerFrom ? `THIS IS BEFORE THE AIS LOGGER'S RECORDS, WHICH START ${stamp(res.loggerFrom)}`
      : `${res.ships.length.toLocaleString('en-US')} SHIP${res.ships.length === 1 ? '' : 'S'} IN VIEW, EACH WHERE IT REPORTED OR WAS ESTIMATED TO BE`;
  setData('cy-ais', res.ships.map(shipFeature));
}

async function load() {
  if (!ais.on) return;
  const mine = ++request;
  const box = viewBox();
  const q = `view=${visibleArea().join(',')}${box ? `&bbox=${box.join(',')}` : ''}`;
  try {
    const meta = await getJSON(`/api/ais?meta=1&${q}`);
    if (mine !== request || !ais.on) return;
    ais.meta = meta; ais.error = null;
    const t = pastTime(), was = ais.past;
    ais.past = t;
    if (t === null) { ais.pastNote = null; ais.pastCredits = []; pastKey = null; }
    if (ais.ships) {
      if (t !== null) await loadPast(t, mine);
      else setData('cy-ais', `/api/ais?${q}`);
    }
    if ((was === null) !== (t === null)) emit('ais');
    lastBox = box;
  } catch (e) {
    if (mine !== request) return;
    ais.error = e.message;
  }
  const m = ais.meta;
  setLamp('ais', ais.error || (m && m.error) ? 'down' : m && m.status === 'RECEIVING' ? 'ok' : 'busy',
    ais.error || (m && (m.error || `${m.ships} ships, ${m.rate} msg/s`)) || 'connecting');
  render();
}

async function loadCoverage() {
  if (!ais.on || !ais.cov) return;
  try {
    const res = await getJSON('/api/ais/coverage');
    ais.covMeta = { hours: res.hours, cells: res.cells };
    setData('cy-ais-cov', res);
    setData('cy-ais-cov-pt', res.features.map((f) => {
      const [w, s] = f.geometry.coordinates[0][0];
      return { type: 'Feature', geometry: { type: 'Point', coordinates: [w + res.cell / 2, s + res.cell / 2] }, properties: f.properties };
    }));
    render();
  } catch (e) {
    ais.error = e.message;
  }
}

export function setAis(patch) {
  const was = ais.on, hadCov = ais.cov;
  Object.assign(ais, patch);
  applyVisibility();
  stop(refreshTimer); stop(covTimer); covTimer = null;
  if (!ais.on) {
    request += 1;
    ais.past = null; pastKey = null;
    clearShip();
    if (was) fetch('/api/ais', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"action":"stop"}' }).catch(() => {});
    setLamp('ais', '');
    render();
    emit('ais');
    return;
  }
  refreshTimer = every(REFRESH_MS, load);
  if (ais.cov) covTimer = every(COVERAGE_REFRESH_MS, loadCoverage);
  if (!was || 'ships' in patch) load();
  if (ais.cov && (!was || !hadCov)) loadCoverage();
  render();
  emit('ais');
}

// ---------------------------------------------------------------- ships on the globe

export function shipAt(point) {
  if (!ais.on || !ais.ships) return null;
  const pad = map.getZoom() < ICON_ZOOM ? 4 : 9;
  const hit = map.queryRenderedFeatures([[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]], { layers: ['cy-ais', 'cy-ais-dot'] });
  if (!hit.length) return null;
  hit.sort((a, b) => a.properties.a - b.properties.a);
  return hit[0];
}

export function describeShip(f) {
  const p = f.properties;
  return {
    title: p.n || `MMSI ${p.m}`,
    sub: `${CATS[p.k][0]}  ${p.mv ? `${p.s.toFixed(1)} KN` : 'STATIONARY'}  `
      + (p.p ? (p.a ? `REPORT ${p.a} MIN FROM BOARD TIME` : 'AT BOARD TIME') : (p.a ? `${p.a} MIN AGO` : 'NOW')),
  };
}

export function clearShip() {
  ais.sel = null;
  setData('cy-ais-track', []);
  setData('cy-ais-sel', []);
}

const knots = (v) => (v === null || v === undefined ? 'N/A' : `${v.toFixed(1)} KN`);
const ago = (sec) => (sec < 90 ? `${sec} S AGO` : sec < 5400 ? `${Math.round(sec / 60)} MIN AGO` : sec < 172800 ? `${(sec / 3600).toFixed(1)} H AGO` : `${(sec / 86400).toFixed(1)} DAYS AGO`);

function etaText(eta) {
  if (!eta || !eta.Month || !eta.Day) return null;
  const mon = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'][eta.Month - 1];
  if (!mon) return null;
  const hm = eta.Hour < 24 && eta.Minute < 60 ? ` ${String(eta.Hour).padStart(2, '0')}:${String(eta.Minute).padStart(2, '0')}Z` : '';
  return `${String(eta.Day).padStart(2, '0')} ${mon}${hm}`;
}

const spanText = (h) => (h >= 48 ? `${(h / 24).toFixed(1)} DAYS` : `${h.toFixed(1)} H`);

/** Feed names from "feed" or "feed/via" source keys, for HEARD VIA. */
function heardVia(sources) {
  return (sources || []).map((x) => {
    const [src, via] = x.source.split('/');
    const name = FEED_NAME[src] || src.toUpperCase();
    return `${name}${via ? ` (${via.startsWith('station:') ? 'VOLUNTEER STATION' : (FEED_NAME[via] || via.toUpperCase())})` : ''}`;
  }).filter((v, i, a) => a.indexOf(v) === i).join(', ') || null;
}

/** Every name, call sign, IMO and type the ship has broadcast, and its voyages, from the logger. */
function history(s) {
  const when = (a) => `${dmy(a.first)}${dmy(a.last) !== dmy(a.first) ? ` TO ${dmy(a.last)}` : ''}`;
  const ids = s.identities || [], voyages = s.voyages || [];
  return [
    ids.length > 1 ? h('details', null, h('summary', null, `${ids.length} IDENTITIES BROADCAST`),
      h('div', { class: 'ship-hist' }, ids.map((a) => h('div', null,
        h('span', null, a.name || 'NO NAME'), h('span', null, when(a)),
        h('small', null, [a.call ? `CALL ${a.call}` : null, a.imo ? `IMO ${a.imo}` : null, a.type ? typeText(a.type) : null,
          a.reports ? `${a.reports} REPORT${a.reports === 1 ? '' : 'S'}` : null].filter(Boolean).join('  ·  ')))))) : null,
    voyages.length ? h('details', null, h('summary', null, `${voyages.length} VOYAGE${voyages.length === 1 ? '' : 'S'} REPORTED`),
      h('div', { class: 'ship-hist' }, voyages.map((v) => h('div', null,
        h('span', null, v.dest || 'NO DESTINATION'), h('span', null, when(v)),
        h('small', null, [etaText(v.eta) ? `ETA ${etaText(v.eta)}` : null, v.draught ? `DRAUGHT ${v.draught} M` : null].filter(Boolean).join('  ·  ')))))) : null,
  ];
}

export async function openShip(mmsi, x, y, span = ais.trackHours) {
  let s;
  try {
    s = await getJSON(`/api/ais/ship?mmsi=${mmsi}${span ? `&hours=${span}` : ''}`);
  } catch (e) {
    toast(`SHIP: ${e.message}`.toUpperCase(), true);
    return;
  }
  ais.sel = mmsi;
  const pt = [s.lon, s.lat];
  const tr = s.track || [];
  setData('cy-ais-track', tr.length > 1 ? [
    { type: 'Feature', geometry: { type: 'LineString', coordinates: tr.map((p) => [p[2], p[1]]) }, properties: {} },
    ...tr.map((p) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p[2], p[1]] }, properties: {} })),
  ] : []);
  setData('cy-ais-sel', [{ type: 'Feature', geometry: { type: 'Point', coordinates: pt }, properties: {} }]);
  const k = Math.max(0, ['cargo', 'tanker', 'passenger', 'fishing', 'military', 'service', 'leisure', 'other'].indexOf(s.category));
  const flag = flagOf(s.mmsi);
  const size = s.length ? `${s.length} × ${s.beam || '?'} M` : null;
  const fact = (key, val) => (val === null || val === undefined || val === '' ? '' : [h('dt', null, key), h('dd', null, val)]);
  const hours = tr.length > 1 ? ((tr[tr.length - 1][0] - tr[0][0]) / 3600000) : 0;
  const el = $('#picker');
  el.classList.add('wide');
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('span', { style: { color: CATS[k][1] } }, s.name || `MMSI ${s.mmsi}`), h('button', { class: 'x', onclick: () => { closePicker(); clearShip(); } }, 'X')),
    h('div', { class: 'panel-body' },
      h('dl', { class: 'facts' },
        fact('MMSI', String(s.mmsi)),
        fact('IMO', s.imo ? String(s.imo) : null),
        fact('CALL SIGN', s.call),
        fact('FLAG', flag ? `${flag} (FROM MMSI)` : 'UNKNOWN'),
        fact('TYPE', `${typeText(s.type)}`),
        fact('STATUS', NAV[s.nav] || null),
        fact('SPEED', knots(s.sog)),
        fact('COURSE', s.cog !== null && s.cog !== undefined ? `${s.cog.toFixed(1)}°` : null),
        fact('HEADING', s.hdg !== null && s.hdg !== undefined ? `${s.hdg}°` : null),
        fact('DESTINATION', s.dest),
        fact('ETA', etaText(s.eta)),
        fact('SIZE', size),
        fact('DRAUGHT', s.draught ? `${s.draught} M` : null),
        fact('TRANSPONDER', s.cls === 'A' ? 'CLASS A (COMMERCIAL)' : s.cls === 'B' ? 'CLASS B (SMALL CRAFT)' : null),
        fact('POSITION', fmtPos(pt, 4)),
        fact('LAST REPORT', `${stamp(s.t)}  ${ago(s.age)}`),
        fact('HEARD VIA', heardVia(s.sources)),
        fact('TRACK', tr.length > 1 ? `${tr.length} POINTS OVER ${spanText(hours)} (${s.trackSource === 'logger' ? 'FROM THE AIS LOGGER' : 'RECORDED BY THIS BOARD'})` : 'NONE RECORDED YET')),
      loggerOk() ? h('div', { class: 'seg track-span', title: 'How far back to fetch the track from the AIS logger' },
        TRACK_SPANS.map(([v, label]) => h('button', { class: (span || 6) === v ? 'on' : '',
          onclick: () => { ais.trackHours = v; openShip(mmsi, x, y, v); } }, label))) : null,
      history(s),
      h('div', { class: 'links', style: { padding: '0 10px 8px' } },
        h('a', { href: `https://www.marinetraffic.com/en/ais/details/ships/mmsi:${s.mmsi}`, target: '_blank', rel: 'noopener noreferrer' }, 'MARINETRAFFIC'),
        h('a', { href: `https://www.vesselfinder.com/vessels/details/${s.mmsi}`, target: '_blank', rel: 'noopener noreferrer' }, 'VESSELFINDER'),
        s.imo ? h('a', { href: `https://www.equasis.org/`, target: '_blank', rel: 'noopener noreferrer', title: `Search IMO ${s.imo} (free account)` }, 'EQUASIS') : ''),
      h('div', { class: 'i-note' }, 'POSITION AND IDENTITY ARE SELF-REPORTED BY THE SHIP. GPS JAMMING AND SPOOFING ARE COMMON IN CONFLICT AREAS.'),
      s.loggerError ? h('div', { class: 'i-note amber' }, `AIS LOGGER NOT USED: ${s.loggerError}`) : null,
      loggerCredits(s.sources)),
    h('div', { class: 'btnrow' },
      h('button', { class: 'primary', title: 'Search imagery of this position with the selected fleet', onclick: () => { closePicker(); setTarget(pt); toast(`FOCUS DESIGNATED ${fmtPos(pt, 3)}`); } }, 'DESIGNATE FOCUS'),
      tr.length > 1 ? h('button', { title: 'Fit the recorded track in view', onclick: () => {
        const lons = tr.map((p) => p[2]), lats = tr.map((p) => p[1]);
        closePicker();
        map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 120, maxZoom: 12, duration: 1200 });
      } }, 'SHOW TRACK') : ''),
  );
  placePicker(x, y, pt);
}

/** The credits of the feeds the logger heard this ship through. */
function loggerCredits(sources) {
  const credits = [...new Set((sources || []).filter((x) => x.source.startsWith('logger/'))
    .map((x) => FEED_CREDIT[x.source.split('/')[1]]).filter(Boolean))];
  return credits.length ? h('div', { class: 'i-note attrib' }, `AIS HISTORY: ${credits.join(' · ')}`) : null;
}

// ---------------------------------------------------------------- control block

function seg(options, onPick) {
  return h('div', { class: 'seg' }, options.map(([on, label, title, fn]) => h('button', { class: on ? 'on' : '', title, onclick: fn || (() => onPick(label)) }, label)));
}

/** The AIS logger's line in the feed list: only when the server has one configured. */
function loggerRow(l) {
  const [state, detail, title] = {
    ok: ['ok', `HISTORY FROM ${dmy(l.oldest || l.since)}`, `AIS logger: recording since ${l.since ? stamp(l.since) : '?'}, `
      + `holding reports from ${l.oldest ? stamp(l.oldest) : '?'}. Feeds receiving: ${(l.feeds || []).join(', ') || 'none'}.`],
    idle: ['wait', 'NO FEED RECEIVING', 'The AIS logger answers, but none of its feeds is receiving now. Its history is still available.'],
    down: ['bad', l.error || 'UNREACHABLE', `${l.error || 'The AIS logger cannot be reached'}. Check the SSH tunnel. The board's own feeds and recordings are used meanwhile.`],
    off: ['off', 'NOT USED', l.error || 'The AIS logger is switched off.'],
    checking: ['wait', 'CHECKING…', 'Asking the AIS logger how it is.'],
  }[l.state] || ['wait', String(l.state || '').toUpperCase(), ''];
  return h('div', { class: `src ${state}`, title }, h('i'), h('span', { class: 'nm' }, 'AIS LOGGER'), h('span', { class: 'st' }, detail));
}

function statusLine() {
  const m = ais.meta;
  const n = (v) => v.toLocaleString('en-US');
  if (ais.error) return h('div', { class: 'ov-note red' }, `UNAVAILABLE: ${ais.error}`.toUpperCase());
  if (!m) return h('div', { class: 'ov-note amber' }, 'CONNECTING…');
  const lines = [];
  if (m.error) lines.push(h('div', { class: 'ov-note red' }, m.error));
  else if (m.status !== 'RECEIVING') lines.push(h('div', { class: 'ov-note amber' }, 'CONNECTING…'));
  else lines.push(h('div', { class: 'ov-note' }, `${ais.past ? 'NOW: ' : ''}${m.inView !== null ? `${n(m.inView)} IN VIEW  ` : ''}${n(m.ships)} TRACKED  ${m.rate} MSG/S`));
  lines.push(h('div', { class: 'ais-src' }, (m.sources || []).map((s) => {
    const state = s.status === 'RECEIVING' ? 'ok' : s.status === 'STOPPED' ? 'off' : s.error ? 'bad' : 'wait';
    const detail = s.error || (s.status === 'RECEIVING' ? `${s.rate}/S${s.view ? ' (VIEW)' : ''}` : s.status);
    return h('div', { class: `src ${state}`, title: [s.error, s.note].filter(Boolean).join('. ') || s.status },
      h('i'), h('span', { class: 'nm' }, s.label), h('span', { class: 'st' }, detail));
  }), m.logger ? loggerRow(m.logger) : null));
  if (m.attribution && m.attribution.length) lines.push(h('div', { class: 'ov-note attrib' }, m.attribution.join(' · ')));
  if (ais.past) {
    lines.push(h('div', { class: 'ov-note amber' }, `SHIPS AT ${stamp(ais.past)} (THE BOARD CLOCK), FROM THIS BOARD AND THE AIS LOGGER. `
      + `${ais.pastNote || 'LOADING…'}. SET THE CLOCK TO LIVE (L) FOR SHIPS NOW.`));
    if (ais.pastCredits.length) lines.push(h('div', { class: 'ov-note attrib' }, `AIS HISTORY: ${ais.pastCredits.join(' · ')}`));
  }
  if (ais.ships && !ais.past && m.status === 'RECEIVING' && m.since && Date.now() / 1000 - m.since < 600) {
    lines.push(h('div', { class: 'ov-note' }, 'MOVING SHIPS APPEAR WITHIN SECONDS; MOORED ONES WITHIN A FEW MINUTES.'));
  }
  if (ais.cov) {
    const c = ais.covMeta;
    lines.push(h('div', { class: 'ov-note' }, c ? `COVERAGE: ${c.hours < 1 ? `${Math.round(c.hours * 60)} MIN` : `${c.hours.toFixed(1)} H`} RECORDED, ${n(c.cells)} CELLS OF 0.5°. BRIGHTER = MORE REPORTS PER HOUR.` : 'LOADING COVERAGE…'));
  }
  return lines;
}

// ---------------------------------------------------------------- recording areas

let rec = null;                  // /api/ais/areas: recording areas and archive size

/** Recording areas as outlines on the globe (while the AIS layer is on). */
function plotAreas() {
  if (!map.getSource('cy-ais-rec')) {
    map.addSource('cy-ais-rec', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: 'cy-ais-rec', type: 'line', source: 'cy-ais-rec', layout: { visibility: ais.on ? 'visible' : 'none' },
      paint: { 'line-color': '#5ac8fa', 'line-width': 1.2, 'line-dasharray': [5, 3], 'line-opacity': 0.75 } }, ANCHOR_OVERLAY);
  }
  setData('cy-ais-rec', (rec ? rec.areas : []).map((a) => ({ type: 'Feature', properties: { name: a.name },
    geometry: { type: 'Polygon', coordinates: [a.poly || [[a.w, a.s], [a.e, a.s], [a.e, a.n], [a.w, a.n], [a.w, a.s]]] } })));
}

async function loadAreas() {
  try {
    const res = await getJSON('/api/ais/areas');
    rec = res && Array.isArray(res.areas) ? res : null;           // an older server answers with ships instead
  } catch { rec = null; }
  plotAreas();
  render();
}

async function areaCommand(body, done) {
  try {
    const res = await getJSON('/api/ais', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!res || !Array.isArray(res.areas)) throw new Error('the server is out of date: restart it (./run.sh) to record AIS');
    rec = res;
    if (done) toast(done);
  } catch (e) { toast(e.message.toUpperCase(), true, 5000); }
  plotAreas();
  render();
}

function recordView() {
  const [w, s, e, n] = visibleArea();
  if (!(e > w) || (e - w) * (n - s) > (rec ? rec.maxSqDeg : 30)) {
    toast(`ZOOM IN TO RECORD: AT MOST ${rec ? rec.maxSqDeg : 30} SQUARE DEGREES (ABOUT 600 KM ACROSS)`, true, 5000);
    return;
  }
  const name = prompt('Name for this recording area', fmtPos([(w + e) / 2, (s + n) / 2], 1));
  if (name === null) return;
  areaCommand({ action: 'area-add', name, bbox: [w, s, e, n] }, 'RECORDING AIS IN THIS AREA');
}

async function recordDrawn() {
  const max = rec ? rec.maxSqDeg : 30;
  const ring = await drawPolygon('AIS RECORDING AREA', 600);
  if (!ring) return;
  const [w, s, e, n] = ringBox(ring);
  if ((e - w) * (n - s) > max) { toast(`TOO LARGE: THE AREA'S BOUNDING BOX MUST BE AT MOST ${max} SQUARE DEGREES`, true, 5000); return; }
  const name = prompt('Name for this recording area', `${fmtPos([(w + e) / 2, (s + n) / 2], 1)} (${Math.round(ringAreaKm2(ring)).toLocaleString('en')} KM²)`);
  if (name === null) return;
  areaCommand({ action: 'area-add', name, poly: ring }, 'RECORDING AIS IN THE DRAWN AREA');
}

function recordingBlock() {
  const areas = rec ? rec.areas : [];
  const mb = rec ? (rec.bytes / 1e6).toFixed(rec.bytes < 1e7 ? 1 : 0) : '0';
  return h('div', { class: 'ais-rec' },
    h('div', { class: 'grp-head' }, h('b', null, 'RECORDING'),
      h('span', { class: rec && rec.receiving ? 'amber' : '' }, areas.length ? `${rec.receiving ? 'RECEIVING' : 'WAITING'}  ${rec.points.toLocaleString('en')} PTS  ${mb} MB` : 'OFF')),
    areas.map((a) => h('div', { class: 'rec-area', title: `${a.w.toFixed(2)}, ${a.s.toFixed(2)} to ${a.e.toFixed(2)}, ${a.n.toFixed(2)}. Since ${stamp(a.created)}` },
      h('a', { href: '#', onclick: (e) => { e.preventDefault(); map.fitBounds([[a.w, a.s], [a.e, a.n]], { padding: 40, duration: 1200 }); } }, a.name),
      h('span', { class: 'ct' + (a.shipsHour ? '' : ' amber'), title: a.shipsHour ? 'Ships reported in this area in the last hour' : 'No ship has reported here in the last hour: the running feeds may not cover this area' },
        a.shipsHour ? `${a.shipsHour} SHIPS / H` : 'NO REPORTS / H'),
      h('button', { class: 'x', title: 'Stop recording here (the points already saved are kept until they expire)', onclick: () => {
        if (confirm(`Stop recording AIS in ${a.name}?`)) areaCommand({ action: 'area-remove', id: a.id }, 'RECORDING STOPPED');
      } }, 'X'))),
    h('div', { class: 'btnrow' },
      h('button', { title: 'Keep receiving AIS in the visible area, even with no browser open, and keep it for a week', onclick: recordView }, 'RECORD VIEW'),
      h('button', { title: 'Draw the area to record on the globe', onclick: recordDrawn }, 'DRAW AREA')),
    h('div', { class: 'ov-note' }, `RECORDED AIS IS KEPT ${rec ? rec.retainDays : 7} DAYS, SO SENTINEL-1 SHIP DETECTIONS CAN BE COMPARED WITH IT. THE FEEDS STAY ON WHILE ANY AREA IS RECORDING.`));
}

function render() {
  const el = $('#ais-block');
  if (!el) return;
  const toggle = (key, label, title) => [ais[key], label, title, () => setAis({ [key]: !ais[key] })];
  el.replaceChildren(
    h('div', { class: 'row-c ov-head' + (ais.on ? '' : ' off'), style: { '--c': '#5ac8fa' }, title: 'Live ship positions (AIS) from aisstream.io',
      onclick: () => setAis({ on: !ais.on }) },
    h('button', { class: 'lampbtn' + (ais.on ? ' lit' : ''), 'aria-pressed': String(ais.on), title: ais.on ? 'Hide ships' : 'Show ships',
      onclick: (e) => { e.stopPropagation(); setAis({ on: !ais.on }); } }),
    h('span', { class: 'nm' }, 'AIS SHIPPING'),
    h('span', { class: 'tag', title: ais.past ? `Ships at the board clock's time, from the AIS logger` : 'Ships now' }, ais.past ? 'PAST' : 'LIVE')),
    ais.on ? h('div', { class: 'ov-body' },
      h('div', { class: 'ctl' },
        h('span', { class: 'k' }, 'SHOW'),
        seg([toggle('ships', 'SHIPS', 'Ship positions heard in the last hour'), toggle('cov', 'COVERAGE', 'Where reports have been received while this board was recording'),
          toggle('moving', 'MOVING', 'Only ships under way')]),
        h('span', { class: 'k' }, 'TYPES'),
        h('div', { class: 'i-cats' }, CATS.map(([label], k) => h('button', {
          class: ais.hidden.has(k) ? 'off' : '', title: `${label}. Click to ${ais.hidden.has(k) ? 'show' : 'hide'}.`,
          onclick: () => { if (ais.hidden.has(k)) ais.hidden.delete(k); else ais.hidden.add(k); applyVisibility(); render(); emit('ais'); },
        }, h('img', { src: iconUrl[k], alt: label, style: { width: '16px', height: '16px' } }))))),
      statusLine(), recordingBlock())
      : rec && rec.areas.length ? h('div', { class: 'ov-body' }, h('div', { class: 'ov-note amber' }, `RECORDING AIS IN ${rec.areas.length} AREA${rec.areas.length > 1 ? 'S' : ''} (${rec.points.toLocaleString('en')} POINTS)`)) : '',
  );
}

export function initAis() {
  addLayers();
  render();
  loadAreas();
  every(60000, loadAreas, { when: () => ais.on || (rec && rec.areas.length), background: true });     // recording runs on the server
  document.addEventListener('ais-areas', loadAreas);
  // With a logger, moving the board clock well into the past shows ships at that time.
  on('clock', () => {
    if (!ais.on || (!loggerOk() && ais.past === null)) return;
    clearTimeout(clockTimer);
    clockTimer = setTimeout(load, 300);
  });
  map.on('moveend', () => {
    if (!ais.on || !ais.ships) return;
    clearTimeout(moveTimer);
    moveTimer = setTimeout(() => {
      const box = viewBox();
      if (ais.past !== null || JSON.stringify(box) !== JSON.stringify(lastBox) || box === null) load();
      else getJSON(`/api/ais?meta=1&view=${visibleArea().join(',')}`).catch(() => {});     // let view-following feeds move
    }, 400);
  });
}
