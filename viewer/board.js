import {analysisMenu} from './regional.js';
import {anomaly,circling,flagOrder,flightData,icon,registration} from './traffic.js';

const label = (en,es) => document.documentElement.lang === 'es' ? es : en;
const fold = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const validPeriod = x => ['week','day',12,6,3,2,1].includes(x);

export function viewLink({map,period,active,hideStale,craft,category,airspace}) {
  const url = new URL(location.pathname,location.origin);
  const bounds = map.bounds().map((x,i) => {
    const limit = i%2 ? 85 : 180;
    return Number(Math.max(-limit,Math.min(limit,x)).toFixed(6));
  });
  const layers = [...map.layers].filter(([,on]) => on).map(([name]) => name);
  const flags = document.body.classList;
  const view = {bounds,layers,active:[...active],craft,category,hideStale,airspace,
    period:validPeriod(period) ? period : 'day',tracks:flags.contains('all-tracks'),manual:flags.contains('no-auto-tracks')};
  url.hash = 'view=' + encodeURIComponent(JSON.stringify(view));
  return url.href;
}

export function readView(region) {
  const hash = location.hash;
  if (!hash.startsWith('#view=') || hash.length > 3000) return;
  try {
    const view = JSON.parse(decodeURIComponent(hash.slice(6)));
    const {bounds,layers,active,period} = view;
    if (!Array.isArray(bounds) || bounds.length !== 4 || !bounds.every(Number.isFinite) ||
        !Array.isArray(active) || !Array.isArray(layers) || !validPeriod(period)) return;
    const [w,s,e,n] = bounds, [left,bottom,right,top] = region.bbox;
    if (w < -180 || e > 180 || s < -85 || n > 85 || e-w < 0.00001 || n-s < 0.00001 ||
        w >= right || e <= left || s >= top || n <= bottom) return;
    return view;
  } catch {}
}

export function openBoard({node,button,popup,map,region,rows,report,actions,share,t}) {
  const box = node('div');
  box.id = 'board-menu';
  const input = node('input');
  input.id = 'locate';
  input.type = 'search';
  input.autocomplete = 'off';
  input.maxLength = 100;
  input.placeholder = label('Place, craft or latitude, longitude','Lugar, nave o latitud, longitud');
  input.setAttribute('aria-label',input.placeholder);
  const results = node('div');
  results.id = 'locate-results';
  const menu = node('div');
  menu.className = 'board-grid';
  const panel = document.getElementById('panel');
  const focus = xy => {
    panel.close();
    map.focus(xy);
  };
  const names = map.cities.map(f => ({name:f.properties.name,xy:f.geometry.coordinates}));
  const reports = rows.map(r => ({row:r,name:r.vessel_name || r.flight || r.title,
    key:fold([r.title,r.location,r.identity,r.operator,r.vessel_name,r.flight,registration(r),r.model,r.id].join(' '))}));
  function search() {
    const q = fold(input.value.trim());
    results.replaceChildren();
    menu.hidden = !!q;
    if (!q) return;
    function add(name,hint,fn) {
      const item = button('',fn);
      item.append(node('b',name),node('small',hint));
      results.append(item);
    }
    const coords = /^([+-]?\d{1,2}(?:\.\d+)?)\s*,\s*([+-]?\d{1,3}(?:\.\d+)?)$/.exec(q);
    if (coords) {
      const [,lat,lon] = coords.map(Number);
      const [w,s,e,n] = region.bbox;
      if (lon >= w && lat >= s && lon <= e && lat <= n) {
        add(lat + ', ' + lon,t('show'),() => focus([lon,lat]));
      } else results.append(node('p',label('Outside this region.','Fuera de esta zona.')));
      return;
    }
    for (const {name,xy} of names) {
      if (!name || !fold(name).includes(q)) continue;
      add(name,xy[1].toFixed(4) + ', ' + xy[0].toFixed(4),() => focus(xy));
      if (results.childElementCount >= 6) break;
    }
    for (const {row,name,key} of reports) {
      if (!key.includes(q)) continue;
      add(name,[t(row.category),row.identity || row.location].filter(Boolean).join(' / '),() => report(row.id));
      if (results.childElementCount >= 12) break;
    }
    if (!results.childElementCount) results.append(node('p',label('No match in this region.','Sin resultados en esta zona.')));
  }
  input.oninput = search;
  input.onkeydown = e => {
    if (e.key === 'Enter') results.querySelector('button')?.click();
  };
  function link() {
    const field = node('input');
    field.id = 'view-link';
    field.readOnly = true;
    field.value = share();
    field.setAttribute('aria-label',label('View link','Enlace a la vista'));
    field.onclick = () => field.select();
    const copy = button(label('Copy link','Copiar enlace'),async () => {
      try {
        await navigator.clipboard.writeText(field.value);
        copy.textContent = label('Copied','Copiado');
      } catch {
        field.focus();
        field.select();
        copy.textContent = label('Copy the selected link','Copia el enlace seleccionado');
      }
    });
    popup(node('h2',label('Link to this view','Enlace a esta vista')),node('p',label(
      'The link opens the latest map at these coordinates with your layers and filters. It omits searches, notes and login details.',
      'El enlace abre el mapa actualizado con estas coordenadas, capas y filtros. Omite las consultas, notas y claves.')),field,copy);
  }
  function guide() {
    const key = node('div',undefined,'board-key');
    for (const [category,rotorcraft,name] of [['aviation',false,t('aviation')],['aviation',true,t('helicopters')],['maritime',false,t('maritime')]]) {
      if (!region.layers.includes(category)) continue;
      key.append(icon({category,rotorcraft,classification:'civilian'}),node('span',name));
    }
    for (const [symbol,desc] of [
      ['\u25a1',label('At least one military craft','Al menos una nave militar')],
      ['?',label('Unconfirmed classification','Clase sin confirmar')],
      ['!',label('Missing from one comparable feed','Falta en una fuente comparable')],
      ['\u21bb',t('circling')],
      ['\u25f7',t('stalePosition')],
      ['12',label('A number groups nearby items. Tap to see the list.','Un n\u00famero agrupa elementos cercanos. Toca para ver la lista.')]]) {
      key.append(node('b',symbol),node('span',desc));
    }
    popup(node('h2',label('Map key','Leyenda')),key,
      node('p',label('Tap a craft to see its track and sources. Tap the totals to filter the map.',
        'Toca una nave para ver su ruta y fuentes. Toca los totales para filtrar el mapa.')),
      node('p',label('Press / to search. Press Escape to close a tool.','Pulsa / para buscar. Pulsa Esc para cerrar.')));
  }
  const shortcuts = [...actions,
    ['share-view',label('View link','Enlace'),label('Copy map settings','Copiar ajustes'),link,'M9 15l6-6M7 10l-3 3a5 5 0 0 0 7 7l3-3M17 14l3-3a5 5 0 0 0-7-7l-3 3'],
    ['map-key',label('Map key','Leyenda'),label('Symbols and keys','S\u00edmbolos y teclas'),guide,'M12 17v-6h-2m2-4v1M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0']];
  const analysis = analysisMenu({node,popup});
  if (analysis) shortcuts.push(analysis);
  for (const [id,title,sub,fn,path] of shortcuts) {
    const item = button('',fn);
    item.id = id;
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const mark = document.createElementNS(svg.namespaceURI,'path');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    mark.setAttribute('d',path);
    svg.append(mark);
    item.append(svg,node('b',title),node('small',sub));
    menu.append(item);
  }
  box.append(node('h2',label('Search and tools','Buscar y usar herramientas')),input,results,menu);
  popup(box);
}

export function openContents({node,button,popup,t,rows,tag,report}) {
  const box = node('div');
  box.id = 'contents';
  box.append(node('h2',label('In view','En pantalla')));
  const filter = node('select');
  filter.id = 'contents-filter';
  filter.setAttribute('aria-label',label('Filter this list','Filtrar esta lista'));
  const list = node('div');
  const more = button(label('Show more','Ver m\u00e1s'),next);
  const groups = new Map();
  function add(name,items) {
    if (!items.length) return;
    const id = String(groups.size);
    groups.set(id,items);
    filter.add(new Option(name + ' (' + items.length + ')',id));
  }
  rows.sort((a,b) => flagOrder(b)-flagOrder(a) || (b.time || 0)-(a.time || 0));
  add(label('All points','Todos los puntos'),rows);
  for (const cat of [...new Set(rows.map(r => r.category))].sort()) add(t(cat),rows.filter(r => r.category === cat));
  add(t('anomaly'),rows.filter(anomaly));
  add(t('circling'),rows.filter(circling));
  add(t('staleTraffic'),rows.filter(r => r.stale));
  let index;
  function next() {
    const data = groups.get(filter.value);
    const end = Math.min(index+30,data.length);
    for (;index<end;index++) {
      const row = data[index];
      const control = button('',() => report(row.id),'row');
      control.dataset.category = row.category;
      const title = node('strong',row.title);
      if (row.metric === 'transport' || row.metric === 'location') title.prepend(icon(row));
      const info = [row.classification && t(row.classification),row.role || row.model,flightData(row),
        row.metric === 'location' && row.source].filter(Boolean);
      control.append(tag(row),title);
      if (info.length) control.append(node('small',info.join(' / ')));
      list.append(control);
    }
    more.hidden = index >= data.length;
  }
  if (rows.length) {
    box.append(filter,list,more);
    filter.onchange = () => {
      index = 0;
      list.replaceChildren();
      next();
    };
    filter.onchange();
  } else box.append(node('p',label('No points in this view.','No hay puntos en esta vista.')));
  popup(box);
}
