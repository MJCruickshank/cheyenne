import {tr} from './i18n.js';
import {overviewTracks,trackLayer} from './track.js';
import {flagOf} from './maritime-registration.js';

const plane = 'M12 1Q14 2 14 5V9L23 14V16L14 13.5L13.5 19L17 21V23L12 22L7 23V21L10.5 19L10 13.5L1 16V14L10 9V5Q10 2 12 1Z';
const rotor = 'M12 2Q16 3 16 9L21 4L22 6L17 11L22 16L20 18L15 13L13.5 16L13 20H16V22H8V20H11L10.5 16L9 13L4 18L2 16L7 11L2 6L3 4L8 9Q8 3 12 2Z';
const ship = 'M10 2H14V5H19V11L23 13L19 21H5L1 13L5 11V5H10ZM8 10L12 8L16 10V7H8Z';
const hull = 'M12 1Q18 7 18 12V21L15 23H9L6 21V12Q6 7 12 1ZM9 12V18H15V12Z';
const colors = {military:'#ffaf79',civilian:'#a6e2fc',unknown:'#cad3dc'};
export const locationColors = {lastSeen:'#ff987b',ground:'#abc9d1',bases:'#e3b2ff',airports:'#a9ccff',ports:'#8af3d9',navaids:'#ffdc85',sites:'#f1d8a4',detections:'#bfe8a6'};
export const optionalLayers = ['airports','navaids','ports','ground','detections'];
const symbols = {
  detections:'M2 3H9V6H5V9H2ZM15 3H22V9H19V6H15ZM2 15H5V18H9V21H2ZM19 15H22V21H15V18H19ZM7 12L12 7L17 12L12 17Z',
  lastSeen:'M12 23C10 20 3 14 3 10A9 9 0 1 1 21 10C21 14 14 20 12 23ZM12 4A6 6 0 1 0 12 16A6 6 0 1 0 12 4ZM11 6H13V9L16 11L15 13L11 10Z',
  bases:'M3 3H21V12Q21 18 12 23Q3 18 3 12ZM12 5L10 9L5 10L9 13L8 18L12 15L16 18L15 13L19 10L14 9Z',
  airports:'M6 1H18V23H6ZM11 3V7H13V3ZM11 10V14H13V10ZM11 17V21H13V17Z',
  ports:'M10 9A4 4 0 1 1 14 9V11H18V14H14V19Q18 18 19 15L16 15L21 10L24 16L22 16Q20 21 12 23Q4 21 2 16H0L3 10L8 15H5Q6 18 10 19V14H6V11H10ZM10.5 5.5A1.5 1.5 0 1 0 13.5 5.5A1.5 1.5 0 1 0 10.5 5.5',
  navaids:'M12 1L23 12L12 23L1 12ZM12 6L6 12L12 18L18 12ZM12 9L15 12L12 15L9 12Z',
  sites:'M12 1L22 7V17L12 23L2 17V7ZM12 7L7 10V14L12 17L17 14V10Z'
};
const aircraftNames = {
  C17:'C-17 cargo jet', C27J:'C-27J Spartan', C130:'C-130 Hercules', C30J:'C-130J Super Hercules',
  B737:'Boeing 737-700', B738:'Boeing 737-800', B739:'Boeing 737-900', B38M:'Boeing 737 MAX 8',
  B39M:'Boeing 737 MAX 9', B752:'Boeing 757-200', B763:'Boeing 767-300', B77W:'Boeing 777-300ER',
  B788:'Boeing 787-8', B789:'Boeing 787-9', A319:'Airbus A319', A320:'Airbus A320',
  A321:'Airbus A321', A20N:'Airbus A320neo', A21N:'Airbus A321neo'
};

function aircraftName(row) {
  if (row.category !== 'aviation' && !row.ground) return '';
  if (row.model === 'C17' && document.documentElement.lang === 'es') return 'C-17 de carga';
  if (aircraftNames[row.model]) return aircraftNames[row.model];
  if (row.description || row.model) return row.description || row.model;
  const flight = /^Aircraft (\S+) \(ICAO /.exec(row.title);
  return row.flight || flight?.[1] || (row.registration !== 'unknown' && row.registration) || row.identity || '';
}

const term = key => tr(key,document.documentElement.lang);
const feedName = key => ({adsbfi:'adsb.fi',adsblol:'adsb.lol'})[key] || key;

export function currentFeeds(row) {
  return row.feeds?.map(feedName).join(', ');
}

export function lastText(row) {
  const utc = n => new Date(n*1000).toISOString().slice(11,19) + ' UTC';
  return term('lastSeen') + ' ' + utc(row.last_seen) + ' / ' + term('noSignal') + ' ' +
    row.checked_feeds.map(feedName).join(', ') + ' / ' + utc(row.absent_at);
}

export function trafficPosition(row,source,clock,keep,failed = false) {
  if (!source?.success || !Number.isFinite(row.time) || row.time > clock) return null;
  const limit = source.max_age || 2 * source.interval + 120;
  if (!(keep && failed) && !row.stale && !source.error && clock - source.success <= limit &&
      (!source.max_age || clock - row.time <= source.max_age)) return row;
  if (!keep) return null;
  return row.stale ? row : {...row,stale:true};
}

function reportTime(time) {
  return new Date(time*1000).toISOString().slice(0,19).replace('T',' ') + ' UTC';
}

export function staleText(row) {
  return row.stale ? term('stalePosition') + ' / ' + reportTime(row.time) : '';
}

function staleBadge(button,traffic,stale) {
  const mixed = stale.length < traffic.length;
  const times = stale.map(r => r.time);
  const first = Math.min(...times), last = Math.max(...times);
  const count = stale.length + '/' + traffic.length;
  const note = traffic.length === 1 ? staleText(stale[0]) :
    term('stalePosition') + ' / ' + count + ' / ' + reportTime(first) + (first === last ? '' : ' - ' + reportTime(last));
  button.classList.add(mixed ? 'mixed-stale' : 'stale');
  button.dataset.staleCount = String(stale.length);
  button.title = [button.title,note].filter(Boolean).join(' / ');
  button.setAttribute('aria-label',button.getAttribute('aria-label') + ' / ' + note);
  const badge = document.createElement('span');
  badge.className = 'stale-badge';
  badge.setAttribute('aria-hidden','true');
  if (mixed) badge.textContent = stale.length;
  button.append(badge);
}

export function unclassified(row) {
  return row.metric === 'transport' && !row.last_seen && (!row.classification || row.classification === 'unknown');
}

export function craftMatches(row,choice) {
  if (choice === 'all' || (row.metric !== 'transport' && !row.last_seen && !row.ground)) return true;
  const kind = row.classification || 'unknown';
  return choice === 'exclude' ? kind !== 'civilian' : kind === choice;
}

export function anomaly(row) {
  return !!row.missing_feed || unclassified(row);
}

export function trafficType(row) {
  if (row.metric !== 'transport' || row.last_seen) return '';
  if (row.category === 'aviation') {
    if (row.rotorcraft) return 'helicopters';
    if (row.classification === 'military') return 'milPlanes';
  }
  if (row.category === 'maritime' && (row.classification === 'military' || row.role === 'Law enforcement')) return 'govShips';
  return '';
}

export function anomalyText(row) {
  if (!row.missing_feed) return '';
  const time = new Date(row.compared_at*1000).toLocaleString(document.documentElement.lang,
    {timeZone:'UTC',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
  return [term('difference'),term('seenBy') + ' ' + feedName(row.comparison_feed || row.source),
    term('missingFrom') + ' ' + feedName(row.missing_feed),term('compared') + ' ' + time + ' UTC'].join(' / ');
}

export function circling(row) {
  const turn = row.circling;
  return turn && (!turn.expires || turn.expires >= Math.floor(Date.now()/1000));
}

export function turnText(row) {
  if (!circling(row)) return '';
  const turn = row.circling;
  const clock = n => new Date(n*1000).toISOString().slice(11,19);
  return [term('circling'),turn.degrees + '\u00b0 ' + term(turn.direction),
    term('radius') + ' ' + turn.radius_m + ' m',turn.samples + ' ' + term('positions'),
    clock(turn.start) + ' - ' + clock(turn.end) + ' UTC'].join(' / ');
}

export function flagOrder(row) {
  return (circling(row) ? 2 : 0) + (row.missing_feed ? 1 : 0);
}

function color(row) {
  if (locationColors[row.category]) return locationColors[row.category];
  if (row.category === 'maritime' && row.classification !== 'military') {
    return row.classification === 'civilian' ? '#45dbca' : '#9bbeb9';
  }
  return colors[row.classification] || colors.unknown;
}

export function registration(row) {
  if (row.category !== 'maritime') return row.registration;
  if (row.flag && row.flag !== 'unknown') return row.flag;
  const id = /^MMSI ([0-9]{9})$/.exec(row.identity);
  return (id && flagOf(id[1])) || 'unknown';
}

export function icon(row) {
  const vessel = row.category === 'maritime';
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('width','24');
  svg.setAttribute('height','24');
  svg.setAttribute('aria-hidden','true');
  const path = document.createElementNS(ns,'path');
  const heading = !row.last_seen && Number.isFinite(row.heading);
  path.setAttribute('d',symbols[row.category] || (vessel ? (heading ? hull : ship) : row.rotorcraft ? rotor : plane));
  if (heading) path.setAttribute('transform','rotate(' + row.heading + ' 12 12)');
  path.setAttribute('fill',color(row));
  path.setAttribute('fill-rule','evenodd');
  path.setAttribute('stroke','#0a1c2b');
  path.setAttribute('stroke-linejoin','round');
  path.setAttribute('stroke-width','1.25');
  svg.append(path);
  return svg;
}

export function positions(rows) {
  const groups = new Map();
  for (const row of rows) {
    if (!row.geometry || row.category === 'imagery') continue;
    const key = row.geometry.coordinates.join();
    const group = groups.get(key) || {row,ids:[],traffic:[]};
    if (row.metric === 'transport' || row.metric === 'location') {
      if (!group.traffic.length) group.row = row;
      group.traffic.push(row);
    }
    group.ids.push(row.id);
    groups.set(key,group);
  }
  return groups;
}

export function flightData(row) {
  const values = [];
  if (row.ground) values.push(term('ground'));
  if (Number.isFinite(row.altitude_ft)) values.push(row.altitude_ft.toLocaleString(document.documentElement.lang) + ' ft');
  if (Number.isFinite(row.speed_kt)) {
    const speed = row.category === 'maritime' ? Math.round(row.speed_kt*10)/10 : Math.round(row.speed_kt);
    values.push(speed.toLocaleString(document.documentElement.lang) + ' kt');
  }
  return values.join(' / ');
}

function summary(rows) {
  const counts = {plane:0,rotor:0,ship:0,place:0,lost:0,parked:0};
  for (const row of rows) counts[row.ground ? 'parked' : row.last_seen ? 'lost' : row.metric === 'location' ? 'place' :
    row.category === 'maritime' ? 'ship' : row.rotorcraft ? 'rotor' : 'plane']++;
  return Object.entries(counts).filter(([,n]) => n).map(([key,n]) =>
    n + ' ' + tr(key + (n === 1 ? '' : 's'), document.documentElement.lang)).join(', ');
}

function priority(row,selected) {
  if (selected && row.geometry.coordinates.join() === selected) return 16;
  if (row.last_seen) return 3.25;
  if (row.metric === 'location') return row.category === 'bases' ? 3.5 : -1;
  return flagOrder(row)*4 + (row.classification === 'military' ? 2 : 0) + (row.rotorcraft ? 1 : 0);
}

export function countVisible(rows,locate) {
  const counts = Object.create(null);
  const add = key => counts[key] = (counts[key] || 0) + 1;
  for (const row of rows) {
    if (!row.geometry || !locate(row.geometry.coordinates,row)) continue;
    add(row.category);
    if (row.stale) add(row.category + ':stale');
    if (row.classification) add(row.category + ':' + row.classification);
    const type = trafficType(row);
    if (type) add(type);
    if (anomaly(row)) add('anomaly');
    if (row.missing_feed) add('difference');
    if (circling(row)) add('circling');
  }
  return counts;
}

function altitude(row) {
  return row?.category === 'aviation' && !row.ground && !row.last_seen && Number.isFinite(row.altitude_ft) ?
    row.altitude_ft : 0;
}

function* atHeight(groups,tilted) {
  for (const group of groups.values()) {
    if (!tilted || group.traffic.length < 2 || group.traffic.every(r => !altitude(r))) {
      yield group;
      continue;
    }
    const ids = group.ids.filter(id => !group.traffic.some(r => r.id === id));
    for (const row of group.traffic) yield {traffic:[row],ids:[row.id,...ids.splice(0)]};
  }
}

function clusters(groups,locate,selected,tilted) {
  const points = [];
  for (const {ids,traffic} of atHeight(groups,tilted)) {
    if (!traffic.length) continue;
    const row = traffic.reduce((a,b) => priority(a,selected) >= priority(b,selected) ? a : b);
    const point = locate(row.geometry.coordinates,row);
    if (!point) continue;
    const [x,y] = point;
    points.push({row,ids:[...ids],traffic:[...traffic],x,y,rank:priority(row,selected)});
  }
  const radius = points.length > 60 ? 46 : 36;
  const result = [];
  for (const point of points.sort((a,b) => b.rank - a.rank)) {
    let near, distance = Infinity;
    for (const group of result) {
      const gap = Math.hypot(group.x-point.x,group.y-point.y);
      if (gap < distance && gap < radius) {
        near = group;
        distance = gap;
      }
    }
    if (near) {
      near.traffic.push(...point.traffic);
      near.ids.push(...point.ids);
    } else result.push(point);
  }
  return result.sort((a,b) => b.rank - a.rank || b.traffic.length - a.traffic.length);
}

function closeCaption(row,name) {
  const vessel = row.category === 'maritime';
  const label = vessel ? [name,row.role,registration(row)] :
    [row.flight || row.registration,name || row.identity];
  const title = [...new Set(label.filter(s => s && s !== 'unknown'))].join(' / ');
  const course = Number.isFinite(row.heading) ? row.heading + '\u00b0' : '';
  const rate = Number.isFinite(row.vertical_fpm) && row.vertical_fpm ? row.vertical_fpm + ' ft/min' : '';
  const metrics = [flightData(row),course,rate].filter(Boolean).join(' / ');
  const start = row.track?.[0]?.[0];
  const utc = n => new Date(n*1000).toISOString().slice(11,16);
  const history = Number.isFinite(start) && start < row.time ?
    utc(start) + '-' + utc(row.time) + 'Z / ' + row.track.length + ' ' + term('positions') :
    Number.isFinite(row.time) ? utc(row.time) + 'Z' : '';
  return [title || row.title,metrics,history].filter(Boolean);
}

function caption(button,group,boxes,w,top,bottom,close) {
  const {row,traffic,x,y} = group;
  const many = traffic.length > 1;
  const vessel = row.category === 'maritime';
  const name = many ? summary(traffic) : row.last_seen ? row.flight || row.identity : row.metric === 'location' ? row.title :
    vessel ? row.vessel_name || row.identity || row.title : aircraftName(row);
  const extra = vessel ? [row.role,registration(row)].filter(s => s && s !== 'unknown').join(' / ') : flightData(row);
  const value = many ? '' : row.last_seen ? term('lastSeen') + ' ' + new Date(row.time*1000).toISOString().slice(11,16) + 'Z' :
    circling(row) ? term('circling') : row.missing_feed ? term('missingFrom') + ' ' + feedName(row.missing_feed) : extra;
  const mph = !many && !vessel && !row.last_seen && !flagOrder(row) && Number.isFinite(row.speed_kt) ? ' (' + Math.round(row.speed_kt * 1.15078) + ' mph)' : '';
  const choices = [...new Set([value + mph,value,''])].map(text => [name,text].filter(Boolean));
  if (close && !many && !row.last_seen && row.metric === 'transport') choices.unshift(closeCaption(row,name));
  for (const lines of choices) {
    if (!lines.length) continue;
    const width = Math.min(248,Math.max(...lines.map((s,i) => s.length * (i ? 6.6 : 7.3))) + (many ? 30 : 8));
    const height = many ? 30 : 16*lines.length+2;
    const left = Math.min(w-width-4,Math.max(4,x-width/2));
    const rightEdge = x + (many ? 24 : 19);
    const leftEdge = x - width - (row.missing_feed ? 25 : 19);
    const options = [[rightEdge,y-height/2],[leftEdge,y-height/2],[left,y-height-25],[left,y+19]];
    for (const shift of [16,-16,32,-32,48,-48,64,-64]) {
      options.push([rightEdge,y-height/2+shift],[leftEdge,y-height/2+shift]);
      if (many && Math.abs(shift) >= 48) options.push([left,y-height/2+shift]);
    }
    for (const [a,b] of options) {
      if (a < 3 || a+width > w-3 || b < top || b+height > bottom) continue;
      if (boxes.some(r => a < r.right && a+width > r.left && b < r.bottom && b+height > r.top)) continue;
      const label = document.createElement('span');
      label.className = many ? 'vehicle-caption cluster' : 'vehicle-caption';
      label.style.left = (a-x+20) + 'px';
      label.style.top = (b-y+20) + 'px';
      label.style.width = width + 'px';
      label.textContent = lines[0];
      for (const text of lines.slice(1)) {
        const stats = document.createElement('span');
        stats.textContent = text;
        if (text.includes('Z / ')) stats.className = 'history';
        label.append(stats);
      }
      const dx = Math.max(a,Math.min(x,a+width)) - x;
      const dy = Math.max(b,Math.min(y,b+height)) - y;
      button.style.setProperty('--leader',Math.hypot(dx,dy) + 'px');
      button.style.setProperty('--angle',Math.atan2(dy,dx) + 'rad');
      button.append(label);
      boxes.push({left:a-2,right:a+width+2,top:b-2,bottom:b+height+2});
      return true;
    }
  }
  return false;
}

export function trafficLayer(host,open,onView,drawNames) {
  const overview = overviewTracks(host);
  const drawTrack = trackLayer(host);
  const layer = document.createElement('div');
  layer.className = 'traffic';
  host.append(layer);
  const world = !!document.getElementById('globe');
  return (groups,project,top,bottom,selected,reserved = [],track = null,zoom = 1) => {
    const close = !track && zoom >= (world ? 4 : 1.35);
    const all = !track && document.body.classList.contains('all-tracks');
    const automatic = close && !document.body.classList.contains('no-auto-tracks');
    drawTrack(track,project,top,bottom,track && circling(track) && track.circling);
    if (track) {
      groups = positions([track]);
      selected = track.geometry.coordinates.join();
    }
    const w = host.clientWidth;
    const projected = new Map();
    const tilted = project.tilted?.();
    function locate(xy,row) {
      const key = row || xy;
      if (!projected.has(key)) {
        const [x,y] = project(xy,tilted ? altitude(row) : 0);
        projected.set(key,x >= 0 && x <= w && y >= top && y <= bottom ? [x,y] : null);
      }
      return projected.get(key);
    }
    const markers = clusters(groups,locate,selected,tilted);
    const visible = markers.flatMap(group => group.traffic);
    const trails = all ? [...groups.values()].flatMap(group => group.traffic) : automatic ? visible : [];
    overview(trails,project,top,bottom,close);
    onView?.(locate,visible);
    const boxes = markers.map(group => {
      const {x,y,row,traffic} = group;
      const stale = group.stale = traffic.filter(r => r.stale === true);
      const mixed = stale.length && stale.length < traffic.length;
      const width = mixed ? 13 + 6*String(stale.length).length : 0;
      return {
        left:x-Math.max(row.missing_feed ? 23 : 15,width),right:x+(traffic.length > 1 ? 21 : 15),
        top:y-(row.missing_feed || traffic.length > 1 ? 23 : 15),
        bottom:y+(stale.length ? traffic.some(circling) ? 32 : 20 : 15)
      };
    });
    boxes.unshift(...reserved);
    drawNames?.(project,boxes,top,bottom,zoom);
    const fragment = document.createDocumentFragment();
    for (const group of markers) {
      const {x,y,row,ids,traffic} = group;
      const button = document.createElement('button');
      button.className = 'vehicle';
      button.dataset.kind = row.classification;
      button.dataset.category = row.category;
      button.style.left = x + 'px';
      button.style.top = y + 'px';
      button.style.color = color(row);
      const differences = traffic.filter(r => r.missing_feed);
      const unknown = traffic.filter(unclassified);
      const title = traffic.length > 1 ? summary(traffic) : row.last_seen ? lastText(row) + ' / ' + row.title : row.title;
      button.setAttribute('aria-label',title);
      const xy = row.geometry.coordinates, feet = altitude(row);
      const heading = project.heading?.(xy,feet,row.heading);
      button.append(icon(Number.isFinite(heading) ? {...row,heading} : row));
      if (tilted && feet > 0 && traffic.length === 1) {
        const [u,v] = project(xy);
        const length = Math.hypot(u-x,v-y);
        if (length >= 5 && u >= 0 && u <= w && v >= top && v <= bottom) {
          const line = document.createElement('span');
          line.className = 'altitude-drop';
          line.setAttribute('aria-hidden','true');
          line.style.height = length + 'px';
          line.style.transform = 'rotate(' + Math.atan2(x-u,v-y) + 'rad)';
          button.prepend(line);
        }
      }
      if (differences.length) {
        const note = traffic.length > 1 ? term('anomaly') + ' / ' + differences.length : anomalyText(row);
        button.classList.add('anomaly');
        button.title = note;
        button.setAttribute('aria-label',title + ' / ' + note);
        const badge = document.createElement('span');
        badge.className = 'anomaly-badge';
        badge.textContent = '!';
        button.append(badge);
      }
      if (unknown.length) {
        const note = term('unclassified') + ' / ' + unknown.length;
        button.classList.add('unclassified');
        button.title = [button.title,note].filter(Boolean).join(' / ');
        button.setAttribute('aria-label',button.getAttribute('aria-label') + ' / ' + note);
        const badge = document.createElement('span');
        badge.className = 'unknown-badge';
        badge.textContent = '?';
        button.append(badge);
      }
      const turns = traffic.filter(circling);
      if (turns.length) {
        const note = traffic.length > 1 ? term('circling') + ' / ' + turns.length : turnText(row);
        button.classList.add('circling');
        button.title = [button.title,note].filter(Boolean).join(' / ');
        button.setAttribute('aria-label',title + ' / ' + button.title);
        const badge = document.createElement('span');
        badge.className = 'turn-badge';
        badge.textContent = turns[0].circling.direction === 'clockwise' ? '\u21bb' : '\u21ba';
        button.append(badge);
      }
      if (group.stale.length) staleBadge(button,traffic,group.stale);
      const military = traffic.filter(r => r.classification === 'military' && r.metric === 'transport').length;
      if (military) {
        button.classList.add('with-military');
        button.setAttribute('aria-label',button.getAttribute('aria-label') + ' / ' + term('military') + ' ' + military);
      }
      if (traffic.length > 1) button.classList.add('grouped');
      flightLinks.mark(button,traffic);
      const labeled = caption(button,group,boxes,w,top,bottom,close);
      if (!labeled && traffic.length > 1) {
        const count = document.createElement('b');
        count.textContent = traffic.length;
        button.append(count);
      }
      if (traffic.some(r => r.geometry.coordinates.join() === selected)) button.classList.add('located');
      button.onclick = e => {e.stopPropagation();open(row.id,ids);};
      fragment.append(button);
    }
    layer.replaceChildren(fragment);
    return reserved.length ? boxes.slice(reserved.length) : boxes;
  };
}

export const flightLinks = (() => {
  const enabled = new Set();
  const text = (en,es) => document.documentElement.lang === 'es' ? es : en;
  const title = status => status === 'confirmed' ?
    text('Confirmed links','V\u00ednculos confirmados') : text('Unverified links','V\u00ednculos sin verificar');
  const caution = () => text('Unverified links can include rumors. A link does not identify passengers or prove ownership.',
    'Un grupo puede incluir rumores. Un v\u00ednculo no identifica pasajeros ni demuestra la propiedad.');
  function node(tag,cls,value) {
    const el = document.createElement(tag);
    el.className = cls;
    if (value) el.textContent = value;
    return el;
  }
  function controls(panel,layers,refresh) {
    if (!Array.isArray(layers) || !layers.length) return;
    const box = node('div','flight-options');
    for (const status of ['confirmed','unverified']) {
      if (!layers.includes(status)) continue;
      const label = node('label','');
      const check = node('input','');
      check.type = 'checkbox';
      check.id = 'links-' + status;
      check.checked = enabled.has(status);
      check.onchange = () => {
        if (check.checked) enabled.add(status);
        else enabled.delete(status);
        refresh();
      };
      label.append(check,node('span','link-ring ' + status),title(status));
      box.append(label);
    }
    box.append(node('p','',caution()));
    panel.append(box);
  }
  function links(row) {
    return enabled.size && Array.isArray(row.flight_links) ?
      row.flight_links.filter(item => enabled.has(item?.status)) : [];
  }
  function mark(button,rows) {
    if (!enabled.size) return;
    const found = new Set();
    for (const row of rows) {
      for (const item of links(row)) found.add(item.status);
      if (found.size === enabled.size) break;
    }
    for (const status of found) {
      const ring = node('span','link-ring ' + status);
      ring.setAttribute('aria-hidden','true');
      button.append(ring);
      button.setAttribute('aria-label',button.getAttribute('aria-label') + ' / ' + title(status));
    }
  }
  function details(parent,row) {
    const log = document.documentElement.dataset.flights;
    if (log && row.category !== 'maritime' && /^ICAO [A-F0-9]{6}$/.test(row.identity)) {
      const tail = row.registration && row.registration !== 'unknown';
      const q = tail ? row.registration : row.identity.slice(5);
      const link = node('a','mini',text('Flight log','Registro de vuelos'));
      link.href = log + '?' + new URLSearchParams({kind:tail ? 'tail' : 'hex',q});
      parent.append(link);
    }
    const items = links(row);
    if (!items.length) return;
    const box = node('section','flight-evidence');
    box.append(node('p','mini',caution()));
    for (const item of items) {
      const line = node('p','',item.label);
      const source = node('a','mini',[item.source,item.date].filter(Boolean).join(' / '));
      try {
        const url = new URL(item.url);
        if (url.protocol !== 'https:' || url.username || url.password) continue;
        source.href = url.href;
      } catch {
        continue;
      }
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      box.append(node('b','link-tag ' + item.status,title(item.status)),line,source);
      if (item.status === 'confirmed') box.append(node('p','mini',item.from + ' - ' + item.through + ' UTC'));
    }
    parent.append(box);
  }
  return {controls,mark,details,search:row => links(row).map(item => item.label).join(' '),reset:() => enabled.clear()};
})();
