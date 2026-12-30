import {regional} from './regional.js';
import {flightLinks,anomaly,craftMatches,anomalyText,circling,countVisible,currentFeeds,flagOrder,flightData,icon,lastText,locationColors,optionalLayers,registration,staleText,trafficPosition,trafficType,turnText,unclassified} from './traffic.js';
import {openTrends} from './trends.js';
import {orbits} from './orbits.js';
import {showProducts} from './products.js';
import {notebook} from './notebook.js';
import {mapTools} from './map-tools.js';
import {openBoard,openContents,readView,viewLink} from './board.js';
import {tr} from './i18n.js';
import {replayControls,searchCoverage} from './replay.js';
import {airspace} from './airspace.js';
import {inspector} from './inspect.js';
import {nearbyPanel} from './nearby.js';
import {retireUnusedWorker, saveBriefing, clearBriefing, hasBriefing, readBriefing} from './offline.js';

const $ = id => document.getElementById(id);
const colors = {...locationColors,news:'#70cafa', power:'#ffcf69', internet:'#69dfcb', hazards:'#ff8a64',
  advisory:'#d5b3ff', imagery:'#a4c4fa', aviation:'#a6e2fc', maritime:'#45dbca'};
const root = new URL('./', location.href);
const key = 'sitrep:' + root.pathname;
function get(name) {
  try {return localStorage.getItem(key + name);} catch {return null;}
}
function put(name,value) {
  try {localStorage.setItem(key + name, value);} catch {}
}
let lang = get('lang') || (navigator.language.startsWith('es') ? 'es' : 'en');
const t = name => tr(name,lang);
const since = Number(get('visited'));
let latest, snapshot, region, sources, map, active, picked = '', offline = false, busy = false;
let trafficFilter = '', trafficDeadline = Infinity;
let marks, journal, orbitView, inFrame;
let mapped = [];
let hideStale = false;
const staleSources = new Set();
const trafficGroups = new Map();
let refreshError = '', lastPoll = 0;
let wasExpanded = false, currentEvents = [];
let listData, listScroll = 0;
let locations = [], extraLayers = [];
const defaultLayers = () => new Set([...region.layers,...extraLayers.filter(cat => !optionalLayers.includes(cat))]);
const inspection = inspector($('workspace'),{
  start() {
    marks?.close();
    wasExpanded = $('events').hidden;
    $('legend').hidden = true;
    $('layers').setAttribute('aria-expanded','false');
    expand(true);
  },
  map(row,loop,fit) {
    map.track(row,loop,fit);
    if (fit) map.resize();
  },
  end() {
    expand(wasExpanded);
    map.track(null);
    render();
  },
  details:row => showEvent(row.id),
  nearby:showArea
});
let updateCounts = () => {};
let onlyNew = false, period = 'day', textOnly = false, mapPending = false, authDenied = false;
const node = (tag, text, cls) => {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
function button(label, fn, cls) {
  const b = node('button',label,cls);
  b.onclick = fn;
  return b;
}
function link(label, url) {
  const a = node('a',label);
  a.href = url;
  a.rel = 'noopener noreferrer';
  a.target = '_blank';
  return a;
}
const formats = new Map();
function local(stamp, opts) {
  const id = JSON.stringify([lang,region.timezone,opts]);
  if (!formats.has(id)) formats.set(id,new Intl.DateTimeFormat(lang,{...opts,timeZone:region.timezone}));
  return formats.get(id).format(stamp * 1000);
}
function stamp(value, dateOnly = false) {
  if (!value) return t('none');
  return local(value,{month:'short',day:'numeric',...dateOnly ? {} : {hour:'2-digit',minute:'2-digit',hourCycle:'h23'}});
}
let liveResult, replayTime = 0;
const now = () => replayTime || Math.floor(Date.now()/1000);
const replay = replayControls({node,button,read:json,failed:denied,show(row,data) {
  if (authDenied) return;
  if (row && data.region?.id !== liveResult.snapshot.region.id) throw new SiteError();
  if (!$('legend').hidden) $('layers').click();
  $('panel').close();
  replayTime = row?.time || 0;
  refreshError = '';
  display(row ? {latest:{...liveResult.latest,generated:row.time,snapshot:row.snapshot},snapshot:data} : liveResult,false);
  if (!row) refresh();
}});
const warning = text => {
  $('alert').hidden = !text;
  $('alert').textContent = text;
};
const coverage = searchCoverage($('workspace'),node);
const air = airspace({clock:now,t,node,button,link,popup,showSources,updateHealth,selectReport,extraShips,shipSummary,
  getMap:() => textOnly ? null : map,
  showMap() {
    inspection.close();
    expand(true);
    map.resize();
  }
});
function popup(...elements) {
  $('detail').replaceChildren(...elements);
  $('panel').showModal();
  $('panel').scrollTop = 0;
}
function showArea(row) {
  popup(node('h2',row.vessel_name || row.flight || row.title),nearbyPanel(row,currentEvents,snapshot.sources,
    other => selectReport(other.id),map?.cities,now()));
}
function selectReport(id) {
  const row = currentEvents.find(r => r.id === id);
  if (!row) return;
  if (map && !textOnly && row.track?.length >= 2 && inspection.current?.id !== id) {
    $('panel').close();
    inspection.start(row);
  } else showEvent(id);
}
function tag(row) {
  const el = node('div', undefined,'tag');
  el.style.setProperty('--color',colors[row.category]);
  el.append(node('i'), t(row.category), node('span', row.metric === 'location' ? t('reference') :
    stamp(row.time,row.time_precision === 'day'),'time'));
  if (row.stale) el.insertBefore(node('b',t('staleTraffic'),'stale-tag'),el.lastChild);
  if (row.missing_feed) el.insertBefore(node('b','! ' + t('difference'),'anomaly-tag'),el.lastChild);
  if (unclassified(row)) el.insertBefore(node('b','? ' + t('unknown'),'unknown-tag'),el.lastChild);
  if (circling(row)) el.insertBefore(node('b','\u21bb ' + t('circling'),'turn-tag'),el.lastChild);
  return el;
}
function showMark(id,group) {
  if (group.length < 2) return selectReport(id);
  const selected = new Set(group);
  const rows = currentEvents.filter(r => selected.has(r.id))
    .sort((a,b) => flagOrder(b) - flagOrder(a));
  const items = rows.map(row => {
    const item = button('',() => selectReport(row.id),'row');
    const ship = row.category === 'maritime';
    const info = [ship ? row.role : row.description || row.model,ship && registration(row),flightData(row),
      row.classification && t(row.classification),currentFeeds(row) || sources.get(row.source)?.name || row.source].filter(Boolean);
    item.append(tag(row),node('strong',row.title),node('small',info.join(' / ')));
    if (row.missing_feed) item.append(node('p',anomalyText(row),'anomaly-note'));
    if (row.last_seen) item.append(node('p',lastText(row),'track-last'));
    if (circling(row)) item.append(node('p',turnText(row),'circling-note'));
    return item;
  });
  const first = rows.find(row => row.id === id);
  const title = node('h2',t('nearby') + ' (' + items.length + ')');
  if (first && ['transport','location'].includes(first.metric)) items.unshift(button(t('closer'),() => {
    $('panel').close();
    map.focus(first.geometry.coordinates);
  }));
  popup(title,...items);
}
function showEvent(id) {
  const row = currentEvents.find(r => r.id === id);
  if (!row) return;
  if (row.metric === 'location') {
    const items = [tag(row),node('h2',row.title),node('p',row.source),
      node('p',row.geometry.coordinates.slice().reverse().join(', '))];
    if (row.category === 'detections') {
      items.push(node('p',new Date(row.time*1000).toISOString().slice(0,19).replace('T',' ') + ' UTC'),
        node('p',row.info),node('p',t('detectionNote'),'mini'));
    }
    if (row.category === 'navaids') items.push(node('p',t('radioNote'),'mini'));
    if (map && !textOnly) items.push(button(t('nearArea'),() => showArea(row)),button(t('show'),() => {
      $('panel').close();
      inspection.close();
      active.add(row.category);
      picked = trafficFilter = $('query').value = '';
      onlyNew = false;
      sidebar();
      render();
      map.focus(row.geometry.coordinates);
    }));
    items.push(journal.action(row));
    return popup(...items);
  }
  const source = sources.get(row.source);
  const items = [tag(row),node('h2',row.title),node('p',t(row.status) + ' / ' + source.name)];
  const detail = node('section');
  if (row.category === 'news') {
    detail.append(node('p',t('publisher') + ' / ' + new URL(row.url).hostname),
      node('p',t('listedBy') + ' / ' + source.name));
  }
  const facts = [row.location,t(row.precision)];
  if (row.precision === 'mention') detail.append(node('p',t('mentioned')));
  if (row.geometry && row.precision === 'point') facts.push(row.geometry.coordinates.slice().reverse().join(', '));
  detail.append(node('p',facts.filter(Boolean).join(' / ')));
  if (row.metric === 'transport') {
    if (row.stale) detail.append(node('p',staleText(row),'notice-warning'));
    if (row.last_seen) detail.append(node('p',lastText(row),'track-last'),node('p',t('lostNote'),'mini'));
    if (unclassified(row)) detail.append(node('p','? ' + t('unclassified') + ' / ' + t('unknownNote'),'unknown-note'));
    if (!textOnly && !row.track) detail.append(node('p',t('noTrack'),'mini'));
    if (!textOnly) detail.append(button(t('nearArea'),() => showArea(row)));
    const field = (label,value) => detail.append(node('p',t(label) + ' / ' +
      (value && value !== 'unknown' ? value : t('unknown'))));
    if (row.missing_feed) {
      detail.append(node('p',anomalyText(row),'anomaly-note'),node('p',t('coverage'),'mini'));
      if (snapshot.air_check?.compared && snapshot.air_check.compared === row.compared_at) {
        detail.append(node('p',checkArea(snapshot.air_check),'mini'));
      }
    }
    if (currentFeeds(row)) field(row.last_seen ? 'seenBy':'feeds',currentFeeds(row));
    if (circling(row)) detail.append(node('p',turnText(row),'circling-note'));
    field('classification',t(row.classification));
    if (row.government && row.classification !== 'military') detail.append(node('p',t('governmentBasis'),'mini'));
    if (flightData(row)) detail.append(node('p',flightData(row)));
    if (Number.isFinite(row.vertical_fpm)) field('rate',row.vertical_fpm + ' ft/min');
    if (row.position_source) field('method',row.position_source);
    if (Number.isFinite(row.heading)) field('track',row.heading + '\u00b0');
    if (row.basis) detail.append(node('p',row.basis,'mini'));
    if (row.category === 'maritime') {
      if (row.vessel_name) field('vessel',row.vessel_name);
      field('identity',row.identity);
      field('type',row.role);
      field(row.flag && row.flag !== 'unknown' ? 'reportedFlag' : 'flag',registration(row));
    } else {
      field('role',row.role);
      flightLinks.details(detail,row);
      field('registration',row.registration);
    }
    field('operator',row.operator);
    if (row.receiver && row.receiver !== 'unknown') field('receiver',row.receiver);
    if (overdue(source)) detail.append(node('p',t('stale')));
  }
  const routing = row.source === 'ripestat' && row.metric?.startsWith('bgp_');
  if (routing) detail.append(node('p',t('bgpNote')),node('p',t('bgpRule'),'mini'));
  else if (row.value != null) detail.append(node('h2', row.value + ' ' + (row.unit || '')));
  if (row.metric === 'reachability_change') detail.append(node('p',t('change')));
  if (row.metric === 'fire_power') detail.append(node('p',t('heatNote')));
  detail.append(node('p', [t(row.time_precision === 'day' ? 'date':'when'), stamp(row.time,row.time_precision === 'day'),region.timezone].join(' / ')),
    node('p',t('acquired') + ' / ' + stamp(row.acquired)));
  if (row.changed !== row.acquired) detail.append(node('p',t('revised') + ' / ' + stamp(row.changed)));
  if (row.metric && !routing && ['internet','power'].includes(row.category)) {
    const history = snapshot.events.filter(r => r.metric === row.metric && r.location === row.location && r.source === row.source);
    if (history.length > 1) {
      detail.append(node('b',t('chart')));
      for (const r of history.slice(0,7)) detail.append(node('p',stamp(r.time,r.time_precision === 'day') + ' / ' + r.value + ' ' + r.unit,'mini'));
    }
  }
  if (row.image && !offline) {
    const img = node('img');
    img.src = row.image;
    img.alt = row.title;
    detail.append(img);
  }
  if (row.geometry && row.category !== 'imagery' && map && !textOnly) {
    detail.append(button(t('show'), () => {
      $('panel').close();
      if (inspection.current) inspection.close();
      map.focus(row.geometry.coordinates);
    }));
  }
  const credit = node('p');
  credit.append(link(t('open') + ' / ' + source.name,row.url));
  detail.append(credit,node('p',source.license,'mini'));
  if (source.coverage) detail.append(node('p',source.coverage,'mini'));
  detail.append(node('p',row.id,'mini'));
  detail.append(journal.action(row,source,sources));
  popup(...items,detail);
}
function overdue(s) {
  return !s.success || s.error || now() - s.success > (s.max_age || s.interval * 2 + 120);
}
function availableSource(s) {
  return !overdue(s) || staleSources.has(s.id);
}
function trafficRows(rows,clock) {
  const result = [];
  for (const row of rows) {
    if (row.metric !== 'transport' || (offline && !region.show_saved_traffic)) {
      result.push(row);
      continue;
    }
    const position = trafficPosition(row,sources.get(row.source),clock,region.show_saved_traffic,refreshError);
    if (!position) continue;
    if (position.stale) staleSources.add(row.source);
    if (replayTime && position.circling?.expires) {
      const {expires,...turn} = position.circling;
      result.push({...position,circling:expires >= clock ? turn : null});
    } else result.push(position);
  }
  return result;
}
function groupSummary(group) {
  return t('currentPositions') + ' ' + group.current + ' / ' + t('staleTraffic') + ' ' + group.old;
}
function trafficStatus(events,ground) {
  trafficGroups.clear();
  const banner = $('saved-traffic');
  banner.hidden = true;
  if (!region.show_saved_traffic) return;
  for (const row of [...events,...ground]) {
    if (row.metric !== 'transport') continue;
    const key = row.category;
    if (!trafficGroups.has(key)) trafficGroups.set(key,{current:0,old:0,last:0});
    const group = trafficGroups.get(key);
    if (row.stale) {
      group.old++;
      group.last = Math.max(group.last,row.time);
    } else group.current++;
  }
  const limited = refreshError === '429' || snapshot.sources.some(s => s.error === 'HTTP 429' && ['aviation','maritime'].includes(s.category)) ||
    snapshot.air_check?.error === 'HTTP 429';
  const shown = [...trafficGroups].filter(([key]) => active.has(key));
  const expired = shown.filter(([,group]) => !group.current);
  if (!expired.length && !limited) return;
  const last = Math.max(0,...expired.map(([,group]) => group.last));
  const date = last ? new Date(last*1000).toISOString() : '';
  const message = expired.length > 1 && expired.length === shown.length ? t('staleReports') :
    expired.map(([key]) => t(key)).join(', ') + ' / ' + t('staleTraffic');
  banner.querySelector('span').textContent = [last && message,limited && t('rateLimit') + ' (429)'].filter(Boolean).join(' / ');
  const time = banner.querySelector('time');
  time.dateTime = date;
  time.textContent = date && date.slice(0,16).replace('T',' ') + ' UTC';
  banner.title = t('sources');
  banner.hidden = false;
}
function lateSource(s) {
  const check = snapshot.air_check;
  if (s.id === 'adsblol' && check && !check.error && !s.error && check.next >= now()) return false;
  return overdue(s);
}
function routeTable(report) {
  const table = node('table',undefined,'routes');
  const head = node('tr');
  head.append(node('th','BGP'),node('th',t('earlier')),node('th',t('latest')));
  table.append(head);
  const labels = ['IPv4 ' + t('prefixes'),'IPv6 ' + t('prefixes'),t('networks')];
  labels.forEach((label,i) => {
    const row = node('tr');
    const old = report.bgp_previous?.[i];
    const current = report.bgp_counts[i];
    row.append(node('th',label),node('td',old ?? '--'),node('td',current));
    if (old != null && current !== old) row.className = 'routing-change';
    table.append(row);
  });
  return table;
}
function internetStatus() {
  const source = sources.get('ripestat');
  const report = snapshot.events.find(r => r.source === 'ripestat' && r.metric === 'bgp_routing');
  const reachable = snapshot.events.find(r => r.metric === 'reachability_change');
  const ready = report && !overdue(source) && now() - report.time <= 21600;
  const state = ready && report.value === 1 ? 'bgpChanged' : ready && report.value === 0 ? 'bgpSame' : '';
  const utc = n => new Date(n*1000).toISOString().slice(0,16).replace('T',' ') + ' UTC';
  const name = state ? t(state) : 'BGP --';
  const control = button('',() => {
    const routing = node('section');
    routing.append(node('h3',t('routing') + ' / ' + region.country),link(source.name,source.url));
    if (!ready) routing.append(node('p',report ? t('stale') : t('none')));
    if (report) {
      routing.append(node('p',utc(report.time),'mini'));
      if (report.bgp_counts && state) {
        routing.append(node('p',t(state === 'bgpSame' ? 'steady' : 'changedRoutes')),routeTable(report));
      } else routing.append(node('p',report.title));
      for (const change of snapshot.events.filter(r => r.source === 'ripestat' && r.metric === 'bgp_change' &&
          r.time > report.time - 86400 && r.time <= report.time)) {
        routing.append(node('p',change.title,'routing-change'));
      }
    }
    routing.append(node('p',t('bgpNote')),node('p',t('bgpRule'),'mini'));
    const reach = node('section');
    reach.append(node('h3',t('reach')));
    if (reachable) {
      const feed = sources.get(reachable.source);
      reach.append(link(feed.name,feed.url),node('p',utc(reachable.time),'mini'));
      if (overdue(feed)) reach.append(node('p',t('stale')));
    }
    reach.append(node('p',reachable?.title || t('none')));
    popup(node('h2',t('internet')),routing,reach);
  });
  control.dataset.layer = 'internet';
  control.dataset.status = state;
  control.setAttribute('aria-haspopup','dialog');
  const value = reachable && !overdue(sources.get(reachable.source)) ? ' ' + (reachable.value > 0 ? '+' : '') + reachable.value + '%' : '';
  control.append(node('span',value ? t('netShort') + value : t('internet')),node('b',name));
  control.title = [t('internet') + value,name,report && utc(report.time)].filter(Boolean).join(' / ');
  return control;
}
function extraShips() {
  const sample = snapshot.aishub;
  return sample && !offline && sample.expires > now() ? sample : null;
}
function shipSummary(sample) {
  const box = node('section',undefined,'ship-summary');
  box.append(node('h3',t('regionalShips') + ' / ' + sample.total),
    node('p',t('govShips') + ' / ' + sample.government + ' / ' + t('military') + ' ' + sample.military +
      ' / ' + t('law') + ' ' + sample.law_enforcement),
    node('p',t('regionalNote'),'mini'),node('p',stamp(sample.time) + ' / ' + region.timezone,'mini'),
    link('Open Waters AIS','https://openwaters.io/ais/'),'. ' + t('dataCredit') + ': ',
    link('AISHub contributors','https://www.aishub.net/'));
  return box;
}
function checkArea(check) {
  return [t('checkArea') + ' ' + check.index + '/' + check.total,
    check.lat.toFixed(2) + ', ' + check.lon.toFixed(2),t('radius') + ' ' + check.radius_nm + ' NM'].join(' / ');
}
function checkTime(value) {
  return value ? local(value,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}) : t('none');
}
function checkSummary(check) {
  const box = node('section',undefined,'air-summary');
  box.append(node('h3',t('airComparison')),node('p',checkArea(check)));
  if (check.error) {
    const message = check.error === 'HTTP 429' ? t('rateLimit') + ' / ' + check.error : check.error;
    box.append(node('p',message,'check-error'));
  }
  if (check.compared && !check.error) {
    box.append(node('p',t('compared') + ' / ' + checkTime(check.compared)));
    const counts = node('div',undefined,'air-counts');
    for (const [feed,total] of [['',check.shared],['adsb.fi',check.only_fi],['adsb.lol',check.only_lol]]) {
      const cell = node('div',feed ? t('oneFeed').replace('{name}',feed) : t('bothFeeds'));
      cell.append(node('b',total));
      counts.append(cell);
    }
    box.append(counts);
  } else box.append(node('p',t('noComparison')));
  if (check.next > now() && !offline) box.append(node('p',t('nextCheck') + ' / ' + checkTime(check.next)));
  box.append(node('p',t('areaNote'),'mini'));
  return box;
}
function showSources() {
  const items = [node('h2',t('sources')),node('p',region.timezone)];
  if (snapshot.coverage?.length) items.push(coverage.details(snapshot,stamp));
  if (trafficGroups.size) {
    const box = node('section',undefined,'traffic-status');
    box.append(node('h3',t('regionalPositions')));
    for (const [key,group] of trafficGroups) {
      box.append(node('p',t(key) + ' / ' + groupSummary(group)));
    }
    items.push(box);
  }
  if (refreshError) items.push(node('p',t('stale') + ' / ' + (refreshError === '429' ? t('rateLimit') + ' (429)' : t('error')),'notice-warning'));
  if (snapshot.airspace) items.push(button(t('airspace'),air.list),air.credits('airspace'));
  if (snapshot.position_quality) {
    const q = snapshot.position_quality;
    const box = node('section',undefined,'position-quality');
    const sample = (low,total,time) => [t('lowQuality'),total ? low + '/' + total : t('none'),stamp(time)].join(' / ');
    box.append(node('h3',t('positionQuality')),node('p',sample(q.low,q.assessed,q.time)));
    if (q.previous_assessed != null && q.previous_low != null) {
      box.append(node('p',t('earlier') + ' / ' + sample(q.previous_low,q.previous_assessed,q.previous_time)));
    }
    box.append(node('p',t('qualityBasis'),'mini'));
    items.push(box);
  }
  if (snapshot.air_check) items.push(checkSummary(snapshot.air_check));
  if (!document.documentElement.hasAttribute('data-dynamic')) {
    const copy = button(t('offline'),manageCopy);
    copy.id = 'manage-copy';
    if (!replayTime) items.push(copy);
  }
  if (extraShips()) items.push(shipSummary(extraShips()));
  for (const s of sources.values()) {
    const box = node('section',undefined,'source-status');
    const state = !s.success ? 'none' : lateSource(s) ? 'stale' : 'updated';
    box.append(link(s.name,s.url),' / ',node('strong',t(state)));
    if (s.success && Number.isInteger(s.count) && s.count >= 0) {
      const sample = [t('sample'),s.count.toLocaleString(lang)];
      if (s.id === 'adsbfi' || s.id === 'adsblol') {
        sample.push(t(s.id === 'adsblol' && snapshot.air_check?.total > 1 ? 'area' : 'fullArea'));
      }
      box.append(node('p',sample.join(' / ')));
      if (s.count === 0) box.append(node('p',t('gap')));
    }
    box.append(node('p',t('checked') + ' / ' + checkTime(s.checked)));
    if (s.success && s.success !== s.checked) box.append(node('p',t('success') + ' / ' + checkTime(s.success)));
    if (s.error) {
      const label = s.error === 'HTTP 429' ? t('rateLimit') : t('failed');
      box.append(node('p',label + ' / ' + s.error,'notice-warning'));
      if (!offline) {
        const next = s.id === 'adsblol' && snapshot.air_check?.next;
        box.append(node('p',t('nextCheck') + ' / ' + checkTime(next > now() ? next : null)));
      }
    }
    if (s.coverage) box.append(node('p',s.coverage));
    box.append(node('p',s.license,'mini'));
    if (s.license.includes('Open Database License')) box.append(link('ODbL 1.0','https://opendatacommons.org/licenses/odbl/1-0/'));
    if (s.license === 'CC BY 4.0') box.append(link(s.license,'https://creativecommons.org/licenses/by/4.0/'));
    items.push(box);
  }
  items.push(link(t('link'),latest.snapshot));
  popup(...items);
}
function updateHealth() {
  const missing = refreshError || snapshot.sources.some(lateSource) || air.stale();
  $('health').style.setProperty('--color',missing || offline ? 'var(--amber)' : 'var(--sea)');
  $('checked').textContent = t(offline ? 'offline' : missing ? 'stale' : 'updated') + ' ' + stamp(latest.generated);
  $('report-time').textContent = local(latest.generated,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
  $('health').title = $('checked').textContent + ' / ' + t('sources');
  $('health').setAttribute('aria-label',$('health').title);
}
async function manageCopy() {
  const saved = await hasBriefing();
  const items = [node('h2',t('save')),node('p',t('saveInfo'))];
  if (!offline) items.push(button(t(saved ? 'replace':'save'),async e => {
    e.currentTarget.disabled = true;
    try {
      await saveBriefing({latest, snapshot});
      $('panel').close();
    } catch (error) {
      popup(node('p',t('unavailable')),node('p',error.message));
    }
  },'primary'));
  if (saved) items.push(button(t('remove'),async () => {
    await clearBriefing();
    $('panel').close();
    if (offline) location.reload();
  }));
  popup(...items);
}
function staleSwitch(id) {
  const label = node('label',undefined,'stale-switch');
  const check = node('input');
  check.type = 'checkbox';
  check.id = id;
  check.checked = hideStale;
  check.onchange = () => {
    hideStale = check.checked;
    for (const other of document.querySelectorAll('.stale-switch input')) other.checked = hideStale;
    render();
  };
  label.append(node('span',t('hideStale')),check);
  return label;
}
function sidebar() {
  const sel = $('category');
  sel.replaceChildren(new Option(t('allLayers'),''));
  $('layer-list').replaceChildren();
  if (!offline) replay.controls($('layer-list'),liveResult?.snapshot.history);
  coverage.controls($('layer-list'),snapshot.coverage,map);
  orbitView?.controls($('layer-list'),Array.isArray(snapshot.orbits));
  if (region.show_saved_traffic && region.layers.some(cat => ['aviation','maritime'].includes(cat))) {
    $('layer-list').append(staleSwitch('hide-stale'));
  }
  if (snapshot.events.some(r => r.track?.length >= 2)) {
    for (const [id,flag,name,on] of [['all-tracks','all-tracks','allTracks',true],
                                    ['zoom-tracks','no-auto-tracks','zoomTracks',false]]) {
      const label = node('label');
      const check = node('input');
      check.type = 'checkbox';
      check.id = id;
      check.checked = document.body.classList.contains(flag) === on;
      check.onchange = () => {
        document.body.classList.toggle(flag,check.checked === on);
        render();
      };
      label.append(check,node('span',undefined,'track-key'),t(name));
      $('layer-list').append(label);
    }
  }
  for (const cat of [...extraLayers,...region.layers]) {
    sel.add(new Option(t(cat),cat));
    if (cat === 'aviation' || cat === 'maritime') {
      const kinds = ['civilian','military','unknown'];
      if (cat === 'aviation') kinds.push('difference','milPlanes','helicopters');
      if (cat === 'maritime') kinds.push('govShips');
      for (const kind of kinds) {
        sel.add(new Option(t(cat) + ' / ' + t(kind),cat + ':' + kind));
      }
    }
    if (cat === 'news') sel.add(new Option(t('checkedOnly'),'news:verified'));
    const label = node('label');
    const check = node('input');
    check.type = 'checkbox';
    check.checked = active.has(cat);
    check.onchange = () => {
      if (check.checked) active.add(cat);
      else active.delete(cat);
      picked = trafficFilter = '';
      sel.value = '';
      render();
    };
    if (extraLayers.includes(cat)) {
      const wrapper = node('div',undefined,'map-option');
      label.append(check,icon({category:cat,metric:'location'}),t(cat));
      const only = button(t('only'),() => {
        onlyNew = false;
        $('query').value = '';
        choose(cat);
        $('layers').click();
      });
      only.dataset.only = cat;
      only.setAttribute('aria-pressed',String(picked === cat));
      wrapper.append(label,only);
      $('layer-list').append(wrapper);
    } else {
      const dot = node('i');
      dot.style.backgroundColor = colors[cat];
      label.append(check,dot,t(cat));
      $('layer-list').append(label);
    }
  }
  flightLinks.controls($('layer-list'),snapshot.flight_layers,render);
  air.layer($('layer-list'));
  for (const kind of ['country','border','lake','river','satellite']) {
    if (!map?.layers.has(kind)) continue;
    const label = node('label');
    const check = node('input');
    check.type = 'checkbox';
    check.id = 'map-' + kind;
    check.checked = map.layers.get(kind);
    check.onchange = () => map.showLayer(kind,check.checked);
    const title = kind === 'satellite' ? [t(kind),'NASA GIBS',map.imagery.date].join(' / ') : t(kind);
    label.append(check,node('span',kind === 'country' ? 'Aa' : undefined,'map-key ' + kind),title);
    $('layer-list').append(label);
  }
  if (region.layers.some(cat => ['aviation','maritime'].includes(cat))) {
    sel.add(new Option(t('anomaly'),':anomaly'));
    sel.add(new Option(t('circling'),':circling'));
  }
  sel.value = trafficFilter ? picked + ':' + trafficFilter : picked;
}
function reset() {
  marks?.close();
  orbitView?.reset();
  hideStale = false;
  document.body.classList.remove('all-tracks','no-auto-tracks');
  active = defaultLayers();
  air.reset();
  flightLinks.reset();
  coverage.reset();
  if (map) for (const [kind,on] of map.layers) {
    const start = kind !== 'satellite';
    if (on !== start) map.showLayer(kind,start);
  }
  $('craft').value = 'all';
  picked = trafficFilter = '';
  $('query').value = '';
  period = 'day';
  onlyNew = false;
  sidebar();
  render();
}
function choose(cat,kind = '') {
  const clear = picked === cat && trafficFilter === kind;
  const choice = $('craft').value;
  if (['military','civilian','unknown'].includes(kind) && choice !== 'all' &&
      (choice === 'exclude' ? kind === 'civilian' : kind !== choice)) $('craft').value = 'all';
  picked = clear ? '' : cat;
  trafficFilter = clear ? '' : kind;
  if (picked) active.add(picked);
  if (trafficFilter === 'circling' || trafficFilter === 'anomaly') {
    for (const layer of ['aviation','maritime']) if (region.layers.includes(layer)) active.add(layer);
  }
  sidebar();
  render();
}
function mapOnly(on) {
  if (on) marks?.close();
  if (on && !$('legend').hidden) $('layers').click();
  if (on) expand(true);
  const control = $('map-toggle');
  control.setAttribute('aria-pressed',String(on));
  control.title = t(on ? 'showControls' : 'hideControls');
  control.setAttribute('aria-label',control.title);
  if (document.body.classList.contains('map-only') === on) return;
  document.body.classList.toggle('map-only',on);
  requestAnimationFrame(() => map?.resize());
}
function updateStats() {
  if (!$('panel').open) return;
  for (const action of $('detail').querySelectorAll('[data-stat]')) {
    const source = document.querySelector(action.dataset.stat);
    action.hidden = !source || source.hidden;
    if (action.hidden) continue;
    const amount = source.querySelector('b').textContent;
    const ages = action.nextElementSibling;
    if (ages?.classList.contains('position-counts')) {
      ages.querySelector('.current-count').textContent = t('currentPositions') + ' ' + (source.dataset.current ?? '--');
      ages.querySelector('.stale-count').textContent = t('staleTraffic') + ' ' + (source.dataset.stale ?? '--');
      ages.querySelector('.hidden-count').hidden = !hideStale || !(Number(source.dataset.stale) > 0);
    }
    const total = action.querySelector('b');
    if (total.textContent !== amount) total.textContent = amount;
    if (!action.dataset.label) action.querySelector('span').textContent = source.querySelector('span').textContent;
    action.title = source.title;
    if (source.hasAttribute('aria-pressed')) action.setAttribute('aria-pressed',source.getAttribute('aria-pressed'));
    const segment = action.segment;
    if (segment) {
      segment.hidden = !(Number(amount) > 0);
      segment.style.flexGrow = Number(amount) || 0;
    }
  }
}
function showStats() {
  const panel = node('div',undefined,'map-stats');
  const filter = $('category').value ? $('category').selectedOptions[0].text : $('craft').selectedOptions[0].text;
  const time = document.querySelector('#periods [aria-pressed=true],#days [aria-pressed=true]');
  panel.append(node('h2',t('statistics')),node('p',[t('inView'),filter,time?.textContent].filter(Boolean).join(' / ')));
  if (region.show_saved_traffic) panel.append(staleSwitch('stats-hide-stale'));
  function add(parent,selector,label) {
    const source = document.querySelector(selector);
    if (!source || source.hidden) return;
    const control = button('',() => {
      $('panel').close();
      document.querySelector(selector)?.click();
    });
    control.dataset.stat = selector;
    if (label) control.dataset.label = label;
    control.append(node('span',label),node('b'));
    parent.append(control);
    return control;
  }
  for (const category of ['aviation','maritime']) {
    if (!region.layers.includes(category)) continue;
    const sea = category === 'maritime';
    const section = node('div',undefined,'breakdown ' + category);
    const title = add(section,sea ? '#facts [data-layer=ship-total]' : '#facts [data-layer=air-total]',t(category));
    title.prepend(icon({category,classification:'civilian'}));
    if (region.show_saved_traffic) {
      const ages = node('div',undefined,'position-counts');
      ages.append(node('span','','current-count'),node('span','','stale-count'),node('span',t('hidden'),'hidden-count'));
      section.append(ages);
    }
    const bar = node('div',undefined,'class-bar');
    bar.setAttribute('aria-hidden','true');
    const classes = node('div',undefined,'classes');
    for (const kind of ['civilian','military','unknown']) {
      const segment = node('i',undefined,kind);
      const control = add(classes,'#facts [data-layer=' + (sea ? 'ship-' : '') + kind + ']');
      control.className = kind;
      control.segment = segment;
      bar.append(segment);
    }
    section.append(bar,classes);
    panel.append(section);
  }
  const traffic = node('div',undefined,'stat-grid');
  add(traffic,'#turns');
  add(traffic,'#facts [data-layer=anomaly]');
  for (const kind of ['milPlanes','helicopters','govShips']) add(traffic,'#brief [data-kind=' + kind + ']');
  const hud = !$('live-counts').hidden;
  if (hud && region.layers.includes('aviation')) add(traffic,'#hud-air',t('officialShort'));
  if (hud && region.layers.includes('maritime')) add(traffic,'#hud-ships',t('shipList'));
  panel.append(traffic);
  const area = node('div',undefined,'stat-grid');
  for (const kind of ['power','internet','hazards']) add(area,'#facts [data-layer=' + kind + ']');
  if (hud) add(area,'#hud-notams');
  add(area,'#brief [data-kind=news]');
  if (area.childElementCount) panel.append(node('h3',t('regionTotals') + ' / ' + region.name),area);
  const extra = extraShips();
  if (extra) panel.append(shipSummary(extra));
  if (sources.size) panel.append(button(t('sources'),showSources));
  popup(panel);
  updateStats();
}
function periodRows(row) {
  if (period === 'week' || (row.stale && period === 'day')) return true;
  const hours = period === 'day' ? 24 : period;
  if (typeof hours === 'number') return row.time >= latest.generated - hours*3600;
  return local(row.time,{day:'numeric',month:'numeric'}) === period;
}
function drawFacts(items,events,hidden) {
  const box = $('facts');
  const turns = $('turns');
  const counters = [];
  box.replaceChildren();
  function add(cat,label,value,hint,kind = '') {
    if (cat && !region.layers.includes(cat)) return;
    const filter = kind === 'air-total' || kind === 'total' ? '' : kind;
    const b = button('',() => {
      if (cat === 'power' && !current && loss) period = 'week';
      if (kind) {
        if (typeof period !== 'number' && period !== 'week') period = 'day';
        onlyNew = false;
        $('query').value = '';
      }
      choose(cat,filter);
    });
    b.dataset.layer = cat === 'maritime' && kind ? 'ship-' + kind : kind || cat;
    b.setAttribute('aria-pressed',String(picked === cat && trafficFilter === filter));
    const total = node('b',value);
    if (kind) {
      if (kind !== 'anomaly') total.prepend(icon({category:cat,classification:kind}));
      const label = count => [cat && t(cat),filter && t(filter),t('inView'),String(count),hint].filter(Boolean).join(' / ');
      b.setAttribute('aria-label',label(value));
      if (value !== '--') counters.push(counts => {
        const count = String(counts[cat && filter ? cat + ':' + filter : cat || filter] || 0);
        if (!filter) {
          const old = counts[cat + ':stale'] || 0;
          b.dataset.current = Number(count) - old;
          b.dataset.stale = old + (counts[cat + ':hidden'] || 0);
        }
        if (total.lastChild.nodeValue === count) return;
        total.lastChild.nodeValue = count;
        b.title = label(count);
        b.setAttribute('aria-label',b.title);
      });
    }
    const past = cat === 'power' && !current && loss;
    b.append(node('span',past ? t('lossShort') + ' ' + stamp(loss.time,true) : t(label)),total);
    b.title = b.getAttribute('aria-label') || hint || t(label);
    box.append(b);
  }
  const current = items.find(r => r.metric === 'morning_outage_mw');
  const loss = current || (period === 'day' && !onlyNew && snapshot.events.find(r => r.metric === 'morning_outage_mw'));
  const reach = items.find(r => r.metric === 'reachability_change');
  const fires = items.filter(r => r.metric === 'fire_power').length;
  function transport(cat,id,kinds) {
    const feeds = snapshot.sources.filter(s => s.category === cat);
    const available = feeds.filter(availableSource);
    const time = Math.max(...available.map(s => s.success));
    const reports = events.filter(r => r.category === cat);
    const unknown = reports.filter(r => r.classification === 'unknown').length;
    const group = trafficGroups.get(cat);
    const note = group?.old ? t('regionalPositions') + ' / ' + groupSummary(group) :
      available.length ? t('sample') + ' / ' + stamp(time) :
      t(feeds.some(s => s.success) ? 'stale':'none');
    const credit = $(id);
    credit.hidden = !feeds.length;
    credit.replaceChildren();
    for (const source of feeds) {
      const item = link(source.name,source.url);
      if (lateSource(source)) {
        item.className = 'overdue';
        item.title = source.name + ' / ' + (source.error || t('stale'));
        item.setAttribute('aria-label',item.title);
      }
      credit.append(item);
    }
    if (feeds.some(s => s.id === 'openwaters')) {
      credit.append(link('ODbL','https://opendatacommons.org/licenses/odbl/1-0/'));
    }
    const check = cat === 'aviation' && snapshot.air_check;
    if (check) {
      const label = check.error === 'HTTP 429' ? t('rateLimit') :
        t('checkArea') + ' ' + check.index + '/' + check.total;
      const control = button(label,showSources,'air-check');
      control.classList.toggle('waiting',!!check.error || !check.compared);
      control.title = [t('airComparison'),label,check.error].filter(Boolean).join(' / ');
      control.setAttribute('aria-label',control.title);
      credit.append(control);
    }
    if (available.length) {
      function tally(key,label,initial) {
        const text = node('span',initial + ' ' + label);
        credit.append(text);
        counters.push(counts => {
          const value = (counts[key] || 0) + ' ' + label;
          if (text.textContent !== value) text.textContent = value;
        });
      }
      tally(cat,t(cat).toLowerCase(),reports.length);
      if (cat === 'aviation' && !check) tally('aviation:unknown',t('unknown').toLowerCase(),unknown);
      credit.append(node('time',local(time,{hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})));
    } else credit.append(node('span',note));
    credit.title = t('inView') + ' / ' + note + ' / ' + region.timezone;
    add(cat,cat === 'aviation' ? 'airTotal' : 'maritime',available.length ? String(reports.length) : '--',
      note,cat === 'aviation' ? 'air-total' : 'total');
    for (const kind of kinds) {
      const count = reports.filter(r => r.classification === kind).length;
      add(cat,kind,available.length ? String(count) : '--',note,kind);
    }
    return reports;
  }
  add('power','loss',loss ? loss.value + ' MW' : '--',loss?.title);
  if (sources.get('ripestat')?.category === 'internet') box.append(internetStatus());
  else add('internet','internet',reach ? (reach.value > 0 ? '+' : '') + reach.value + '%' : '--',reach?.title);
  const traffic = region.layers.some(cat => ['aviation','maritime'].includes(cat));
  $('craft').hidden = !traffic;
  $('craft').classList.toggle('filtered',$('craft').value !== 'all');
  turns.hidden = !traffic;
  box.append(turns);
  if (traffic) {
    const available = snapshot.sources.some(s => ['aviation','maritime'].includes(s.category) && availableSource(s));
    add('','anomaly',available ? String(events.filter(anomaly).length) : '--',t('anomalyHint'),'anomaly');
  }
  transport('aviation','air-update',['civilian','military','unknown']);
  transport('maritime','sea-update',['civilian','military','unknown']);
  if (!traffic || !region.layers.includes('power') || !region.layers.includes('internet')) {
    add('hazards','heat',fires || (sources.get('firms')?.success ? '0' : '--'),t('heatNote'));
  }
  box.classList.toggle('many',box.children.length > 4);
  box.classList.toggle('traffic-counts',traffic);
  $('workspace').classList.toggle('two-credits',!$('air-update').hidden && !$('sea-update').hidden);
  const craft = events.filter(r => r.metric === 'transport');
  const brief = $('brief');
  placeBrief();
  brief.replaceChildren();
  function shortcut(cat,kind,label) {
    if (!region.layers.includes(cat) || (cat !== 'news' && !snapshot.sources.some(s => s.category === cat))) return;
    const b = button('',() => {
      onlyNew = false;
      $('query').value = '';
      choose(cat,kind);
      if ($('events').hidden) expand(false);
      $('feed').scrollTop = 0;
    });
    const name = kind || cat;
    b.dataset.kind = name;
    b.setAttribute('aria-pressed',String(picked === cat && trafficFilter === kind));
    const reports = items.filter(r => kind ? trafficType(r) === kind : r.category === cat);
    const total = node('b',reports.length);
    if (kind) {
      const current = snapshot.sources.some(s => s.category === cat && availableSource(s));
      counters.push(counts => {
        const value = current ? String(counts[kind] || 0) : '--';
        if (total.textContent !== value) total.textContent = value;
      });
    }
    b.append(total,node('span',t(name)));
    b.title = t(label || name) + ' / ' + t(kind ? 'inView':'period');
    const extra = kind === 'govShips' && extraShips();
    if (extra?.government) {
      total.dataset.area = '+' + extra.government;
      b.title += ' / ' + t('regionalShips') + ' / ' + extra.government + ' / AISHub';
    }
    brief.append(b);
  }
  shortcut('aviation','milPlanes');
  shortcut('aviation','helicopters');
  shortcut('maritime','govShips','govBasis');
  shortcut('news','');
  brief.hidden = !brief.children.length;
  turns.setAttribute('aria-pressed',String(trafficFilter === 'circling'));
  turns.title = t('circling') + ' / ' + t('inView');
  const available = snapshot.sources.some(s => ['aviation','maritime'].includes(s.category) && availableSource(s));
  const showTurns = counts => {
    const value = available ? String(counts.circling || 0) : '--';
    const total = turns.querySelector('b');
    if (total.textContent !== value) total.textContent = value;
    turns.classList.toggle('found',!!counts.circling);
  };
  counters.push(showTurns);
  showTurns({circling:craft.filter(circling).length});
  const compact = !!region.compact_controls && traffic;
  $('stats-toggle').hidden = !compact;
  const clear = $('clear-stat');
  clear.hidden = !compact || !($('category').value || $('query').value || onlyNew);
  if (!clear.hidden) {
    const label = $('category').value ? $('category').selectedOptions[0].text : onlyNew ? t('since') : $('query').value;
    clear.querySelector('span').textContent = label;
    clear.setAttribute('aria-label',t('clear') + ' / ' + label);
    $('craft').hidden = true;
  }
  if (compact) {
    for (const [category,kind] of [['aviation','air-total'],['maritime','ship-total'],['anomaly','anomaly']]) {
      const value = box.querySelector('[data-layer=' + kind + '] b');
      const total = $('total-' + category);
      total.parentElement.hidden = !value;
      if (!value) continue;
      const sync = () => {
        if (total.lastChild.nodeValue !== value.textContent) total.lastChild.nodeValue = value.textContent;
      };
      sync();
      counters.push(sync);
    }
    counters.push(updateStats);
  }
  updateCounts = (locate,visible) => {
    inFrame = locate;
    marks?.draw();
    orbitView?.draw();
    coverage.draw(map);
    air.view(visible,staleSources);
    const counts = countVisible(visible,locate);
    for (const row of hidden) {
      if (!row.geometry || !locate(row.geometry.coordinates,row)) continue;
      const key = row.category + ':hidden';
      counts[key] = (counts[key] || 0) + 1;
    }
    for (const update of counters) update(counts);
  };
}
function drawDays(events) {
  $('days').replaceChildren();
  const days = new Map();
  for (let d=6; d>=0; d--) {
    const ts = latest.generated - 86400*d;
    const key = local(ts,{day:'numeric',month:'numeric'});
    days.set(key,{label:local(ts,{weekday:'short',day:'numeric'}),n:0});
  }
  for (const r of events) {
    const day = days.get(local(r.time,{day:'numeric',month:'numeric'}));
    if (day) day.n++;
  }
  const max = Math.max(1,...Array.from(days.values(),d => d.n));
  for (const [k,d] of days) {
    const b = button(d.label, () => {period = k; onlyNew = false; render();});
    b.setAttribute('aria-pressed',String(period === k));
    b.title = d.n + ' ' + t('events');
    const bar = node('span');
    bar.style.opacity = 0.1 + 0.9 * d.n/max;
    b.append(bar);
    $('days').append(b);
  }
  $('range').textContent = region.timezone;
  const hours = new Intl.NumberFormat(lang,{style:'unit',unit:'hour',unitDisplay:'long'});
  for (const control of $('periods').children) {
    const n = Number(control.value);
    control.setAttribute('aria-pressed',String(control.value === String(period)));
    control.setAttribute('aria-label',n ? hours.format(n) : t(control.value));
  }
}
function render() {
  if (!snapshot || authDenied) return;
  const query = $('query').value.toLowerCase().trim();
  const clock = now();
  staleSources.clear();
  const reports = trafficRows(snapshot.events,clock);
  const matches = reports.filter(row => onlyNew ? row.changed > since : periodRows(row));
  const pins = (snapshot.last_seen || []).filter(r => r.expires > clock)
    .map(r => ({...r,category:'lastSeen'}));
  const ground = trafficRows(snapshot.ground || [],clock);
  trafficStatus(reports,ground);
  const shown = row => !hideStale || row.metric !== 'transport' || !row.stale;
  const events = hideStale ? reports.filter(shown) : reports;
  $('layers').classList.toggle('current-only',hideStale);
  const choice = $('craft').value;
  const include = row => craftMatches(row,choice);
  currentEvents = [...events,...locations,...pins,...ground.filter(shown)].filter(include);
  const traffic = snapshot.sources.filter(s => ['aviation','maritime'].includes(s.category) && !overdue(s));
  trafficDeadline = Math.min(...traffic.map(s => s.success + (s.max_age || 2 * s.interval + 120)));
  for (const pin of pins) trafficDeadline = Math.min(trafficDeadline,pin.expires-1);
  const extra = extraShips();
  if (extra) trafficDeadline = Math.min(trafficDeadline,extra.expires-1);
  const routing = sources.get('ripestat');
  if (routing && !overdue(routing)) {
    trafficDeadline = Math.min(trafficDeadline,routing.success + 2 * routing.interval + 120);
    const report = events.find(r => r.source === 'ripestat' && r.metric === 'bgp_routing');
    if (report && report.time + 21600 >= clock) trafficDeadline = Math.min(trafficDeadline,report.time + 21600);
  }
  for (const row of [...reports,...ground]) {
    const limit = !row.stale && sources.get(row.source).max_age;
    if (limit && row.time + limit >= clock) trafficDeadline = Math.min(trafficDeadline,row.time + limit);
    if (circling(row) && row.circling.expires) trafficDeadline = Math.min(trafficDeadline,row.circling.expires);
  }
  const selected = matches.filter(row => include(row) && active.has(row.category) && (!picked || picked === row.category) &&
    (trafficFilter === 'circling' ? circling(row) :
      trafficFilter === 'anomaly' ? anomaly(row) : trafficFilter === 'difference' ? !!row.missing_feed :
        trafficFilter === 'verified' ? row.status === 'verified' :
        !trafficFilter || row.classification === trafficFilter || trafficType(row) === trafficFilter) &&
    (!query || [row.title,row.location,sources.get(row.source).name,row.id,row.operator,row.role,row.model,row.description,
      row.classification,registration(row),row.identity,row.vessel_name,currentFeeds(row),anomalyText(row),turnText(row),
      flightLinks.search(row)].join(' ').toLowerCase().includes(query)));
  const hidden = hideStale ? selected.filter(row => !shown(row)) : [];
  const rows = hidden.length ? selected.filter(shown) : selected;
  drawFacts(hideStale ? matches.filter(shown) : matches,events,hidden);
  const places = trafficFilter || onlyNew ? [] : [...pins.filter(periodRows),...ground.filter(periodRows),...locations].filter(row =>
    shown(row) &&
    include(row) && (!picked || row.category === picked) && (query || active.has(row.category)) &&
    (!query || [row.title,row.source,row.identity,row.flight,row.model,t(row.category),flightLinks.search(row)].join(' ').toLowerCase().includes(query)));
  if (query || picked) rows.push(...places);
  if (onlyNew) rows.sort((a,b) => b.changed - a.changed);
  if (!query && !picked && !trafficFilter && !onlyNew) {
    const headline = rows.findIndex(row => row.category === 'news');
    if (headline > 0) rows.unshift(...rows.splice(headline,1));
  }
  $('all').setAttribute('aria-pressed', String(!onlyNew));
  $('new').setAttribute('aria-pressed', String(onlyNew));
  $('summary').hidden = !onlyNew;
  $('summary').textContent = since ? t('last') + ' ' + stamp(since) : t('first');
  const changes = events.filter(r => r.changed > since).length;
  $('new').textContent = t('since') + (since && changes ? ' (' + changes + ')' : '');
  $('count').textContent = rows.length;
  listData = {rows,events,query,extra};
  if (!$('events').hidden) drawFeed();
  mapped = query || picked ? rows : [...rows,...places];
  map?.set(mapped,colors);
  inspection.sync(currentEvents);
  drawDays(events);
  updateHealth();
}
function drawFeed() {
  const {rows,events,query,extra} = listData;
  const feed = $('feed');
  const scroll = feed.firstChild ? feed.scrollTop : listScroll;
  const fragment = document.createDocumentFragment();
  if (extra && picked === 'maritime' && (!trafficFilter || trafficFilter === 'govShips') && !query && !onlyNew) {
    fragment.append(shipSummary(extra));
  }
  for (const r of rows) {
    const b = button('',() => selectReport(r.id),'row');
    const foot = node('small',currentFeeds(r) || sources.get(r.source)?.name || r.source);
    if (r.category === 'news') {
      const host = new URL(r.url).hostname.replace(/^www\./,'');
      if (host !== new URL(sources.get(r.source).url).hostname.replace(/^www\./,'')) foot.prepend(host + ' / ');
    }
    if (r.metric === 'transport') foot.append(node('small',t(r.classification)));
    if (r.precision === 'mention') foot.append(node('small',r.location));
    if (r.metric !== 'location') foot.append(node('em',r.revision > 1 && r.status !== 'corrected' ? t('revised') : t(r.status)));
    const title = r.description || r.model;
    let heading = r.title;
    if (r.category === 'aviation' && title) {
      heading = [r.flight || (r.registration !== 'unknown' && r.registration) || r.identity,title].filter(Boolean).join(' / ');
    } else if (r.category === 'maritime') {
      heading = [r.vessel_name || r.title,r.role,registration(r)].filter(v => v && v !== 'unknown').join(' / ');
    }
    b.append(tag(r),node('strong',heading),foot);
    fragment.append(b);
  }
  if (!rows.length) {
    const message = node('div',trafficFilter === 'govShips' ? t('govBasis') + ' / 0' : t('empty'),'empty');
    if (trafficFilter === 'circling' && !events.some(circling)) message.append(node('p',t('noTurn')));
    if (picked) {
      const group = snapshot.sources.filter(s => s.category === picked);
      if (trafficFilter === 'difference') {
        message.append(node('p',snapshot.compared_at ? t('compared') + ' / ' + stamp(snapshot.compared_at) : t('noComparison')));
      } else if (group.some(lateSource)) message.append(node('p',t('stale')));
      else if (group.length && group.every(s => s.count === 0)) message.append(node('p',t('gap')));
      if (group.length) message.append(button(t('sources'),showSources));
    }
    message.append(button(t('clear'),reset));
    fragment.append(message);
  }
  feed.replaceChildren(fragment);
  feed.scrollTop = scroll;
}
function translate() {
  document.documentElement.lang = lang;
  const title = lang === 'es' ? 'Buscar y usar herramientas' : 'Search and tools';
  $('board').title = title;
  $('board').setAttribute('aria-label',title);
  $('hud-age').querySelector('span').dataset.t = region?.compact_controls ? 'lastCheck' : 'ageShort';
  mapOnly(!!region?.compact_controls && document.body.classList.contains('map-only'));
  for (const item of document.querySelectorAll('[data-t]')) item.textContent = t(item.dataset.t);
  $('lang').lang = lang === 'es' ? 'en' : 'es';
  $('lang').textContent = lang === 'es' ? 'English' : 'Espa\u00f1ol';
  $('expand').textContent = t($('events').hidden ? 'restore':'expand');
  $('query').placeholder = t('search');
  $('query').setAttribute('aria-label',t('search'));
  $('category').setAttribute('aria-label',t('layers'));
  $('craft').setAttribute('aria-label',t('craftFilter'));
  $('close').setAttribute('aria-label',t('close'));
  $('text').textContent = t(textOnly ? 'map':'text');
  if (region) {
    air.update(snapshot,offline);
    sidebar();
    render();
  }
}
function placeBrief() {
  const parent = $('events').hidden ? $('scale') : document.querySelector('.asidehead');
  if ($('brief').parentNode !== parent) parent.prepend($('brief'));
}
function expand(on) {
  if (on === $('events').hidden) return;
  if (on) {
    listScroll = $('feed').scrollTop;
    $('feed').replaceChildren();
  }
  $('events').hidden = on;
  placeBrief();
  document.querySelector('main').classList.toggle('expanded',on);
  $('expand').setAttribute('aria-pressed',String(on));
  $('expand').textContent = t(on ? 'restore':'expand');
  if (!on && listData) drawFeed();
  requestAnimationFrame(() => map?.resize());
}
function reader(on) {
  if (on) marks?.close();
  if (on) mapOnly(false);
  if (on) expand(false);
  textOnly = on;
  air.update(snapshot,offline);
  document.body.classList.toggle('reader', on);
  $('text').textContent = t(on ? 'map':'text');
  if (!on) {
    if (map) map.resize();
    else if (!mapPending) startMap();
  }
}
async function startMap() {
  mapPending = true;
  const fail = () => {reader(true);warning(t('unavailableMap'));};
  try {
    const mod = await import('./map.js');
    map = await mod.makeMap(region,showMark,fail,(locate,visible) => updateCounts(locate,visible),air.details);
    air.update(snapshot,offline);
    marks = mapTools({host:$('map'),workspace:$('workspace'),region,button,node,popup,getMap:() => map});
    orbitView = orbits({host:$('map'),region,node,button,popup,getMap:() => map,
      getRows:() => snapshot.orbits || [],getObserver:() => map.center(),
      close:() => {
        $('panel').close();
        if (!$('legend').hidden) $('layers').click();
      }});
    $('board').disabled = false;
    $('area').hidden = !region.view_bbox;
    restoreView();
    sidebar();
    render();
  } catch {
    fail();
  } finally {
    mapPending = false;
  }
}
class SiteError extends Error {}
async function json(url) {
  const r = await fetch(url,{cache:'no-store',credentials:'same-origin',mode:'same-origin'});
  if (!r.ok) throw new SiteError(String(r.status));
  return r.json();
}
function display(result, saved) {
  latest = result.latest;
  snapshot = result.snapshot;
  regional(snapshot,{replay:!!replayTime});
  offline = saved;
  const first = !region;
  region = snapshot.region;
  if (first) journal = notebook({node,button,popup,region});
  if (!region.show_saved_traffic) hideStale = false;
  document.body.classList.toggle('compact',!!region.compact_controls);
  $('map-toggle').hidden = !region.compact_controls;
  sources = new Map(snapshot.sources.map(s => [s.id,s]));
  locations = [...(snapshot.locations || []),...(snapshot.detections || [])];
  const added = new Set(locations.map(row => row.category));
  if (snapshot.last_seen) added.add('lastSeen');
  if (snapshot.ground) added.add('ground');
  const previous = extraLayers;
  extraLayers = Object.keys(locationColors).filter(cat => added.has(cat));
  if (first) active = defaultLayers();
  else for (const cat of extraLayers) if (!previous.includes(cat) && !optionalLayers.includes(cat)) active.add(cat);
  $('loading').hidden = true;
  document.querySelector('main').hidden = false;
  $('region').textContent = region.name;
  document.title = region.name + ' / Cheyenne';
  warning(saved ? t('offline') + ' / ' + stamp(latest.generated) : '');
  if (saved) reader(true);
  $('text').disabled = saved;
  translate();
  if (first && !saved) {
    if (new URLSearchParams(location.search).has('text')) reader(true);
    else startMap();
  }
  if (!saved && !replayTime) put('visited',latest.generated);
}
function denied(error) {
  if (error instanceof SiteError && ['401','403'].includes(error.message)) {
    authDenied = true;
    regional(null);
    replay.reset();
    liveResult = null;
    coverage.reset();
    orbitView?.reset();
    marks?.close();
    mapOnly(false);
    $('map-toggle').hidden = true;
    $('panel').close();
    air.update({},true);
    $('saved-traffic').hidden = true;
    document.querySelector('main').hidden = true;
    $('region').textContent = '';
    $('area').hidden = true;
    $('loading').hidden = true;
    for (const id of ['sources','health','lang']) $(id).disabled = true;
    warning(t('auth'));
    return true;
  }
  return false;
}
async function refresh() {
  if (busy || authDenied) return;
  busy = true;
  lastPoll = now();
  try {
    const next = await json('data/latest.json');
    if (next.version !== 1 || !/^data\/snapshots\/[a-f0-9]{16}\.json$/.test(next.snapshot)) throw new SiteError();
    if (authDenied || (replayTime && next.snapshot === liveResult.latest.snapshot)) return;
    if (!offline && next.snapshot === latest?.snapshot) {
      if (refreshError) {
        refreshError = '';
        render();
      } else updateHealth();
      warning('');
      return;
    }
    const data = await json(next.snapshot);
    if (data.version !== 1 || !Array.isArray(data.events)) throw new SiteError();
    refreshError = '';
    if (authDenied) return;
    liveResult = {latest:next,snapshot:data};
    if (replayTime) {
      if (data.history?.some(row => row.snapshot === latest.snapshot)) return;
      replay.reset();
      replayTime = 0;
    }
    display(liveResult,false);
  } catch (error) {
    if (!denied(error) && !replayTime) {
      const copy = !snapshot && error instanceof TypeError && await readBriefing();
      if (copy) display(copy,true);
      else if (!offline) {
        $('loading').hidden = true;
        if (region?.show_saved_traffic && snapshot) {
          refreshError = error instanceof SiteError && error.message === '429' ? '429' : 'error';
          render();
        }
        warning($('saved-traffic').hidden ? t('error') : '');
      }
    }
  } finally {
    busy = false;
  }
}
for (const category of ['aviation','maritime']) {
  $('total-' + category).prepend(icon({category,classification:'civilian'}));
}
$('map-toggle').onclick = () => mapOnly(!document.body.classList.contains('map-only'));
$('board').disabled = true;
function restoreView() {
  const view = readView(region);
  if (!view) return;
  const allowed = id => [...$(id).options].some(o => o.value === view[id]);
  if (allowed('craft')) $('craft').value = view.craft;
  if (allowed('category')) [picked,trafficFilter = ''] = view.category.split(':');
  hideStale = !!region.show_saved_traffic && view.hideStale === true;
  period = view.period;
  active = new Set([...region.layers,...extraLayers].filter(cat => view.active.includes(cat)));
  document.body.classList.toggle('all-tracks',view.tracks === true);
  document.body.classList.toggle('no-auto-tracks',view.manual === true);
  for (const [kind,on] of map.layers) if (on !== view.layers.includes(kind)) map.showLayer(kind,!on);
  if (view.airspace === false) $('map-airspace')?.click();
  map.fit(view.bounds);
}
$('board').onclick = () => {
  if (!map || textOnly || authDenied || inspection.current) return;
  const l = (en,es) => lang === 'es' ? es : en;
  const contents = () => {
    const rows = mapped.filter(r => r.geometry?.type === 'Point' && r.category !== 'imagery' && inFrame?.(r.geometry.coordinates,r));
    openContents({node,button,popup,t,rows,tag,report:id => {
      if (currentEvents.some(row => row.id === id)) selectReport(id);
      else contents();
    }});
  };
  const actions = [
    ['in-view',l('In view','En pantalla'),l('List map items','Lista de puntos'),contents,
      'M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1'],
    ['draw-tools',l('Measure and draw','Medir y dibujar'),l('Pins, ruler and notes','Puntos, regla y notas'),marks.open,
      'M2 16 16 2l6 6L8 22ZM6 12l3 3m1-7 2 2m2-6 3 3'],
    ['journal',l('Investigation','Investigaci\u00f3n'),l('Notes and evidence','Notas y pruebas'),journal.open,
      'M5 3h15v18H5zM3 8h4m-4 8h4m3-8h6m-6 4h6m-6 4h4']
  ];
  if (snapshot.products?.length && /^assets\/[a-f0-9]{16}\/$/.test(latest.assets)) {
    const assetBase = new URL(latest.assets,location.href);
    const products = snapshot.products;
    actions.push(['products',l('Imagery','Im\u00e1genes'),products.length > 1 ? l('Compare dates','Comparar fechas') : l('View and save','Ver y guardar'),
      () => showProducts({products,node,button,popup,assetBase}),'M3 4h18v16H3ZM3 17l6-6 4 4 3-3 5 5M15 8h1v1h-1z']);
  }
  if (snapshot.orbits?.length) {
    actions.push(['orbits',l('Satellites','Sat\u00e9lites'),l('Tracks and passes','Rutas y pasos'),orbitView.open,
      'M8 11l5-5 5 5-5 5ZM2 9l4-4 3 3-4 4ZM15 17l4-4 3 3-4 4ZM4 16q0 4 4 4m-6-4q0 6 6 6']);
  }
  if (snapshot.trends?.length) {
    actions.push(['trends',l('Trends','Tendencias'),l('Graphs and CSV','Gr\u00e1ficas y CSV'),
      () => openTrends({node,popup,series:snapshot.trends}),'M3 3v18h18M6 16l5-6 4 3 6-8']);
  }
  openBoard({node,button,popup,map,region,t,rows:currentEvents,report:selectReport,actions,
    share:() => viewLink({map,period,active,hideStale,craft:$('craft').value,category:$('category').value,
      airspace:$('map-airspace')?.checked})});
};
$('stats-toggle').onclick = showStats;
$('clear-stat').onclick = () => {
  onlyNew = false;
  $('query').value = '';
  choose('');
};
$('saved-traffic').onclick = showSources;
$('lang').onclick = () => {lang = lang === 'en' ? 'es':'en';put('lang',lang);translate();};
$('layers').onclick = () => {
  $('legend').hidden = !$('legend').hidden;
  $('layers').setAttribute('aria-expanded',String(!$('legend').hidden));
};
document.addEventListener('click',e => {
  if (!e.target.closest('#layers, #legend') && !$('legend').hidden) $('layers').click();
});
$('expand').onclick = () => expand(!$('events').hidden);
function fitArea(full) {
  const control = $('area');
  control.setAttribute('aria-pressed',String(full));
  control.dataset.t = full ? 'startArea' : 'fullArea';
  control.textContent = t(control.dataset.t);
  map?.fit(full ? region.bbox : region.view_bbox || region.bbox);
}
$('area').onclick = () => fitArea($('area').getAttribute('aria-pressed') !== 'true');
$('fit').onclick = () => {
  reset();
  listScroll = $('feed').scrollTop = 0;
  fitArea(false);
};
$('turns').onclick = () => {
  period = 'day';
  onlyNew = false;
  $('query').value = '';
  choose('','circling');
};
document.addEventListener('keydown',e => {
  if (e.key === '/' && !$('panel').open && !inspection.current && !$('board').disabled &&
      !textOnly && !authDenied && !e.ctrlKey && !e.metaKey && !e.altKey &&
      !e.target.closest('input,textarea,select,[contenteditable]') && !$('workspace').classList.contains('placing-mark')) {
    e.preventDefault();
    $('board').click();
    $('locate')?.focus();
    return;
  }
  if (e.key !== 'Escape' || $('panel').open) return;
  if (inspection.current) return inspection.close();
  if (document.body.classList.contains('map-only')) return mapOnly(false);
  if (!$('legend').hidden) $('layers').click();
  else if ($('events').hidden) expand(false);
});
$('craft').onchange = () => {
  onlyNew = false;
  picked = trafficFilter = $('query').value = '';
  for (const cat of ['aviation','maritime']) if (region.layers.includes(cat)) active.add(cat);
  listScroll = $('feed').scrollTop = 0;
  sidebar();
  render();
};
$('query').oninput = render;
$('category').onchange = e => choose(...e.target.value.split(':'));
$('new').onclick = () => {onlyNew = true;render();};
$('all').onclick = () => {onlyNew = false;render();};
for (const control of $('periods').children) control.onclick = () => {
  period = Number(control.value) || control.value;
  onlyNew = false;
  render();
};
$('text').onclick = () => reader(!textOnly);
$('sources').onclick = $('health').onclick = () => {if (snapshot) showSources();};
$('panel').onclick = e => {if (e.target === $('panel')) $('panel').close();};
function poll() {
  if (document.hidden || authDenied) return;
  air.tick();
  if (now() > trafficDeadline) render();
  refresh();
}
document.addEventListener('visibilitychange',poll);
window.addEventListener('online',poll);
setInterval(poll,30000);
setInterval(() => {
  if (document.hidden || offline || authDenied || replayTime) return;
  air.tick();
  const clock = now();
  if (clock > trafficDeadline) render();
  if (clock - lastPoll >= 5 && region?.show_saved_traffic && !refreshError &&
      snapshot.sources.some(s => s.category === 'aviation' && !s.error && s.success && s.interval < s.max_age &&
        clock >= s.success + s.max_age - 5 && clock < s.success + s.max_age + 30)) refresh();
},1000);
translate();
refresh();
retireUnusedWorker();
