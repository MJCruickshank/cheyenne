const field = id => document.getElementById(id);
const box = field('flight-review');
const output = field('review-results');
const status = field('review-status');
const utc = value => new Date(value * 1000).toISOString().slice(0,16).replace('T',' ');
const actions = [
  ['identity','Identity'],
];

function element(tag,text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

function section(title,detail) {
  const item = element('article','');
  item.append(element('strong',title),element('p',detail));
  output.append(item);
  return item;
}

function identity(data) {
  if (data.more) output.append(element('p','Only the latest 500 reports appear. Select a shorter interval.'));
  if (!data.periods.length) output.append(element('p','No matching reports.'));
  for (const p of data.periods) {
    const title = [p.identity,p.registration,p.flight].filter(Boolean).join(' / ');
    const item = section(title,[p.source,p.operator,utc(p.first) + ' to ' + utc(p.last)].filter(Boolean).join(' / '));
    if (p.owner) item.append(element('p','Reported owner / ' + p.owner));
    for (const [key,label] of [['confirmed','Confirmed'],['unverified','Unverified']]) {
      const links = p[key] || [];
      if (!links.length) continue;
      const group = element('details','');
      group.append(element('summary',label + ' / ' + links.length));
      for (const link of links) {
        const name = element('p',[link.label,link.source,link.date].filter(Boolean).join(' / '));
        try {
          const url = new URL(link.url);
          if (url.protocol === 'https:' && !url.username && !url.password) {
            const a = element('a','Source');
            a.href = url.href;
            a.rel = 'noopener noreferrer';
            a.target = '_blank';
            name.append(' ',a);
          }
        } catch {}
        group.append(name);
      }
      item.append(group);
    }
  }
}

let pending, download;

function clear() {
  if (download) URL.revokeObjectURL(download);
  download = null;
  pending?.abort();
  pending = null;
  output.replaceChildren();
  status.textContent = '';
}

async function run(op,label,ext) {
  clear();
  const controller = pending = new AbortController();
  const q = field('q').value.trim();
  const start = field('start').valueAsNumber/1000;
  const end = field('end').valueAsNumber/1000 + 86399;
  if (!q || !(start <= end)) {
    status.textContent = 'Enter an identifier and both UTC dates.';
    return;
  }
  const opts = {op,q,start,end};
  const region = field('region')?.value;
  if (region && op !== 'wind') opts.region = region;
  if (field('flags').checked) {
    status.textContent = 'Clear Anomalies only to use the full interval.';
    return;
  }
  status.textContent = 'Reading reports...';
  try {
    const r = await fetch('./review.json?' + new URLSearchParams(opts),{
      cache:'no-store',mode:'same-origin',redirect:'error',signal:controller.signal
    });
    if (r.status === 401 || r.status === 403) {
      window.dispatchEvent(new Event('access-denied'));
      status.textContent = 'Sign in again.';
      return;
    }
    if (r.status === 503) throw Error('The flight archive is unavailable. Try again later.');
    if (!r.ok) throw Error('Check the identifier. For one aircraft, use a registration or ICAO address and a shorter interval.');
    if (ext) {
      const blob = await r.blob();
      if (pending !== controller) return;
      const link = element('a','Save ' + label);
      link.href = download = URL.createObjectURL(blob);
      link.download = 'reports-' + start + '-' + end + '.' + ext;
      output.append(link);
      link.click();
      status.textContent = 'The file is ready.';
      return;
    }
    const data = await r.json();
    if (pending !== controller) return;
    display[op](data);
    status.textContent = label + ' / ' + q + ' / UTC';
  } catch (error) {
    if (pending === controller) status.textContent = error.message;
  }
}

for (const args of actions) {
  const b = element('button',args[1]);
  b.type = 'button';
  b.onclick = () => run(...args);
  box.querySelector('.review-actions').append(b);
}
for (const id of ['q','start','end','flags','kind','region']) field(id)?.addEventListener('input',clear);
window.addEventListener('pagehide',clear);
window.addEventListener('access-denied',clear);
