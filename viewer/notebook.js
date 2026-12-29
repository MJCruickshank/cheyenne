import {tr} from './i18n.js';

const text = (en,es) => document.documentElement.lang === 'es' ? es : en;
const term = name => tr(name,document.documentElement.lang);
const limit = 48;
const fields = {title:320,stamp:120,info:360,credit:480};

function clean(value,max) {
  const line = String(value || '').replace(/[\s\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]+/g,' ').trim();
  return line.length > max ? line.slice(0,max-3) + '...' : line;
}

function record(row,source,region,sources) {
  let when = '';
  if (Number.isFinite(row.time) && row.time > 0 && row.time < 253402300800) {
    const date = new Date(row.time*1000);
    when = row.time_precision === 'day' ? date.toLocaleDateString(document.documentElement.lang,
      {timeZone:region.timezone,year:'numeric',month:'short',day:'numeric'}) :
      date.toISOString().slice(0,19).replace('T',' ') + ' UTC';
  }
  const point = row.geometry?.type === 'Point' && (row.precision === 'point' || row.metric === 'location');
  const xy = point && row.geometry.coordinates;
  const place = Array.isArray(xy) && xy.length === 2 && xy.every(Number.isFinite) ?
    xy[1].toFixed(4) + ', ' + xy[0].toFixed(4) : row.location;
  const value = Number.isFinite(row.value) ? [row.value,row.unit].filter(v => v != null).join(' ') : '';
  const stamp = [term(row.category),when].filter(Boolean).join(' / ');
  const info = [row.stale && term('stalePosition'),row.status && term(row.status),
    row.precision === 'mention' && term('mention'),place,value,row.category === 'detections' && row.info].filter(Boolean).join(' / ');
  const feeds = Array.isArray(row.feeds) ? row.feeds.map(id => sources?.get(id)) : [];
  const credits = new Set([source,...feeds].filter(Boolean).map(feed =>
    [feed.name,feed.license].filter(Boolean).join(' / ')));
  const credit = [...credits].join(' / ') || row.source;
  const item = {title:row.title,stamp,info,credit};
  for (const [k,size] of Object.entries(fields)) item[k] = clean(item[k],size);
  return item;
}

function read(raw) {
  if (raw === null) return {question:'',notes:'',items:[]};
  if (raw.length > 200000) throw Error();
  const data = JSON.parse(raw);
  if (typeof data?.question !== 'string' || data.question.length > 240 ||
      typeof data.notes !== 'string' || data.notes.length > 4000 ||
      !Array.isArray(data.items) || data.items.length > limit ||
      !data.items.every(item => item && Object.entries(fields).every(([k,size]) =>
        typeof item[k] === 'string' && item[k].length <= size))) throw Error();
  return {question:data.question,notes:data.notes,items:data.items.map(item =>
    Object.fromEntries(Object.keys(fields).map(k => [k,item[k]])))};
}

function picture(item,region,index,fail) {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx || !canvas.toBlob) return fail();
  canvas.width = 1200;
  let y = 52;
  const lines = [];
  function block(value,size,color,weight=500) {
    if (!value) return;
    const font = weight + ' ' + size + 'px system-ui, sans-serif';
    ctx.font = font;
    let line = '';
    function add() {
      lines.push({line,y,color,font});
      y += Math.ceil(size*1.35);
      line = '';
    }
    for (const word of value.split(' ')) {
      if (line && ctx.measureText(line + ' ' + word).width > 1080) add();
      if (line) line += ' ';
      for (const char of word) {
        if (ctx.measureText(line + char).width > 1080) add();
        line += char;
      }
    }
    if (line) add();
    y += 22;
  }
  block('CHEYENNE  /  ' + clean(region.name,80),28,'#69dfcb',700);
  block(item.stamp,30,'#c8dbe5');
  block(item.title,50,'#ffffff',700);
  block(item.info,32,'#d7e6ef');
  y = Math.max(y + 16,510);
  block(item.credit,25,'#bdd0de');
  canvas.height = y + 34;
  ctx.fillStyle = '#0c1e2c';
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle = '#69dfcb';
  ctx.fillRect(0,0,canvas.width,10);
  ctx.textBaseline = 'top';
  for (const line of lines) {
    ctx.fillStyle = line.color;
    ctx.font = line.font;
    ctx.fillText(line.line,60,line.y);
  }
  canvas.toBlob(blob => {
    if (!blob) return fail();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'cheyenne-' + String(index+1).padStart(2,'0') + '.png';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href),60000);
  },'image/png');
}

export function notebook({node,button,popup,region}) {
  const key = 'sitrep:' + new URL('./',location.href).pathname + 'notebook:' + region.id;
  let temporary = null;
  const title = () => text('Investigation','Investigaci\u00f3n');
  const questionLabel = () => text('Question','Pregunta');
  const notesLabel = () => text('Notes and conclusions','Notas y conclusiones');
  const writeError = () => text('Cannot save in this browser. Check site storage.','No se puede guardar. Revise el almacenamiento del navegador.');
  function evidence(item,index) {
    const card = node('li');
    card.dataset.evidence = index+1;
    card.append(node('small',String(index+1).padStart(2,'0') + ' / ' + item.stamp),
      node('h3',item.title));
    if (item.info) card.append(node('p',item.info));
    card.append(node('small',item.credit,'case-credit'));
    return card;
  }
  function print(data) {
    const page = node('article');
    page.id = 'notebook-report';
    page.append(node('strong','Cheyenne / ' + region.name),node('h1',data.question || title()));
    const list = node('ol');
    data.items.forEach((item,index) => list.append(evidence(item,index)));
    page.append(list);
    if (data.notes) page.append(node('h2',notesLabel()),node('p',data.notes));
    document.getElementById(page.id)?.remove();
    document.body.append(page);
    const clear = () => page.remove();
    window.addEventListener('afterprint',clear,{once:true});
    document.getElementById('panel').addEventListener('close',clear,{once:true});
    window.print();
  }
  function open(add) {
    const panel = node('div');
    panel.id = 'notebook';
    const storage = node('p');
    panel.append(node('h2',title()),storage);
    const status = node('div',undefined,'case-status');
    status.setAttribute('role','status');
    let raw,data,local = true;
    try {
      raw = localStorage.getItem(key);
    } catch {
      local = false;
      raw = temporary;
    }
    const session = () => text('Storage is off. A reload will clear this investigation.',
      'Almacenamiento desactivado. Al recargar se borrar\u00e1 esta investigaci\u00f3n.');
    storage.textContent = region.name + ' / ' + (local ?
      text('Saved only in this browser.','Solo en este navegador.') : session());
    try {
      data = read(raw);
    } catch {
      return popup(panel,node('p',text('Cannot read the investigation. Check site storage.',
        'No se puede leer la investigaci\u00f3n. Revise los datos del sitio.')));
    }
    function save(next) {
      try {
        if (local && localStorage.getItem(key) !== raw) {
          status.textContent = text('Another tab changed the investigation. Reopen it before you save.',
            'Otra pesta\u00f1a cambi\u00f3 la investigaci\u00f3n. Vuelva a abrirla.');
          return false;
        }
        const value = JSON.stringify(next);
        if (local) localStorage.setItem(key,value);
        else temporary = value;
        raw = value;
        data = next;
        status.textContent = local ? term('saved') : session();
        return true;
      } catch {
        status.textContent = writeError();
        return false;
      }
    }
    if (add) {
      if (data.items.some(item => Object.keys(fields).every(k => item[k] === add[k]))) {
        status.textContent = text('This report is already in the list.','Este informe ya figura en la lista.');
      } else if (data.items.length >= limit) {
        status.textContent = text('Remove a report before you add another.','Elimine un informe para agregar otro.');
      } else save({...data,items:[...data.items,add]});
    }
    function field(id,name,value,max,rows) {
      const area = node('textarea');
      area.id = id;
      area.value = value;
      area.maxLength = max;
      area.rows = rows;
      area.autocomplete = 'off';
      const label = node('label',name);
      label.htmlFor = id;
      panel.append(label,area);
      return area;
    }
    const question = field('case-question',questionLabel(),data.question,240,2);
    const notes = field('case-notes',notesLabel(),data.notes,4000,3);
    const draft = () => ({...data,question:question.value,notes:notes.value});
    const saveNotes = button(text('Save notes','Guardar notas'),() => save(draft()));
    saveNotes.id = 'case-save';
    const output = button(text('Print / PDF','Imprimir / PDF'),() => print(draft()));
    output.id = 'case-print';
    const actions = node('div',undefined,'case-actions');
    actions.append(saveNotes,output);
    const list = node('ol');
    list.id = 'evidence-list';
    panel.append(actions,status,list);
    function draw() {
      list.replaceChildren();
      if (!data.items.length) list.append(node('li',text('Open a report to add it here.',
        'Abra un informe para agregarlo aqu\u00ed.'),'case-empty'));
      data.items.forEach((item,index) => {
        const card = evidence(item,index);
        const row = node('div',undefined,'case-actions');
        function action(name,label,run,disabled=false) {
          const control = button(label,run);
          control.dataset.action = name;
          control.disabled = disabled;
          row.append(control);
        }
        function change(step) {
          const items = data.items.slice();
          items.splice(index,1);
          if (step) items.splice(index+step,0,item);
          if (!save({...data,items})) return;
          draw();
          const target = list.children[Math.min(index+step,items.length-1)];
          const focus = target?.querySelector('[data-action=png]') || saveNotes;
          focus.focus({preventScroll:true});
          focus.scrollIntoView({block:'nearest'});
        }
        action('up',text('Up','Subir'),() => change(-1),index === 0);
        action('down',text('Down','Bajar'),() => change(1),index === data.items.length-1);
        action('png','PNG',() => picture(item,region,index,() => {
          status.textContent = text('Cannot save the image.','No se puede guardar la imagen.');
        }));
        action('remove',text('Remove','Quitar'),() => change(0));
        card.append(row);
        list.append(card);
      });
    }
    draw();
    popup(panel);
  }
  return {
    open:() => open(),
    action(row,source,sources) {
      const control = button(text('Save to investigation on this device','Guardar en la investigaci\u00f3n en este dispositivo'),
        () => open(record(row,source,region,sources)));
      control.id = 'save-evidence';
      return control;
    }
  };
}
