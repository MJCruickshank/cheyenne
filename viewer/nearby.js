import {tr} from './i18n.js';

function point(geometry) {
  const xy = geometry?.coordinates;
  return geometry?.type === 'Point' && Array.isArray(xy) && xy.length === 2 &&
    xy.every(Number.isFinite) && Math.abs(xy[0]) <= 180 && Math.abs(xy[1]) <= 90 ? xy : null;
}

export function distance([x,y],[lon,lat]) {
  const rad = Math.PI / 180;
  const a = Math.sin((lat-y)*rad/2)**2 +
    Math.cos(lat*rad) * Math.cos(y*rad) * Math.sin((lon-x)*rad/2)**2;
  return 12742 * Math.asin(Math.sqrt(Math.min(1,a)));
}

export function el(tag,css,text) {
  const node = document.createElement(tag);
  node.className = css;
  if (text != null) node.textContent = text;
  return node;
}

export function button(css,text,action) {
  const node = el('button',css,text);
  node.type = 'button';
  node.onclick = action;
  return node;
}

export function nearbyPanel(selected, events, sources, open, cities = []) {
  const root = el('section','nearby-panel');
  const origin = point(selected.geometry);
  if (!origin || selected.precision !== 'point') {
    root.hidden = true;
    return root;
  }
  const es = document.documentElement.lang === 'es';
  const t = (en,spanish) => es ? spanish : en;
  const now = Math.floor(Date.now()/1000);
  const labels = {
    aviation:t('Aircraft','Aviones'), maritime:t('Ships','Buques'),
    fire_power:t('Heat signals','Calor'), magnitude:t('Earthquakes','Sismos')
  };
  const km = value => value < 1 ? Math.round(value*1000) + ' m' :
    value.toLocaleString(es ? 'es' : 'en',{maximumFractionDigits:1}) + ' km';
  const stale = source => source.error || !source.success ||
    now - source.success > (source.max_age || 2*source.interval + 120);
  const byId = new Map(sources.map(s => [s.id,s]));
  const byKind = {
    aviation:sources.filter(s => s.category === 'aviation'),
    maritime:sources.filter(s => s.category === 'maritime'),
    fire_power:sources.filter(s => s.id === 'firms'),
    magnitude:sources.filter(s => s.id === 'usgs')
  };
  const reports = [];
  const utc = stamp => new Date(stamp*1000).toISOString().slice(5,16).replace('T',' ') + ' UTC';
  for (const row of events) {
    if (row.id === selected.id || row.precision !== 'point' || !Number.isFinite(row.time) || row.time > now) continue;
    const craft = row.metric === 'transport' && (row.category === 'maritime' || row.category === 'aviation');
    if (!craft && (row.category !== 'hazards' || !['fire_power','magnitude'].includes(row.metric))) continue;
    if (craft && row.category === selected.category && row.identity && row.identity === selected.identity) continue;
    const xy = point(row.geometry);
    if (!xy) continue;
    const range = distance(origin,xy);
    if (range > 100) continue;
    const feed = row.provider || byId.get(row.source);
    const age = now-row.time;
    const limit = craft ? feed?.max_age || (row.category === 'aviation' ? 120 : 1800) :
      row.metric === 'fire_power' ? 86400 : 604800;
    if (!(craft && row.stale) && (age > limit || (craft && feed && stale(feed)))) continue;
    reports.push({row,range,age,feed,kind:craft ? row.category : row.metric});
  }
  reports.sort((a,b) => a.range-b.range || a.age-b.age);
  const heading = el('div','nearby-heading');
  const title = t('Nearby reports','Informes cercanos');
  root.setAttribute('aria-label',title);
  const radius = el('div','nearby-radius');
  radius.setAttribute('role','group');
  radius.setAttribute('aria-label',t('Radius','Radio'));
  heading.append(el('h3','',title),radius);
  root.append(heading);
  let closest, best = Infinity;
  for (const city of cities) {
    const xy = point(city.geometry);
    if (!xy || !city.properties?.name) continue;
    const range = distance(origin,xy);
    if (range < best) {
      closest = city.properties;
      best = range;
    }
  }
  if (closest) root.append(el('div','nearby-city',
    [t('Nearest city','Ciudad cercana'),closest.name,km(best)].join(' / ')));
  const places = events.filter(row => row.metric === 'location' && row.id !== selected.id && point(row.geometry))
    .map(row => ({row,range:distance(origin,row.geometry.coordinates)}))
    .sort((a,b) => a.range-b.range);
  const place = el('div','nearby-place');
  root.append(place);
  const counts = el('div','nearby-counts');
  const list = el('div','nearby-list');
  list.setAttribute('aria-live','polite');
  root.append(counts,list);
  let size = 50, filter = '';
  for (const n of [10,50,100]) {
    const control = button('',n + ' km',() => {size = n; draw();});
    control.dataset.km = n;
    radius.append(control);
  }
  for (const [kind,label] of Object.entries(labels)) {
    const control = button('',label,() => {filter = filter === kind ? '' : kind; draw();});
    control.dataset.kind = kind;
    control.append(el('b',''));
    counts.append(control);
  }
  function report({row,range,age,feed,kind}) {
    const control = button('nearby-report','',() => open(row));
    control.dataset.kind = kind;
    const name = kind === 'fire_power' ? labels[kind] + ' / ' + row.value + ' MW' :
      kind === 'magnitude' ? labels[kind] + ' / M ' + row.value : row.vessel_name || row.flight || row.title;
    const time = utc(row.time);
    const interval = age < 60 ? age + ' s' : age < 3600 ? Math.floor(age/60) + ' min' : Math.floor(age/3600) + ' h';
    const ageText = es ? 'hace ' + interval : interval + ' ago';
    const names = row.feeds?.map(id => byId.get(id)?.name || id).join(', ') || feed?.name || row.source;
    control.append(el('span','nearby-name',name),el('span','nearby-distance',km(range)),
      el('small','',[row.stale && tr('stalePosition',document.documentElement.lang),names,time,ageText].filter(Boolean).join(' / ')));
    return control;
  }
  function draw() {
    place.replaceChildren();
    place.hidden = !places.length || places[0].range > size;
    if (!place.hidden) {
      const {row,range} = places[0];
      place.append(button('',[tr('nearestSite',document.documentElement.lang),row.title,km(range)].join(' / '),
        () => open(row)));
    }
    for (const b of radius.children) b.setAttribute('aria-pressed',String(+b.dataset.km === size));
    const visible = reports.filter(item => item.range <= size);
    const shown = [];
    for (const b of counts.children) {
      const kind = b.dataset.kind;
      const group = visible.filter(item => item.kind === kind);
      const online = byKind[kind].some(s => !stale(s));
      const checked = byKind[kind].some(s => s.success || s.error);
      b.setAttribute('aria-pressed',String(filter === kind));
      b.querySelector('b').textContent = group.length || (online ? '0' : '--');
      if (!online && checked) {
        b.classList.add('overdue');
        if (!b.querySelector('small')) b.append(el('small','',t('Update overdue','Sin actualizar')));
      }
      if (!filter || filter === kind) shown.push(...group.slice(0,filter ? 5 : 1));
    }
    list.replaceChildren();
    if (filter) {
      const names = new Map();
      for (const feed of byKind[filter]) {
        const time = feed.success || 0;
        names.set(feed.name,Math.max(time,names.get(feed.name) || 0));
      }
      for (const [name,time] of names) {
        const checked = time ? t('Last successful check','\u00daltima consulta correcta') + ' ' + utc(time) :
          t('No successful check','Sin datos');
        list.append(el('div','nearby-source',name + ' / ' + checked));
      }
    }
    if (shown.length) list.append(el('div','nearby-caption',filter ?
      t('Closest reports','Informes m\u00e1s cercanos') : t('Closest in each group','El m\u00e1s cercano por grupo')));
    else list.append(el('div','nearby-caption',filter && !byKind[filter].some(s => !stale(s)) ?
      t('No current data.','Sin datos actuales.') : t('No reports in this area.','Sin informes en esta zona.')));
    for (const entry of shown) list.append(report(entry));
  }
  draw();
  return root;
}
