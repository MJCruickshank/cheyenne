import {$,h} from './util.js';
import {map} from './globe.js';

export function worldBorders(host,getView,tracking,read,draw) {
  const worldCountries = h('div',{id:'world-countries','aria-hidden':'true'});
  $('#points').before(worldCountries);
  let worldGeography, worldSurface;

  function installWorldBorders() {
    const svg = $('#flat');
    if (svg && host.dataset.loadingGlobe) return;
    const next = svg || (getView()?.camera && map);
    if (!worldGeography || !next || next === worldSurface) return;
    worldSurface = next;
    if (svg) {
      const group = document.createElementNS(svg.namespaceURI,'g');
      group.id = 'world-borders';
      group.setAttribute('transform',svg.querySelector('.land').getAttribute('transform') || '');
      for (const feature of worldGeography.features) {
        const d = feature.geometry.coordinates.map(line => 'M' + line.join(' ')).join('');
        for (const style of ['outline','boundary']) {
          const path = document.createElementNS(svg.namespaceURI,'path');
          path.setAttribute('class',style + (feature.properties.disputed ? ' disputed' : ''));
          path.setAttribute('vector-effect','non-scaling-stroke');
          path.setAttribute('d',d);
          group.append(path);
        }
      }
      svg.append(group);
      return;
    }
    map.addSource('world-borders',{type:'geojson',data:{type:'FeatureCollection',features:worldGeography.features}});
    for (const disputed of [false,true]) {
      for (const outline of [true,false]) {
        const id = 'world-borders' + (disputed ? '-disputed' : '') + (outline ? '-outline' : '');
        const paint = {
          'line-color':outline ? '#02121b' : '#f1f7fa',
          'line-opacity':outline ? 0.72 : 0.80,
          'line-width':['interpolate',['linear'],['zoom'],0,outline ? 1.65 : 0.65,6,outline ? 2.4 : 1.1]
        };
        if (disputed) paint['line-dasharray'] = outline ? [1.5,1.5] : [3.5,3.5];
        map.addLayer({id,type:'line',source:'world-borders',filter:['==','disputed',disputed],
          layout:{'line-join':'round'},paint},'cy-anchor-overlay');
      }
    }
  }

  function drawWorldCountries(project,boxes,top,bottom,zoom) {
    if (!worldGeography || !getView()) return;
    installWorldBorders();
    const names = document.createDocumentFragment();
    const flatMap = $('#flat');
    const w = host.clientWidth;
    const scale = flatMap ? Math.min(w/360,host.clientHeight/180)*zoom : 2**map.getZoom()*512/360;
    const level = Math.log2(scale)+1.85;
    const halfHeight = 12;
    const occupied = [];
    if (!tracking()) {
      top = Math.max(top,$('#controls').offsetTop+$('#controls').offsetHeight);
      bottom = Math.min(bottom,$('#attribution').offsetTop-4);
      for (const point of $('#points').children) {
        const x = parseFloat(point.style.left), y = parseFloat(point.style.top);
        occupied.push({left:x-17,right:x+17,top:y-17,bottom:y+17});
      }
    }
    const cap = Math.max(4,Math.min(42,Math.floor(w*(bottom-top)/11500)));
    for (const [name,minLevel,anchors] of worldGeography.labels) {
      if (level < minLevel) continue;
      const half = name.length*3.85 + 7;
      for (const anchor of anchors) {
        const [x,y] = project(anchor);
        if (x < half+3 || x > w-half-3 || y < top+halfHeight || y > bottom-halfHeight) continue;
        const rect = {left:x-half,right:x+half,top:y-halfHeight,bottom:y+halfHeight};
        const hit = box => rect.left < box.right && rect.right > box.left && rect.top < box.bottom && rect.bottom > box.top;
        if (boxes.some(hit) || occupied.some(hit)) continue;
        names.append(h('span',{class:'world-country',style:{left:Math.round(x)+'px',top:Math.round(y)+'px'}},name));
        boxes.push(rect);
        occupied.push({left:rect.left-12,right:rect.right+12,top:rect.top-8,bottom:rect.bottom+8});
        break;
      }
      if (names.childElementCount >= cap) break;
    }
    worldCountries.replaceChildren(names);
  }

  if (host.hasAttribute('data-borders')) read('./world-assets/borders.geojson').then(data => {
    worldGeography = data;
    draw();
  }).catch(() => {worldCountries.hidden = true;});
  return drawWorldCountries;
}
