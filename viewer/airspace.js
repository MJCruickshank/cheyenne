const $ = id => document.getElementById(id);
const clock = () => Math.floor(Date.now()/1000);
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

export function airspace({t,node,button,link,popup,showSources,updateHealth,selectReport,extraShips,shipSummary,getMap,showMap}) {
  let data, notices = [], sources, next, updated, available, selected, displayed = true;
  let aircraft = [], ships = [], feeds = [], saved, refreshRoster, activeNotices, activeRoutes;
  const hud = $('live-counts');
  const utc = n => Number.isFinite(n) && Math.abs(n) <= 8640000000000 ? new Date(n*1000).toISOString().slice(0,16).replace('T',' ') + ' UTC' : t('none');
  const lifetime = s => s.max_age || 2*s.interval + 120;
  const fresh = s => !saved && s?.success && !s.error && clock() - s.success <= lifetime(s);
  const stale = () => data && (!available || data.sources.some(s => !fresh(s)));
  const drawable = row => row.geometry && ['active','scheduled'].includes(row.status);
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
    getMap()?.setAirspace(displayed ? notices.filter(drawable) : [],selected);
  }
  function layer(parent) {
    if (!data || !getMap()) return;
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
    const row = notices.find(item => item.id === id);
    if (!row) return list();
    const source = sources.get(row.source);
    const box = node('div',undefined,'notice-panel');
    box.dataset.notice = row.id;
    box.append(button(t('allNotices'),list),node('h2',row.title),
      node('p',[t(type(row)),row.number,t(row.status),row.routine && t('routine')].filter(Boolean).join(' / '),'notice-state'));
    if (row.summary) box.append(node('p',row.summary));
    if (row.altitude) box.append(node('p',t('altitude') + ' / ' + row.altitude));
    if (periods(row).some(w => w.starts || w.ends)) {
      for (const w of periods(row)) box.append(node('p',stamp(w),'notice-time'));
    } else box.append(node('p',t('unknownTime')));
    if (!fresh(source)) box.append(node('p',t('stale'),'notice-warning'));
    box.append(sourceLink(t('open') + ' / ' + (source?.name || row.source),row.url));
    if (drawable(row) && getMap()) {
      const control = button(t('show'),() => {
        $('panel').close();
        showMap();
        displayed = true;
        selected = row.id;
        if ($('map-airspace')) $('map-airspace').checked = true;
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
    if (!notices.some(r => r.id === selected && drawable(r))) selected = null;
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
      if (notices.length) {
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
  return {update,layer,tick,view,details,list,credits,stale,reset() {displayed = true;selected = null;draw();}};
}
