const radians = Math.PI / 180;

export function projector(map) {
  function project(xy,altitudeFt = 0) {
    try {
      const p = globalThis.maplibregl?.LngLat?.convert?.(xy) || xy;
      const tr = map.transform;
      if (tr?.isLocationOccluded?.(p)) return [-1,-1];
      const tilted = project.tilted();
      if (tilted && tr?.lngLatToCameraDepth) {
        if (!Number.isFinite(depth) || Math.abs(depth) > 1) return [-1,-1];
      }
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
