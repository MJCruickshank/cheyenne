import {noticeBounds} from './airspace-map.js';

const $ = id => document.getElementById(id);
const periods = row => row.windows?.length ? row.windows : [row];
const end = w => w.permanent === true && w.ends == null ? Infinity : w.ends;
const valid = w => Number.isFinite(w.starts) && typeof end(w) === 'number' && end(w) > w.starts;
const states = ['scheduled','unknownTime','expired','cancelled'];
const type = row => ({tfr:'tfr',notam:'notam',route:'routeNotice',index:'indexNotice'})[row.kind] || 'indexNotice';
const isNotice = row => row.kind === 'tfr' || row.kind === 'notam';

function distinct(rows,key) {
  const seen = new Set();
  return rows.filter(row => {
    const id = key(row);
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

function status(row, time, fresh) {
  if (row.status === 'cancelled') return 'cancelled';
  if (!fresh || row.status === 'unknown' || row.kind === 'index') return 'unknownTime';
  const times = periods(row);
  if (!times.every(valid)) return 'unknownTime';
  if (times.some(w => w.starts <= time && time < end(w))) return 'active';
  return times.some(w => time < w.starts) ? 'scheduled' : 'expired';
}

function since(seconds) {
  if (seconds < 60) return seconds + 's';
  if (seconds < 3600) return Math.floor(seconds/60) + 'm';
  if (seconds < 86400) return Math.floor(seconds/3600) + 'h';
  return Math.floor(seconds/86400) + 'd';
}

export function airspace({clock = () => Math.floor(Date.now()/1000),t,node,button,link,popup,showSources,updateHealth,selectReport,extraShips,shipSummary,getMap,showMap}) {
  let data, notices = [], sources, next, updated, available, selected, displayed = true;
  let aircraft = [], ships = [], feeds = [], saved, refreshRoster, activeNotices, activeRoutes;
  const hud = $('live-counts');
  const sectors = new Map();
  const workspace = $('workspace');
  let showRegions = true;
  const banName = () => document.documentElement.lang === 'es' ? 'Restricci\u00f3n de EE. UU.' : 'US restriction';
  const regionName = () => (notices.some(row => row.status === 'active' && data.firs.some(f => f.code === row.whole_fir)) ?
    banName() : (document.documentElement.lang === 'es' ? 'Regiones de vuelo' : 'Flight regions')) +
    ' / ' + data.firs.map(item => item.code).join(', ');
  const utc = n => Number.isFinite(n) && Math.abs(n) <= 8640000000000 ? new Date(n*1000).toISOString().slice(0,16).replace('T',' ') + ' UTC' : t('none');
  const lifetime = s => s.max_age || 2*s.interval + 120;
  const fresh = s => !saved && s?.success && !s.error && clock() >= s.success && clock() - s.success <= lifetime(s);
  const stale = () => data && (!available || data.sources.some(s => !fresh(s)));
  const drawable = row => row.geometry && (row.sector || ['active','scheduled'].includes(row.status));
  const stamp = w => utc(w.starts) + ' - ' + (end(w) === Infinity ? t('permanent') : utc(w.ends));
  function sourceLink(name,url) {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === 'https:' && !parsed.username && !parsed.password) return link(name,parsed.href);
    } catch {}
    return node('span',name);
  }
  function value(id,text,hint,warning = false) {
    const control = $(id);
    const total = control.querySelector('b');
    if (total.textContent !== text) total.textContent = text;
    control.title = hint;
    control.setAttribute('aria-label',hint + ' / ' + text);
    control.classList.toggle('pending',warning);
  }
  function draw() {
    for (const {button} of sectors.values()) button.remove();
    sectors.clear();
    const map = getMap();
    const rows = displayed ? notices.filter(drawable) : [];
    if ($('fir-key') && data?.firs?.length) $('fir-key').textContent = regionName();
    if (map) for (const sector of data?.firs || []) {
      const bounds = noticeBounds(sector);
      if (!bounds) continue;
      const matches = notices.filter(row => row.fir === sector.code);
      const order = ['active',...states];
      matches.sort((a,b) => order.indexOf(a.status)-order.indexOf(b.status) ||
        Number(!!b.whole_fir) - Number(!!a.whole_fir) || (b.starts || 0) - (a.starts || 0));
      const match = matches[0];
      const base = match || {id:'fir-' + sector.code, title:sector.name + ' FIR', status:'unknownTime'};
      const row = {...base,sector,geometry:sector.geometry};
      const ban = row.whole_fir === sector.code && row.status === 'active';
      const es = document.documentElement.lang === 'es';
      const text = ban ? banName() :
        !match ? (es ? 'Sin aviso asociado' : 'No linked notice') :
        row.status === 'unknownTime' || !row.whole_fir ? (es ? 'Verificar aviso' : 'Check notice') : t(row.status);
      const label = button('',() => details(row.id),'fir-label');
      label.dataset.sector = sector.code;
      label.dataset.state = ban ? 'ban' : row.status;
      label.append(node('b',text),node('small',sector.code + (ban ? (es ? ' / Ciertos vuelos' : ' / Certain flights') : ' / FIR')));
      label.title = row.title;
      label.hidden = true;
      if (showRegions) workspace.append(label);
      const [west,south,east,north] = bounds;
      sectors.set(row.id,{row,button:label,anchor:[(west+east)/2,south],bounds:[west,south,east,north]});
      if (showRegions) rows.unshift(row);
    }
    map?.setAirspace(rows,selected);
    positionLabels();
  }
  function positionLabels() {
    const map = getMap();
    if (!map || !showRegions || !sectors.size) return;
    const host = $('map');
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    const top = Math.max(...['tools','facts'].map(id => $(id).offsetTop + $(id).offsetHeight)) + 27;
    const bottom = ($('scale').offsetTop || h) - 27;
    const visible = map.bounds();
    const used = [];
    for (const {button,anchor,bounds:[west,south,east,north]} of sectors.values()) {
      const point = map.project(anchor);
      button.hidden = !point || !visible || w < 180 || top >= bottom ||
        visible[0] > east || visible[2] < west || visible[1] > north || visible[3] < south;
      if (button.hidden) continue;
      const x = Math.round(Math.max(88,Math.min(w-88,point[0])));
      let y = Math.round(Math.max(top,Math.min(bottom,point[1]+18)));
      while (used.some(([a,b]) => Math.abs(x-a)<175 && Math.abs(y-b)<50)) y -= 50;
      if (y < top) {
        button.hidden = true;
        continue;
      }
      used.push([x,y]);
      button.style.transform = 'translate3d('+x+'px,'+y+'px,0) translate(-50%,-50%)';
    }
  }
  function layer(parent) {
    if (!data || !getMap()) return;
    if (data.firs?.length) {
      const item = node('label');
      const toggle = node('input');
      toggle.type = 'checkbox';
      toggle.id = 'map-flight-ban';
      toggle.checked = showRegions;
      toggle.onchange = () => {
        showRegions = toggle.checked;
        selected = null;
        draw();
      };
      const name = node('span',regionName());
      name.id = 'fir-key';
      item.append(toggle,node('span',undefined,'zone-key fir-key'),name);
      parent.prepend(item);
    }
    const label = node('label');
    const check = node('input');
    check.type = 'checkbox';
    check.id = 'map-airspace';
    check.checked = displayed;
    check.onchange = () => {
      displayed = check.checked;
      selected = null;
      draw();
    };
    label.append(check,node('span',undefined,'zone-key'),t('airspace'));
    parent.append(label);
  }
  function details(id) {
    const row = sectors.get(id)?.row || notices.find(item => item.id === id);
    if (!row) return list();
    const source = sources.get(row.source);
    const box = node('div',undefined,'notice-panel');
    box.dataset.notice = row.id;
    box.append(button(t('allNotices'),list),node('h2',row.title),
      node('p',[row.kind && t(type(row)),row.number,t(row.status),row.routine && t('routine')].filter(Boolean).join(' / '),'notice-state'));
    if (row.summary) box.append(node('p',row.summary));
    if (row.altitude) box.append(node('p',t('altitude') + ' / ' + row.altitude));
    if (periods(row).some(w => w.starts || w.ends)) {
      for (const w of periods(row)) box.append(node('p',stamp(w),'notice-time'));
    } else if (row.kind) box.append(node('p',t('unknownTime')));
    if (source && !fresh(source)) box.append(node('p',t('stale'),'notice-warning'));
    if (row.url) box.append(sourceLink(t('open') + ' / ' + (source?.name || row.source),row.url));
    if (row.sector) {
      const {code,name,url,attribution} = row.sector;
      box.append(node('h3',name + ' FIR / ' + code));
      if (!row.whole_fir || !['active','scheduled'].includes(row.status)) {
        box.append(node('p',document.documentElement.lang === 'es' ?
          'La l\u00ednea indica la regi\u00f3n de vuelo. Consulte el aviso vigente de la FAA.' :
          'The dashed line shows the flight information region. Check the current FAA notice.'));
      }
      box.append(sourceLink(attribution,url));
      if (source?.success) box.append(node('p',t('checked') + ' / ' + utc(source.success),'notice-time'));
    }
    if (drawable(row) && getMap()) {
      const control = button(t('show'),() => {
        $('panel').close();
        showMap();
        if (row.sector) showRegions = true;
        else displayed = true;
        selected = row.id;
        if ($('map-airspace')) $('map-airspace').checked = displayed;
        if ($('map-flight-ban')) $('map-flight-ban').checked = showRegions;
        draw();
        getMap()?.focusAirspace(row);
      },'primary');
      control.id = 'locate-notice';
      box.append(control);
    }
    box.append(node('p',t('airspaceCaution'),'mini'));
    popup(box);
  }
  function list() {
    const box = node('div',undefined,'notice-panel');
    box.append(node('h2',t('airspace')),node('p',t('noticeScope')));
    if (!available) box.append(node('p',t('countUnavailable'),'notice-warning'));
    if (!notices.length) box.append(node('p',t('noNotices')));
    function group(title,rows) {
      if (!rows.length) return;
      const section = node('section');
      section.append(node('h3',t(title) + ' / ' + rows.length));
      for (const row of rows) {
        const control = button('',() => details(row.id),'notice-row');
        control.dataset.noticeId = row.id;
        control.dataset.status = row.status;
        control.append(node('small',[t(type(row)),row.number,row.routine && t('routine')].filter(Boolean).join(' / ')),
          node('strong',row.title));
        const window = periods(row).find(w => valid(w) && end(w) > clock()) || periods(row).at(-1);
        if (valid(window)) control.append(node('span',stamp(window)));
        section.append(control);
      }
      box.append(section);
    }
    group('activeNotamList',activeNotices);
    group('activeRoutes',activeRoutes);
    for (const state of states) group(state,notices.filter(row => row.status === state));
    box.append(credits(),node('p',t('airspaceCaution'),'mini'));
    popup(box);
  }
  function credits(title = 'sources') {
    const section = node('section',undefined,'airspace-sources');
    section.append(node('h3',t(title)));
    for (const s of sources.values()) {
      const line = node('p');
      line.append(sourceLink(s.name,s.url),' / ' + t('checked') + ' ' + utc(s.checked));
      if (!fresh(s)) line.append(node('span',' / ' + (s.error || t('stale')),'notice-warning'));
      section.append(line);
    }
    return section;
  }
  function count() {
    const time = clock();
    notices = data.notices.map(row => ({...row,status:status(row,time,fresh(sources.get(row.source)))}));
    const required = data.sources.filter(s => s.id === 'faa-tfr' || s.id === 'faa-index');
    available = data.complete && required.length > 0 && required.every(fresh);
    const active = notices.filter(r => r.status === 'active');
    activeNotices = distinct(active.filter(isNotice),r => r.number || r.id);
    activeRoutes = distinct(active.filter(r => r.kind === 'route'),r => r.id);
    value('hud-notams',available ? String(activeNotices.length) : '--',t('activeNotams'),!available);
    next = Infinity;
    for (const s of sources.values()) {
      const expires = s.success + lifetime(s) + 1;
      if (expires > time) next = Math.min(next,expires);
    }
    for (const row of notices) for (const w of periods(row)) {
      if (w.starts > time) next = Math.min(next,w.starts);
      if (w.ends > time) next = Math.min(next,w.ends);
    }
    if (!notices.some(r => r.id === selected && (r.fir || drawable(r))) && !sectors.has(selected)) selected = null;
    draw();
    const open = $('panel').open && $('detail').querySelector('.notice-panel');
    if (open) {
      const scroll = $('panel').scrollTop;
      if (open.dataset.notice) details(open.dataset.notice);
      else list();
      $('panel').scrollTop = scroll;
    }
  }
  function tick() {
    if (!data) return;
    const time = clock();
    if (time >= next) {
      count();
      updateHealth();
    }
    value('hud-age',updated ? since(Math.max(0,time-updated)) : '--',t('sampleAge'),!feeds.some(fresh));
  }
  function view(visible,staleSources = new Set()) {
    if (!data) return;
    positionLabels();
    if (!getMap()) visible = [];
    const mapped = visible.filter(r => r.metric === 'transport' && !r.ground && !r.last_seen);
    aircraft = mapped.filter(r => r.category === 'aviation' &&
      (r.classification === 'military' || r.classification === 'government' || r.government === true));
    ships = mapped.filter(r => r.category === 'maritime');
    for (const [id,label,category,rows] of [['hud-air','officialAir','aviation',aircraft],['hud-ships','maritime','maritime',ships]]) {
      const aged = rows.filter(row => row.stale).length;
      const ready = getMap() && feeds.some(s => s.category === category && (fresh(s) || staleSources.has(s.id)));
      const hint = t('inView') + (aged ? ' / ' + t('staleTraffic') + ' ' + aged : '');
      value(id,ready ? String(rows.length) : '--',t(label) + ' / ' + hint,!ready || (aged > 0 && aged === rows.length));
    }
    refreshRoster?.();
  }
  function roster(sea,limit = 75) {
    const rows = sea ? ships : aircraft;
    const title = t(sea ? 'maritime' : 'officialAir');
    const box = node('div',undefined,'hud-roster');
    const counter = $(sea ? 'hud-ships' : 'hud-air').querySelector('b');
    const total = counter.textContent;
    const extra = sea && extraShips();
    const aged = rows.filter(row => row.stale).length;
    box.append(node('h2',title),node('p',t('inView') + ' / ' + total));
    if (aged) box.append(node('p',t('staleReports') + ' / ' + aged,'notice-warning'));
    if (extra) box.append(shipSummary(extra));
    if (!rows.length) box.append(node('p',t('empty')));
    let pos = 0;
    const more = button(t('moreRows'),() => batch(75));
    function batch(size) {
      more.remove();
      for (const row of rows.slice(pos,pos+size)) {
        const item = button('',() => selectReport(row.id),'notice-row');
        item.append(node('strong',row.title),node('small',[t(row.classification),row.operator,row.role].filter(Boolean).join(' / ')));
        if (row.stale) item.append(node('span',t('stalePosition') + ' / ' + utc(row.time),'notice-warning'));
        if (row.government && row.classification !== 'military') item.append(node('span',t('governmentBasis')));
        box.append(item);
      }
      pos += size;
      if (pos < rows.length) box.append(more);
    }
    batch(limit);
    popup(box);
    refreshRoster = () => {
      if (!$('panel').open || !box.isConnected) {
        refreshRoster = null;
        return;
      }
      const current = sea ? ships : aircraft;
      if (counter.textContent === total &&
          extra === (sea && extraShips()) && rows.length === current.length &&
          rows.every((row,i) => row === current[i])) return;
      const scroll = $('panel').scrollTop;
      roster(sea,pos);
      $('panel').scrollTop = scroll;
    };
  }
  function update(snapshot,offline) {
    data = snapshot.airspace;
    saved = offline;
    hud.hidden = !data;
    document.body.classList.toggle('with-hud',!!data);
    if (!data) {
      refreshRoster = null;
      if (notices.length || sectors.size) {
        notices = [];
        draw();
      }
      if ($('panel').open && $('detail').querySelector('.notice-panel,.hud-roster')) $('panel').close();
      return;
    }
    sources = new Map(data.sources.map(s => [s.id,s]));
    feeds = [...snapshot.sources,...data.sources];
    updated = Math.max(0,...feeds.map(s => s.success || 0));
    count();
    tick();
    if (!getMap()) view([]);
  }
  $('hud-air').onclick = () => roster(false);
  $('hud-ships').onclick = () => roster(true);
  $('hud-notams').onclick = list;
  $('hud-age').onclick = showSources;
  return {update,layer,tick,view,details,list,credits,stale,reset() {displayed = showRegions = true;selected = null;draw();}};
}
