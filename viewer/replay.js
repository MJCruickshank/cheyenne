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
    if (snapshot.baselines?.length) {
      box.append(node('h3','Regional activity'),node('p','Last complete hour and up to eight weeks at the same local time and weekday.'));
      for (const row of snapshot.baselines) {
        const status = {limited:'Insufficient history',gap:'Coverage gap',high:'Above range',low:'Below range',typical:'Typical'};
        const label = row.category === 'aviation' ? 'Aircraft' : 'Ships';
        box.append(node('p',[label,stamp(row.time),row.count,status[row.status]].join(' / ')));
        if (row.status !== 'gap') {
          const values = [row.samples + ' comparable hours'];
          if (row.range) values.push('Range ' + row.range.join(' to '),'Median ' + row.median,'MAD ' + row.mad);
          box.append(node('p',values.join(' / '),'mini'));
        }
      }
    }
    return box;
  }
  return {draw,controls,details,reset() {on = false;draw(null);}};
}

export function replayControls({node,button,read,show,failed}) {
  const panel = node('section');
  panel.id = 'replay';
  panel.hidden = true;
  panel.setAttribute('aria-label','Replay');
  const label = node('output');
  label.setAttribute('aria-live','polite');
  const slider = node('input');
  slider.type = 'range';
  slider.min = '0';
  slider.setAttribute('aria-label','Sample time in UTC');
  const previous = button('Prev',() => step(-1));
  const next = button('Next',() => step(1));
  const play = button('Play',toggle);
  const live = button('Live',() => {reset();show(null);});
  live.id = 'replay-live';
  panel.append(label,slider,previous,play,next,live);
  document.querySelector('main').before(panel);
  let rows = [], index = -1, timer, playing = false, sequence = 0;
  function pause() {
    clearTimeout(timer);
    playing = false;
    play.textContent = 'Play';
  }
  function toggle() {
    if (playing) return pause();
    playing = true;
    play.textContent = 'Pause';
    jump(index + 1 >= rows.length ? 0 : index + 1);
  }
  function step(delta) {
    pause();
    jump(index + delta);
  }
  function stamp(row) {
    return new Date(row.time * 1000).toISOString().slice(0,16).replace('T',' ') + ' UTC';
  }
  async function jump(i) {
    if (!rows[i]) return;
    index = i;
    const row = rows[i], ticket = ++sequence;
    slider.value = String(i);
    previous.disabled = i === 0;
    next.disabled = i === rows.length - 1;
    label.textContent = 'Load ' + stamp(row);
    try {
      const data = await read(row.snapshot);
      if (ticket !== sequence) return;
      if (data.version !== 1 || data.received !== row.time || !Array.isArray(data.events) ||
          !Array.isArray(data.sources)) throw new Error();
      show(row,data);
      const gap = i && Math.floor(row.time/3600) > Math.floor(rows[i-1].time/3600)+1;
      label.textContent = (gap ? 'Gap / ' : 'Replay / ') + stamp(row);
      if (playing && !next.disabled) timer = setTimeout(() => jump(i+1),1800);
      else pause();
    } catch (error) {
      if (failed(error) || ticket !== sequence) return;
      pause();
      label.textContent = 'No sample / ' + stamp(row);
    }
  }
  slider.onchange = () => {pause();jump(Number(slider.value));};
  slider.oninput = pause;
  document.addEventListener('visibilitychange',() => {if (document.hidden) pause();});
  function reset() {
    pause();
    ++sequence;
    panel.hidden = true;
    rows = [];
    index = -1;
  }
  function controls(parent,history) {
    if (!Array.isArray(history) || !history.length) return;
    const open = button('Replay',() => {
      if (!panel.hidden) return slider.focus();
      rows = history.slice(-73).filter(item => Number.isSafeInteger(item?.time) && item.time > 0 &&
        item.time <= 253402300799 && /^data\/snapshots\/[a-f0-9]{16}\.json$/.test(item.snapshot));
      if (!rows.length) return;
      panel.hidden = false;
      slider.max = String(rows.length-1);
      jump(rows.length-1);
      slider.focus();
    });
    open.id = 'open-replay';
    parent.append(open);
  }
  return {controls,reset};
}
