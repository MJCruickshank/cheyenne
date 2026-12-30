export function svg(name,attrs) {
  const el = document.createElementNS('http://www.w3.org/2000/svg',name);
  for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
  return el;
}

function screenPoint(sample,project,feet) {
  if (!Array.isArray(sample) || sample.length !== 3 || !sample.every(Number.isFinite)) return null;
  const [time,lon,lat] = sample;
  if (Math.abs(lon) > 180 || Math.abs(lat) > 90) return null;
  const [x,y] = project([lon,lat],feet);
  if (!Number.isFinite(x) || !Number.isFinite(y) || (x === -1 && y === -1)) return null;
  return {x,y,time,lon};
}

function connected(a,b,w) {
  return a && b && b.time > a.time && (Math.abs(a.lon-b.lon) <= 180 || Math.abs(a.x-b.x) <= w/2);
}

function segment(a,b) {
  return 'M' + a.x + ' ' + a.y + 'L' + b.x + ' ' + b.y;
}

function trackPoints(row,project,w,inspect = false) {
  const feet = row.track_altitudes_ft;
  const raised = project.tilted?.() && (row.category === 'aviation' || row.category === 'lastSeen') &&
    !row.ground && Array.isArray(feet) && feet.length === row.track.length && feet.some(Number.isFinite);
  const points = row.track.map((sample,i) => {
    if (!raised) return screenPoint(sample,project);
    return Number.isFinite(feet[i]) ? screenPoint(sample,project,feet[i]) : null;
  });
  let ground = '', stems = '', previous, last;
  if (raised) for (let i=0; i<points.length; i++) {
    const fix = points[i];
    const gap = !points[i-1] || !fix;
    if (!inspect && !gap && points[i+1]) {
      previous = null;
      continue;
    }
    const base = screenPoint(row.track[i],project);
    if ((inspect || gap) && connected(previous,base,w)) ground += segment(previous,base);
    previous = base;
    if (inspect && base && fix && i < points.length-1 && Math.hypot(fix.x-base.x,fix.y-base.y) >= 5 &&
        (!last || Math.hypot(fix.x-last.x,fix.y-last.y) >= 52)) {
      stems += segment(base,fix);
      last = fix;
    }
  }
  return {points,ground,stems};
}

function groundTrace(name,d) {
  return svg('path',{class:name,d,stroke:'#b6e4ee','stroke-width':1.4,'stroke-dasharray':'4 5',opacity:0.62});
}

export function overviewTracks(host) {
  const overlay = svg('svg',{class:'track-overview','aria-hidden':'true','pointer-events':'none',
    overflow:'hidden',fill:'none','stroke-linejoin':'round','stroke-linecap':'round'});
  Object.assign(overlay.style,{position:'absolute',left:'0',width:'100%',zIndex:'1'});
  host.append(overlay);
  return (rows,project,top = 0,bottom = host.clientHeight,detail = false) => {
    if (!rows?.length) {
      if (overlay.firstChild) overlay.replaceChildren();
      return;
    }
    const w = host.clientWidth, h = bottom - top;
    if (w <= 0 || h <= 0) return overlay.replaceChildren();
    overlay.style.top = top + 'px';
    overlay.style.height = h + 'px';
    overlay.setAttribute('viewBox',[0,top,w,h].join(' '));
    const now = Math.floor(Date.now()/1000);
    const paths = {aviation:'',maritime:'',loitering:''};
    let fixes = '', ground = '';
    for (const row of rows) {
      if (row.last_seen != null || !Array.isArray(row.track) || row.track.length < 2) continue;
      if (row.category !== 'aviation' && row.category !== 'maritime') continue;
      const turn = row.circling;
      const active = turn && (!turn.expires || turn.expires >= now);
      let previous, run, lastFix;
      const trail = trackPoints(row,project,w);
      ground += trail.ground;
      for (const b of trail.points) {
        const a = previous;
        previous = b;
        if (b) {
          b.x = Math.round(b.x*2)/2;
          b.y = Math.round(b.y*2)/2;
        }
        if (!connected(a,b,w) ||
            (a.x < 0 && b.x < 0) || (a.x > w && b.x > w) ||
            (a.y < top && b.y < top) || (a.y > bottom && b.y > bottom)) {
          run = null;
          continue;
        }
        if (a.x === b.x && a.y === b.y) continue;
        const key = active && a.time >= turn.start && b.time <= turn.end ? 'loitering' : row.category;
        if (run !== key) paths[key] += 'M' + a.x + ' ' + a.y;
        paths[key] += 'L' + b.x + ' ' + b.y;
        if (detail && a.x >= 0 && a.x <= w && a.y >= top && a.y <= bottom &&
            (!lastFix || Math.hypot(a.x-lastFix.x,a.y-lastFix.y) >= 16)) {
          fixes += 'M' + a.x + ' ' + a.y + 'h0.01';
          lastFix = a;
        }
        run = key;
      }
    }
    const lines = [];
    if (ground) lines.push(groundTrace('overview-ground',ground));
    function line(name,d,stroke,width,opacity) {
      if (d) lines.push(svg('path',{class:'overview-' + name,d,stroke,'stroke-width':width,opacity}));
    }
    line('aircraft',paths.aviation,'#5ae8ff',detail ? 1.8 : 1.25,detail ? 0.78 : 0.5);
    line('ships',paths.maritime,'#45dbbc',detail ? 2 : 1.5,detail ? 0.84 : 0.65);
    line('loitering',paths.loitering,'#ffcf62',detail ? 2.7 : 2,0.92);
    line('fixes',fixes,'#f1ffff',3.3,0.85);
    overlay.replaceChildren(...lines);
  };
}

function ruler(clip,project,row,bottom) {
  const [lon,lat] = row.geometry.coordinates;
  const [x,y] = project([lon,lat]);
  const [u,v] = project([lon + (lon > 0 ? -0.001 : 0.001),lat]);
  if ((x === -1 && y === -1) || (u === -1 && v === -1) || Math.abs(lat) >= 90) return;
  const pixels = Math.hypot(u-x,v-y) / (111.195 * Math.cos(lat*Math.PI/180));
  if (!Number.isFinite(pixels) || pixels <= 0) return;
  const unit = 10 ** Math.floor(Math.log10(84/pixels));
  const metres = [5,2,1].find(n => n*unit*pixels <= 84) * unit;
  const group = svg('g',{class:'track-scale',transform:'translate(16 ' + (bottom-10) + ')'});
  const width = Math.round(metres*pixels);
  const bar = 'M0 -4V0H' + width + 'V-4';
  const label = svg('text',{x:0,y:-9,fill:'#fff',stroke:'#051926','stroke-width':3,
    'paint-order':'stroke','font-size':12,'font-family':'system-ui'});
  label.textContent = metres >= 1000 ? metres/1000 + ' km' : metres + ' m';
  group.append(svg('path',{d:bar,stroke:'#051926','stroke-width':5}),
    svg('path',{d:bar,stroke:'#fff','stroke-width':2}),label);
  clip.append(group);
}

export function trackLayer(host) {
  const overlay = svg('svg',{class:'track-overlay','aria-hidden':'true','pointer-events':'none'});
  host.append(overlay);
  return (row,project,top = 0,bottom = host.clientHeight,turn) => {
    overlay.replaceChildren();
    const w = host.clientWidth;
    const h = bottom - top;
    if (!Array.isArray(row?.track) || row.track.length < 2 || w <= 0 || h <= 0) return;
    const {points,ground,stems} = trackPoints(row,project,w,true);
    const clip = svg('svg',{y:top,width:w,height:h,viewBox:[0,top,w,h].join(' '),
      overflow:'hidden',fill:'none','stroke-linejoin':'round','stroke-linecap':'round'});
    const ink = '#051926', cyan = '#5ae8ff', gold = '#ffcf62';
    if (ground) clip.append(groundTrace('track-ground',ground));
    if (stems) clip.append(svg('path',{class:'track-stems',d:stems,stroke:cyan,'stroke-width':1,opacity:0.45}));
    const marks = svg('g',{stroke:ink,'stroke-width':1.4});
    let path = '', loop = '', distance = 0, lastMark;
    for (let i=1; i<points.length; i++) {
      const a = points[i-1], b = points[i];
      if (!connected(a,b,w)) continue;
      const dx = b.x-a.x, dy = b.y-a.y;
      const length = Math.hypot(dx,dy);
      if (!length) continue;
      const line = segment(a,b);
      const highlighted = turn && a.time >= turn.start && b.time <= turn.end;
      path += line;
      if (highlighted) loop += line;
      distance += length;
      const x = a.x+dx/2, y = a.y+dy/2;
      if (distance >= 60 && x >= 0 && x <= w && y >= top && y <= bottom) {
        const transform = 'translate(' + x + ' ' + y + ') rotate(' + Math.atan2(dy,dx)*180/Math.PI + ')';
        marks.append(svg('path',{class:'track-arrow',d:'M-5 -5L6 0L-5 5L-2 0Z',fill:'#fff',transform}));
        distance = 0;
      }
      if (i === points.length-1 || b.x < 0 || b.x > w || b.y < top || b.y > bottom) continue;
      if (lastMark && Math.hypot(b.x-lastMark.x,b.y-lastMark.y) < 10) continue;
      marks.append(svg('circle',{class:'track-fix',cx:b.x,cy:b.y,r:2.6,fill:highlighted ? gold : cyan}));
      lastMark = b;
    }
    if (path) clip.append(svg('path',{d:path,stroke:ink,'stroke-width':6,opacity:0.85}),
      svg('path',{class:'track-line',d:path,stroke:cyan,'stroke-width':2.6}));
    if (loop) clip.append(svg('path',{class:'track-loitering',d:loop,stroke:gold,'stroke-width':3.3}));
    const start = points[0];
    if (start) marks.append(svg('circle',{class:'track-start',cx:start.x,cy:start.y,r:4.5,
      fill:ink,stroke:'#fff','stroke-width':2}));
    clip.append(marks);
    if (h > 64) ruler(clip,project,row,bottom);
    overlay.append(clip);
  };
}
