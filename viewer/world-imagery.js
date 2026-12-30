import {$,h} from './util.js';
import {map} from './globe.js';

export function worldImagery(host,getView) {
  const button = h('button',{id:'world-satellite',type:'button',class:'on','aria-pressed':'true'},'Satellite');
  const credit = h('span',{id:'world-credit'},'NASA GIBS / Blue Marble');
  const attribution = $('#attribution');
  const tiles = new URL('./world-assets/',location.href).href + 'earth-1-{x}-{y}.jpg';
  const layer = 'world-earth';
  let enabled = true, surface, image, globeMap;
  $('#controls').prepend(button);

  function showCredit() {
    if (host.dataset.earth && !credit.isConnected) attribution.prepend(credit);
    if (!host.dataset.earth && credit.isConnected) credit.remove();
  }
  new MutationObserver(showCredit).observe(attribution,{childList:true});

  function update() {
    button.setAttribute('aria-pressed',String(enabled));
    button.classList.toggle('on',enabled);
    delete host.dataset.earth;
    if (image) {
      if (enabled && image.dataset.loaded) host.dataset.earth = 'flat';
    } else if (globeMap) {
      if (enabled && !globeMap.getSource(layer)) {
        globeMap.addSource(layer,{type:'raster',tiles:[tiles],tileSize:256,minzoom:1,maxzoom:1});
        globeMap.addLayer({id:layer,type:'raster',source:layer,paint:{
          'raster-opacity':0.88,'raster-brightness-max':0.91,'raster-fade-duration':0
        }},'coast-glow');
      }
      if (globeMap.getLayer(layer)) {
        globeMap.setLayoutProperty(layer,'visibility',enabled ? 'visible' : 'none');
        if (enabled) host.dataset.earth = 'globe';
      }
    }
    showCredit();
  }

  function failed() {
    enabled = false;
    button.title = 'Satellite image unavailable. Select to retry.';
    update();
    if (globeMap?.getLayer(layer)) globeMap.removeLayer(layer);
    if (globeMap?.getSource(layer)) globeMap.removeSource(layer);
  }

  function connect() {
    const svg = $('#flat');
    if (svg && host.dataset.loadingGlobe) return;
    const next = svg || (getView()?.camera && map);
    if (!next || next === surface) return;
    surface = next;
    image = globeMap = null;
    if (svg) {
      const coast = svg.querySelector('.land');
      const group = document.createElementNS(svg.namespaceURI,'g');
      group.setAttribute('transform',coast.getAttribute('transform') || '');
      image = document.createElementNS(svg.namespaceURI,'image');
      const attrs = {id:'earth-image',x:-180,y:-90,width:360,height:180,
        transform:'scale(1 -1)',preserveAspectRatio:'none','pointer-events':'none'};
      for (const [name,value] of Object.entries(attrs)) image.setAttribute(name,value);
      image.onload = event => {
        if (event.target !== image) return;
        image.dataset.loaded = 'true';
        update();
      };
      image.onerror = event => {
        if (event.target === image) failed();
      };
      group.append(image);
      coast.before(group);
      image.setAttribute('href','./world-assets/earth.jpg');
    } else {
      globeMap = next;
      globeMap.on('error',event => {
        if (next === globeMap && enabled && event.sourceId === layer) failed();
      });
    }
    update();
  }

  function select(on) {
    enabled = on;
    button.removeAttribute('title');
    if (enabled && image && !image.dataset.loaded) image.setAttribute('href','./world-assets/earth.jpg');
    update();
  }
  button.onclick = () => select(!enabled);
  $('#reset').addEventListener('click',() => select(true));
  new MutationObserver(connect).observe(host,{childList:true,attributes:true,attributeFilter:['data-loading-globe']});
  connect();
}
