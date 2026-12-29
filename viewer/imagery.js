const url = new URL('satellite.jpg',import.meta.url);

function toggle(meta,install) {
  if (!meta) return () => {};
  let enabled = false, loading = false, show;
  const note = document.createElement('span');
  note.className = 'satellite-credit';
  note.style.cssText = 'position:absolute;left:8px;z-index:1;pointer-events:none;background:#071929d9;color:#fff;border-radius:4px;padding:2px 5px;font:10px system-ui';
  const map = document.getElementById('map');
  const facts = document.getElementById('facts');
  function place() {
    const rect = map.getBoundingClientRect();
    const edge = facts.getBoundingClientRect();
    note.style.top = (edge.right > rect.left ? Math.max(6,edge.bottom-rect.top+5) : 6) + 'px';
  }
  const observer = new ResizeObserver(place);
  return async on => {
    enabled = on;
    if (!on) {
      observer.disconnect();
      note.remove();
      show?.(false);
      return;
    }
    note.textContent = meta.source + ' / ' + meta.date + ' UTC';
    map.append(note);
    place();
    observer.observe(map);
    observer.observe(facts);
    if (show) return show(true);
    if (loading) return;
    loading = true;
    try {
      const response = await fetch(url,{mode:'same-origin',redirect:'error'});
      if (!response.ok) throw new Error();
      const blob = await response.blob();
      if (blob.type !== 'image/jpeg' || blob.size > 8388608) throw new Error();
      const image = new Image();
      const src = URL.createObjectURL(blob);
      try {
        image.src = src;
        await image.decode();
        if (image.naturalWidth !== meta.width || image.naturalHeight !== meta.height) throw new Error();
        if (enabled) show = install(image,src);
      } finally {
        if (!show) URL.revokeObjectURL(src);
      }
    } catch {
      note.textContent = 'NASA GIBS / Image unavailable';
    } finally {
      loading = false;
    }
  };
}

function mercatorImage(image,south,north) {
  const canvas = document.createElement('canvas');
  const w = canvas.width = image.naturalWidth;
  const h = canvas.height = image.naturalHeight;
  const ctx = canvas.getContext('2d');
  const mercator = lat => Math.asinh(Math.tan(lat*Math.PI/180));
  const top = mercator(north), step = (mercator(south)-top)/h;
  let start = 0;
  for (let y=0;y<h;y++) {
    const latitude = Math.atan(Math.sinh(top+(y+1)*step))*180/Math.PI;
    const end = h*(north-latitude)/(north-south);
    ctx.drawImage(image,0,start,w,end-start,0,y,w,1);
    start = end;
  }
  return canvas;
}

export function glImagery(map,meta) {
  let loaded = false, enabled = false;
  const set = toggle(meta,(image,src) => {
    URL.revokeObjectURL(src);
    const [west,south,east,north] = meta.bbox;
    const canvas = mercatorImage(image,south,north);
    const coordinates = [[west,north],[east,north],[east,south],[west,south]];
    map.addSource('satellite',{type:'canvas',canvas,coordinates,animate:false});
    map.addLayer({id:'satellite',source:'satellite',type:'raster',paint:{'raster-opacity':0.79}},'coast');
    return on => map.setLayoutProperty('satellite','visibility',on ? 'visible' : 'none');
  });
  map.once('load',() => {
    loaded = true;
    if (enabled) set(true);
  });
  return on => {
    enabled = on;
    if (loaded) set(on);
  };
}

export function flatImagery(shore,meta) {
  return toggle(meta,(image,src) => {
    const [west,south,east,north] = meta.bbox;
    const tile = document.createElementNS('http://www.w3.org/2000/svg','image');
    const attrs = {x:west,y:-north,width:east-west,height:north-south,transform:'scale(1 -1)',
      preserveAspectRatio:'none',opacity:0.79,'pointer-events':'none',href:src};
    for (const [k,v] of Object.entries(attrs)) tile.setAttribute(k,v);
    shore.insertBefore(tile,shore.querySelector('[data-geography]'));
    return on => tile.setAttribute('display',on ? 'inline' : 'none');
  });
}
