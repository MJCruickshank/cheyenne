import {cameraControls,fitFlight,projector} from './perspective.js';
import {positions,trafficLayer} from './traffic.js';
import {makeSimpleMap,mapCities,mapNames} from './simple-map.js';
import {trackFrame} from './inspect.js';
import {noticeBounds,noticeFeatures,noticeLayers} from './airspace-map.js';
import {glImagery} from './imagery.js';

const asset = name => new URL(name, import.meta.url).href;

function geography(base) {
  const groups = {
    stream:{kind:'river',color:'#538aa4',width:0.8},
    seasonal:{kind:'river',color:'#619ab3',width:0.9,dash:[2,3]},
    river:{kind:'river',color:'#65acce',width:1.35},
    lake:{kind:'lake',color:'#63acd2',width:0.95,fill:'#0c304b'},
    border:{kind:'border',color:'#d6c49c',width:1.15,dash:[5,3]},
    disputed:{kind:'border',color:'#d6c49c',width:1.2,dash:[1,3]}
  };
  const land = [], details = [];
  for (const [id,style] of Object.entries(groups)) Object.assign(style,{id,features:[]});
  for (const feature of base.features) {
    const {type} = feature.geometry;
    const {kind,rank,intermittent,disputed} = feature.properties || {};
    if (type === 'Polygon' || type === 'MultiPolygon') {
      if (kind === 'lake') groups.lake.features.push(feature);
      else land.push(feature);
    } else if (type === 'LineString' || type === 'MultiLineString') {
      if (kind === 'border') (disputed ? groups.disputed : groups.border).features.push(feature);
      if (kind === 'river') (intermittent ? groups.seasonal : rank > 5 ? groups.stream : groups.river).features.push(feature);
    }
  }
  for (const style of Object.values(groups)) if (style.features.length) details.push(style);
  return {land,details};
}

function inlandLayers(details) {
  const layers = [], features = [];
  for (const {id,color,width,dash,fill,features:items} of details) {
    const source = 'inland', filter = ['==',['get','style'],id];
    for (const {geometry} of items) features.push({type:'Feature',geometry,properties:{style:id}});
    if (fill) layers.push({id:id+'-fill',type:'fill',source,filter,paint:{'fill-color':fill}});
    const paint = {'line-color':color,'line-width':['interpolate',['linear'],['zoom'],4,width,10,width*1.65]};
    if (dash) paint['line-dasharray'] = dash;
    layers.push({id,type:'line',source,filter,paint});
  }
  return {layers,features};
}

export async function makeMap(region, open, onFailure, onView, openAirspace) {
  const response = await fetch(asset('land.geojson'), {mode:'same-origin'});
  if (!response.ok) throw new Error('Cannot load map data.');
  const base = await response.json();
  const background = geography(base);
  const layers = new Map(background.details.map(style => [style.kind,true]));
  if (base.countries?.length) layers.set('country',true);
  if (base.imagery) layers.set('satellite',false);
  let active, last, timer, simple = false, tracking, area, notices;
  function fallback() {
    if (simple) return;
    simple = true;
    clearTimeout(timer);
    active?.remove();
    try {
      active = makeSimpleMap(region,open,base,onView,background,openAirspace);
      for (const [kind,on] of layers) if (kind === 'satellite' ? on : !on) active.showLayer(kind,on);
      if (notices) active.setAirspace(notices);
      if (area) active.fit(area);
      if (last) active.set(...last);
      if (tracking) active.track(...tracking);
    } catch {
      onFailure();
    }
  }
  if (new URLSearchParams(location.search).has('simple')) fallback();
  else {
    try {
      active = await makeGlMap(region,open,base,fallback,() => clearTimeout(timer),onView,background,openAirspace);
      timer = setTimeout(fallback,8000);
    } catch {
      fallback();
    }
  }
  return {
    cities:base.features.filter(f => f.geometry.type === 'Point'),
    imagery:base.imagery,
    layers,
    setAirspace(rows,selectedId) {
      notices = noticeFeatures(rows,selectedId);
      active?.setAirspace(notices);
    },
    focusAirspace(notice) {
      const bounds = noticeBounds(notice);
      if (!bounds || !active) return false;
      area = bounds;
      active.fit(bounds);
      return true;
    },
    showLayer(kind,on) {
      layers.set(kind,on);
      active?.showLayer(kind,on);
    },
    track(row,loop,fit) {
      tracking = row ? [row,loop,true] : null;
      active?.track(row,loop,fit);
    },
    fit(bounds) {
      area = bounds;
      active?.fit(bounds);
    },
    center:() => active?.center(),
    project:xy => active?.project(xy),
    unproject:xy => active?.unproject(xy),
    bounds:() => active?.bounds(),
    resize:() => active?.resize(),
    focus:xy => active?.focus(xy),
    set(rows,colors) {
      last = [rows,colors];
      active?.set(rows,colors);
    }
  };
}

async function makeGlMap(region, open, base, onFailure, onLoad, onView, background, openAirspace) {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = asset('maplibre-gl.css');
  document.head.append(css);
  const script = document.createElement('script');
  script.src = asset('maplibre-gl.js');
  const ready = new Promise((ok, no) => {
    const timeout = setTimeout(no,5000);
    script.onload = () => {clearTimeout(timeout);ok();};
    script.onerror = () => {clearTimeout(timeout);no();};
  });
  document.head.append(script);
  await ready;
  const gl = window.maplibregl;
  const {cities,reserve} = mapCities(base,region.center);
  const land = {...base,features:background.land};
  const inland = inlandLayers(background.details);
  const grid = [];
  for (let x = -180; x <= 180; x += 2) grid.push([[x, -85], [x, 85]]);
  for (let y = -84; y <= 84; y += 2) grid.push([[-180, y], [0, y], [180, y]]);
  const startArea = region.view_bbox || region.bbox;
  let bounds = startArea, startZoom;
  const geo = data => ({type:'geojson', data});
  const empty = {type:'FeatureCollection', features:[]};
  const source = land.features.length ? land : region.boundary;
  const airspace = noticeLayers();
  const style = {
    version:8,
    sources:{
      grid:geo({type:'MultiLineString',coordinates:grid}),
      shore:{...geo(source), attribution:land.features.length ? 'Natural Earth' : 'Region boundary'},
      inland:geo({type:'FeatureCollection',features:inland.features}),
      airspace:geo(empty),
      dots:geo(empty)
    },
    layers:[
      {id:'sea', type:'background', paint:{'background-color':'#0a1c2b'}},
      {id:'lines', type:'line', source:'grid', paint:{'line-color':'#213949','line-opacity':0.55,'line-width':0.7}},
      {id:'shelf', type:'line', source:'shore', paint:{'line-color':'#207e85','line-opacity':0.35,'line-width':11,'line-blur':10}},
      {id:'land', type:'fill', source:'shore', paint:{'fill-color':'#24424d'}},
      {id:'coast', type:'line', source:'shore', paint:{'line-color':'#60908f','line-width':1}},
      ...inland.layers,
      ...airspace,
      {id:'glow', type:'circle', source:'dots', paint:{'circle-color':['get','color'],'circle-radius':11,'circle-opacity':0.19}},
      {id:'point', type:'circle', source:'dots', paint:{'circle-color':['get','color'],'circle-radius':4.5,'circle-stroke-width':1,'circle-stroke-color':'#101924'}}
    ]
  };
  const map = new gl.Map({container:'map',style,center:region.center,zoom:4,renderWorldCopies:false,
    attributionControl:false,pixelRatio:Math.min(devicePixelRatio,2),dragRotate:true,touchPitch:true,maxPitch:60});
  const satellite = glImagery(map,base.imagery);
  map.addControl(new gl.AttributionControl({compact:false}), 'bottom-right');
  map.addControl(new gl.NavigationControl({showCompass:false}), 'top-right');
  let current = empty, notices = empty;
  const hidden = new Set();
  const drawTraffic = trafficLayer(map.getContainer(),open,onView,mapNames(map.getContainer(),base,hidden));
  let groups = new Map(), trafficBoxes = [], track, loop, previous, camera;
  const project = projector(map);
  function draw() {
    if (!loaded) return;
    const pad = track ? trackFrame(map.getContainer(),track,loop) : padding();
    const ratio = startZoom === undefined ? 1 : 2 ** (map.getZoom()-startZoom);
    const {clientWidth:w,clientHeight:h} = map.getContainer();
    const controls = camera.reserve(pad.top);
    const reserved = [controls,...reserve(project,w,pad.top,h-pad.bottom)];
    trafficBoxes = [controls,...drawTraffic(groups,project,pad.top-6,h-pad.bottom+6,null,reserved,track,ratio)];
  }
  let loaded = false;
  let labels = [];
  let fitted = true;
  function padding() {
    const host = map.getContainer();
    const bottom = host.clientHeight - document.getElementById('scale').offsetTop + 10;
    const top = Math.max(...['tools','facts'].map(id => {
      const item = document.getElementById(id);
      return item.offsetTop + item.offsetHeight;
    })) + 10;
    const side = host.clientWidth < 600 ? 22 : 42;
    return {top,bottom,left:side,right:side};
  }
  function fit() {
    const pad = padding();
    const host = map.getContainer();
    if (loaded && host.clientHeight > pad.top + pad.bottom && host.clientWidth > pad.left + pad.right) {
      const options = {padding:pad,maxZoom:12};
      const start = map.cameraForBounds(startArea,options);
      if (start) startZoom = Math.max(map.getMinZoom(),start.zoom);
      if (!fitted) return;
      const camera = bounds === startArea ? start : map.cameraForBounds(bounds,options);
      if (camera) map.jumpTo({...camera,bearing:0,pitch:0,roll:0});
    }
  }
  function fitTrack() {
    if (!loaded || !track) return;
    const frame = trackFrame(map.getContainer(),track,loop);
    fitFlight(map,frame,track);
  }
  function resize() {
    if (!map.getContainer().clientWidth) return;
    map.resize();
    if (track) fitTrack();
    else fit();
    draw();
    if (loaded) names();
  }
  const observer = new ResizeObserver(resize);
  for (const id of ['map','tools','facts','scale']) observer.observe(document.getElementById(id));
  map.on('movestart', e => {if (e.originalEvent) fitted = false;});
  function names() {
    labels.forEach(label => label.remove());
    labels = [];
    const boxes = trafficBoxes.slice();
    const pad = padding();
    const {clientWidth:w,clientHeight:h} = map.getContainer();
    for (const city of cities) {
      const p = city.properties;
      const coords = city.geometry.coordinates;
      const {x,y} = map.project(coords);
      if (x < 0 || x > w-40 || y < pad.top || y > h-pad.bottom) continue;
      const right = x + Math.min(p.name.length * 8 + 22, 185);
      if (right > w - 4) continue;
      if (boxes.some(b => y+16 > b.top && y-16 < b.bottom && x < b.right && right > b.left)) continue;
      if (labels.length >= Math.max(6, w / 57)) break;
      const element = document.createElement('span');
      element.className = 'city' + (p.capital ? ' major' : '');
      element.textContent = p.name;
      labels.push(new gl.Marker({element, anchor:'left'}).setLngLat(coords).addTo(map));
      boxes.push({left:x,right,top:y-17,bottom:y+17});
    }
  }
  function showLayer(kind,on) {
    if (on) hidden.delete(kind);
    else hidden.add(kind);
    if (kind === 'satellite') satellite(on);
    if (!loaded) return;
    for (const style of background.details) {
      if (style.kind !== kind) continue;
      const visibility = on ? 'visible' : 'none';
      map.setLayoutProperty(style.id,'visibility',visibility);
      if (style.fill) map.setLayoutProperty(style.id+'-fill','visibility',visibility);
    }
    draw();
    names();
  }
  map.on('load', () => {
    onLoad();
    camera = cameraControls(map,map.getContainer(),() => {
      if (track) fitTrack();
      else fitted = false;
    });
    loaded = true;
    for (const kind of hidden) showLayer(kind,false);
    if (track) fitTrack();
    else fit();
    map.getSource('dots').setData(current);
    if (notices.features.length) map.getSource('airspace').setData(notices);
    draw();
    names();
  });
  map.on('move',draw);
  map.on('moveend', names);
  map.on('click','point', e => {
    const top = e.features[0];
    const rows = current.features.filter(f => f.geometry.coordinates.join() === top.geometry.coordinates.join());
    open(top.properties.id, rows.map(f => f.properties.id));
  });
  map.on('click', e => {
    if (!loaded || track || !notices.features.length || map.queryRenderedFeatures(e.point,{layers:['point']}).length) return;
    const {x,y} = e.point;
    const hits = map.queryRenderedFeatures([[x-6,y-6],[x+6,y+6]],{layers:airspace.map(layer => layer.id)});
    const hit = hits.find(row => row.properties.selected) || hits[0];
    if (hit && notices.features.some(row => row.properties.id === hit.properties.id)) openAirspace?.(hit.properties.id);
  });
  map.on('mouseenter','point', () => {map.getCanvas().style.cursor='pointer';});
  map.on('mouseleave','point', () => {map.getCanvas().style.cursor='';});
  map.on('webglcontextlost', onFailure);
  map.on('error', () => {if (!loaded) onFailure();});
  return {
    showLayer,
    project(xy) {
      const p = map.project(xy);
      return [p.x,p.y];
    },
    center() {
      const {top,right,bottom,left} = padding();
      const host = map.getContainer();
      return map.unproject([(host.clientWidth+left-right)/2,(host.clientHeight+top-bottom)/2]).toArray();
    },
    unproject:xy => map.unproject(xy).toArray(),
    bounds() {
      const {top,right,bottom,left} = padding();
      const host = map.getContainer();
      const x = host.clientWidth-right, y = host.clientHeight-bottom;
      const corners = [[left,top],[x,top],[x,y],[left,y]].map(p => map.unproject(p));
      const xs = corners.map(p => p.lng), ys = corners.map(p => p.lat);
      return [Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)];
    },
    setAirspace(data) {
      notices = data;
      if (loaded) map.getSource('airspace').setData(data);
    },
    fit(area) {
      map.stop();
      bounds = area;
      fitted = true;
      resize();
    },
    resize,
    track(row,focusLoop,refit) {
      if (row && !track) previous = {center:map.getCenter(),zoom:map.getZoom(),pitch:map.getPitch(),bearing:map.getBearing(),fitted};
      track = row;
      loop = focusLoop;
      if (!track && previous) {
        fitted = previous.fitted;
        if (fitted) fit();
        else map.jumpTo({center:previous.center,zoom:previous.zoom,pitch:previous.pitch,bearing:previous.bearing});
        previous = null;
      } else if (refit) fitTrack();
      draw();
      if (loaded) names();
    },
    remove() {
      observer.disconnect();
      camera?.remove();
      satellite(false);
      map.remove();
    },
    focus(xy) {
      fitted = false;
      map.easeTo({center:xy, zoom:Math.min(15,Math.max(map.getZoom()+2,7)), duration:350});
    },
    set(rows,colors) {
      current = {type:'FeatureCollection',features:[]};
      groups = positions(rows);
      for (const row of track ? [] : rows) {
        if (!row.geometry || row.category === 'imagery') continue;
        if (groups.get(row.geometry.coordinates.join()).traffic.length) continue;
        current.features.push({type:'Feature',geometry:row.geometry,
          properties:{id:row.id,color:colors[row.category]}});
      }
      draw();
      if (loaded) {
        map.getSource('dots').setData(current);
        names();
      }
    }
  };
}
