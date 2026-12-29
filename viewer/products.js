const kinds = {
  visual:['True color','Color natural'], 'false-color':['False color','Falso color'],
  infrared:['Infrared','Infrarrojo'], radar:['Radar','Radar'], thermal:['Surface heat','Calor superficial'],
  burns:['Burn scars','Zonas quemadas'], change:['Radar change','Cambios de radar'],
  ndvi:['Vegetation / NDVI','Vegetaci\u00f3n / NDVI'], water:['Water','Agua'],
  moisture:['Moisture','Humedad'], lights:['Night lights','Luces nocturnas'],
  weather:['Weather','Tiempo'], release:['High resolution','Alta resoluci\u00f3n']
};

export function showProducts({products,node,button,popup,assetBase}) {
  const language = document.documentElement.lang === 'es' ? 1 : 0;
  const text = (en,es) => language ? es : en;
  const base = assetBase ? new URL(assetBase,location.href) : new URL('./',import.meta.url);
  const root = new URL('./',location.href);
  base.username = base.password = '';
  const valid = row => row && typeof row.kind === 'string' && Object.hasOwn(kinds,row.kind) &&
    typeof row.source === 'string' && typeof row.file === 'string' &&
    typeof row.time === 'string' && /^(?:satellite\.jpg|product-[a-f0-9]{16}\.(?:png|jpg))$/.test(row.file);
  if (base.origin !== root.origin || !base.pathname.startsWith(root.pathname) ||
      !/^assets\/[a-f0-9]{16}\/$/.test(base.pathname.slice(root.pathname.length)) ||
      !Array.isArray(products) || !products.length || !products.every(valid)) {
    popup(node('h2',text('No images available','No hay im\u00e1genes')));
    return;
  }
  const screen = node('div',undefined,'products');
  screen.append(node('h2',text('Scene viewer','Im\u00e1genes')));
  const field = (id,name) => {
    const label = node('label',name);
    const input = node('select');
    input.id = 'product-' + id;
    label.append(input);
    return label;
  };
  const kindLabel = field('kind',text('View','Vista'));
  const kind = kindLabel.lastChild;
  for (const key of new Set(products.map(row => row.kind))) kind.add(new Option(kinds[key][language],key));
  const stage = node('div',undefined,'product-stage');
  const divider = node('div',undefined,'product-divider');
  const note = node('div',undefined,'product-note');
  note.setAttribute('role','status');
  const swipe = node('input');
  swipe.id = 'product-swipe';
  swipe.type = 'range';
  swipe.setAttribute('aria-label',text('Compare images','Comparar im\u00e1genes'));
  swipe.value = 50;
  swipe.oninput = () => stage.style.setProperty('--split',swipe.value + '%');
  function drag(e) {
    if (swipe.hidden) return;
    const rect = stage.getBoundingClientRect();
    swipe.value = 100 * (e.clientX-rect.left)/rect.width;
    swipe.oninput();
  }
  stage.onpointerdown = e => {
    if (swipe.hidden || !e.isPrimary) return;
    stage.setPointerCapture(e.pointerId);
    drag(e);
  };
  stage.onpointermove = e => {
    if (stage.hasPointerCapture(e.pointerId)) drag(e);
  };
  const dates = node('div',undefined,'product-dates');
  const beforeLabel = field('before',text('Before','Antes'));
  const afterLabel = field('after',text('After','Despu\u00e9s'));
  dates.append(beforeLabel,afterLabel);
  const before = beforeLabel.lastChild, after = afterLabel.lastChild;
  const credit = node('div',undefined,'product-credit');
  const position = node('div',undefined,'product-position');
  const save = node('a',text('Download','Descargar'));
  save.id = 'product-save';
  const actions = node('div',undefined,'product-actions');
  const play = button('',() => {
    if (playing) stop();
    else {
      playing = true;
      split = false;
      after.selectedIndex = (after.selectedIndex+1) % series.length;
      draw();
    }
  });
  play.id = 'product-play';
  const compare = button(text('Compare','Comparar'),() => {
    stop();
    split = !split;
    if (split && !after.selectedIndex) after.selectedIndex = 1;
    draw();
  });
  compare.id = 'product-compare';
  actions.append(play,compare,position,save);
  screen.append(kindLabel,stage,swipe,dates,actions,credit,note);
  let series, timer, playing = false, split = true, drawId = 0;
  const label = row => row.time.replace('T',' ').replace('Z','') + ' UTC';
  function stop() {
    clearTimeout(timer);
    playing = false;
    play.textContent = text('Play','Reproducir');
    play.setAttribute('aria-pressed','false');
  }
  function draw() {
    clearTimeout(timer);
    const id = ++drawId;
    const current = series[after.selectedIndex];
    if (before.selectedIndex < 0 || before.selectedIndex >= after.selectedIndex) {
      before.selectedIndex = after.selectedIndex-1;
    }
    if (!after.selectedIndex) split = false;
    const other = split && series[before.selectedIndex];
    compare.hidden = series.length < 2;
    compare.setAttribute('aria-pressed',String(!!other));
    beforeLabel.hidden = swipe.hidden = !other;
    afterLabel.firstChild.textContent = other ? text('After','Despu\u00e9s') : text('Date','Fecha');
    for (const option of before.options) option.disabled = option.index >= after.selectedIndex;
    play.hidden = series.length < 2;
    play.textContent = playing ? text('Pause','Pausa') : text('Play','Reproducir');
    play.setAttribute('aria-pressed',String(playing));
    position.textContent = (after.selectedIndex+1) + ' / ' + series.length;
    stage.replaceChildren();
    stage.classList.toggle('compare',!!other);
    save.hidden = true;
    save.removeAttribute('href');
    note.textContent = text('Loading image...','Cargando imagen...');
    credit.replaceChildren();
    const images = [];
    function add(row,side) {
      const img = node('img',undefined,side);
      img.alt = kinds[row.kind][language] + ' / ' + label(row) + ' / ' + row.source;
      img.draggable = false;
      img.src = new URL(row.file,base);
      images.push(img);
      stage.append(img);
    }
    add(current,'product-current');
    if (other) {
      add(other,'product-earlier');
      stage.append(divider);
      credit.append(node('div',label(other) + ' / ' + other.source));
    }
    credit.append(node('div',label(current) + ' / ' + current.source));
    save.download = current.kind + '-' + current.time.replace(/[:T]/g,'-') + current.file.slice(-4);
    save.setAttribute('aria-label',text('Download','Descargar') + ' / ' + label(current));
    Promise.all(images.map(image => image.decode())).then(() => {
      if (drawId !== id || !screen.isConnected) return;
      if (images.some(image => image.naturalWidth !== current.width || image.naturalHeight !== current.height)) {
        throw new Error();
      }
      save.href = images[0].src;
      save.hidden = false;
      note.textContent = other ? text('Drag the line to compare. Download saves the later image.',
        'Mueva la l\u00ednea para comparar. La descarga guarda la imagen posterior.') : '';
      if (playing) timer = setTimeout(() => {
        if (!screen.isConnected || !screen.closest('dialog')?.open || document.hidden) return stop();
        after.selectedIndex = (after.selectedIndex+1) % series.length;
        draw();
      },1400);
    }).catch(() => {
      if (drawId !== id) return;
      stop();
      stage.replaceChildren();
      swipe.hidden = true;
      note.textContent = text('Image unavailable. Check the report again.','Imagen no disponible. Revise el informe.');
    });
  }
  kind.onchange = () => {
    stop();
    series = products.filter(row => row.kind === kind.value);
    for (const menu of [before,after]) {
      menu.replaceChildren();
      for (const row of series) menu.add(new Option(label(row),row.time));
    }
    after.selectedIndex = series.length-1;
    split = series.length > 1;
    swipe.value = 50;
    swipe.oninput();
    draw();
  };
  before.onchange = after.onchange = () => {
    stop();
    draw();
  };
  popup(screen);
  screen.closest('dialog').addEventListener('close',() => {
    drawId++;
    stop();
  },{once:true});
  kind.onchange();
}
