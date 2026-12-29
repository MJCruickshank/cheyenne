import {anomalyText,circling,currentFeeds,flightData,icon,lastText,staleText,turnText,unclassified} from './traffic.js';
import {tr} from './i18n.js';
import {distance,el as element,button as action} from './nearby.js';

const term = key => tr(key,document.documentElement.lang);

export function trackFrame(host,row,loop) {
  const fixes = loop && circling(row) ? row.track.filter(p => p[0] >= row.circling.start) : row.track;
  const xs = fixes.map(p => p[1]), ys = fixes.map(p => p[2]);
  const w = Math.min(...xs), e = Math.max(...xs), s = Math.min(...ys), n = Math.max(...ys);
  const x = (w+e)/2, y = (n+s)/2;
  const dx = Math.max((e-w)*0.58,0.001), dy = Math.max((n-s)*0.58,0.001);
  const top = 60;
  const bottom = host.clientHeight - document.getElementById('track-card').offsetTop + 16;
  const side = Math.min(54,host.clientWidth/7);
  const inset = Math.min(32,Math.max(0,(host.clientHeight-top-bottom)/5));
  return {bounds:[x-dx,y-dy,x+dx,y+dy],center:[x,y],top,bottom,
    padding:{left:side,right:side,top:top+inset,bottom:bottom+inset}};
}

export function flatFrame(host,frame,ratio,scale) {
  const [w,s,e,n] = frame.bounds;
  const p = frame.padding;
  const width = Math.max(1,host.clientWidth-p.left-p.right);
  const height = Math.max(1,host.clientHeight-p.top-p.bottom);
  const pixels = Math.min(width/((e-w)*ratio),height/(n-s));
  const zoom = Math.max(1,Math.min(131072,pixels/scale));
  const center = [frame.center[0],frame.center[1] + (p.top-p.bottom)/(2*scale*zoom)];
  return {center,zoom};
}

export function inspector(host,actions) {
  let selected, loop, lastFocus;
  const controls = element('div','track-controls');
  const card = element('section','track-card');
  card.id = 'track-card';
  const back = action('track-back','',close);
  back.id = 'track-back';
  const fit = action('track-fit','',() => actions.map(selected,loop,true));
  controls.append(back,fit);
  controls.hidden = card.hidden = true;
  host.append(controls,card);
  function close() {
    if (!selected) return;
    selected = null;
    document.body.classList.remove('inspecting');
    controls.hidden = card.hidden = true;
    card.replaceChildren();
    actions.end();
    if (lastFocus?.isConnected) lastFocus.focus({preventScroll:true});
  }
  function paint() {
    const row = selected;
    const turn = circling(row);
    const start = row.track[0];
    const clock = time => new Date(time*1000).toISOString().slice(11,19);
    const label = row.vessel_name || row.flight || (row.registration !== 'unknown' && row.registration) || row.identity || row.title;
    back.textContent = '\u2039 ' + term('back');
    fit.textContent = term('fitTrack');
    const heading = element('div','track-header');
    heading.append(icon(row),element('strong','',label),element('span','',flightData(row)));
    const legend = element('div','track-history');
    const [lon,lat] = row.geometry.coordinates;
    const span = Math.ceil(1000 * Math.max(...row.track.map(p => distance(row.geometry.coordinates,p.slice(1)))));
    const position = Math.abs(lat).toFixed(4) + (lat < 0 ? ' S' : ' N') + ' / ' +
      Math.abs(lon).toFixed(4) + (lon < 0 ? ' W' : ' E');
    legend.append(element('span','track-range',clock(start[0]) + ' - ' + clock(row.time) + ' UTC'),
      element('span','',row.track.length + ' ' + term('positions')));
    const text = element('div','track-summary');
    text.append(heading);
    if (row.stale) text.append(element('p','track-stale',staleText(row)));
    text.append(element('div','track-position',position),legend);
    if (span < 60) text.append(element('p','track-static',
      span ? term('nearPosition').replace('{m}',span) : term('noMovement')));
    if (turn) text.append(element('p','track-turn',turnText(row)));
    if (row.last_seen) text.append(element('p','track-last',lastText(row)));
    if (row.missing_feed) text.append(element('p','track-difference',anomalyText(row)));
    if (unclassified(row)) text.append(element('p','track-unknown','? ' + term('unclassified')));
    const buttons = element('div','track-actions');
    if (turn) {
      const toggle = action('track-loop',loop ? term('allTrack') : term('focusLoop'),() => {
        loop = !loop;
        paint();
        actions.map(row,loop,true);
      });
      toggle.setAttribute('aria-pressed',String(loop));
      buttons.append(toggle);
    }
    buttons.append(action('track-details',term('details'),() => actions.details(row)));
    if (actions.nearby) buttons.append(action('track-nearby',term('nearArea'),() => actions.nearby(row)));
    card.replaceChildren(text,buttons);
    card.setAttribute('aria-label',[term('recentTrack'),label,currentFeeds(row) || row.provider?.name || row.source,
      staleText(row)].filter(Boolean).join(' / '));
  }
  function start(row) {
    if (!selected) {
      lastFocus = document.activeElement;
      document.body.classList.add('inspecting');
      controls.hidden = card.hidden = false;
      actions.start();
    }
    selected = row;
    loop = !!circling(row);
    paint();
    actions.map(row,loop,true);
    back.focus({preventScroll:true});
  }
  function sync(events) {
    if (!selected) return;
    const next = events.find(r => r.category === selected.category && r.identity === selected.identity);
    if (!next?.track?.length) return close();
    const refit = loop && !circling(next);
    if (refit) loop = false;
    selected = next;
    paint();
    actions.map(next,loop,refit);
  }
  return {start,close,sync,get current() {return selected;}};
}
