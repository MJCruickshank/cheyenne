// The desktop app (see desktop/). In a browser there is no window.cheyenneDesktop and this does
// nothing. In the app it shows the two Options items that open the key dialog and check for updates.

import { $ } from './util.js';

/** The desktop app's bridge, or null in a browser. */
export const desktop = () => window.cheyenneDesktop || null;

export function initDesktop() {
  const app = desktop();
  if (!app) return;
  document.documentElement.classList.add('in-app');
  for (const el of document.querySelectorAll('[data-desktop]')) el.hidden = false;
  const keys = $('#btn-api-keys');
  if (keys) keys.addEventListener('click', () => app.openKeys());
  const updates = $('#btn-updates');
  if (updates) {
    updates.title = `Cheyenne ${app.version}`;
    updates.addEventListener('click', () => app.checkForUpdates());
  }
}
