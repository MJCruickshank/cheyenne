// Phones and narrow tablets (820 px and below): the left panel becomes a drawer opened from a bar
// along the bottom, the top bar wraps onto two rows, and floating cards dock along the bottom edge.
// The layout itself is in board.css; this wires the bar and keeps --top equal to the top bar's height.

import { toggleLegend } from './legend.js';
import { $ } from './util.js';

const NARROW = window.matchMedia('(max-width: 820px)');

export const isPhone = () => NARROW.matches;

export function setDrawer(open) {
  document.body.classList.toggle('drawer-open', open);
  paintNav();
}

function activeTab() {
  return ['assets', 'intel', 'layers'].find((t) => $(`#tab-${t}`).classList.contains('on'));
}

function paintNav() {
  const open = document.body.classList.contains('drawer-open');
  const tab = activeTab();
  for (const b of document.querySelectorAll('#mnav [data-pane]')) {
    if (b.dataset.pane === 'key') continue;
    const on = open && b.dataset.pane === tab;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', String(on));
  }
}

/** The wrapping top bar changes height; everything placed below it follows --top. */
function trackTopBar() {
  const bar = $('#topbar');
  const sync = () => {
    if (NARROW.matches) document.documentElement.style.setProperty('--top', `${Math.ceil(bar.getBoundingClientRect().height)}px`);
    else document.documentElement.style.removeProperty('--top');
  };
  new ResizeObserver(sync).observe(bar);
  NARROW.addEventListener('change', () => { sync(); if (!NARROW.matches) setDrawer(false); });
  sync();
}

export function initMobile() {
  trackTopBar();
  for (const b of document.querySelectorAll('#mnav [data-pane]')) {
    b.addEventListener('click', () => {
      const pane = b.dataset.pane;
      if (pane === 'key') { setDrawer(false); toggleLegend(); return; }
      const open = document.body.classList.contains('drawer-open');
      if (open && activeTab() === pane) { setDrawer(false); return; }
      $(`#tab-${pane}`).click();
      setDrawer(true);
    });
  }
  // A grip along the top of the drawer closes it.
  const grip = document.createElement('button');
  grip.className = 'drawer-grip';
  grip.title = 'Close the panel';
  grip.setAttribute('aria-label', 'Close the panel');
  grip.addEventListener('click', () => setDrawer(false));
  $('#roster').prepend(grip);
  for (const t of ['assets', 'intel', 'layers']) $(`#tab-${t}`).addEventListener('click', () => requestAnimationFrame(paintNav));
  // The Intel tab's unread count is copied to the bar.
  const badge = $('#intel-badge'), copy = $('#mnav-intel');
  const mirror = () => { copy.textContent = badge.textContent ? ` ${badge.textContent}` : ''; };
  new MutationObserver(mirror).observe(badge, { childList: true, characterData: true, subtree: true });
  mirror();
  // Share card from the options menu (the CARD button is folded away on a phone).
  const card = $('#btn-card-menu');
  if (card) card.addEventListener('click', () => $('#btn-card').click());
  paintNav();
}
