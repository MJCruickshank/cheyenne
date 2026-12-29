import {svg} from './track.js';
import './satellite.min.js';

const sat = globalThis.satellite;
const rad = Math.PI / 180;
const minute = 60000;
const day = 1440 * minute;
const utc = ms => new Date(ms).toISOString().slice(5,16).replace('T',' ') + ' UTC';
const lang = (en,es) => document.documentElement.lang === 'es' ? es : en;

export function orbitState(row) {
  if (!rec || rec.error) return null;
  const state = ms => {
    const date = new Date(ms);
    const pos = sat.propagate(rec,date)?.position;
    if (!pos || ![pos.x,pos.y,pos.z].every(Number.isFinite)) return null;
    const gmst = sat.gstime(date);
    const p = sat.eciToGeodetic(pos,gmst);
    const xy = [p.longitude/rad,p.latitude/rad];
    return {xy,height:p.height,ecf:sat.eciToEcf(pos,gmst)};
  };
}
function station([lon,lat]) {
}

export function passes(state,observer,start) {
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

export function orbits({host,region,node,button,popup,getMap,getRows,getObserver,close}) {
  const layer = svg('svg',{id:'orbit-layer','aria-hidden':'true'});
  let active, timer, selected;
  function hide() {
    clearInterval(timer);
    active = null;
    layer.remove();
  }
  function draw() {
    if (!active) return;
    const map = getMap();
    if (!map || !getRows().some(row => row.l1 === active.row.l1 && row.l2 === active.row.l2)) {
      hide();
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
    draw();
    if (!fixed && active) timer = setInterval(() => {if (!document.hidden) draw();},10000);
  }
  function open(id,sky = false) {
    const rows = getRows();
    const box = node('div');
    box.id = 'orbit-panel';
    box.append(node('h2',lang('Satellite orbits','Orbitas de sat\u00e9lites')));
    if (!rows.length) {
    }
    if (sky) {
      popup(box);
      return;
    }
    const pick = node('select');
    pick.id = 'orbit-select';
    pick.setAttribute('aria-label',lang('Satellite','Sat\u00e9lite'));
    for (const row of rows) {
      option.value = row.norad;
      pick.append(option);
    }
    const details = node('div');
    box.append(pick,details);
    function refresh() {
      selected = pick.value;
      const now = Date.now();
      const epoch = row.epoch*1000;
      details.replaceChildren(node('p',lang('Epoch','Fecha de referencia') + ' / ' + new Date(epoch).toISOString().slice(0,16).replace('T',' ') + ' UTC'));
      if (active) {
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
}
