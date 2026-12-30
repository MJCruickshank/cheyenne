import {positions,trafficLayer} from './traffic.js';
import {flatFrame,trackFrame} from './inspect.js';
import {flatImagery} from './imagery.js';

function element(tag, attrs, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg',tag);
  for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
  if (text !== undefined) node.textContent = text;
  return node;
}

export function mapCities(base, center) {
  const cities = base.features.filter(f => f.geometry.type === 'Point')
    .sort((a,b) => Number(b.properties.capital) - Number(a.properties.capital) ||
      b.properties.population - a.properties.population);
  const index = cities.findIndex(city => center.every((n,i) => n === city.geometry.coordinates[i]));
  if (index > 0) cities.unshift(...cities.splice(index,1));
  function reserve(project,w,top,bottom) {
    if (index < 0) return [];
    const [x,y] = project(center);
    const {name,capital} = cities[0].properties;
    const right = x + name.length * (capital ? 9 : 8) + 22;
    if (x < 5 || right > w-5 || y < top+12 || y > bottom-12) return [];
    return [{left:x-4,right,top:y-17,bottom:y+17}];
  }
  return {cities,reserve};
}

function riverAnchors(geometry) {
  const anchors = [];
  for (const line of geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates) {
    const length = [0];
    for (let i=1;i<line.length;i++) {
      const [x,y] = line[i], [a,b] = line[i-1];
      length.push(length[i-1] + Math.hypot((x-a)*Math.cos(y*Math.PI/180),y-b));
    }
    const total = length[length.length-1];
    if (!total) continue;
    const count = Math.min(80,Math.max(3,Math.ceil(total*6)));
    let segment = 1;
    for (let i=0;i<count;i++) {
      const dist = (i+0.5)*total/count;
      while (length[segment] < dist) segment++;
      const [x,y] = line[segment-1], [a,b] = line[segment];
      const t = (dist-length[segment-1])/(length[segment]-length[segment-1]);
      anchors.push([x+(a-x)*t,y+(b-y)*t]);
    }
  }
  return anchors;
}

export function mapNames(host,base,hidden) {
  const countries = (base.countries || []).map(row => ({...row,kind:'country'}));
  const water = [];
  for (const {properties:p,geometry} of base.features) {
    if (!p?.name || !['lake','river'].includes(p.kind)) continue;
    const anchors = p.kind === 'river' ? riverAnchors(geometry) : p.anchors;
    if (anchors?.length) water.push({...p,anchors});
  }
  if (!countries.length && !water.length) return;
  water.sort((a,b) => (a.rank || 0)-(b.rank || 0));
  const layer = document.createElement('div');
  layer.className = 'map-names';
  host.append(layer);
  return (project,boxes,top,bottom,zoom) => {
    const w = host.clientWidth, h = bottom-top;
    const fragment = document.createDocumentFragment();
    const seen = new Set();
    const [x0,y0] = project([0,0]), [x1,y1] = project([1,0]);
    const scale = Math.hypot(x1-x0,y1-y0);
    function place({kind,name,anchors,clearance}) {
      const country = kind === 'country';
      if (hidden.has(kind) || seen.has(kind+name)) return;
      const half = name.length * (country ? 4.65 : 3.65) + 6;
      let best, score = Infinity;
      for (let i=0;i<anchors.length;i++) {
        const space = clearance ? clearance[i]*scale : Infinity;
        if (space < 3) continue;
        const [x,y] = project(anchors[i]);
        if (x < half+3 || x > w-half-3 || y < top+14 || y > bottom-14) continue;
        const edge = Math.max(0,1-space/Math.min(half,24));
        const cost = Math.abs(x-w/2)/w + Math.abs(y-top-h/2)/h + edge - (kind !== 'river' && i===0 ? 0.3 : 0);
        if (cost >= score) continue;
        const left=x-half, right=x+half;
        if (boxes.some(b => y+13>b.top && y-13<b.bottom && left<b.right && right>b.left)) continue;
        best = {x,y,left,right};
        score = cost;
      }
      if (!best) return;
      const {x,y,left,right} = best;
      const item = document.createElement('span');
      item.className = 'map-name ' + kind;
      item.style.left = x+'px';
      item.style.top = y+'px';
      item.textContent = name;
      fragment.append(item);
      boxes.push({left,right,top:y-14,bottom:y+14});
      seen.add(kind+name);
    }
    if (zoom >= 1.25) {
      const limit = Math.max(4,Math.floor(w*h/30000));
      for (const item of water) {
        if (seen.size >= limit) break;
        if (zoom >= 1.7 || item.rank <= 7 || item.rank == null) place(item);
      }
    }
    for (const country of countries) place(country);
    layer.replaceChildren(fragment);
  };
}

export function makeSimpleMap(region, open, base, onView, background, openAirspace) {
  const byId = id => document.getElementById(id);
  const host = byId('map');
  const tools = byId('tools'), facts = byId('facts'), timeline = byId('scale');
  const svg = element('svg',{class:'simple-map',width:'100%',height:'100%',role:'group','aria-label':region.name});
  const shore = element('g',{fill:'#24424d',stroke:'#60908f','fill-rule':'evenodd'});
  const land = background.land.map(f => f.geometry);
  function paths(parent,shape) {
    const polygon = shape.type.endsWith('Polygon');
    const parts = shape.type.startsWith('Multi') ? shape.coordinates : [shape.coordinates];
    for (const part of parts) {
      const d = polygon ? part.map(ring => 'M' + ring.join(' ') + 'Z').join('') : 'M' + part.join(' ');
      parent.append(element('path',{d,'vector-effect':'non-scaling-stroke'}));
    }
  }
  for (const shape of land.length ? land : [region.boundary]) paths(shore,shape);
  const satellite = flatImagery(shore,base.imagery);
  const inland = [];
  for (const {kind,color,width,dash,fill,features} of background.details) {
    const group = element('g',{'data-geography':kind,stroke:color,'stroke-width':width,fill:fill || 'none'});
    if (dash) group.setAttribute('stroke-dasharray',dash.map(n => n*width).join(' '));
    for (const item of features) paths(group,item.geometry);
    shore.append(group);
    inland.push(group);
  }
  const {cities,reserve} = mapCities(base,region.center);
  const [west,south,east,north] = region.bbox;
  const lon = (west + east)/2, lat = (south + north)/2;
  const ratio = Math.cos(lat * Math.PI/180);
  let area = region.view_bbox || region.bbox, fitted = true;
  let groups = new Map();
  let palette;
  let selected = '';
  let track, loop, previous, refit = false;
  let center = [lon,lat], zoom = 1, scale, middle;
  const touches = new Map();
  const restrictions = element('g',{'fill-rule':'evenodd','stroke-linejoin':'round'});
  const points = [];
  let pressed;
  function setAirspace(data) {
    pressed = null;
    points.length = 0;
    restrictions.replaceChildren();
    for (const {geometry,properties} of data.features) {
      const {id,label,color,selected,scheduled,reference,sector} = properties;
      const group = element('g',{class:'airspace-shape','data-notice':id,role:'button',
        tabindex:0,'aria-label':label,cursor:'pointer',stroke:color,fill:color});
      group.append(element('title',{},label));
      if (geometry.type === 'Point') {
        group.append(element('circle',{r:15,opacity:0}),element('circle',{r:selected ? 8 : 6,
          stroke:'#14212c','stroke-width':2}));
        points.push([group,geometry.coordinates]);
      } else {
        const polygon = geometry.type.endsWith('Polygon');
        const outline = element('g',{'stroke-width':reference ? 1.5 : selected ? 3 : sector ? 2.5 : 2,
          fill:polygon ? color : 'none','fill-opacity':selected ? 0.27 : sector ? 0.18 : 0.12});
        if (sector || scheduled) outline.setAttribute('stroke-dasharray',reference ? '3 4.5' : '6 4');
        paths(outline,geometry);
        const hit = outline.cloneNode(true);
        hit.removeAttribute('stroke-dasharray');
        hit.setAttribute('stroke-width',14);
        hit.setAttribute('opacity',0);
        group.append(hit,outline);
      }
      group.addEventListener('keydown',e => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openAirspace?.(id);
        }
      });
      restrictions.append(group);
    }
    draw();
  }
  host.replaceChildren(svg);
  const hidden = new Set();
  const drawTraffic = trafficLayer(host,open,onView,mapNames(host,base,hidden));

  function draw() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    const frame = track && trackFrame(host,track,loop);
    const top = frame ? frame.top : Math.max(tools.offsetTop + tools.offsetHeight, facts.offsetTop + facts.offsetHeight);
    const bottom = frame ? h-frame.bottom : timeline.offsetTop;
    const fitScale = ([x0,y0,x1,y1]) => Math.min(Math.max(1,w-36)/((x1-x0)*ratio), Math.max(1,bottom-top-36)/(y1-y0));
    const baseScale = fitScale(region.bbox);
    if (!frame && fitted) {
      center = [(area[0]+area[2])/2,(area[1]+area[3])/2];
      zoom = fitScale(area)/baseScale;
    }
    if (frame && refit) {
      ({center,zoom} = flatFrame(host,frame,ratio,baseScale));
      refit = false;
    }
    scale = zoom * baseScale;
    middle = [w/2,frame ? h/2 : (top+bottom)/2];
    const dx = middle[0] - center[0]*scale*ratio, dy = middle[1] + center[1]*scale;
    const project = ([x,y]) => [dx + x*scale*ratio,dy - y*scale];
    shore.setAttribute('transform',`translate(${dx} ${dy}) scale(${scale*ratio} ${-scale})`);
    restrictions.setAttribute('transform',shore.getAttribute('transform'));
    for (const [group,[x,y]] of points) {
      group.setAttribute('transform',`translate(${x} ${y}) scale(${1/(scale*ratio)} ${-1/scale})`);
    }
    svg.replaceChildren(shore);
    if (restrictions.childElementCount) {
      restrictions.toggleAttribute('inert',!!track);
      restrictions.setAttribute('pointer-events',track ? 'none' : 'visiblePainted');
      svg.append(restrictions);
    }
    if (land.length || cities.length) {
      svg.append(element('text',{x:w-8,y:h-5,'text-anchor':'end',fill:'#a5b8c5','font-size':10},'Natural Earth'));
    }
    const zoomRatio = scale / fitScale(region.view_bbox || region.bbox);
    const boxes = drawTraffic(groups,project,top+2,bottom-2,selected,reserve(project,w,top,bottom),track,zoomRatio);
    let count = 0;
    for (const city of cities) {
      const [x,y] = project(city.geometry.coordinates);
      const {name,capital} = city.properties;
      const width = name.length * (capital ? 9 : 8) + 18;
      const left = x + width < w-5 ? x : x-width;
      if (left < 5 || left + width > w-5 || y < top+12 || y > bottom-12) continue;
      if (boxes.some(b => y+13 > b.top && y-13 < b.bottom && left < b.right && left+width > b.left)) continue;
      boxes.push({left,right:left+width,top:y-14,bottom:y+14});
      const fill = capital ? '#fff' : '#ccdae2';
      svg.append(element('circle',{cx:x,cy:y,r:2,fill}),
        element('text',{x:x + (left === x ? 13 : -13),y:y+4,'text-anchor':left === x ? 'start':'end',
          'font-size':capital ? 14 : 12,fill,stroke:'#0a1c2b','stroke-width':3,'paint-order':'stroke'},name));
      if (++count >= Math.max(4,w/70)) break;
    }
    if (track) return;
    for (const [key,{row,ids,traffic}] of groups) {
      if (traffic.length) continue;
      const [x,y] = project(row.geometry.coordinates);
      if (x < -18 || x > w+18 || y < top-18 || y > bottom+18) continue;
      const color = palette[row.category];
      const marker = element('g',{transform:`translate(${x} ${y})`,role:'button',tabindex:0,
        'aria-label':row.title,cursor:'pointer'});
      marker.append(element('title',{},row.title),
        element('circle',{r:18,fill:'transparent'}),
        element('circle',{r:12,fill:color,'fill-opacity':0.2}));
      marker.append(element('circle',{r:5,fill:color,stroke:'#101924'}));
      const activate = () => open(row.id,ids);
      marker.addEventListener('click',activate);
      marker.addEventListener('keydown',e => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          activate();
        }
      });
      if (key === selected) marker.append(element('circle',{r:14,fill:'none',stroke:'#fff','stroke-width':2}));
      svg.append(marker);
    }
  }

  function gesture() {
    const [a,b] = [...touches.values()];
    return b ? [(a[0]+b[0])/2,(a[1]+b[1])/2,Math.max(1,Math.hypot(a[0]-b[0],a[1]-b[1]))] : [...a,1];
  }
  function move(from,to,factor) {
    fitted = false;
    const next = Math.max(1,Math.min(track ? 131072 : 64,zoom*factor));
    const x = center[0] + (from[0]-middle[0] - (to[0]-middle[0])*zoom/next)/(scale*ratio);
    const y = center[1] - (from[1]-middle[1] - (to[1]-middle[1])*zoom/next)/scale;
    center = next === 1 ? [lon,lat] : [Math.max(west,Math.min(east,x)),Math.max(south,Math.min(north,y))];
    zoom = next;
    draw();
  }
  function locationOnMap(e) {
    const box = svg.getBoundingClientRect();
    return [e.clientX-box.left,e.clientY-box.top];
  }
  svg.onpointerdown = e => {
    pressed = null;
    const notice = e.target.closest('.airspace-shape');
    if ((!notice && e.target.closest('[role=button]')) || e.button !== 0) return;
    pressed = notice && !touches.size ? {id:notice.dataset.notice,x:e.clientX,y:e.clientY} : null;
    svg.setPointerCapture(e.pointerId);
    touches.set(e.pointerId,locationOnMap(e));
  };
  svg.onpointermove = e => {
    if (!touches.has(e.pointerId)) return;
    if (pressed && Math.hypot(e.clientX-pressed.x,e.clientY-pressed.y) < 6) return;
    pressed = null;
    const from = gesture();
    touches.set(e.pointerId,locationOnMap(e));
    const to = gesture();
    move(from,to,to[2]/from[2]);
  };
  svg.onclick = e => {
    const id = pressed?.id || (!e.detail && e.target.closest('.airspace-shape')?.dataset.notice);
    pressed = null;
    if (id) openAirspace?.(id);
  };
  svg.onpointercancel = () => {pressed = null;};
  svg.onlostpointercapture = e => touches.delete(e.pointerId);
  svg.ondblclick = e => {
    if (!e.target.closest('[role=button]')) move(locationOnMap(e),middle,2);
  };
  svg.addEventListener('wheel',e => {
    e.preventDefault();
    const point = locationOnMap(e);
    move(point,point,e.deltaY < 0 ? 1.4 : 1/1.4);
  },{passive:false});
  const observer = new ResizeObserver(() => {refit = !!track;draw();});
  for (const node of [host,tools,facts,timeline]) observer.observe(node);
  draw();
  return {
    cities,
    center:() => center,
    project([x,y]) {
      return scale && [middle[0]+(x-center[0])*scale*ratio,middle[1]-(y-center[1])*scale];
    },
    unproject([x,y]) {
      return scale && [center[0]+(x-middle[0])/(scale*ratio),center[1]-(y-middle[1])/scale];
    },
    bounds() {
      const low = this.unproject([18,timeline.offsetTop-18]);
      const high = this.unproject([host.clientWidth-18,2*middle[1]-timeline.offsetTop+18]);
      return [...low,...high];
    },
    setAirspace,
    showLayer(kind,on) {
      if (on) hidden.delete(kind);
      else hidden.add(kind);
      if (kind === 'satellite') satellite(on);
      for (const group of inland) {
        if (group.dataset.geography === kind) group.setAttribute('display',on ? 'inline' : 'none');
      }
      draw();
    },
    track(row,focusLoop,fit) {
      if (row && !track) previous = {center,zoom,fitted};
      track = row;
      loop = focusLoop;
      refit = fit;
      if (!track && previous) {
        ({center,zoom,fitted} = previous);
        previous = null;
      }
      draw();
    },
    resize:draw,
    fit(bounds) {
      touches.clear();
      selected = '';
      area = bounds;
      fitted = true;
      draw();
    },
    focus(xy) {fitted = false;selected = xy.join();center = xy;zoom = Math.min(64,zoom*4);draw();},
    set(rows,colors) {
      groups = positions(rows);
      palette = colors;
      if (!groups.has(selected)) selected = '';
      draw();
    }
  };
}
