const text = (en,es) => document.documentElement.lang === 'es' ? es : en;
const name = kind => ({
  lights:text('Night lights','Luces nocturnas'),
  ndvi:text('Vegetation / NDVI','Vegetaci\u00f3n / NDVI'),
  burn:text('Burned area','Superficie quemada')
})[kind];

function download(data) {
  const {kind,center,columns,rows,severity} = data;
  const lines = [columns,...rows.map(row => row.join(','))];
  if (severity.length) lines.push('','severity,min_dNBR,km2',...severity.map(row => row.join(',')));
  const url = URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/csv'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = ['cheyenne',kind === 'lights' ? 'night_lights' : kind,center.replace(' ','_'),
    rows[0][0],rows[rows.length-1][0]].filter(Boolean).join('_') + '.csv';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url),60000);
}

function graph(data,column,unit,slider) {
  const {kind,rows} = data;
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.id = 'trend-graph';
  svg.setAttribute('viewBox','0 0 360 184');
  svg.setAttribute('role','img');
  svg.setAttribute('aria-label',name(kind) + ' / ' + unit);
  function add(tag,attrs,label) {
    const child = document.createElementNS(svg.namespaceURI,tag);
    for (const [k,v] of Object.entries(attrs)) child.setAttribute(k,v);
    if (label) child.textContent = label;
    svg.append(child);
    return child;
  }
  const time = rows.map(row => Date.parse(row[0])/86400000);
  const end = rows.length-1;
  const x = i => 60 + 288*(time[i]-time[0])/(time[end]-time[0]);
  const values = rows.flatMap(row => kind === 'ndvi' ? [row[2],row[3]] : [row[column]])
    .filter(value => value !== '').map(Number);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const low = min === max ? min - 0.1 : min;
  const high = min === max ? max + 0.1 : max;
  const y = v => 15 + (high-v)*132/(high-low);
  for (const v of [low,(low+high)/2,high]) {
    add('line',{x1:60,x2:348,y1:y(v),y2:y(v),class:'grid'});
    add('text',{x:55,y:y(v)+4,'text-anchor':'end'},String(+v.toPrecision(4)));
  }
  add('text',{x:60,y:174},rows[0][0]);
  add('text',{x:348,y:174,'text-anchor':'end'},rows[end][0]);
  const step = kind === 'ndvi' ? 16 : 1;
  const gaps = time.map((day,i) => kind !== 'burn' && day-time[i-1] > step);
  gaps.forEach((gap,i) => {
    if (gap) add('path',{class:'gap',d:'M' + ((x(i)+x(i-1))/2-3) + ' 153l6 6m-6 0l6 -6'});
  });
  function line(col,type) {
    let path = '',start = true;
    rows.forEach((row,i) => {
      if (!row[col]) {
        start = true;
        return;
      }
      const cy = y(+row[col]);
      path += (start || gaps[i] ? 'M' : 'L') + x(i) + ' ' + cy;
      if (type === 'normal') add('rect',{x:x(i)-2,y:cy-2,width:4,height:4,class:type});
      else add('circle',{cx:x(i),cy,r:2.5,class:type});
      start = false;
    });
    add('path',{d:path,class:type});
  }
  if (kind === 'ndvi' && rows.some(row => row[3])) line(3,'normal');
  line(column,'observed');
  const cursor = add('line',{y1:6,y2:150,class:'cursor'});
  svg.onclick = e => {
    const box = svg.getBoundingClientRect();
    const px = (e.clientX-box.left)*360/box.width;
    slider.value = rows.reduce((best,row,i) => Math.abs(x(i)-px) < Math.abs(x(best)-px) ? i : best,0);
    slider.oninput();
  };
  return {svg,gaps,select(i) {
    cursor.setAttribute('x1',x(i));
    cursor.setAttribute('x2',x(i));
  }};
}

export function openTrends({node,popup,series}) {
  const panel = node('section');
  panel.id = 'trend-view';
  const heading = text('Satellite graphs','Gr\u00e1ficos de sat\u00e9lite');
  const select = node('select');
  select.id = 'trend-series';
  select.setAttribute('aria-label',heading);
  series.forEach(({kind,center,rows},i) => {
    select.add(new Option([i+1,name(kind),center,rows[0][0]].filter(Boolean).join(' / '),String(i)));
  });
  const body = node('div');
  panel.append(node('h2',heading),select,body);
  function show() {
    const data = series[select.selectedIndex];
    const {kind,rows} = data;
    const column = {lights:1,ndvi:2,burn:4}[kind];
    const unit = {lights:'nW/cm\u00b2/sr',ndvi:'NDVI',burn:'km\u00b2'}[kind];
    const slider = node('input');
    slider.type = 'range';
    slider.min = 0;
    slider.max = rows.length-1;
    slider.value = slider.max;
    slider.id = 'trend-date';
    slider.setAttribute('aria-label',text('Observation date','Fecha de observaci\u00f3n'));
    const {svg,gaps,select:mark} = graph(data,column,unit,slider);
    const date = node('time');
    const value = node('strong');
    const readout = node('div',undefined,'trend-value');
    readout.append(date,value);
    const detail = node('p');
    slider.oninput = () => {
      const i = Number(slider.value),row = rows[i];
      mark(i);
      date.textContent = row[0];
      value.textContent = row[column] ? row[column] + ' ' + unit : text('Reference','Referencia');
      slider.setAttribute('aria-valuetext',row[0] + ' / ' + value.textContent);
      const info = [];
      if (kind === 'burn') {
        if (row[3]) info.push('+' + row[3] + ' ' + unit);
        info.push(row[2] + text('% cloud free','% sin nubes'));
      } else {
        info.push(row[kind === 'lights' ? 2 : 11] + text('% area covered','% del \u00e1rea cubierta'));
        if (kind === 'lights') {
          info.push(row[3] + text('% at upper limit','% en el l\u00edmite superior'));
          const first = Date.parse(row[0])-29*86400000;
          const recent = rows.slice(0,i+1).filter(sample => Date.parse(sample[0]) >= first);
          const average = recent.reduce((sum,sample) => sum + Number(sample[1]),0)/recent.length;
          info.push(text('30-day mean ','Media de 30 d\u00edas ') + average.toFixed(3) + ' ' + unit +
            ' (' + recent.length + '/30 ' + text('nights','noches') + ')');
        } else if (row[3]) {
          info.push('Normal ' + row[3] + ' (' + row[7] + text(' years',' a\u00f1os') + ')');
          if (row[8]) info.push(text('Difference ','Diferencia ') + row[8] + (row[9] ? ' (' + row[9] + '%)' : ''));
        } else info.push(text('No normal','Sin media de referencia'));
        if (gaps[i]) info.push(text('Previous date ','Fecha anterior ') + rows[i-1][0]);
      }
      detail.textContent = info.join(' / ');
    };
    slider.oninput();
    const key = kind === 'ndvi' ? text('MODIS / 16 days / Squares show the normal',
      'MODIS / 16 d\u00edas / Los cuadrados indican la media') :
      kind === 'burn' ? text('Sentinel-2 / Cumulative area','Sentinel-2 / Superficie acumulada') :
      text('VIIRS / Mean radiance','VIIRS / Radiancia media');
    const csv = node('button',text('Download CSV','Descargar CSV'));
    csv.id = 'trend-csv';
    csv.onclick = () => download(data);
    body.replaceChildren(node('small',key),readout,svg,slider,detail);
    const missing = gaps.filter(Boolean).length;
    if (missing) body.append(node('p','\u00d7 ' + missing + ' / ' + (kind === 'ndvi' ?
      text('Intervals over 16 days','Intervalos de m\u00e1s de 16 d\u00edas') :
      text('Intervals over one day. Sampling can skip nights.','Intervalos de m\u00e1s de un d\u00eda. El muestreo puede omitir noches.')),'trend-gaps'));
    if (kind === 'burn') {
      const severity = node('details');
      severity.append(node('summary',text('Burn severity','Gravedad del incendio')));
      const levels = text(['Low','Moderate-low','Moderate-high','High'],['Baja','Media-baja','Media-alta','Alta']);
      data.severity.forEach((row,i) => severity.append(node('p',levels[i] + ' / ' + row[2] + ' ' + unit)));
      body.append(severity);
    }
    const source = kind === 'burn' ? 'Sentinel-2' : 'NASA GIBS';
    body.append(node('small',text('Cheyenne export / ','Datos de Cheyenne / ') + source),csv);
  }
  select.onchange = show;
  show();
  popup(panel);
}
