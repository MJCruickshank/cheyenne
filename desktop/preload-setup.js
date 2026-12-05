'use strict';
/* The key dialog's link to the shell: read the keys found or saved, save the answers, or skip. */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('cheyenneSetup', Object.freeze({
  load: () => ipcRenderer.invoke('setup:load'),
  save: (answers) => ipcRenderer.invoke('setup:save', answers),
  skip: () => ipcRenderer.invoke('setup:skip'),
  openLink: (name) => ipcRenderer.invoke('setup:open-link', name),
}));
