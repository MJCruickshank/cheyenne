// The Trackable Assets tab has four sections (Orbital, Sea and Air, Ground, Hazards). They start
// closed and open when their heading is clicked; a closed heading still says what is switched on.

import { on } from './state.js';
import { ais } from './ais.js';
import { adsb } from './adsb.js';
import { firms } from './firms.js';
import { quakes } from './quakes.js';
import { cams } from './ground.js';
import { $, h } from './util.js';

const SUMMARY = {
  seaair: { idle: 'LIVE TRANSPONDERS', on: () => [ais.on && 'SHIPS', adsb.on && 'AIRCRAFT'] },
  ground: { idle: 'LIVE CAMERAS', on: () => [cams.on && (cams.data ? `${cams.shown.toLocaleString('en')} CAMERAS` : 'CAMERAS')] },
  hazards: { idle: 'FIRES AND EARTHQUAKES', on: () => [firms.on && 'FIRES', quakes.on && 'EARTHQUAKES'] },
};

const sections = () => [...document.querySelectorAll('#pane-assets .asect')];

export function openSection(id, open = true) {
  const sect = $(`#sect-${id}`);
  if (!sect) return;
  const head = sect.querySelector('.sec-head'), body = sect.querySelector('.sec-body');
  body.hidden = !open;
  sect.classList.toggle('open', open);
  head.setAttribute('aria-expanded', String(open));
  $('#pane-assets').classList.toggle('all-closed', sections().every((s) => !s.classList.contains('open')));
}

function paint() {
  for (const [id, s] of Object.entries(SUMMARY)) {
    const el = $(`#sect-${id} .sec-sum`);
    if (!el) continue;
    const lit = s.on().filter(Boolean);
    el.closest('.sec-head').classList.toggle('live', lit.length > 0);
    el.replaceChildren(...(lit.length ? [h('i', { class: 'sec-lamp' }), `${lit.join(' + ')} ON`] : [s.idle]));
  }
}

export function initSections() {
  for (const sect of sections()) {
    const id = sect.id.replace('sect-', '');
    sect.querySelector('.sec-head').addEventListener('click', () => openSection(id, !sect.classList.contains('open')));
  }
  $('#pane-assets').append(h('div', { class: 'pane-hint' }, 'CLICK A HEADING TO OPEN IT'));
  $('#pane-assets').classList.add('all-closed');
  for (const ev of ['ais', 'adsb', 'firms', 'quakes', 'cams']) on(ev, paint);
  paint();
}
