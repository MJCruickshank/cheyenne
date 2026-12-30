import {svg} from './track.js';

const states = {ok:'Reports',empty:'No reports',failed:'Failed',partial:'Partial search',idle:'No recent check',unknown:'No history'};

function ring([lat,lon,radius]) {
  const rad = Math.PI/180;
  const center = lat*rad, angle = radius/3440.065;
  return Array.from({length:48},(_,i) => {
    const b = i*Math.PI/24;
    const y = Math.asin(Math.sin(center)*Math.cos(angle)+Math.cos(center)*Math.sin(angle)*Math.cos(b));
    const dx = Math.atan2(Math.sin(b)*Math.sin(angle)*Math.cos(center),Math.cos(angle)-Math.sin(center)*Math.sin(y));
    return [lon+dx/rad,y/rad];
  });
}

export function searchCoverage(host,node) {
  let on = false, lines = [], layer;
  function draw(map) {
    layer?.remove();
    if (!map || !on || !lines.length) return;
    layer = svg('svg',{'aria-hidden':'true',class:'search-coverage'});
    const pattern = svg('pattern',{id:'coverage-stripe',patternUnits:'userSpaceOnUse',width:10,height:10});
    pattern.append(svg('path',{d:'M0 10L10 0',stroke:'#c7d5e0','stroke-opacity':0.35}));
    layer.append(pattern);
    for (const {shape,status} of lines) {
      const points = shape.map(p => map.project(p));
      if (points.some(p => !p || !p.every(Number.isFinite))) continue;
      layer.append(svg('polygon',{points:points.map(p => p.join(',')).join(' '),'data-status':status}));
    }
    host.append(layer);
  }
  function controls(parent,rows,map) {
    lines = [];
    if (!rows?.length) return draw(map);
    const label = node('label');
    const toggle = node('input');
    toggle.type = 'checkbox';
    toggle.id = 'show-coverage';
    toggle.checked = on;
    toggle.onchange = () => {on = toggle.checked;draw(map);};
    label.append(toggle,node('span','Search coverage'));
    parent.append(label);
    for (const row of rows) {
      const status = row.status;
      for (const circle of row.circles || []) lines.push({status,shape:ring(circle)});
      for (const [w,s,e,n] of row.boxes || []) lines.push({status,shape:[[w,s],[e,s],[e,n],[w,n]]});
    }
    draw(map);
  }
  function details(snapshot,stamp) {
    const rows = snapshot.coverage;
    const box = node('section',undefined,'coverage-detail');
    box.append(node('h3','Search coverage'),node('p','A search does not guarantee radio reception.'));
    for (const row of rows) {
      const line = node('p',[row.source,states[row.status],row.count == null ? '' : row.count + ' reports',
        row.time == null ? '' : stamp(row.time)].filter(Boolean).join(' / '));
      line.dataset.status = row.status;
      box.append(line);
    }
    return box;
  }
  return {draw,controls,details,reset() {on = false;draw(null);}};
}
