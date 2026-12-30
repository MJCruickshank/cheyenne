import {savedAreas} from './map-tools.js';

let current, replaying;
const endpoint = () => current && !replaying && document.documentElement.dataset.areas;
const when = t => new Date(t*1000).toISOString().slice(0,19).replace('T',' ');

export function regional(snapshot, {replay=false} = {}) {
  current = snapshot;
  replaying = replay;
  if (!snapshot || replay) document.getElementById('rule-editor')?.remove();
}

function writer(root, node, region) {
  const box = node('section');
  box.id = 'rule-editor';
  const notice = node('p','Read area rules...');
  notice.setAttribute('role','status');
  root.append(box);
  box.append(notice);
  const items = node('div');
  box.append(items);
  async function request(body) {
    if (!endpoint() || current?.region.id !== region) return;
    const url = new URL(endpoint(),location.href);
    const options = {mode:'same-origin',cache:'no-store',redirect:'error'};
    if (body) Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Cheyenne-Watch':'1'},
      body:JSON.stringify({...body,region})});
    else url.searchParams.set('region',region);
    if (body && new TextEncoder().encode(options.body).byteLength > 4096) {
      notice.textContent = 'Use fewer points.';
      return;
    }
    try {
      const response = await fetch(url,options);
      if (!response.ok) {
        if (response.status === 401) items.replaceChildren();
        notice.textContent = response.status === 403 ? 'Check the writer account.' : 'Check the area and writer access.';
        return;
      }
      const result = await response.json();
      if (!box.isConnected || !endpoint() || current?.region.id !== region) return;
      render(result.rules);
      notice.textContent = body ? 'Area rules changed. The next update uses the new rules.' : 'Changes apply to all readers.';
    } catch {
      notice.textContent = 'Cannot load the area rules.';
    }
  }
  function render(rows) {
    items.replaceChildren();
    const areas = savedAreas();
    const form = node('form');
    form.method = 'post';
    form.autocomplete = 'off';
    function field(name, label, type, choices) {
      const holder = node('label',label);
      const input = node(choices ? 'select' : 'input');
      input.id = 'rule-' + name;
      if (choices) {
        for (const [value,title] of choices) input.add(new Option(title,value));
      } else input.type = type;
      input.required = true;
      holder.append(input);
      form.append(holder);
      return input;
    }
    const changes = [...areas.map((a,i) => ['new-'+i,'Save ' + a.label]),...rows.map((r,i) => ['old-'+i,'Remove ' + r.name])];
    for (const rule of rows) items.append(node('p',rule.name + ' / ' + rule.kind + ' / ' + rule.events.join(', ') +
      (rule.events.includes('dwell') ? ' ' + rule.dwell + ' min' : '')));
    if (!areas.length) items.append(node('p','Use Measure and draw to save an area or a line with at least three points.'));
    if (!changes.length) return;
    const choice = field('shape','Area or action',null,changes);
    const name = field('name','Area name','text');
    name.maxLength = 48;
    const kind = field('kind','Craft',null,[['both','Aircraft and ships'],['aviation','Aircraft'],['maritime','Ships'],
      ['anchorage','Ships at an anchorage'],['berth','Ships at a berth']]);
    const dwell = field('minutes','Dwell time in minutes','number');
    Object.assign(dwell,{min:1,max:1440,value:15});
    const options = node('fieldset');
    options.append(node('legend','Alerts'));
    for (const event of ['entry','exit','dwell']) {
      const holder = node('label');
      const check = node('input');
      Object.assign(check,{type:'checkbox',value:event,checked:true});
      holder.append(check,document.createTextNode(event));
      options.append(holder);
    }
    form.append(options);
    const user = field('user','Writer name','text');
    const password = field('password','Writer password','password');
    const save = node('button','Apply');
    save.type = 'submit';
    form.append(save);
    choice.onchange = () => {
      const remove = choice.value.startsWith('old-');
      for (const input of [name,kind,dwell]) input.disabled = input.parentElement.hidden = remove;
      options.hidden = remove;
      save.textContent = remove ? 'Remove area' : 'Save area';
    };
    choice.onchange();
    form.onsubmit = async e => {
      e.preventDefault();
      const [action,index] = choice.value.split('-');
      const change = action === 'old' ? {action:'remove',name:rows[index].name} :
        {action:'save',name:name.value.trim(),kind:kind.value,points:areas[index].points,dwell:Number(dwell.value),
          events:[...options.querySelectorAll(':checked')].map(input => input.value)};
      const value = password.value;
      password.value = '';
      save.disabled = true;
      await request({...change,user:user.value,password:value});
      save.disabled = false;
    };
    items.append(form);
  }
  document.getElementById('panel').addEventListener('close',() => box.remove(),{once:true});
  request();
}

export function analysisMenu({node,popup}) {
  if (!current?.analysis && !endpoint()) return;
  function show() {
    if (!current) return;
    const data = current.analysis || {};
    const root = node('section');
    root.id = 'region-analysis';
    root.append(node('h2','Regional analysis'),node('p',(replaying ? 'Replay / ' : '') + 'Times in UTC'));
    function section(title, count) {
      const group = node('details');
      group.append(node('summary',title + (count == null ? '' : ' / ' + count)));
      root.append(group);
      return group;
    }
    if (data.areas) {
      const box = section('Area alerts',data.alerts.length);
      box.append(node('p',data.areas.join(', ')));
      for (const alert of data.alerts) {
        const part = node('article');
        part.append(node('strong',alert.name + ' / ' + alert.event + ' / ' + alert.identity));
        for (const r of [alert.start,alert.end]) {
          part.append(node('p',[when(r.time),r.source,r.point[1].toFixed(4),r.point[0].toFixed(4)].join(' / ')));
        }
        box.append(part);
      }
    }
    if (data.outages) {
      const box = section('Outage timeline','7 days');
      box.append(node('p','Compare power, Internet, BGP, and night lights. Times alone cannot show a cause. Missing reports leave gaps.'));
      for (const day of data.outages) {
        const part = node('article');
        part.append(node('strong',day.date));
        if (!day.rows.length) part.append(node('p','No reports'));
        for (const {label,samples,count} of day.rows) {
          part.append(node('h4',label + (count > samples.length ? ' / latest 3 of ' + count : '')));
          for (const s of samples) {
            const clock = s.time == null ? '' : when(s.time).slice(11);
            part.append(node('p',[clock,s.source,s.value,s.title].filter(Boolean).join(' / ')));
          }
        }
        box.append(part);
      }
    }
    if (data.news) {
      const {reports,groups,origins,unknown,omitted} = data.news;
      const box = section('News sources',reports);
      box.append(node('p',origins + ' distinct cited sites / ' + unknown + ' reports without a source link.'),
        node('p','This is an estimate of independent sources. Different sites can repeat the same account.'));
      if (omitted) box.append(node('p',omitted + ' additional copies have no source count.'));
      if (origins > groups.length) box.append(node('p','The list shows the 24 most cited sites.'));
      for (const group of groups) {
        const part = node('article');
        part.append(node('strong',group.origin + ' / ' + group.count));
        for (const item of group.items) part.append(node('p',[when(item.time),item.source,item.title].join(' / ')));
        if (group.items.length < group.count) part.append(node('p','The list shows the five latest reports.'));
        box.append(part);
      }
    }
    if (data.calls) {
      const box = section('Port calls',data.calls.length);
      box.append(node('p','AIS reports show time in each area. They cannot confirm that a ship was at anchor or tied to a berth.'));
      for (const row of data.calls) {
        const part = node('article');
        const minutes = Math.floor((row.end.time - row.start.time)/60);
        part.append(node('strong',[row.identity,row.name,row.kind].join(' / ')),
          node('p',row.status + ' / ' + minutes + ' min observed'),
          node('p',(row.entry ? 'Entry' : 'First report') + ' / ' + when(row.start.time) + ' / ' + row.start.source),
          node('p','Last report in area / ' + when(row.end.time) + ' / ' + row.end.source));
        if (row.checked) part.append(node('p',row.status + ' / ' + when(row.checked)));
        box.append(part);
      }
    }
    if (data.revisions) {
      const box = section('Notice revisions',data.revisions.length);
      box.append(node('p','Compare the two source checks. Check the original notice before flight.'));
      function display(field, value) {
        if (value == null || value === '') return 'No value';
        if (field === 'windows') return value.map(pair => pair.map(when).join(' to ')).join(', ');
        if (field === 'starts' || field === 'ends') return when(value);
        return typeof value === 'boolean' ? value ? 'Yes' : 'No' : value;
      }
      for (const row of data.revisions) {
        const part = node('article');
        part.append(node('strong',row.number + ' / ' + row.source),node('p',when(row.earlier) + ' to ' + when(row.time)));
        for (const [field,a,b] of row.changes) {
          part.append(node('b',field.replace('_',' ')),node('p','Before / ' + display(field,a)),node('p','After / ' + display(field,b)));
        }
        box.append(part);
      }
    }
    if (endpoint()) {
      const options = section('Area rules');
      options.ontoggle = () => {
        if (options.open && !options.querySelector('#rule-editor')) writer(options,node,current.region.id);
      };
    }
    popup(root);
  }
  return ['regional-analysis','Analysis','Alerts, sources, and outages',show,'M3 19h18M5 15l4-7 5 4 5-9M5 3v16'];
}
