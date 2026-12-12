// AutoEdit AI – Workflow Integration plugin entry (Electron main process).
//
// Resolve Studio loads this file from
//   %PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins\AutoEdit AI\
// and opens it via Workspace > Workflow Integrations > AutoEdit AI.
// The UI talks to the local Python backend (analysis, AI, timeline building)
// through IPC -> HTTP on 127.0.0.1 with a per-session token.
'use strict';

const { app, BrowserWindow, ipcMain, dialog, shell, clipboard } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const net = require('net');
const crypto = require('crypto');
const { spawn } = require('child_process');
const backendCfg = require('./lib/backend-config');

const PLUGIN_ID = 'com.autoeditai.resolve';
let mainWindow = null;
let backend = null;
let backendReady = false;
let backendLog = [];
let resolveObj = null;
const TOKEN = crypto.randomBytes(24).toString('hex');
const cfg = backendCfg.load(__dirname);

// ---------------------------------------------------------------- Resolve (native WorkflowIntegration module)
function initResolve() {
  // WorkflowIntegration.node ships with Resolve Studio (Developer/Workflow Integrations/Examples).
  // The installer copies it next to this file. The plugin works without it (Python API is used for editing),
  // it only provides the project name instantly.
  try {
    const WorkflowIntegration = require('./WorkflowIntegration.node');
    if (WorkflowIntegration.Initialize(PLUGIN_ID)) {
      resolveObj = WorkflowIntegration.GetResolve();
    }
  } catch (e) {
    resolveObj = null;
  }
}

function resolveQuickInfo() {
  try {
    if (!resolveObj) return null;
    const pm = resolveObj.GetProjectManager();
    const proj = pm && pm.GetCurrentProject();
    const tl = proj && proj.GetCurrentTimeline();
    return { product: resolveObj.GetProductName(), version: resolveObj.GetVersionString(),
             project: proj ? proj.GetName() : null, timeline: tl ? tl.GetName() : null };
  } catch (e) {
    return null;
  }
}

// ---------------------------------------------------------------- backend process
// a free local port for every start: a left-over backend can never answer in place of this one
function freePort() {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once('error', () => resolve(cfg.port));
    srv.listen(0, '127.0.0.1', () => { const p = srv.address().port; srv.close(() => resolve(p)); });
  });
}

let portKnown;
const portReady = new Promise((r) => { portKnown = r; });  // resolved once the first port is chosen

async function startBackend() {
  cfg.port = await freePort();
  portKnown();
  return new Promise((resolve) => {
    if (!cfg.python || !fs.existsSync(cfg.python)) {
      backendLog.push(`Python nicht gefunden: ${cfg.python}. Bitte Installationsprogramm erneut ausführen.`);
      return resolve(false);
    }
    const env = Object.assign({}, process.env, {
      PYTHONPATH: cfg.app_dir, PYTHONIOENCODING: 'utf-8', AUTOEDIT_TOKEN: TOKEN,
    });
    if (cfg.ffmpeg_dir) env.AUTOEDIT_FFMPEG_DIR = cfg.ffmpeg_dir;
    // --parent-pid: the backend ends itself when this process is gone (closed or crashed).
    // stdin is not passed on at all (a pending read on an inherited pipe can stall Windows processes).
    backend = spawn(cfg.python, ['-m', 'autoedit.server', '--port', String(cfg.port), '--parent-pid', String(process.pid)], {
      cwd: cfg.app_dir, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    });
    const timer = setTimeout(() => resolve(backendReady), 45000);
    backend.stdout.on('data', (d) => {
      const s = d.toString();
      backendLog.push(s);
      if (s.includes('AUTOEDIT_READY')) { backendReady = true; clearTimeout(timer); resolve(true); }
    });
    backend.stderr.on('data', (d) => { backendLog.push(d.toString()); backendLog = backendLog.slice(-300); });
    const me = backend;
    backend.on('exit', (code) => {
      if (backend !== me && backend !== null) return;  // an older, replaced process ended
      backendReady = false;
      backendLog.push(`Backend beendet (Code ${code})`);
      if (mainWindow) mainWindow.webContents.send('backend-exit', code);
    });
  });
}

function stopBackend() {
  if (!backend) return;
  const proc = backend;
  backend = null;
  // On Windows the venv python.exe is only a launcher: kill the whole process tree, not just the launcher.
  if (process.platform === 'win32' && proc.pid) {
    try { spawn('taskkill', ['/PID', String(proc.pid), '/T', '/F'], { windowsHide: true }); } catch (e) { /* ignore */ }
  } else {
    try { proc.kill(); } catch (e) { /* already gone */ }
  }
}

async function apiRequest(method, urlPath, body) {
  await portReady;  // never ask before the backend port is known
  return new Promise((resolve) => {
    const data = body ? Buffer.from(JSON.stringify(body), 'utf-8') : null;
    const req = http.request({
      host: '127.0.0.1', port: cfg.port, path: urlPath, method,
      headers: Object.assign({ 'X-AutoEdit-Token': TOKEN },
        data ? { 'Content-Type': 'application/json', 'Content-Length': data.length } : {}),
      timeout: urlPath === '/api/ping' ? 3000 : 600000,
    }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        let parsed = null;
        try { parsed = JSON.parse(Buffer.concat(chunks).toString('utf-8')); } catch (e) { parsed = null; }
        resolve({ status: res.statusCode, data: parsed });
      });
    });
    req.on('error', (e) => resolve({ status: 0, data: { error: {
      code: 'backend_offline', message: 'Backend nicht erreichbar.',
      hint: 'Plugin schliessen und erneut öffnen. Besteht das Problem weiter: Installationsprogramm reparieren.',
      detail: String(e) } } }));
    req.on('timeout', () => { req.destroy(new Error('timeout')); });
    if (data) req.write(data);
    req.end();
  });
}

// ---------------------------------------------------------------- IPC
ipcMain.handle('api', (_e, method, urlPath, body) => apiRequest(method, urlPath, body));
ipcMain.handle('backend-state', () => ({ ready: backendReady, log: backendLog.slice(-40).join(''), cfg }));
ipcMain.handle('restart-backend', async () => { stopBackend(); backendReady = false; return startBackend(); });
ipcMain.handle('resolve-info', () => resolveQuickInfo());
ipcMain.handle('pick-files', async (_e, opts) => {
  const r = await dialog.showOpenDialog(mainWindow, Object.assign({ properties: ['openFile', 'multiSelections'] }, opts || {}));
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle('pick-folder', async () => {
  const r = await dialog.showOpenDialog(mainWindow, { properties: ['openDirectory', 'createDirectory'] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('open-external', (_e, url) => {
  if (/^https:\/\/(www\.)?epidemicsound\.com\//.test(url)) return shell.openExternal(url);
  return false; // only the Epidemic Sound website is allowed
});
ipcMain.handle('show-item', (_e, p) => shell.showItemInFolder(p));
ipcMain.handle('copy', (_e, text) => { clipboard.writeText(String(text)); return true; });

// ---------------------------------------------------------------- window
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280, height: 860, minWidth: 980, minHeight: 640, backgroundColor: '#1b1b1f',
    title: 'AutoEdit AI', autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false,
                      sandbox: false },
  });
  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  mainWindow.on('closed', () => { mainWindow = null; stopBackend(); });
}

app.whenReady().then(async () => {
  initResolve();
  createWindow();
  const ok = await startBackend();
  if (mainWindow) mainWindow.webContents.send('backend-ready', ok);
});
app.on('window-all-closed', () => { stopBackend(); if (process.platform !== 'darwin') app.quit(); });
app.on('before-quit', stopBackend);
