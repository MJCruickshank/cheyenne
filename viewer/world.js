import {worldClouds} from './world-clouds.js';
import {worldImagery} from './world-imagery.js';
import {worldBorders} from './world-borders.js';
import {orbits} from './orbits.js';
import {worldArea} from './world-area.js';
import {cameraControls,fitFlight,projector} from './perspective.js';
import {initGlobe, map, setGridVisible, updateNight} from './globe.js';
import {S} from './state.js';
import {flatFrame,inspector,trackFrame} from './inspect.js';
import {nearbyPanel} from './nearby.js';
import {tr} from './i18n.js';
import {$, clamp, h, hms, dmy, nightPolygon} from './util.js';
import {flightLinks,anomaly, anomalyText, circling, countVisible, craftMatches, currentFeeds, flagOrder, flightData, lastText, optionalLayers, positions, registration, staleText, trafficLayer, trafficPosition, turnText, unclassified} from './traffic.js';

const host = $('#map');
const simple = new URLSearchParams(location.search).has('simple');
const options = $('#world-options');
const toggle = $('#world-toggle');
function panel(open) {
  document.body.classList.toggle('globe-only',!open);
  toggle.setAttribute('aria-expanded',String(open));
  toggle.textContent = open ? 'Hide' : 'Show';
  options.hidden = !open;
}
toggle.onclick = () => panel(options.hidden);
$('#world-regions').onclick = () => {panel(true); options.scrollTop = 0;};
$('#world-layers').onclick = () => {
  panel(true);
  const top = options.getBoundingClientRect().top;
  options.scrollTop += craft.getBoundingClientRect().top - top - 32;
};
const regions = [...document.querySelectorAll('#regions a')].map(link => ({
  link, code:link.dataset.code, center:[+link.dataset.lon,+link.dataset.lat], reports:[], sources:[]
}));
const layers = new Map([['aviation','Aircraft'],['maritime','Ships'],['hazards','Hazards']]);
const disabled = new Set(optionalLayers);
const craft = h('select',{id:'craft','aria-label':tr('craftFilter','en'),onchange:refresh});
for (const [value,label] of [['all','allCraft'],['exclude','excludeCivilian'],['civilian','civilianOnly'],
                              ['military','militaryOnly'],['unknown','unknownOnly']]) {
  craft.add(new Option(tr(label,'en'),value));
}
$('#layers').before(craft);
const counters = new Map();
const drawWorldCountries = worldBorders(host,() => view,() => currentTrack,read,draw);
const drawTraffic = trafficLayer(host, show, (locate,visible) => {
  const counts = countVisible(visible,locate);
  if (!currentTrack) for (const [name,n] of observationCounts) counts[name] = n;
  for (const [key,label] of counters) {
    const value = String(counts[key] || 0);
    if (label.textContent !== value) label.textContent = value;
  }
},drawWorldCountries);
const origin = regions.length === 1 ? regions[0].center : [0,20];
let points = [], traffic = new Map(), view;
const observationCounts = new Map();
let observations = [], expiresAt = Infinity;
const limits = h('div',{id:'world-limits'});
host.append(limits);
let showLimits = true, limitsExpire = Infinity;
let grid = true, night = true;
let loading = false, selectedFlag = '', hideStale = false;
let currentTrack, focusLoop;
let detailRegions = new Set();
let satellites = [];
const area = worldArea(host,regions,refresh);
const orbitView = orbits({
  host,region:{center:origin},getRows:() => satellites,getMap:() => view,getObserver:() => area.center() || view?.center(),
  node:(tag,text,cls) => h(tag,cls ? {class:cls} : null,text),
  button:(text,fn,cls) => h('button',{onclick:fn,class:cls || ''},text),
  close:() => $('#detail').close(),
  popup(box) {
    detailRegions = new Set(regions.filter(r => r.orbits?.length));
    $('#rows').replaceChildren(box);
    $('#detail').showModal();
    $('#detail').scrollTop = 0;
  }
});
const inspection = inspector(host,{
  start:() => view.save(),
  map(row,loop,fit) {
    currentTrack = row;
    focusLoop = loop;
    if (fit) view.fit(trackFrame(host,row,loop));
    draw();
  },
  end() {
    currentTrack = null;
    view.restore();
    draw();
  },
  details:row => show(row.id,null,true),
  nearby:showArea
});
document.addEventListener('keydown',e => {
  if (e.key === 'Escape' && !$('#detail').open) inspection.close();
});

function showArea(row) {
  detailRegions = new Set(regions);
  const rows = $('#rows');
  const panel = nearbyPanel(row,points,regions.flatMap(r => r.sources),other => show(other.id));
  rows.replaceChildren(h('article',null,h('strong',null,row.title),panel));
  $('#detail').showModal();
  $('#detail').scrollTop = 0;
}

function date(seconds) {
  return dmy(seconds*1000) + ' ' + hms(seconds*1000) + ' UTC';
}

function show(id, ids, detailsOnly = false) {
  const match = new Set(ids || [id]);
  const rows = $('#rows');
  rows.replaceChildren();
  if (match.size > 1) {
    rows.append(h('p', {class:'group-total'}, match.size + ' reports in this area'));
  }
  const group = points.filter(r => match.has(r.id));
  if (!detailsOnly && group.length === 1 && group[0].track?.length >= 2 && currentTrack?.id !== id) {
    $('#detail').close();
    inspection.start(group[0]);
    return;
  }
  detailRegions = new Set(group.map(row => row.region));
  group.sort((a,b) => flagOrder(b) - flagOrder(a));
  let index = 0;
  const more = h('button',{id:'world-more',onclick:append});
  function append() {
    more.remove();
    const end = Math.min(index+24,group.length);
    for (;index<end;index++) addReport(group[index]);
    if (index < group.length) {
      more.textContent = 'Show more / ' + (group.length-index) + ' left';
      rows.append(more);
    }
  }
  append();
  function addReport(row) {
    const xy = row.geometry.coordinates;
    if (row.metric === 'location') {
      rows.append(h('article',null,h('strong',null,row.title),
        h('p',null,tr(row.category,'en'),' / ',row.source),
        h('p',null,xy[1].toFixed(4) + ', ' + xy[0].toFixed(4)),
        row.category === 'navaids' && h('p',null,tr('radioNote','en')),
        h('button',{onclick:() => {$('#detail').close();inspection.close();view.focus(xy);}},'Locate'),
        h('button',{onclick:() => showArea(row)},'Nearby'),
        h('a',{href:row.region.link.href},'Open ' + row.region.code)));
      return;
    }
    const source = row.provider;
    const ship = row.category === 'maritime';
    const details = [row.classification, row.model, !ship && row.role, flightData(row),
      Number.isFinite(row.heading) && row.heading + '\u00b0'];
    const flag = row.flag && row.flag !== 'unknown' ? 'Reported flag' : 'Flag indicated by MMSI';
    rows.append(h('article', null, h('strong', null, row.title),
      row.stale && h('p',{class:'track-last'},staleText(row)),
      row.last_seen && h('p',{class:'track-last'},lastText(row)),
      row.last_seen && h('p',null,tr('lostNote','en')),
      unclassified(row) && h('p',{class:'unknown-note'},'? ',tr('unclassified','en'),' / ',tr('unknownNote','en')),
      row.missing_feed && h('p',{class:'anomaly-note'},anomalyText(row)),
      row.missing_feed && h('p',null,'Receiver coverage and report times can differ.'),
      circling(row) && h('p',{class:'circling-note'},turnText(row)),
      h('p', null, details.filter(Boolean).join(' / ')),
      ship && h('p',null,'Vessel type / ',row.role || 'unknown',' / ',row.identity),
      ship && h('p',null,flag,' / ',registration(row)),
      !ship && row.registration && h('p',null,'Registration / ',row.registration),
      row.metric === 'transport' && h('p',null,'Owner or operator / ',row.operator || 'unknown'),
      row.receiver && row.receiver !== 'unknown' && h('p',null,'Receiver source / ',row.receiver),
      row.basis && h('p',null,row.basis),
      h('p', null, currentFeeds(row) || source.name, ' / ', date(row.time)),
      h('p', null, xy[1].toFixed(4) + ', ' + xy[0].toFixed(4)),
      row.track && !detailsOnly && h('button',{onclick:() => show(row.id)},'View track'),
      row.metric === 'transport' && !row.track && h('p',null,'No continuous track is available for this position.'),
      h('button', {onclick:() => { $('#detail').close(); inspection.close(); view.focus(xy); }}, 'Locate'),
      row.metric === 'transport' && h('button',{onclick:() => showArea(row)},'Nearby'),
      h('a', {href:row.region.link.href}, 'Open ' + row.region.code)));
    flightLinks.details(rows.lastElementChild,row);
  }
  rows.parentElement.scrollTop = 0;
  $('#detail').showModal();
}

function drawLimits(width,height) {
  limits.replaceChildren();
  limitsExpire = Infinity;
  if (!showLimits || currentTrack) return;
  const now = Math.floor(Date.now()/1000);
  const sectors = new Map();
  for (const region of regions) {
    const data = region.airspace;
    if (!data?.firs?.length) continue;
    const source = data.sources.find(s => s.id === 'faa-index');
    const fresh = !region.failed && active(source,now) && now >= source.success;
    if (fresh) limitsExpire = Math.min(limitsExpire,source.success+(source.max_age || source.interval*2+120)+1);
    for (const sector of data.firs) {
      let notice = false;
      for (const row of data.notices) {
        if (row.whole_fir !== sector.code || row.source !== 'faa-index' || row.status === 'cancelled') continue;
        if (row.starts > now) limitsExpire = Math.min(limitsExpire,row.starts);
        else if (Number.isFinite(row.starts) && (row.permanent || now < row.ends)) {
          if (!row.permanent) limitsExpire = Math.min(limitsExpire,row.ends);
          notice = fresh && row.status !== 'unknown' ? 'current' : 'check';
          if (notice === 'current') break;
        }
      }
      const previous = sectors.get(sector.code);
      if (!previous || notice === 'current' || (notice && !previous.notice)) {
        sectors.set(sector.code,{region,sector,notice});
      }
    }
  }
  for (const {region,sector,notice} of sectors.values()) {
    const current = notice === 'current';
    const {type,coordinates} = sector.geometry;
    const rings = type === 'Polygon' ? coordinates : coordinates.flat();
    const paths = rings.map(ring => ring.map(xy => view.project(xy)));
    const points = paths.flat();
    if (!points.length || points.some(([x,y]) => !Number.isFinite(x+y) || x === -1 && y === -1)) continue;
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
    if (right-left < 70 || right < 0 || left > width || top > height || bottom < 0) continue;
    const layer = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path = document.createElementNS(layer.namespaceURI,'path');
    path.setAttribute('d',paths.map(ring => 'M' + ring.join(' ') + 'Z').join(' '));
    path.setAttribute('fill-rule','evenodd');
    layer.append(path);
    const link = h('a',{href:region.link.href,title:sector.attribution,
      style:{left:Math.max(82,Math.min(width-82,(left+right)/2))+'px',
             top:Math.max(74,Math.min(height-50,bottom+15))+'px'}},
      (current ? 'US ban on certain flights' : notice ? 'Check US notice' : 'Flight region') + ' / ' + sector.code);
    if (current) {layer.classList.add('in-force');link.classList.add('in-force');}
    limits.append(layer,link);
  }
}

function draw() {
  if (!view || host.classList.contains('moving') || document.hidden) return;
  if (!currentTrack) area.draw(view);
  orbitView.draw();
  const w = host.clientWidth, height = host.clientHeight;
  drawLimits(w,height);
  const visible = ([x,y]) => x >= 0 && x <= w && y >= 0 && y <= height;
  const place = (x,y) => ({left:x + 'px', top:y + 'px'});
  const pins = document.createDocumentFragment(), marks = document.createDocumentFragment();
  observationCounts.clear();
  if (currentTrack) {
    $('#pins').replaceChildren();
    $('#points').replaceChildren();
    const frame = trackFrame(host,currentTrack,focusLoop);
    const occupied = view.camera ? [view.camera.reserve(frame.top)] : [];
    drawTraffic(traffic,view.project,frame.top,height-frame.bottom,null,occupied,currentTrack,view.zoomRatio());
    return;
  }
  const clusters = [], cells = new Map();
  const stride = Math.ceil(w/26)+3;
  for (const row of observations) {
    const p = view.project(row.geometry.coordinates);
    if (!visible(p) || p[1] < 50 || p[1] > height-16) continue;
    const [x,y] = p;
    observationCounts.set(row.category,(observationCounts.get(row.category) || 0)+1);
    const cell = Math.floor(y/26)*stride+Math.floor(x/26);
    let near;
    for (let a=-1;a<=1 && !near;a++) for (let b=-1;b<=1 && !near;b++) {
      near = cells.get(cell+a*stride+b)?.find(c => (c.x-x)**2+(c.y-y)**2 < 676);
    }
    if (near) near.ids.push(row.id);
    else {
      const entry = {x,y,ids:[row.id],title:row.title};
      if (!cells.has(cell)) cells.set(cell,[]);
      cells.get(cell).push(entry);
      clusters.push(entry);
    }
  }
  for (const {x,y,ids,title} of clusters) {
    const many = ids.length > 1;
    marks.append(h('button', {class:'observation', style:place(x,y),
      'aria-label':many ? ids.length + ' reports' : title, onclick:() => show(ids[0],ids)},
      h('b', null, many ? ids.length : '')));
  }
  const used = [];
  const controls = $('#controls');
  const minY = controls.offsetTop + controls.offsetHeight + 24;
  const maxY = $('#attribution').offsetTop - 30;
  const offsets = [[0,-53],[50,-42],[-50,-42],[0,53],[53,0],[-53,0],[50,45],[-50,45]];
  for (const region of regions) {
    if (!area.contains(region.center)) continue;
    const p = view.project(region.center);
    if (!visible(p) || minY > maxY || w < 46) continue;
    const [x,y] = p;
    for (const [dx,dy] of offsets) {
      const left = Math.max(23,Math.min(x+dx,w-23));
      const top = Math.max(minY,Math.min(y+dy,maxY));
      const distance = Math.hypot(x-left,y-top);
      if (distance < 35 || used.some(([a,b]) => Math.abs(a-left)<46 && Math.abs(b-top)<46)) continue;
      used.push([left,top]);
      const style = {...place(left,top),'--leader':distance+'px','--angle':Math.atan2(y-top,x-left)+'rad'};
      pins.append(h('a',{class:'region-pin',style,href:region.link.href,
        'aria-label':region.link.textContent},h('span',null,region.code)));
      break;
    }
  }
  const reserved = used.map(([x,y]) => ({left:x-23,right:x+23,top:y-23,bottom:y+23}));
  if (view.camera) reserved.push(view.camera.reserve(controls.offsetTop+controls.offsetHeight+8));
  $('#pins').replaceChildren(pins);
  $('#points').replaceChildren(marks);
  drawTraffic(traffic,view.project,50,height-16,null,reserved,null,view.zoomRatio());
}

function active(source, now) {
  return source?.success && !source.error && now <= source.success + (source.max_age || source.interval*2 + 120);
}

function reportKey(row) {
  if (row.metric === 'location') {
    return JSON.stringify([row.category,row.source,row.title,row.geometry.coordinates]);
  }
  if (row.metric === 'transport') {
    const id = (row.identity || '').toUpperCase();
    if (row.category === 'maritime' ? /^MMSI \d{9}$/.test(id) : /^ICAO [0-9A-F]{6}$/.test(id)) return id;
  }
  return row.id;
}

function refresh() {
  const now = Math.floor(Date.now()/1000);
  expiresAt = Infinity;
  const expire = time => { if (time > now && time < expiresAt) expiresAt = time; };
  const items = new Map();
  const credits = new Map();
  const reporting = new Set();
  const limited = new Set();
  for (const region of regions) {
    const byId = new Map(region.sources.map(s => [s.id,s]));
    for (const row of region.locations || []) {
      layers.set(row.category,tr(row.category,'en'));
      items.set(reportKey(row),{...row,region});
    }
    if (region.limited) limited.add(region.code);
    for (const source of region.sources) {
      if (source.success) expire(source.success+(source.max_age || source.interval*2+120)+1);
      if (active(source,now)) reporting.add(source.category);
      if (source.error === 'HTTP 429') limited.add(source.name);
    }
    for (let row of region.reports) {
      const provider = byId.get(row.source);
      if (!provider || row.precision !== 'point' || row.geometry?.type !== 'Point') continue;
      const xy = row.geometry.coordinates;
      if (!Array.isArray(xy) || xy.length !== 2 || !xy.every(Number.isFinite) ||
          Math.abs(xy[0]) > 180 || Math.abs(xy[1]) > 90) continue;
      if (!Number.isFinite(row.time)) continue;
      if (row.time > now) {expire(row.time);continue;}
      if (row.category === 'aviation' || row.category === 'maritime' || row.ground) {
        if (row.metric !== 'transport') continue;
        row = trafficPosition(row,provider,now,region.showSavedTraffic,region.failed);
        if (!row) continue;
        if (!row.stale && provider.max_age) expire(row.time+provider.max_age+1);
        if (row.circling?.expires) expire(row.circling.expires+1);
        credits.set(provider.name,provider.url);
        for (const id of [...(row.feeds || []),row.comparison_feed,row.missing_feed]) {
          const feed = byId.get(id);
          if (feed) credits.set(feed.name,feed.url);
        }
      }
      if (!layers.has(row.category)) layers.set(row.category,tr(row.category,'en'));
      const key = reportKey(row);
      const old = items.get(key);
      if (!old || (old.stale && !row.stale) || (!!old.stale === !!row.stale && old.time < row.time)) {
        items.set(key,{...row,region,provider});
      }
    }
  }
  const live = new Set([...items.values()].filter(r => r.category === 'aviation' || r.ground).map(r => r.identity));
  for (const region of regions) {
    for (const row of region.lastSeen || []) {
      if (row.expires <= now || live.has(row.identity)) continue;
      expire(row.expires);
      const provider = region.sources.find(s => s.id === row.source);
      if (!provider) continue;
      layers.set('lastSeen','Last seen');
      const old = items.get(row.identity);
      if (!old || old.time < row.time) items.set(row.identity,{...row,region,provider,category:'lastSeen'});
    }
  }
  const available = area.filter([...items.values()]);
  const choice = craft.value;
  const matching = available.filter(row => craftMatches(row,choice));
  const included = row => !hideStale || !row.stale;
  points = matching.filter(included);
  observations = selectedFlag ? [] : points.filter(r =>
    r.metric !== 'transport' && r.metric !== 'location' && !disabled.has(r.category));
  inspection.sync(points);
  const flagged = {anomaly:matching.filter(anomaly),circling:matching.filter(circling)};
  const selected = (selectedFlag ? flagged[selectedFlag] : matching).filter(r =>
    (r.metric === 'transport' || r.metric === 'location') && !disabled.has(r.category));
  traffic = positions(selected.filter(included));
  const panel = $('#layers');
  panel.replaceChildren();
  flightLinks.controls(panel,regions.flatMap(r => r.flightLayers || []),refresh);
  if (regions.some(r => r.airspace?.firs?.length)) {
    const toggle = h('button',{'aria-pressed':String(showLimits),onclick:() => {
      showLimits = !showLimits;
      toggle.setAttribute('aria-pressed',String(showLimits));
      draw();
    }},'Flight restrictions');
    panel.append(toggle);
  }
  counters.clear();
  const catalog = new Map();
  for (const region of regions) for (const row of region.orbits || []) {
    const old = catalog.get(row.norad);
    if (!old || old.epoch < row.epoch) catalog.set(row.norad,row);
  }
  satellites = [...catalog.values()].sort((a,b) => a.name.localeCompare(b.name));
  orbitView.controls(panel,regions.some(r => Array.isArray(r.orbits)));
  if (regions.some(region => region.showSavedTraffic)) {
    panel.append(h('button',{dataset:{category:'hide-stale'},'aria-pressed':String(hideStale),
      onclick:() => {
        hideStale = !hideStale;
        refresh();
        panel.querySelector('[data-category="hide-stale"]').focus({preventScroll:true});
      }},tr('hideStale','en')));
  }
  if (available.some(r => r.track?.length >= 2 && !r.last_seen)) {
    const toggle = h('button',{dataset:{category:'tracks'},
      'aria-pressed':String(document.body.classList.contains('all-tracks')),
      onclick:() => {
        toggle.setAttribute('aria-pressed',String(document.body.classList.toggle('all-tracks')));
        draw();
      }},'All tracks');
    panel.append(toggle);
    const automatic = h('button',{dataset:{category:'zoom-tracks'},
      'aria-pressed':String(!document.body.classList.contains('no-auto-tracks')),
      onclick:() => {
        automatic.setAttribute('aria-pressed',String(!document.body.classList.toggle('no-auto-tracks')));
        draw();
      }},'Tracks on zoom');
    panel.append(automatic);
  }
  function tally(key,count,available,empty) {
    const label = h('b',{title:'In view'},count || (available ? '0' : empty));
    if (count || available) counters.set(key,label);
    return label;
  }
  for (const [category,label] of layers) {
    const count = available.filter(r => r.category === category).length;
    const on = !selectedFlag && !disabled.has(category);
    panel.append(h('button', {disabled:!count, 'aria-pressed':String(on), dataset:{category},
      onclick:() => {
        selectedFlag = '';
        if (on) disabled.add(category); else disabled.delete(category);
        refresh();
        panel.querySelector('[data-category="' + category + '"]').focus({preventScroll:true});
      }}, label, tally(category,count,reporting.has(category),'No data')));
  }
  const compared = regions.some(r => r.comparedAt) && reporting.has('aviation');
  function flagButton(key,label,counter,available) {
    const on = selectedFlag === key;
    const count = flagged[key].length;
    panel.append(h('button', {disabled:!count && !on,'aria-pressed':String(on),
      dataset:{category:key},onclick:() => {
        selectedFlag = on ? '' : key;
        refresh();
        panel.querySelector('[data-category="' + key + '"]').focus({preventScroll:true});
      }},label,tally(counter,count,available,'--')));
  }
  if (compared || flagged.anomaly.length || selectedFlag === 'anomaly' || regions.some(r => r.sources.filter(s => s.category === 'aviation').length > 1)) {
    flagButton('anomaly','! Anomalies','anomaly',reporting.has('aviation') || reporting.has('maritime'));
  }
  if (flagged.circling.length || selectedFlag === 'circling') {
    flagButton('circling','\u21bb Loitering','circling',true);
  }
  const times = regions.map(r => r.generated).filter(Number.isFinite);
  const failed = regions.filter(r => r.failed).map(r => r.code);
  const reports = selected.filter(r => r.metric === 'transport' && !r.last_seen);
  const aged = reports.filter(r => r.stale).length;
  const status = aged === reports.length && !hideStale ? 'Stale positions' :
    (reports.length - aged) + ' current / ' + aged + ' stale' + (hideStale ? ' ' + tr('hidden','en') : '');
  $('#status').textContent = [aged && status,
    limited.size && 'Rate limit (HTTP 429) / ' + [...limited].join(', '),
    times.length && 'Updated ' + date(Math.min(...times)),
    failed.length && 'Cannot update ' + failed.join(', ')].filter(Boolean).join(' / ');
  const attribution = $('#attribution');
  attribution.replaceChildren('Natural Earth');
  if (credits.has('Open Waters AIS') || credits.has('adsb.lol')) {
    credits.set('ODbL','https://opendatacommons.org/licenses/odbl/1-0/');
  }
  for (const [name,url] of credits) {
    const link = /^https:\/\//i.test(url) ? h('a',{href:url,target:'_blank',rel:'noreferrer noopener'},name) : name;
    attribution.append(' / ',link);
  }
  draw();
}

async function read(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(),25000);
  try {
    const res = await fetch(url,{signal:controller.signal,cache:'no-store',mode:'same-origin',redirect:'error'});
    if (!res.ok) throw res;
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

async function load(region) {
  try {
    const url = region.link.href;
    const latest = await read(url + 'data/latest.json');
    if (latest.version !== 1 || !/^data\/snapshots\/[0-9a-f]{16}\.json$/.test(latest.snapshot)) throw Error();
    const changed = latest.snapshot !== region.snapshot;
    if (changed) {
      const data = await read(url + latest.snapshot);
      if (data.version !== 1 || !Array.isArray(data.events) || !Array.isArray(data.sources)) throw Error();
      region.bounds = data.region?.bbox;
      region.comparedAt = data.compared_at;
      region.showSavedTraffic = data.region?.show_saved_traffic === true;
      region.flightLayers = data.flight_layers;
      region.reports = data.events.concat(data.ground || []);
      region.locations = data.locations;
      region.orbits = Array.isArray(data.orbits) ? data.orbits : null;
      region.airspace = data.airspace;
      region.lastSeen = data.last_seen;
      region.sources = data.sources;
      region.snapshot = latest.snapshot;
    }
    const update = changed || region.failed || latest.generated !== region.generated;
    region.generated = latest.generated;
    region.failed = false;
    region.limited = false;
    return update;
  } catch (error) {
    region.failed = true;
    region.limited = error.status === 429;
    if (region.snapshot && (error.status === 401 || error.status === 403)) {
      Object.assign(region,{reports:[],sources:[],locations:[],lastSeen:[],orbits:null,
        flightLayers:null,snapshot:null,generated:null,comparedAt:null,showSavedTraffic:false,airspace:null});
      if (detailRegions.has(region)) {
        $('#detail').close();
        $('#rows').replaceChildren();
        detailRegions.clear();
      }
      if (currentTrack?.region === region) {
        inspection.close();
        $('#track-card').removeAttribute('aria-label');
      }
      refresh();
    }
    return true;
  }
}

async function reload() {
  if (loading || document.hidden) return;
  loading = true;
  let next = 0, pending;
  async function worker() {
    while (next < regions.length && !document.hidden) {
      const changed = await load(regions[next++]);
      if (changed && !pending) pending = setTimeout(() => {
        pending = null;
        refresh();
      },250);
    }
  }
  try {
    await Promise.all(regions.slice(0,3).map(worker));
    if (pending || !regions.length) refresh();
  } finally {
    clearTimeout(pending);
    loading = false;
  }
}

let frame;
function scheduleDraw() {
  if (!frame) frame = requestAnimationFrame(() => {frame = null;draw();});
}
function moving() {
  host.classList.add('moving');
}
function settled() {
  host.classList.remove('moving');
  scheduleDraw();
}

function flat(land) {
  const element = (name,cls) => {
    const tag = document.createElementNS('http://www.w3.org/2000/svg',name);
    tag.setAttribute('class',cls);
    tag.setAttribute('vector-effect','non-scaling-stroke');
    return tag;
  };
  const path = ring => 'M' + ring.join(' ') + 'Z';
  const svg = element('svg','world');
  svg.id = 'flat';
  const coast = element('path','land'), lines = element('path','grid'), shade = element('path','shade');
  coast.setAttribute('d',land.coordinates.flat().map(path).join(''));
  let d = '';
  for (let x = -180; x <= 180; x += 15) d += 'M' + x + ' -90v180';
  for (let y = -90; y <= 90; y += 15) d += 'M-180 ' + y + 'h360';
  lines.setAttribute('d',d);
  svg.append(coast,shade,lines);
  $('#globe').after(svg);
  let center = [0,0], zoom = 1, start, scale, dx, dy, saved, shadeMinute, paintFrame;
  function paint() {
    scale = Math.min(svg.clientWidth/360,svg.clientHeight/180)*zoom;
    dx = svg.clientWidth/2-center[0]*scale;
    dy = svg.clientHeight/2+center[1]*scale;
    for (const el of svg.children) el.setAttribute('transform','translate(' + dx + ' ' + dy + ') scale(' + scale + ' ' + -scale + ')');
    const minute = night ? Math.floor(Date.now()/60000) : -1;
    if (minute !== shadeMinute) {
      shadeMinute = minute;
      shade.setAttribute('d',night ? path(nightPolygon(Date.now()).geometry.coordinates[0]) : '');
    }
    lines.style.display = grid ? '' : 'none';
    scheduleDraw();
  }
  const fingers = new Map();
  let dragged = false;
  const listeners = new AbortController();
  const events = {signal:listeners.signal};
  function gesture() {
    const [a,b = a] = fingers.values();
    const {left,top,width,height} = svg.getBoundingClientRect();
    return {x:(a[0]+b[0]-width)/2-left,y:(a[1]+b[1]-height)/2-top,
      distance:Math.max(1,Math.hypot(a[0]-b[0],a[1]-b[1]))};
  }
  function anchor() {
    const {x,y,distance} = gesture();
    start = {x,y,distance,zoom,lon:center[0]+x/scale,lat:center[1]-y/scale};
  }
  host.addEventListener('pointerdown',e => {
    if (e.button || !scale || !e.target.closest('#flat,#pins,#points,.traffic') || fingers.size >= 2) return;
    dragged = fingers.size > 0;
    fingers.set(e.pointerId,[e.clientX,e.clientY]);
    if (e.target.isConnected && e.isTrusted) e.target.setPointerCapture(e.pointerId);
    anchor();
  },events);
  host.addEventListener('pointermove',e => {
    if (!start || !fingers.has(e.pointerId)) return;
    fingers.set(e.pointerId,[e.clientX,e.clientY]);
    const {x,y,distance} = gesture();
    if (fingers.size === 1 && !host.classList.contains('moving') && Math.hypot(x-start.x,y-start.y)<4) return;
    dragged = true;
    moving();
    zoom = Math.max(1,Math.min(256,start.zoom*distance/start.distance));
    scale = Math.min(svg.clientWidth/360,svg.clientHeight/180)*zoom;
    center = [Math.max(-180,Math.min(180,start.lon-x/scale)),Math.max(-90,Math.min(90,start.lat+y/scale))];
    if (!paintFrame) paintFrame = requestAnimationFrame(() => {paintFrame = null;paint();});
  },events);
  host.addEventListener('click',e => {
    if (!dragged || !e.detail || !e.target.closest('#pins,#points,.traffic')) return;
    e.preventDefault();
    e.stopPropagation();
  },{...events,capture:true});
  function release(e) {
    if (!fingers.delete(e.pointerId)) return;
    if (fingers.size) anchor();
    else {
      start = null;
      if (host.classList.contains('moving')) {
        if (paintFrame) cancelAnimationFrame(paintFrame);
        paintFrame = null;
        paint();
        settled();
      }
    }
  }
  for (const name of ['pointerup','pointercancel','lostpointercapture']) host.addEventListener(name,release,events);
  const observer = new ResizeObserver(paint);
  observer.observe(svg);
  return {
    center:() => center,project:([x,y]) => [dx + x*scale,dy - y*scale],paint,
    unproject:([x,y]) => [clamp((x-dx)/scale,-180,180),clamp((dy-y)/scale,-90,90)],
    save:() => {saved = {center,zoom};},
    restore() {
      if (saved) ({center,zoom} = saved);
      paint();
    },
    fit(frame) {
      const base = Math.min(svg.clientWidth/360,svg.clientHeight/180);
      ({center,zoom} = flatFrame(host,frame,1,base));
      paint();
    },
    remove:() => {
      listeners.abort();
      if (paintFrame) cancelAnimationFrame(paintFrame);
      observer.disconnect();
      svg.remove();
      settled();
    },
    zoomRatio:() => zoom,
    resume(xy,n) {
      center = xy;
      zoom = Math.max(1,Math.min(256,2**n));
      paint();
    },
    zoom:n => {zoom = Math.min(256,Math.max(1,zoom*2**n));paint();},
    reset() {
      start = null;
      fingers.clear();
      settled();
      center = [0,0];
      zoom = 1;
      paint();
    },
    focus:xy => {center = xy;zoom = 32;paint();}
  };
}

async function globe(land, signal) {
  const script = h('script',{src:'./world-assets/maplibre-gl.js'});
  await new Promise((ok,no) => {
    script.onload = ok;
    script.onerror = no;
    document.head.append(script);
  });
  if (signal.aborted) throw Error();
  const initialZoom = () => Math.max(0,Math.log2(Math.min(host.clientWidth,host.clientHeight)/208));
  let saved;
  const ready = initGlobe({lon:origin[0],lat:origin[1],zoom:initialZoom()},land);
  if (matchMedia('(pointer:coarse)').matches && devicePixelRatio > 1.5) map?.setPixelRatio?.(1.5);
  await ready;
  if (signal.aborted) throw Error();
  const zoom = view.zoomRatio();
  const center = view.center();
  if (zoom !== 1 || center[0] || center[1]) map.jumpTo({center,zoom:initialZoom()+Math.log2(zoom)});
  const camera = cameraControls(map,host,() => {
    if (currentTrack) view.fit(trackFrame(host,currentTrack,focusLoop));
  });
  const overlays = [...host.querySelectorAll('#pins,#points,.traffic')];
  map.getCanvasContainer().append(...overlays);
  map.on('movestart',moving);
  map.on('moveend',settled);
  map.on('resize',scheduleDraw);
  const observer = new ResizeObserver(() => map.resize());
  observer.observe(host);
  map.on('webglcontextlost',() => {
    const center = map.getCenter().toArray();
    const zoom = map.getZoom()-initialZoom();
    observer.disconnect();
    $('#controls').before(...overlays);
    camera.remove();
    map.remove();
    view = flat(land);
    settled();
    flatMode();
    if (currentTrack) view.fit(trackFrame(host,currentTrack,focusLoop));
    else view.resume(center,zoom);
  });
  return {
    save:() => {saved = {center:map.getCenter(),zoom:map.getZoom(),bearing:map.getBearing(),pitch:map.getPitch()};},
    restore() {
      map.resize();
      map.jumpTo(saved || {center:origin,zoom:initialZoom()});
    },
    fit(frame) {
      map.resize();
      fitFlight(map,frame,currentTrack);
    },
    camera,
    bounds:() => map.getBounds().toArray(),
    unproject(xy) {
      const p = map.unproject(xy);
      const q = map.project(p);
      return Math.hypot(q.x-xy[0],q.y-xy[1]) <= 2 ? p.toArray() : null;
    },
    center:() => map.getCenter().toArray(),project:projector(map),
    paint:() => {setGridVisible(grid);S.showNight = night;updateNight(Date.now());draw();},
    zoomRatio:() => 2 ** (map.getZoom()-initialZoom()),
    zoom:n => map.zoomTo(map.getZoom()+n),
    reset() {
      map.stop();
      map.resize();
      map.jumpTo({center:origin,zoom:initialZoom(),bearing:0,pitch:0,roll:0});
    },
    focus:xy => map.easeTo({center:xy,zoom:7})
  };
}

function flatMode() {
  const mode = $('#world-mode');
  mode.href = './';
  mode.textContent = simple ? 'Use globe' : 'Flat map in use / Try the globe again';
  delete host.dataset.loadingGlobe;
  scheduleDraw();
}

async function start() {
  if (!simple) host.dataset.loadingGlobe = 'true';
  let land;
  try {
    land = await read('./world-assets/land.geojson');
  } catch {
    land = {type:'MultiPolygon',coordinates:[]};
  }
  view = flat(land);
  $('#controls').hidden = false;
  for (const id of ['grid','night']) {
    const button = $('#' + id);
    button.onclick = () => {
      if (id === 'grid') grid = !grid; else night = !night;
      button.classList.toggle('on');
      button.setAttribute('aria-pressed',String(button.classList.contains('on')));
      view.paint();
    };
  }
  $('#plus').onclick = () => view.zoom(1);
  $('#minus').onclick = () => view.zoom(-1);
  $('#reset').onclick = () => {
    document.body.classList.remove('all-tracks','no-auto-tracks');
    orbitView.reset();
    flightLinks.reset();
    disabled.clear();
    for (const cat of optionalLayers) disabled.add(cat);
    craft.value = 'all';
    selectedFlag = '';
    hideStale = false;
    grid = night = showLimits = true;
    for (const id of ['grid','night']) {
      const button = $('#' + id);
      button.classList.add('on');
      button.setAttribute('aria-pressed','true');
    }
    area.clear();
    view.reset();
    refresh();
    view.paint();
  };
  view.paint();
  setInterval(() => {if (!document.hidden) view.paint();},60000);
  if (simple) return flatMode();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(),8000);
  try {
    const cancel = new Promise((ok,no) => controller.signal.addEventListener('abort',no,{once:true}));
    const board = await Promise.race([globe(land,controller.signal),cancel]);
    view.remove();
    view = board;
    delete host.dataset.loadingGlobe;
    if (currentTrack) view.fit(trackFrame(host,currentTrack,focusLoop));
    else view.paint();
  } catch {
    map?.remove();
    flatMode();
  } finally {
    clearTimeout(timer);
  }
}

function tick() {
  const now = Date.now();
  if (document.hidden) return;
  if (now >= expiresAt*1000 && !host.classList.contains('moving')) refresh();
  if (now >= limitsExpire*1000 && view) scheduleDraw();
  $('#clock-time').textContent = hms(now);
  $('#clock-date').textContent = dmy(now);
}


if (host.hasAttribute('data-satellite')) worldImagery(host,() => view);
if (host.hasAttribute('data-infrared')) worldClouds(host,() => view,read);
tick();
setInterval(tick,1000);
reload();
setInterval(reload,30000);
document.addEventListener('visibilitychange',() => {
  if (document.hidden) return;
  tick();
  if (view?.camera) map.resize();
  settled();
  reload();
});
start().catch(() => {$('#attribution').textContent = 'Map unavailable. Select a region.';});
