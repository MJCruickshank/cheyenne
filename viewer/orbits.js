import {svg} from './track.js';
import './satellite.min.js';

const sat = globalThis.satellite;
const rad = Math.PI / 180;
const minute = 60000;
const day = 1440 * minute;
const states = new WeakMap();
const utc = ms => new Date(ms).toISOString().slice(5,16).replace('T',' ') + ' UTC';
const lang = (en,es) => document.documentElement.lang === 'es' ? es : en;

function validPosition(xy) {
  return Array.isArray(xy) && xy.length === 2 && xy.every(Number.isFinite) &&
    Math.abs(xy[0]) <= 180 && Math.abs(xy[1]) <= 90;
}

export function orbitState(row) {
  if (!Number.isFinite(row?.epoch) || typeof row.l1 !== 'string' || typeof row.l2 !== 'string' ||
      row.l1.length !== 69 || row.l2.length !== 69) return null;
  const {l1,l2,epoch} = row;
  const saved = states.get(row);
  if (saved && saved.l1 === l1 && saved.l2 === l2 && saved.epoch === epoch) return saved.state;
  const rec = sat.twoline2satrec(l1,l2);
  if (!rec || rec.error) return null;
  const state = ms => {
    if (!Number.isFinite(ms) || Math.abs(ms-epoch*1000) > 30*day) return null;
    const date = new Date(ms);
    if (!Number.isFinite(date.getTime())) return null;
    const pos = sat.propagate(rec,date)?.position;
    if (!pos || ![pos.x,pos.y,pos.z].every(Number.isFinite)) return null;
    const gmst = sat.gstime(date);
    const p = sat.eciToGeodetic(pos,gmst);
    const xy = [p.longitude/rad,p.latitude/rad];
    if (!validPosition(xy) || !(p.height > 0) || !Number.isFinite(p.height)) return null;
    return {xy,height:p.height,ecf:sat.eciToEcf(pos,gmst)};
  };
  states.set(row,{l1,l2,epoch,state});
  return state;
}

function dated(rows,ms) {
  return rows.some(row => Math.abs(ms-row.epoch*1000) <= 30*day);
}

function station([lon,lat]) {
  return {longitude:lon*rad,latitude:lat*rad,height:0};
}

export function aboveHorizon(rows,observer,ms,minElevation = 0) {
  if (!Array.isArray(rows) || !validPosition(observer) || !Number.isFinite(ms) ||
      !Number.isFinite(minElevation) || minElevation < 0 || minElevation > 90) return [];
  const site = station(observer);
  const hits = [];
  for (const row of rows) {
    if (!Number.isFinite(row?.epoch) || Math.abs(ms-row.epoch*1000) > 30*day) continue;
    const p = orbitState(row)?.(ms);
    if (!p) continue;
    const look = sat.ecfToLookAngles(site,p.ecf);
    const elevation = look.elevation/rad, azimuth = look.azimuth/rad % 360, range = look.rangeSat;
    if (![elevation,azimuth,range].every(Number.isFinite) || elevation < minElevation || range <= 0) continue;
    hits.push({row,xy:p.xy,height:p.height,elevation,azimuth,range,stale:Math.abs(ms-row.epoch*1000) > 7*day});
  }
  return hits.sort((a,b) => b.elevation-a.elevation);
}

export function passes(state,observer,start) {
  if (!state || !validPosition(observer) || !Number.isFinite(start)) return null;
  const site = station(observer);
  const rows = [];
  let active;
  for (let ms=start; ms<=start+day; ms+=30000) {
    const p = state(ms);
    if (!p) return null;
    const el = sat.ecfToLookAngles(site,p.ecf).elevation/rad;
    if (!Number.isFinite(el)) return null;
    if (el < 10) {
      active = null;
      continue;
    }
    if (!active) {
      active = {start:ms,peak:ms,elevation:el};
      rows.push(active);
    }
    active.end = ms;
    if (el > active.elevation) {
      active.peak = ms;
      active.elevation = el;
    }
  }
  return rows;
}

function rocket(row) {
  return /\bR\/B\b|\bROCKET BODY\b/i.test(row.name);
}

export function catalogNumber(code) {
  const id = String(code);
  if (!/^[A-HJ-NP-Z0-9][0-9]{4}$/.test(id)) return id;
  return String('0123456789ABCDEFGHJKLMNPQRSTUVWXYZ'.indexOf(id[0])*10000 + Number(id.slice(1)));
}

function groupName(row) {
  if (row.catalog === 'both') return lang('Brightest and Earth Resources','Brillantes y recursos terrestres');
  if (row.catalog === 'resource') return lang('Earth Resources','Recursos terrestres');
  if (row.catalog === 'visual') return lang('Brightest','Brillantes');
  return '';
}

function direction(hit) {
  const points = lang('N NE E SE S SW W NW','N NE E SE S SO O NO').split(' ');
  const bearing = Math.round(hit.azimuth) % 360;
  return Math.round(hit.elevation) + '\u00b0 / ' + points[Math.round(hit.azimuth/45)%8] + ' ' + bearing +
    '\u00b0 / ' + Math.round(hit.range) + ' km';
}

export function orbits({host,region,node,button,popup,getMap,getRows,getObserver,close}) {
  const layer = svg('svg',{id:'orbit-layer','aria-hidden':'true'});
  let active, timer, selected;
  const sky = node('div');
  sky.id = 'sky-layer';
  const pins = new Map();
  const badge = button('',() => open(null,true));
  badge.id = 'sky-count';
  const origin = node('span');
  origin.id = 'sky-origin';
  origin.setAttribute('aria-hidden','true');
  let enabled = false, interval, update, list, cached;
  function site() {
    const point = getObserver?.();
    if (!Array.isArray(point)) return region.center;
    const xy = [((point[0]+180)%360+360)%360-180,point[1]];
    return validPosition(xy) ? xy : region.center;
  }
  function drawSky() {
    if (!enabled) return;
    const map = getMap(), rows = getRows();
    if (!map || !rows.length) {
      reset();
      return;
    }
    if (active?.fixed) {
      sky.remove();
      return;
    }
    const now = Date.now(), observer = site();
    const moved = cached && (observer[0] !== cached.lon || observer[1] !== cached.lat);
    if (!cached || cached.rows !== rows || now-cached.stamp >= 10000 || (moved && now-cached.stamp >= 200)) {
      cached = {rows,stamp:now,lon:observer[0],lat:observer[1],hits:aboveHorizon(rows,observer,now).filter(hit => !rocket(hit.row))};
    } else if (moved && !update) {
      update = setTimeout(() => {update = null;drawSky();},200);
    }
    list.textContent = dated(rows,now) ? lang('Above horizon','Sobre el horizonte') + ' / ' + cached.hits.length :
      lang('Update orbit data','Actualiza los datos orbitales');
    if (sky.parentNode !== host) {
      sky.append(origin,badge);
      host.append(sky);
    }
    const center = map.project(observer);
    origin.hidden = !center || !center.every(Number.isFinite) || center.some(n => n < 0);
    if (!origin.hidden) origin.style.transform = 'translate(' + center[0] + 'px,' + center[1] + 'px)';
    const top = Math.max(0,...['tools','facts','controls'].map(id => {
      const e = document.getElementById(id);
      return e ? e.offsetTop + e.offsetHeight : 0;
    })) + 10;
    badge.style.top = top + 'px';
    const used = [], visible = new Set();
    const w = host.clientWidth, h = host.clientHeight;
    const floor = document.getElementById('scale')?.offsetTop || h;
    const bottom = floor > top + 44 ? Math.min(h,floor) : h;
    for (const hit of cached.hits) {
      const px = map.project(hit.xy);
      if (!px || !px.every(Number.isFinite)) continue;
      const [x,y] = px;
      if (x < 15 || x > w-15 || y < Math.max(15,top) || y > bottom-15 ||
          (x < 158 && y < top+58) || used.some(p => Math.hypot(p[0]-x,p[1]-y) < 40)) continue;
      used.push(px);
      const id = hit.row.norad;
      visible.add(id);
      let pin = pins.get(id);
      if (!pin) {
        pin = button('',() => open(id),'sky-pin');
        const icon = svg('svg',{viewBox:'0 0 32 32','aria-hidden':'true'});
        icon.append(svg('path',{d:'M2 12h7v8H2zM12 10h8v12h-8zM23 12h7v8h-7zM9 16h3m8 0h3M16 22v4m-5-2q5 7 10 0'}));
        pin.append(icon);
        sky.append(pin);
        pins.set(id,pin);
      }
      pin.classList.toggle('old',hit.stale);
      const name = hit.row.name + ' / ' + catalogNumber(id) + ' / ' + direction(hit) + (hit.stale ? lang(' / Stale',' / Antiguo') : '');
      pin.title = name;
      pin.setAttribute('aria-label',name);
      pin.style.transform = 'translate3d(' + (x-20) + 'px,' + (y-20) + 'px,0)';
    }
    const summary = dated(rows,now) ? cached.hits.length + lang(' above',' arriba') + ' / ' +
      visible.size + lang(' on map',' en mapa') : list.textContent;
    if (badge.textContent !== summary) badge.textContent = summary;
    badge.setAttribute('aria-label',lang('Satellites','Sat\u00e9lites') + ' / ' + summary);
    for (const [id,pin] of pins) if (!visible.has(id)) {
      pin.remove();
      pins.delete(id);
    }
  }
  function reset() {
    enabled = false;
    clearTimeout(update);
    clearInterval(interval);
    update = cached = null;
    pins.clear();
    sky.replaceChildren();
    sky.remove();
    hide();
  }
  function controls(panel,available) {
    if (!available) {
      reset();
      return;
    }
    const toggle = button(lang('Satellites','Sat\u00e9lites'),() => {
      if (enabled) reset();
      else {
        enabled = true;
        interval = setInterval(() => {if (!document.hidden) drawSky();},10000);
        drawSky();
      }
      toggle.setAttribute('aria-pressed',String(enabled));
      if (!enabled) list.textContent = label;
    });
    toggle.id = 'visible-satellites';
    toggle.disabled = !getRows().length;
    toggle.setAttribute('aria-pressed',String(enabled));
    const label = toggle.disabled ? lang('No orbit data','Sin datos orbitales') : lang('Above horizon','Sobre el horizonte');
    list = button(label,() => open(null,true));
    list.id = 'sky-list';
    panel.append(toggle,list);
    drawSky();
  }
  function hide() {
    clearInterval(timer);
    active = null;
    layer.remove();
  }
  function draw() {
    drawSky();
    if (!active) return;
    const map = getMap();
    if (!map || !getRows().some(row => row.l1 === active.row.l1 && row.l2 === active.row.l2)) {
      hide();
      drawSky();
      return;
    }
    const now = active.fixed || Math.floor(Date.now()/10000)*10000;
    if (now !== active.stamp) {
      active.stamp = now;
      active.points = [];
      for (let offset=-30; offset<=90; offset+=.5) {
        const p = active.state(now + offset*minute);
        active.points.push(p && Math.abs(p.xy[1]) <= 85 ? p.xy : null);
      }
    }
    if (layer.parentNode !== host) host.append(layer);
    const parts = [[],[]];
    let last, anchor;
    active.points.forEach((point,i) => {
      const px = point && map.project(point);
      if (!px || !px.every(Number.isFinite) || (px[0] === -1 && px[1] === -1)) {
        last = null;
        return;
      }
      const part = parts[i <= 60 ? 0 : 1];
      part.push((!last || Math.abs(last[0]-point[0]) > 180 ? 'M' : 'L') + px.join(','));
      last = point;
      if (i === 60) {
        anchor = px;
        parts[1].push('M' + px.join(','));
      }
    });
    layer.replaceChildren(...parts.map((d,i) => svg('path',{d:d.join(' '),class:i ? 'future':'past'})));
    if (!anchor) return;
    const [x,y] = anchor;
    const label = svg('text',{x:x+12,y:y-8});
    label.textContent = active.row.name + ' / ' + utc(now);
    layer.append(svg('rect',{x:x-5,y:y-5,width:10,height:10,transform:'rotate(45 '+x+' '+y+')'}),label);
  }
  function show(row,state,fixed) {
    hide();
    active = {row,state,fixed};
    close();
    draw();
    if (!fixed && active) timer = setInterval(() => {if (!document.hidden) draw();},10000);
  }
  function open(id,sky = false) {
    const rows = getRows();
    const box = node('div');
    box.id = 'orbit-panel';
    box.append(node('h2',lang('Satellite orbits','Orbitas de sat\u00e9lites')));
    if (!rows.length) {
      box.append(node('p',lang('No orbit data. The map needs a satellite catalog.',
        'No hay datos orbitales. El mapa necesita un cat\u00e1logo de sat\u00e9lites.')));
      popup(box);
      return;
    }
    const observer = site();
    const [lon,lat] = observer;
    const place = lat.toFixed(3) + ', ' + lon.toFixed(3);
    const stamp = Date.now();
    const objects = aboveHorizon(rows,observer,stamp);
    const hits = objects.filter(hit => !rocket(hit.row));
    const bodies = objects.filter(hit => rocket(hit.row));
    const label = sky ? lang('All satellites','Todos los sat\u00e9lites') :
      lang('Above horizon','Sobre el horizonte') + ' / ' + hits.length;
    const filter = button(!sky && !dated(rows,stamp) ? lang('Above horizon','Sobre el horizonte') : label,
      () => open(selected,!sky));
    filter.id = 'orbit-horizon';
    filter.setAttribute('aria-pressed',String(sky));
    box.append(filter);
    const publicRows = rows.filter(row => groupName(row));
    if (publicRows.length) {
      const acquired = 1000*Math.min(...publicRows.map(row => row.fetched));
      const source = node('p','CelesTrak GP / ' + utc(acquired),'sky-source');
      if (stamp-acquired > 6*3600000) source.append(node('strong',lang('Stale catalog','Cat\u00e1logo antiguo'),'orbit-warning'));
      box.append(source);
    }
    if (sky) {
      box.querySelector('h2').textContent = lang('Above horizon','Sobre el horizonte') + ' / ' + hits.length;
      box.append(node('p',place + ' / ' + utc(stamp),'sky-place'),node('p',lang(
        'Elevation, direction, and distance from the center. A satellite can be too faint to see.',
        'Elevaci\u00f3n, rumbo y distancia desde el centro. Un sat\u00e9lite puede ser demasiado tenue.')));
      if (!dated(rows,stamp)) box.append(node('p',lang('Update the orbit data. No estimates are available.',
        'Actualiza los datos orbitales. No hay estimaciones.'),'orbit-warning'));
      else if (!hits.length) box.append(node('p',lang('No estimates above the horizon.','Sin estimaciones sobre el horizonte.')));
      function choice(hit) {
        const choose = button(hit.row.name,() => open(hit.row.norad));
        choose.append(node('strong',direction(hit)));
        if (hit.stale) choose.append(node('span',lang('Stale','Antiguo'),'orbit-warning'));
        choose.className = 'sky-choice';
        choose.append(node('span','NORAD ' + catalogNumber(hit.row.norad),'sky-code'));
        return choose;
      }
      for (const hit of hits) box.append(choice(hit));
      if (bodies.length) {
        const group = node('details');
        group.append(node('summary',lang('Rocket bodies','Cuerpos de cohete') + ' / ' + bodies.length));
        for (const hit of bodies) group.append(choice(hit));
        box.append(group);
      }
      box.append(node('p',lang('Symbols mark points on Earth below satellites. Some points are outside the map.',
        'Los s\u00edmbolos indican puntos de la Tierra bajo los sat\u00e9lites. Algunos est\u00e1n fuera del mapa.')));
      popup(box);
      return;
    }
    if (typeof id === 'string' || Number.isInteger(id)) selected = String(id);
    const pick = node('select');
    pick.id = 'orbit-select';
    pick.setAttribute('aria-label',lang('Satellite','Sat\u00e9lite'));
    for (const row of rows) {
      const option = node('option',row.name + ' / ' + catalogNumber(row.norad));
      option.value = row.norad;
      option.selected = selected === String(row.norad);
      pick.append(option);
    }
    const details = node('div');
    box.append(pick,details);
    function refresh() {
      selected = pick.value;
      const row = rows.find(item => String(item.norad) === selected);
      const now = Date.now();
      const epoch = row.epoch*1000;
      details.replaceChildren(node('p',lang('Epoch','Fecha de referencia') + ' / ' + new Date(epoch).toISOString().slice(0,16).replace('T',' ') + ' UTC'));
      if (groupName(row)) details.append(node('p',groupName(row) + ' / NORAD ' + catalogNumber(row.norad)));
      if (rocket(row)) details.append(node('p',lang('Rocket body','Cuerpo de cohete'),'orbit-warning'));
      if (active) {
        const remove = button(lang('Hide track','Ocultar trayectoria') + ' / ' + active.row.name,() => {hide();drawSky();refresh();});
        remove.id = 'orbit-hide';
        details.append(remove);
      }
      const state = orbitState(row);
      const p = state?.(now);
      if (!p) {
        details.append(node('p',lang('Cannot calculate this orbit. Update the elements.','Actualiza los elementos para calcular la \u00f3rbita.'),'orbit-warning'));
        return;
      }
      if (Math.abs(now-epoch) > 7*day) {
        details.append(node('p',lang('Stale elements. Check estimates.','Elementos antiguos. Revisa las estimaciones.'),'orbit-warning'));
      }
      const [x,y] = p.xy;
      const pos = node('p',lang('Estimate','Estimaci\u00f3n') + ' / ' + utc(now));
      pos.append(node('strong',y.toFixed(2) + ', ' + x.toFixed(2) + ' / ' + p.height.toFixed(0) + ' km'));
      const hit = aboveHorizon([row],observer,now)[0];
      if (hit) pos.append(node('strong',lang('Above horizon','Sobre el horizonte') + ' / ' + direction(hit)));
      const track = button(lang('Show current track','Ver trayectoria actual'),() => show(row,state,null),'primary');
      track.id = 'orbit-track';
      track.disabled = !getMap();
      details.append(pos,track,node('p',lang('The solid line shows the past 30 min. Dashes show the next 90 min. Only the part in this map is visible.',
        'La l\u00ednea continua indica los 30 min anteriores. Las rayas indican los pr\u00f3ximos 90 min. Solo se ve el tramo del mapa.')));
      const list = node('div');
      list.id = 'orbit-passes';
      details.append(node('h3',lang('Passes in 24 h','Pasos en 24 h')),node('p',place + ' / ' +
        lang('Elevation of 10 degrees or more. Times are approximate. Select a pass to draw the track at peak elevation.',
          'Elevaci\u00f3n de 10 grados o m\u00e1s. Horas aproximadas. Elige un paso para ver la trayectoria en el punto m\u00e1s alto.')),list);
      const predictions = passes(state,observer,now);
      if (!predictions) list.append(node('p',lang('Prediction unavailable.','Sin pron\u00f3stico.')));
      else if (!predictions.length) list.append(node('p',lang('No passes in this period.','Sin pasos en este periodo.')));
      else for (const window of predictions) {
        const item = button(utc(window.peak),() => show(row,state,window.peak));
        item.disabled = !getMap();
        item.append(node('strong',Math.round(window.elevation) + '\u00b0'));
        list.append(item);
      }
    }
    pick.onchange = refresh;
    refresh();
    popup(box);
  }
  return {open,draw,reset,controls};
}
