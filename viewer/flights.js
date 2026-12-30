const $ = id => document.getElementById(id);
const stamp = t => new Date(t * 1000).toISOString().slice(0,19).replace('T',' ');
const params = new URLSearchParams(location.search);
const now = Math.floor(Date.now()/1000);
$('start').value = stamp(now - 6*86400).slice(0,10);
$('end').value = stamp(now).slice(0,10);
$('q').value = (params.get('q') || '').slice(0,32);
if (['flight','tail','hex'].includes(params.get('kind'))) $('kind').value = params.get('kind');
let next, filter, change, busy = false;

function count(n,unit) {
  return n + ' ' + unit + (n === 1 ? '' : 's');
}

function node(tag,text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

function control(title,fn) {
  const item = node('button',title);
  item.onclick = () => run(fn);
  return item;
}

async function run(fn) {
  if (busy) return;
  busy = true;
  $('status').textContent = 'Please wait...';
  try {
    $('status').textContent = await fn() || '';
  } catch (error) {
    $('status').textContent = error.message;
  } finally {
    busy = false;
  }
}

async function request(args,body) {
  const options = {mode:'same-origin',cache:'no-store',redirect:'error'};
  if (body) Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const response = await fetch(body ? 'change.json' : 'data.json?' + new URLSearchParams(args),options);
  if (response.status === 401 || response.status === 403) window.dispatchEvent(new Event('access-denied'));
  if (response.status === 401) {
    throw Error('Sign in again.');
  }
  if (response.status === 403) throw Error('Check the writer account.');
  if (response.status === 503) throw Error('The flight log is unavailable. Try again later.');
  if (!response.ok) throw Error(args.op === 'case' ?
    'Use one registration or ICAO address with up to 1000 matching reports. Check for conflicting registrations.' :
    'Check the identifier, dates, and watch action.');
  return response;
}

function save(blob,name) {
  const a = node('a','');
  a.href = URL.createObjectURL(blob);
  a.download = name + '.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href),60000);
}

function interval() {
  const start = $('start').valueAsNumber/1000, end = $('end').valueAsNumber/1000 + 86399;
  if (!(start <= end)) throw Error('Check the UTC dates.');
  return {q:$('q').value.trim(),start,end};
}

async function reports(before) {
  const query = before ? {...filter,before} : {op:'search',...interval(),flags:$('flags').checked ? 1 : 0};
  const page = await (await request(query)).json();
  filter = query;
  next = page.next;
  $('more').hidden = !next;
  $('reports').replaceChildren();
  for (const r of page.records) {
    const item = node('details','');
    item.append(node('summary',[stamp(r.time),r.registration,r.flight,r.identity].filter(Boolean).join(' / ')));
    if (r.anomalies.length) item.append(node('strong',r.anomalies.join(' / ')));
    item.append(node('p',[r.classification,r.model,r.operator,r.regions.join(', ')].filter(Boolean).join(' / ')));
    for (const s of [r,...r.source_reports]) {
      const height = Number.isFinite(s.altitude_ft) ? s.altitude_ft + ' ft' : '';
      item.append(node('p',[s.source,stamp(s.time),s.lat,s.lon,height].filter(x => x !== '').join(' / ')));
    }
    $('reports').append(item);
  }
  if (!page.records.length) $('reports').append(node('p','No reports match the search.'));
  return count(page.records.length,'report') + ' on this page.' + (page.capped ? ' The archive reached its size limit.' : '');
}

function chart(data) {
  const box = $('analysis');
  const a = data.analysis;
  box.replaceChildren(node('strong',data.watch.value + ' / ' + a.status),node('p',a.reason));
  if (!a.actual.length || !a.reference.length) return;
  const mid = a.actual[0][1], ratio = Math.cos(a.actual[0][2]*Math.PI/180);
  const tracks = [a.reference,a.actual].map(line => line.map(([,x,y]) => [((x-mid+540)%360-180)*ratio,-y]));
  const xs = tracks.flat().map(p => p[0]), ys = tracks.flat().map(p => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  const scale = Math.min(380/Math.max(.001,Math.max(...xs)-x),170/Math.max(.001,Math.max(...ys)-y));
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 400 190');
  svg.setAttribute('aria-hidden','true');
  for (const track of tracks) {
    const line = document.createElementNS(svg.namespaceURI,'polyline');
    line.setAttribute('points',track.map(([u,v]) => [10+(u-x)*scale,10+(v-y)*scale].join(',')).join(' '));
    svg.append(line);
  }
  box.append(node('p',a.offset_nm + ' NM offset / ' + a.reference_days + ' prior days / ' + stamp(a.end)),
    svg,node('p','Solid line = recent track. Dashed line = earlier track. The cause is unknown.'));
}

function edit(action,request) {
  change = request;
  $('action').textContent = action;
  $('change').showModal();
}

async function evidence(id) {
  let after = 0, through;
  const chunks = [];
  do {
    const args = {op:'evidence',id,after};
    if (through !== undefined) args.through = through;
    const raw = await (await request(args)).text();
    const page = JSON.parse(raw);
    through = page.through;
    chunks.push(raw);
    after = page.next;
    if (after && chunks.length >= 32) throw Error('Use the command line to export this large watch.');
  } while (after);
  save(new Blob(['[',chunks.join(','),']'],{type:'application/json'}),'watch-' + id);
  return 'The file contains all pages through record ' + through + '.';
}

async function watches() {
  const page = await (await request({op:'list'})).json();
  $('watches').replaceChildren();
  if (!page.watches.length) $('watches').append(node('p','No saved watches.'));
  for (const w of page.watches) {
    const item = node('article','');
    const action = w.active ? 'Pause' : 'Resume';
    const title = w.value + ' / ' + w.kind + ' / ' + (w.active ? 'Active' : 'Paused');
    const controls = node('div','');
    controls.className = 'row';
    controls.append(control('Show route',async () => {
      chart(await (await request({op:'detail',id:w.id})).json());
      $('analysis').scrollIntoView({block:'center'});
    }),control(action,() => edit(action + ' ' + w.value,{action:action.toLowerCase(),id:w.id})),
    control('Save evidence',() => evidence(w.id)));
    item.append(node('strong',title),node('p',count(w.positions,'position') + ' / ' + w.flagged + ' flagged / ' +
      count(w.saved_deviations,'deviation')),node('p',w.assessed_at ? stamp(w.assessed_at) + ' / ' + w.reason :
      'No assessment yet. The next archive update checks active watches.'),controls);
    $('watches').append(item);
  }
}

function target() {
  const q = $('q').value.trim();
  if (!q) throw Error('Enter an aircraft or flight identifier.');
  return {kind:$('kind').value,q};
}

$('search').onsubmit = e => { e.preventDefault(); run(() => reports()); };
$('more').onclick = () => run(() => reports(next));
$('case').onclick = () => run(async () => {
  if ($('flags').checked) throw Error('Clear Anomalies only to export the complete interval.');
  const result = await request({op:'case',...interval()});
  save(await result.blob(),'flight-case');
  return 'Saved the full reports as JSON.';
});
$('preview').onclick = () => run(async () => chart(await (await request({op:'preview',...target()})).json()));
$('add').onclick = () => run(() => {
  const {kind,q} = target();
  edit('Watch ' + kind + ' ' + q,{action:'add',kind,value:q});
});
$('cancel').onclick = () => $('change').close();
$('change').onclose = () => $('writer').reset();
$('writer').onsubmit = e => {
  e.preventDefault();
  const body = {...change,user:$('user').value,password:$('password').value};
  $('change').close();
  run(async () => {
    await request({},body);
    await watches();
    return 'The watchlist changed.';
  });
};
run(async () => { await watches(); return reports(); });
setInterval(() => {
  if (!document.hidden && !$('change').open && !busy) {
    const status = $('status').textContent;
    run(async () => { await watches(); return status; });
  }
},60000);

window.addEventListener('access-denied',() => {
  for (const id of ['reports','watches','analysis']) $(id).replaceChildren();
});
