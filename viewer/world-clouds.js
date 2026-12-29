import {$,h} from './util.js';
import {map} from './globe.js';

export function worldClouds(host,getView,read) {
  const id = 'earth-clouds';
  const button = h('button',{id:'world-clouds',type:'button',hidden:true,'aria-pressed':'true'},'Infrared');
  const label = h('span',{id:'cloud-source'});
  const notice = h('div',{id:'cloud-notice'},button,label);
  $('#regions').after(notice);
  let frame = 0, selected = true, current = 0, surface;
  function show() {
    const age = Date.now()/1000 - frame;
    const valid = frame > 0 && age >= 0 && age < 10800;
    const active = selected && valid && Boolean(host.dataset.earth);
    const stamp = valid ? new Date(frame*1000).toISOString().slice(11,16) + ' UTC' : '';
    button.hidden = !valid;
    button.setAttribute('aria-pressed',String(selected));
    button.disabled = !host.dataset.earth;
    label.textContent = valid ? 'GOES and Himawari / ' + stamp + ' / Partial coverage' : 'No recent infrared image';
    const credit = $('#world-credit');
    if (credit) credit.textContent = 'NASA GIBS / Blue Marble' + (active ? ' / IR ' + stamp : '');
    const svg = $('#flat');
    if (svg) {
      const base = $('#earth-image');
      if (!base) return;
      let image = $('#cloud-image');
      if (active && !image) {
        image = base.cloneNode(false);
        image.id = 'cloud-image';
        image.style.opacity = '0.43';
        image.onerror = () => { frame = 0; show(); };
        base.after(image);
      }
      if (image) {
        image.style.visibility = active ? 'visible' : 'hidden';
        if (active && image.dataset.frame !== String(frame)) {
          image.dataset.frame = String(frame);
          image.setAttribute('href','./world-assets/clouds-flat.png?t='+frame);
        }
      }
    } else if (getView()?.camera && map) {
      if (surface !== map) {
        surface = map;
        map.on('error',event => {
          if (event.sourceId === id) { frame = 0; show(); }
        });
      }
      if (active && (!map.getSource(id) || current !== frame)) {
        const tiles = [new URL('./world-assets/clouds.png?t='+frame,location.href).href];
        if (map.getSource(id)) map.getSource(id).setTiles(tiles);
        else {
          map.addSource(id,{type:'raster',tiles,tileSize:256,maxzoom:0});
          map.addLayer({id,type:'raster',source:id,paint:{'raster-opacity':0.43,'raster-fade-duration':0}},'coast-glow');
        }
        current = frame;
      }
      if (map.getLayer(id)) map.setLayoutProperty(id,'visibility',active ? 'visible' : 'none');
    }
  }
  async function check() {
    if (document.hidden) return;
    try {
      const value = await read('./world-assets/clouds.txt');
      if (Number.isSafeInteger(value)) frame = value;
    } catch {}
    show();
  }
  button.onclick = () => { selected = !selected; show(); };
  new MutationObserver(show).observe(host,{attributes:true,attributeFilter:['data-earth']});
  document.addEventListener('visibilitychange',check);
  setInterval(check,120000);
  check();
}
