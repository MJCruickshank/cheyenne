const radians = Math.PI / 180;
const metres = 0.3048;

export function projector(map) {
  let height;
  const elevation = {getElevationForLngLat:() => height,getElevationForLngLatZoom:() => height};
  function project(xy,altitudeFt = 0) {
    if (!xy || !Number.isFinite(xy[0]) || !Number.isFinite(xy[1]) ||
        (altitudeFt != null && !Number.isFinite(altitudeFt))) return [-1,-1];
    try {
      const p = globalThis.maplibregl?.LngLat?.convert?.(xy) || xy;
      const tr = map.transform;
      if (tr?.isLocationOccluded?.(p)) return [-1,-1];
      const tilted = project.tilted();
      height = tilted && altitudeFt ? altitudeFt * metres : 0;
      if (tilted && tr?.lngLatToCameraDepth) {
        const depth = tr.lngLatToCameraDepth(p,height);
        if (!Number.isFinite(depth) || Math.abs(depth) > 1) return [-1,-1];
      }
      const {x,y} = height && tr?.locationToScreenPoint ?
        tr.locationToScreenPoint(p,elevation) : map.project(p);
      if (Number.isFinite(x) && Number.isFinite(y)) return [x,y];
    } catch {}
    return [-1,-1];
  }
  project.tilted = () => map.getPitch() > 0;
  project.heading = (xy,altitudeFt,heading) => {
    if (!Number.isFinite(heading)) return heading;
    const angle = heading * radians;
    const dx = Math.sin(angle) * 0.0001;
    const dy = Math.cos(angle) * Math.cos(xy[1] * radians) * 0.0001;
    const [x,y] = project(xy,altitudeFt);
    const [u,v] = project([xy[0]+dx,xy[1]+dy],altitudeFt);
    const direction = (x === -1 && y === -1) || (u === -1 && v === -1) || (x === u && y === v) ?
      heading - map.getBearing() : Math.atan2(u-x,y-v) / radians;
    return Math.round((direction + 360) * 100) % 36000 / 100;
  };
  return project;
}

export function fitFlight(map,frame,row) {
  const {bounds,padding} = frame;
  const bearing = map.getBearing(), pitch = map.getPitch();
  const options = {padding,bearing,pitch,maxZoom:16,duration:0,retainPadding:false};
  if (!pitch || !row) return map.fitBounds(bounds,options);
  const {clientWidth:w,clientHeight:h} = map.getContainer();
  const space = h - padding.top - padding.bottom;
  if (space <= 0 || w <= padding.left + padding.right) return;
  const [west,south,east,north] = bounds;
  const fixes = [[row.geometry.coordinates,row.altitude_ft]];
  row.track?.forEach(([,lon,lat],i) => {
    if (lon >= west && lon <= east && lat >= south && lat <= north) {
      fixes.push([[lon,lat],row.track_altitudes_ft?.[i]]);
    }
  });
  const peak = Math.max(0,...fixes.map(([,ft]) => Number.isFinite(ft) ? ft : 0));
  const z = maplibregl.MercatorCoordinate.fromLngLat(frame.center,peak*metres).z;
  if (z > 0) options.maxZoom = Math.min(16,Math.log2(space*0.25/(512*z)));
  const camera = map.cameraForBounds(bounds,options);
  if (!Number.isFinite(camera?.zoom)) return;
  const project = projector(map);
  const offset = [(padding.left-padding.right)/2,(padding.top-padding.bottom)/2];
  const min = map.getMinZoom();
  for (let zoom = Math.max(min,camera.zoom);; zoom = Math.max(min,zoom-0.5)) {
    map.easeTo({center:frame.center,bearing,pitch,offset,zoom,duration:0});
    if (zoom === min || fixes.every(([xy,ft]) => {
      const [x,y] = project(xy,ft);
      return x >= padding.left && x <= w-padding.right && y >= padding.top && y <= h-padding.bottom;
    })) break;
  }
}

export function cameraControls(map,host,refit) {
  const panel = document.createElement('div');
  panel.className = 'view-camera';
  const north = document.createElement('button');
  const mode = document.createElement('button');
  mode.id = 'view-3d';
  north.id = 'view-north';
  mode.type = north.type = 'button';
  const dial = document.createElement('span');
  dial.setAttribute('aria-hidden','true');
  const bearing = document.createElement('span');
  north.append(dial,bearing);
  panel.append(north,mode);
  host.append(panel);
  function update() {
    const es = document.documentElement.lang === 'es';
    const tilted = map.getPitch() > 0;
    const value = map.getBearing();
    const label = String((Math.round(value)+360)%360).padStart(3,'0')+'\u00b0';
    north.hidden = !tilted && Math.abs(value) < 0.01;
    dial.style.transform = 'rotate(' + -value + 'deg)';
    bearing.textContent = label;
    north.title = es ? 'Orientar al norte' : 'North up';
    north.setAttribute('aria-label',north.title + ' / ' + label);
    mode.textContent = tilted ? '2D' : '3D';
    mode.setAttribute('aria-pressed',String(tilted));
    mode.title = tilted ? es ? 'Vista vertical' : 'View from above' :
      es ? 'Inclinar el mapa' : 'Tilt the map';
    mode.setAttribute('aria-label',mode.textContent + ' / ' + mode.title);
  }
  function change(options) {
    map.stop();
    map.jumpTo(options);
    refit();
  }
  mode.onclick = () => change({pitch:map.getPitch() > 0 ? 0 : Math.min(52,map.getMaxPitch())});
  north.onclick = () => change({bearing:0});
  map.on('pitch',update);
  map.on('rotate',update);
  update();
  return {
    reserve(top) {
      panel.style.top = Math.round(top) + 'px';
      const left = host.clientWidth-panel.offsetWidth-12;
      return {left,top:top-4,right:host.clientWidth,bottom:top+panel.offsetHeight+4};
    },
    remove() {
      map.off('pitch',update);
      map.off('rotate',update);
      panel.remove();
    }
  };
}
