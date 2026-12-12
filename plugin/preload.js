// Safe bridge between the UI (renderer) and the main process.
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('ae', {
  api: (method, path, body) => ipcRenderer.invoke('api', method, path, body),
  backendState: () => ipcRenderer.invoke('backend-state'),
  restartBackend: () => ipcRenderer.invoke('restart-backend'),
  resolveInfo: () => ipcRenderer.invoke('resolve-info'),
  pickFiles: (opts) => ipcRenderer.invoke('pick-files', opts),
  pickFolder: () => ipcRenderer.invoke('pick-folder'),
  openExternal: (url) => ipcRenderer.invoke('open-external', url),
  showItem: (p) => ipcRenderer.invoke('show-item', p),
  copy: (t) => ipcRenderer.invoke('copy', t),
  on: (channel, fn) => {
    if (['backend-ready', 'backend-exit'].includes(channel)) ipcRenderer.on(channel, (_e, v) => fn(v));
  },
});
