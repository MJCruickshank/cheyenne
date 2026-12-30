import {$,clamp,wrapLon} from './util.js';

export function worldArea(host,regions,refresh) {
  const drawButton = $('#area-draw'), useView = $('#area-view');
  const fitButton = $('#area-fit'), clearButton = $('#area-clear');
  const surface = $('#area-surface'), box = $('#area-box');
  const message = $('#area-message'), edge = $('#area-line path');
  let view, bounds, first, pointer, summary = '';

  function contains([x,y]) {
    if (!bounds) return true;
    const [w,s,e,n] = bounds;
    return y >= s && y <= n && (x < w ? x+360 : x) <= e;
  }

  function filter(rows) {
    if (!bounds) return rows;
    const [w,s,e,n] = bounds;
    const selected = rows.filter(row => contains(row.geometry.coordinates));
    const overlap = [];
    let unknown = false;
    for (const region of regions) {
      const b = region.bounds;
      if (region.failed || !Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)) {
        unknown = true;
        continue;
      }
      const [west,south,east,north] = b;
      if (s <= north && n >= south && [-360,0,360].some(dx =>
        e >= west+dx && w <= east+dx+(west > east ? 360 : 0))) overlap.push(region.code);
    }
    const coverage = overlap.length ? 'Published areas: ' + overlap.join(', ') :
      unknown ? 'Coverage unknown' : 'Outside published coverage';
    summary = (selected.length ? 'Map points: ' + selected.length : 'No reports') + ' / ' + coverage;
    if (surface.hidden) message.textContent = summary;
    return selected;
  }

  function center() {
    if (!bounds) return;
    const [w,s,e,n] = bounds;
    return [wrapLon((w+e)/2),(s+n)/2];
  }

  function fit() {
    const [,s,e,n] = bounds;
    const frame = !view.bounds && e > 180 ? [-180,s,180,n] : bounds;
    const pad = Math.min(20,host.clientHeight/8);
    view.fit({bounds:frame,center:[(frame[0]+frame[2])/2,(s+n)/2],
      padding:{left:pad,right:pad,top:pad*3,bottom:pad*2}});
  }

  function draw(next) {
    if (view !== next) {
      view = next;
      $('#area-tools').hidden = false;
      if (bounds) fit();
    }
    if (!bounds) return;
    const [w,s,e,n] = bounds;
    const corners = [[w,s],[w,n],[e,n],[e,s],[w,s]];
    let path = '', last;
    for (let i=1;i<corners.length;i++) {
      const [x,y] = corners[i-1], [xx,yy] = corners[i];
      for (let k=0;k<=24;k++) {
        const lon = x+(xx-x)*k/24;
        const p = view.project([lon > 180 ? lon-360 : lon,y+(yy-y)*k/24]);
        if (!p.every(Number.isFinite) || (p[0] === -1 && p[1] === -1)) {
          last = null;
          continue;
        }
        path += (last && Math.abs(p[0]-last[0]) < host.clientWidth/2 ? 'L' : 'M') + p.join(' ');
        last = p;
      }
    }
    edge.setAttribute('d',path);
  }

  function select(on) {
    first = pointer = null;
    surface.hidden = !on;
    box.hidden = true;
    drawButton.setAttribute('aria-pressed',String(on));
    drawButton.textContent = on ? 'Cancel' : bounds ? 'New area' : 'Draw area';
    useView.hidden = !!bounds && !on;
    fitButton.hidden = clearButton.hidden = !bounds || on;
    message.hidden = !bounds && !on;
    message.textContent = on ? 'Drag a box or tap two opposite corners.' : summary;
  }

  function clear() {
    bounds = null;
    edge.removeAttribute('d');
    select(false);
  }

  function choose(a,b,whole = false) {
    if (a && b && a.every(Number.isFinite) && b.every(Number.isFinite)) {
      let w = Math.min(a[0],b[0]), e = Math.max(a[0],b[0]);
      if (!whole && view.bounds && e-w > 180 && e-w < 360) [w,e] = [e,w+360];
      const west = wrapLon(w), s = Math.min(a[1],b[1]), n = Math.max(a[1],b[1]);
      if (e > w && n > s && s >= -90 && n <= 90) {
        bounds = [west,s,west+Math.min(360,e-w),n];
        select(false);
        refresh();
        if (!whole) fit();
        return;
      }
    }
    select(true);
    message.textContent = 'Select two corners on the map. Give the box a width and a height.';
  }

  drawButton.onclick = () => select(surface.hidden);
  useView.onclick = () => {
    const [a,b] = view.bounds ? view.bounds() :
      [view.unproject([0,host.clientHeight]),view.unproject([host.clientWidth,0])];
    choose(a,[b[0] < a[0] ? b[0]+360 : b[0],b[1]],true);
  };
  fitButton.onclick = fit;
  clearButton.onclick = () => {clear();refresh();};
  function pixel(e) {
    const rect = host.getBoundingClientRect();
    return [clamp(e.clientX-rect.left,0,rect.width),clamp(e.clientY-rect.top,0,rect.height)];
  }
  surface.addEventListener('touchstart', e => e.preventDefault(), {passive:false});
  surface.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0) return;
    surface.setPointerCapture(e.pointerId);
    pointer = e.pointerId;
    first ||= pixel(e);
    surface.onpointermove(e);
  };
  surface.onpointermove = e => {
    if (e.pointerId !== pointer) return;
    const [x,y] = first, [a,b] = pixel(e);
    box.hidden = false;
    Object.assign(box.style,{left:Math.min(x,a)+'px',top:Math.min(y,b)+'px',
      width:Math.max(5,Math.abs(x-a))+'px',height:Math.max(5,Math.abs(y-b))+'px'});
  };
  surface.onpointerup = e => {
    if (e.pointerId !== pointer) return;
    pointer = null;
    const last = pixel(e);
    if (Math.abs(last[0]-first[0]) < 6 || Math.abs(last[1]-first[1]) < 6) {
      message.textContent = 'Tap the opposite corner.';
      return;
    }
    choose(view.unproject(first),view.unproject(last));
  };
  surface.onpointercancel = () => select(true);
  document.addEventListener('keydown',e => {
    if (e.key === 'Escape' && !surface.hidden) select(false);
  });
  return {center,clear,contains,draw,filter};
}
