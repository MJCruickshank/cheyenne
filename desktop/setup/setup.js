'use strict';
/* The key dialog. Everything it knows comes from the shell through window.cheyenneSetup (preload-setup.js). */

const $ = (sel) => document.querySelector(sel);

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c);
  return el;
}

let openPop = null;          // { pop, button }

function closePop() {
  if (!openPop) return;
  openPop.pop.hidden = true;
  openPop.button.setAttribute('aria-expanded', 'false');
  openPop = null;
}

function keyCard(def, state) {
  const id = `key-${def.name}`;
  const input = h('input', {
    id, name: def.name, type: def.secret ? 'password' : 'text', value: def.value || '', spellcheck: 'false', autocapitalize: 'off',
    autocomplete: 'off', placeholder: def.secret ? 'Paste the key here, or leave empty' : 'Leave empty unless you run a logger',
    'aria-describedby': `${id}-how`,
  });
  const badge = def.source === 'environment' ? h('span', { class: 'badge found' }, 'FOUND ON THIS COMPUTER')
    : def.source === 'saved' ? h('span', { class: 'badge' }, 'SAVED') : null;

  const pop = h('div', { class: 'pop', id: `${id}-pop`, role: 'dialog', 'aria-label': `About the ${def.title} key`, hidden: true },
    h('dl', {},
      h('dt', {}, 'WITH IT'), h('dd', {}, def.withKey),
      h('dt', {}, 'WITHOUT IT'), h('dd', {}, def.without),
      h('dt', {}, 'HOW TO GET IT'), h('dd', {}, def.how)));
  const info = h('button', {
    type: 'button', class: 'info-btn', 'aria-label': `What the ${def.title} key adds`, 'aria-expanded': 'false', 'aria-controls': `${id}-pop`, title: 'What this adds',
    onclick: (e) => {
      e.stopPropagation();
      const wasOpen = openPop && openPop.pop === pop;
      closePop();
      if (wasOpen) return;
      pop.hidden = false;
      info.setAttribute('aria-expanded', 'true');
      openPop = { pop, button: info };
    },
  }, '?');
  pop.addEventListener('click', (e) => e.stopPropagation());

  const show = def.secret ? h('button', {
    type: 'button', 'aria-label': `Show the ${def.title} key`,
    onclick: () => {
      const hidden = input.type === 'password';
      input.type = hidden ? 'text' : 'password';
      show.textContent = hidden ? 'HIDE' : 'SHOW';
    },
  }, 'SHOW') : null;

  const notes = [];
  if (def.name === 'ANTHROPIC_API_KEY' && state.anthropicLogin && !def.value) {
    notes.push(h('div', { class: 'hint' }, 'An Anthropic login was found on this computer, so Intel reports are placed on the map without a key here.'));
  }
  if (def.inEnvironment) {
    notes.push(h('div', { class: 'hint' }, 'A different value is set in this computer’s environment. The value saved here is the one used.'));
  }

  const error = h('div', { class: 'error', id: `${id}-error`, role: 'alert', hidden: true });
  const card = h('section', { class: 'key', 'data-name': def.name },
    h('div', { class: 'key-head' },
      h('label', { class: 'key-title', for: id }, def.title),
      h('span', { class: 'key-purpose' }, def.purpose),
      h('span', { class: 'spacer' }),
      badge, info),
    pop,
    h('div', { class: 'row' }, input, show),
    h('div', { class: 'under' },
      h('button', { type: 'button', class: 'link', onclick: () => window.cheyenneSetup.openLink(def.name) }, def.secret ? 'GET A KEY' : 'READ MORE'),
      h('span', { id: `${id}-how` }, def.how)),
    notes, error);
  input.addEventListener('input', () => {
    card.classList.remove('bad');
    error.hidden = true;
    if (badge) badge.hidden = input.value.trim() !== (def.value || '');
  });
  return card;
}

function showErrors(errors) {
  let first = null;
  for (const card of document.querySelectorAll('.key')) {
    const why = errors[card.dataset.name];
    const box = card.querySelector('.error');
    card.classList.toggle('bad', Boolean(why));
    box.hidden = !why;
    box.textContent = why || '';
    if (why && !first) first = card;
  }
  if (first) {
    if (first.closest('details')) first.closest('details').open = true;
    first.querySelector('input').focus();
  }
}

async function start() {
  const state = await window.cheyenneSetup.load();
  const found = state.keys.filter((k) => k.source === 'environment').length;

  $('#intro').textContent = state.firstRun
    ? 'Cheyenne works straight away with no keys. Each key below is optional and switches on one more data source. Press ? beside a key to see what it adds.'
      + (found ? ` ${found === 1 ? 'One key was' : `${found} keys were`} found on this computer and filled in for you.` : '')
    : 'Each key is optional and switches on one more data source. Press ? beside a key to see what it adds. Clear a box to stop using that key.';
  $('#storage').textContent = state.encrypted
    ? 'Keys are kept on this computer only, encrypted with your system’s own key store. They are sent only to the service each one belongs to.'
    : 'Keys are kept on this computer only, in a file that only your user account can read. They are sent only to the service each one belongs to.';
  $('#skip').textContent = state.firstRun ? 'SKIP FOR NOW' : 'CANCEL';
  $('#save').textContent = state.firstRun ? 'SAVE AND OPEN CHEYENNE' : 'SAVE AND RESTART THE BOARD';

  for (const def of state.keys) (def.advanced ? $('#keys-advanced') : $('#keys')).append(keyCard(def, state));
  $('#advanced').open = state.keys.some((k) => k.advanced && k.value);

  $('#skip').addEventListener('click', () => window.cheyenneSetup.skip());
  $('#form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const answers = {};
    for (const input of document.querySelectorAll('.key input')) answers[input.name] = input.value;
    $('#save').disabled = true;
    $('#message').hidden = true;
    const result = await window.cheyenneSetup.save(answers);
    if (result && result.ok) return;                         // the shell closes this window
    $('#save').disabled = false;
    showErrors((result && result.errors) || {});
    if (result && result.message) {
      $('#message').textContent = result.message;
      $('#message').hidden = false;
    }
  });
  document.addEventListener('click', closePop);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (openPop) {
      const { button } = openPop;
      closePop();
      button.focus();
    } else {
      window.cheyenneSetup.skip();
    }
  });
}

start();
