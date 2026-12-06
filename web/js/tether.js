// Pop-up cards (reports, events, weather, cameras) can be dragged by their heading. Once a card
// has been moved, a line joins it to the place on the globe it describes, and follows as the
// globe turns. On a phone the cards dock along the bottom edge, so they are not dragged.

import { map } from './globe.js';
import { every } from './schedule.js';
import { $, clamp } from './util.js';

const cards = new Map();          // card element -> { where: [lon, lat] | () => [lon, lat] | null, moved }
const phone = () => window.matchMedia('(max-width: 820px)').matches;
let svg = null, frame = 0;

const lngLatOf = (where) => (typeof where === 'function' ? where() : where);
const same = (a, b) => Array.isArray(a) && Array.isArray(b) && Math.abs(a[0] - b[0]) < 1e-6 && Math.abs(a[1] - b[1]) < 1e-6;

/** The map position under a screen point, or null when it is not over the globe. */
export function mapPointAt(x, y) {
  if (!map) return null;
  const r = map.getCanvas().getBoundingClientRect();
  if (x < r.left || x > r.right || y < r.top || y > r.bottom) return null;
  try {
    const ll = map.unproject([x - r.left, y - r.top]);
    return Number.isFinite(ll.lng) && Number.isFinite(ll.lat) ? [ll.lng, ll.lat] : null;
  } catch { return null; }
}

/**
 * Tie a card to a place: [lon, lat], a function giving the current position (for something that
 * moves), or null for none. Returns true when the card should keep where it is: it was moved and
 * is being re-anchored to the same place, or `keep` asks for its position to be kept.
 */
export function anchor(el, where, { keep = false } = {}) {
  const old = cards.get(el);
  const stay = !!old && old.moved && !el.hidden && (keep || same(lngLatOf(old.where), lngLatOf(where)));
  cards.set(el, { where, moved: stay });
  el.classList.toggle('moved', stay);
  redraw();
  return stay;
}

/** Forget a card (closed for good). */
export function release(el) {
  cards.delete(el);
  redraw();
}

/** Let a card be dragged by its heading. Safe to call more than once. */
export function makeMovable(el) {
  if (el.dataset.movable) return;
  el.dataset.movable = '1';
  el.classList.add('movable');
  el.addEventListener('pointerdown', (e) => {
    const head = e.target.closest('.panel-head');
    if (!head || !el.contains(head) || e.button !== 0 || phone() || e.target.closest('button, a, input, select, textarea')) return;
    e.preventDefault();
    const r = el.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    // The card itself holds the pointer, not its heading: a card that redraws while it is being
    // dragged (its data arriving) replaces the heading, and the drag would stop with it.
    el.setPointerCapture(e.pointerId);
    const move = (ev) => {
      el.style.left = `${clamp(ev.clientX - dx, 0, window.innerWidth - r.width)}px`;
      el.style.top = `${clamp(ev.clientY - dy, 0, window.innerHeight - 40)}px`;
      const c = cards.get(el);
      if (c && !c.moved) { c.moved = true; el.classList.add('moved'); }
      redraw();
    };
    const up = () => {
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
    };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
  });
  // Closing a card (hidden, or removed from the page) takes its line away.
  new MutationObserver(redraw).observe(el, { attributes: true, attributeFilter: ['hidden'] });
}

/** The point on the globe on screen, or null when it is off screen or round the back of the globe. */
function screenPoint(ll) {
  if (!ll) return null;
  try {
    if (map.transform && map.transform.isLocationOccluded && map.transform.isLocationOccluded({ lng: ll[0], lat: ll[1] })) return null;
  } catch { /* older projections have no occlusion test */ }
  const p = map.project(ll);
  const r = map.getCanvas().getBoundingClientRect();
  const x = r.left + p.x, y = r.top + p.y;
  return x < r.left || x > r.right || y < r.top || y > r.bottom ? null : [x, y];
}

function draw() {
  frame = 0;
  if (!svg) return;
  const parts = [];
  for (const [el, c] of cards) {
    if (!c.moved || el.hidden || !el.isConnected) continue;
    const p = screenPoint(lngLatOf(c.where));
    if (!p) continue;
    const r = el.getBoundingClientRect();
    const q = [clamp(p[0], r.left, r.right), clamp(p[1], r.top, r.bottom)];
    if (q[0] === p[0] && q[1] === p[1]) continue;                // the place is under the card
    // Each mark is drawn twice: a dark casing underneath, then the amber line, so it reads on the
    // dark board, bright imagery and white cloud alike.
    const marks = `<line x1="${p[0]}" y1="${p[1]}" x2="${q[0]}" y2="${q[1]}"/>`
      + `<circle class="ring" cx="${p[0]}" cy="${p[1]}" r="7"/>`
      + `<circle class="dot" cx="${p[0]}" cy="${p[1]}" r="2.2"/>`
      + `<rect class="end" x="${q[0] - 3.5}" y="${q[1] - 3.5}" width="7" height="7"/>`;
    parts.push(`<g class="tt-case">${marks}</g>`, `<g class="tt-top">${marks}</g>`);
  }
  svg.innerHTML = parts.join('');
}

export function redraw() {
  if (!frame) frame = requestAnimationFrame(draw);
}

export function initTether() {
  svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.id = 'tethers';
  svg.setAttribute('aria-hidden', 'true');
  document.body.append(svg);
  map.on('move', redraw);
  window.addEventListener('resize', redraw);
  // Something on the move (an aircraft) drags its end of the line along.
  every(1000, redraw, { when: () => [...cards.values()].some((c) => c.moved && typeof c.where === 'function') });
  const picker = $('#picker');
  if (picker) makeMovable(picker);
}
