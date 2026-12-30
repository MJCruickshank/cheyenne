import {svg as vector} from './track.js';

const terms = {
  title:['Map tools','Herramientas del mapa'],
  pin:['Focus pin','Punto'], ruler:['Ruler','Regla'], area:['Area','Zona'],
  note:['Note','Nota'], path:['Line','L\u00ednea'], arrow:['Arrow','Flecha'],
  point:['Tap the map to set the point.','Toca el mapa para fijar el punto.'],
  line:['Tap two or more points.','Toca dos o m\u00e1s puntos.'],
  areaHint:['Tap two opposite corners.','Toca dos esquinas opuestas.'],
  arrowHint:['Tap the start and end points.','Toca el inicio y el fin.'],
  cancel:['Cancel','Cancelar'], save:['Save','Guardar'], undo:['Undo','Deshacer'],
  center:['Use center','Usar centro'], enter:['Enter a note','Escribe una nota'],
  marks:['My marks','Mis marcas'], clear:['Clear all','Borrar todo'],
  confirm:['Delete all marks in this region?','\u00bfBorrar todas las marcas de esta zona?'],
  remove:['Delete','Borrar'], locate:['Show on map','Ver en el mapa'],
  local:['This browser saves your marks for this region.','Este navegador guarda las marcas de esta zona.'],
  temporary:['Storage is unavailable. Changes last until you reload.','Sin almacenamiento. Los cambios se pierden al recargar.'],
  full:['Delete a mark to add another.','Borra una marca para agregar otra.'],
  invalid:['Select a different point.','Selecciona otro punto.'],
  export:['Save GeoJSON','Guardar GeoJSON']
};
const text = key => terms[key][document.documentElement.lang === 'es' ? 1 : 0];
const limit = 32;
const tools = {
  pin:[1,1,'point','M12 22S4 14 4 9a8 8 0 1 1 16 0c0 5-8 13-8 13ZM9 9a3 3 0 1 0 6 0 3 3 0 0 0-6 0'],
  ruler:[2,64,'line','M2 16 16 2l6 6L8 22ZM6 12l3 3m1-7 2 2m2-6 3 3'],
  area:[2,2,'areaHint','M3 4h18v16H3ZM3 10h3M3 15h3m12-5h3m-3 5h3'],
  note:[1,1,'point','M4 3h16v13l-5 5H4ZM15 21v-5h5M8 8h8M8 12h6'],
  path:[2,64,'line','M3 18 9 6l6 12 6-12M3 17v2M21 5v2'],
  arrow:[2,2,'arrowHint','M4 20 20 4M8 4h12v12']
};
const validPoint = p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) &&
  Math.abs(p[0]) <= 180 && Math.abs(p[1]) <= 85;
const validText = s => typeof s === 'string' && s.length <= 100 && !/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(s);
function validMark(mark) {
  if (!mark || typeof mark.kind !== 'string' || !Object.hasOwn(tools,mark.kind)) return false;
  const {kind,points,label} = mark;
  const [min,max] = tools[kind];
  if (!Array.isArray(points) || points.length < min || points.length > max || !points.every(validPoint)) return false;
  if (!validText(label) || (kind === 'note' ? !label.trim() : label !== '')) return false;
  const lon = points.map(p => p[0]);
  if (Math.max(...lon) - Math.min(...lon) >= 180) return false;
  if (kind === 'area' && points[0].some((v,i) => v === points[1][i])) return false;
  return points.every(([x,y],i) => !i || x !== points[i-1][0] || y !== points[i-1][1]);
}
const rad = Math.PI/180;
const radius = 6371.0088;
function leg([x,y],[u,v]) {
  const d = (u-x)*rad, a = y*rad, b = v*rad;
  const h = Math.sin((b-a)/2)**2 + Math.cos(a)*Math.cos(b)*Math.sin(d/2)**2;
  const distance = 2*radius*Math.asin(Math.sqrt(Math.min(1,h)));
  const angle = Math.atan2(Math.sin(d)*Math.cos(b),Math.cos(a)*Math.sin(b)-Math.sin(a)*Math.cos(b)*Math.cos(d));
  return {distance,bearing:(Math.round(angle/rad)+360)%360};
}
const lengthText = km => km.toFixed(km < 10 ? 2 : 1) + ' km / ' + (km/1.852).toFixed(km < 10 ? 2 : 1) + ' NM';
const coords = ([x,y]) => y.toFixed(5) + ', ' + x.toFixed(5);
function summary({points,kind}) {
  if (!points.length) return text(tools[kind][2]);
  if (points.length === 1) return coords(points[0]);
  if (kind === 'area') {
    const [[x,y],[u,v]] = points;
    const km2 = radius**2 * Math.abs((x-u)*rad*(Math.sin(y*rad)-Math.sin(v*rad)));
    return km2.toFixed(km2 < 10 ? 3 : 1) + ' km\u00b2';
  }
  return lengthText(points.slice(1).reduce((sum,p,i) => sum + leg(points[i],p).distance,0));
}
function bounds(points) {
  const lon = points.map(p => p[0]), lat = points.map(p => p[1]);
  return [Math.min(...lon),Math.min(...lat),Math.max(...lon),Math.max(...lat)];
}
function geometry({kind,points}) {
  if (points.length === 1) return {type:'Point',coordinates:points[0]};
  if (kind === 'area') {
    const [w,s,e,n] = bounds(points);
    return {type:'Polygon',coordinates:[[[w,s],[e,s],[e,n],[w,n],[w,s]]]};
  }
  return {type:'LineString',coordinates:points};
}
function icon(kind) {
  const el = vector('svg',{viewBox:'0 0 24 24','aria-hidden':true});
  el.append(vector('path',{d:tools[kind][3]}));
  return el;
}
function paint(mark,map,width) {
  const {kind,points,label} = mark;
  if (!points.length) return;
  const g = vector('g',{'data-kind':kind});
  const geo = geometry(mark);
  const coords = geo.type === 'Polygon' ? geo.coordinates[0] : points;
  const pixels = coords.map(p => map.project(p));
  if (!pixels.every(p => p && p.every(Number.isFinite))) return;
  const [x,y] = pixels.at(-1);
  if (pixels.length > 1) {
    g.append(vector(kind === 'area' ? 'polygon':'polyline',{points:pixels.join(' ')}));
    if (kind === 'arrow') {
      const [u,v] = pixels[0];
      g.append(vector('path',{d:'M-10 -5 0 0 -10 5',transform:'translate('+x+' '+y+') rotate('+Math.atan2(y-v,x-u)/rad+')'}));
    }
  }
  if (kind === 'pin' || kind === 'note') {
    g.append(vector('path',{d:tools[kind][3],transform:'translate('+(x-12)+' '+(y-22)+')'}));
  } else {
    for (const [cx,cy] of pixels) g.append(vector('circle',{cx,cy,r:3}));
  }
  if (label || (pixels.length > 1 && (kind === 'ruler' || kind === 'area'))) {
    const right = x > width/2;
    const caption = vector('text',{x:x+(right ? -12 : 12),y:y-10,'text-anchor':right ? 'end':'start'});
    caption.textContent = label.length > 23 ? label.slice(0,22)+'\u2026' : label || summary(mark);
    g.append(caption);
  }
  return g;
}

let readAreas = () => [];

export function savedAreas() {
  return readAreas();
}

export function mapTools({host,workspace,region,node,button,popup,getMap}) {
  const key = 'sitrep:' + new URL('./',location.href).pathname + 'marks:' + region.id;
  const overlay = vector('svg',{id:'map-marks','aria-hidden':true});
  const panel = document.getElementById('panel');
  let marks = [], temporary = false, draft = null;
  try {
    const raw = localStorage.getItem(key);
    if (raw && raw.length <= 120000) {
      const rows = JSON.parse(raw);
      if (Array.isArray(rows)) marks = rows.slice(0,limit).filter(validMark).map(({kind,points,label}) => ({kind,points,label}));
    }
  } catch {
    temporary = true;
  }
  readAreas = () => marks.filter(mark => mark.kind === 'area' || mark.kind === 'path' && mark.points.length >= 3)
    .map(mark => ({label:text(mark.kind) + ' / ' + coords(mark.points[0]),
      points:mark.kind === 'area' ? geometry(mark).coordinates[0].slice(0,-1) : mark.points}));
  function persist() {
    try {
      if (marks.length) localStorage.setItem(key,JSON.stringify(marks));
      else localStorage.removeItem(key);
      temporary = false;
    } catch {
      temporary = true;
    }
    draw();
  }
  function draw() {
    const map = getMap();
    if (!map || !host.clientWidth) return;
    if (overlay.parentNode !== host) host.append(overlay);
    if (!marks.length && !draft && !overlay.childElementCount) return;
    const content = document.createDocumentFragment();
    for (const mark of draft ? [...marks,draft] : marks) {
      const shape = paint(mark,map,host.clientWidth);
      if (shape) content.append(shape);
    }
    overlay.replaceChildren(content);
  }
  const bar = node('div');
  bar.id = 'map-tool-bar';
  bar.hidden = true;
  const title = node('strong');
  const message = node('span');
  message.setAttribute('role','status');
  const field = node('input');
  field.id = 'mark-text';
  field.maxLength = 100;
  field.autocomplete = 'off';
  field.oninput = () => {
    draft.label = field.value.trim();
    update();
  };
  const cancel = button('',close);
  const undo = button('',() => {draft.points.pop();update();});
  const center = button('',() => place([host.clientWidth/2,host.clientHeight/2]));
  const save = button('',() => {
    if (!validMark(draft) || marks.length >= limit) return;
    marks.push(draft);
    close();
    persist();
    if (temporary) open();
  });
  cancel.id = 'mark-cancel';
  undo.id = 'mark-undo';
  center.id = 'mark-center';
  save.id = 'mark-save';
  const actions = node('div');
  actions.append(cancel,undo,center,save);
  bar.append(title,message,field,actions);
  workspace.append(bar);
  function update() {
    undo.disabled = !draft.points.length;
    save.disabled = !validMark(draft);
    message.textContent = summary(draft);
    draw();
  }
  function place(pixel) {
    const raw = getMap()?.unproject(pixel);
    if (!validPoint(raw)) {
      message.textContent = text('invalid');
      return;
    }
    const p = raw.map(v => +v.toFixed(6));
    const {points,kind} = draft;
    const max = tools[kind][1];
    if (points.length === max) points.pop();
    points.push(p);
    update();
    if (points.length >= 2 && save.disabled) message.textContent = text('invalid');
  }
  function keydown(event) {
    if (!draft || panel.open) return;
    if (event.key === 'Escape') close();
    else if (event.key === 'Enter' && event.target === field && !save.disabled) save.click();
    else return;
    event.preventDefault();
    event.stopPropagation();
  }
  function close() {
    if (!draft) return;
    draft = null;
    field.value = '';
    bar.hidden = true;
    workspace.classList.remove('placing-mark');
    document.removeEventListener('keydown',keydown,true);
    draw();
  }
  function start(kind) {
    panel.close();
    draft = {kind,points:[],label:''};
    title.textContent = text(kind);
    cancel.textContent = text('cancel');
    undo.textContent = text('undo');
    center.textContent = text('center');
    save.textContent = text('save');
    field.hidden = kind !== 'note';
    field.placeholder = text('enter');
    field.setAttribute('aria-label',text('enter'));
    bar.hidden = false;
    workspace.classList.add('placing-mark');
    document.addEventListener('keydown',keydown,true);
    update();
    cancel.focus({preventScroll:true});
  }
  overlay.addEventListener('click',e => {
    if (!draft) return;
    const rect = host.getBoundingClientRect();
    place([e.clientX-rect.left,e.clientY-rect.top]);
  });
  function download() {
    const features = marks.map(({kind,label,points}) => ({
      type:'Feature',properties:{kind,label},geometry:geometry({kind,points})
    }));
    const data = JSON.stringify({type:'FeatureCollection',features});
    const a = node('a');
    a.href = URL.createObjectURL(new Blob([data],{type:'application/geo+json'}));
    a.download = 'map-marks.geojson';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href),30000);
  }
  function locate(mark) {
    const [w,s,e,n] = bounds(mark.points);
    const dx = Math.max(.02,(e-w)*.1), dy = Math.max(.02,(n-s)*.1);
    panel.close();
    getMap()?.fit([Math.max(-180,w-dx),Math.max(-85,s-dy),Math.min(180,e+dx),Math.min(85,n+dy)]);
  }
  function open() {
    close();
    const menu = node('div');
    menu.id = 'map-tool-menu';
    menu.append(node('h2',text('title')),node('p',text(temporary ? 'temporary':'local')));
    const grid = node('div',undefined,'mark-kinds');
    for (const kind of Object.keys(tools)) {
      const action = button(text(kind),() => start(kind));
      action.dataset.tool = kind;
      action.disabled = marks.length >= limit || !getMap();
      action.prepend(icon(kind));
      grid.append(action);
    }
    menu.append(grid);
    if (marks.length >= limit) menu.append(node('p',text('full')));
    if (marks.length) {
      const list = node('div');
      list.id = 'mark-list';
      for (const mark of marks) {
        const row = node('div');
        const go = button('',() => locate(mark));
        go.dataset.action = 'locate';
        const label = mark.label || text(mark.kind);
        go.setAttribute('aria-label',text('locate')+' / '+label+' / '+summary(mark));
        go.append(icon(mark.kind),node('strong',label),node('span',summary(mark)));
        const remove = button('\u00d7',() => {
          marks.splice(marks.indexOf(mark),1);
          persist();
          open();
        });
        remove.dataset.action = 'remove';
        remove.setAttribute('aria-label',text('remove')+' / '+label);
        row.append(go,remove);
        if (mark.kind === 'ruler') {
          const legs = node('details');
          legs.append(node('summary',String(mark.points.length-1)+' / km, NM, '+ '\u00b0'));
          mark.points.slice(1).forEach((p,i) => {
            const {distance,bearing} = leg(mark.points[i],p);
            legs.append(node('div',(i+1)+'. '+lengthText(distance)+' / '+bearing+'\u00b0'));
          });
          row.append(legs);
        }
        list.append(row);
      }
      const clear = button(text('clear'),() => {
        const confirm = button(text('remove'),() => {marks=[];persist();open();});
        confirm.id = 'mark-confirm';
        popup(node('h2',text('confirm')),button(text('cancel'),open),confirm);
      });
      clear.id = 'mark-clear';
      const exportButton = button(text('export'),download);
      exportButton.id = 'mark-export';
      const footer = node('div',undefined,'mark-footer');
      footer.append(exportButton,clear);
      menu.append(node('h3',text('marks')+' (' + marks.length + ')'),list,footer);
    }
    popup(menu);
  }
  return {open,close,draw};
}
