'use strict';
/*
 * What the board's pages can see of the desktop app: that they are running in it, its version,
 * which features are on, and a way to open the key dialog. They never see the keys themselves.
 */

const { contextBridge, ipcRenderer } = require('electron');

const info = ipcRenderer.sendSync('desktop:info');

contextBridge.exposeInMainWorld('cheyenneDesktop', Object.freeze({
  version: info.version,
  platform: info.platform,
  edition: info.edition,
  features: Object.freeze({ ...info.features }),
  openKeys: () => { ipcRenderer.send('desktop:open-keys'); },
  checkForUpdates: () => { ipcRenderer.send('desktop:check-updates'); },
}));
