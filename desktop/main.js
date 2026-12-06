'use strict';
/*
 * CHEYENNE desktop - the shell.
 *
 * Runs the board's own server (frozen into the app) on this machine only, and shows the board in a
 * window. The board is the same code as the web version: nothing in ../web knows it is in an app,
 * apart from one optional menu item that opens the key dialog.
 *
 *   lib/server.js        starts and stops the server
 *   lib/keys.js          the optional API keys: finding them, keeping them, handing them to the server
 *   lib/entitlements.js  which features are on (all of them, today)
 *   lib/updates.js       updates from GitHub releases
 *   lib/zoom.js          how much to enlarge the board on a very large display
 *   setup/               the key dialog shown on first run and from the menu
 */

const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, nativeImage, safeStorage, screen, session, shell } = require('electron');

const config = require('./app-config.json');
const keys = require('./lib/keys');
const { Server, serverCommand } = require('./lib/server');
const entitlementsLib = require('./lib/entitlements');
const updates = require('./lib/updates');
const { automaticZoom, steppedZoom } = require('./lib/zoom');

// A development run keeps its data, and its entry in the system key store, apart from an installed copy's.
if (!app.isPackaged) app.setName('Cheyenne-dev');
if (process.env.CHEYENNE_USER_DATA) app.setPath('userData', path.resolve(process.env.CHEYENNE_USER_DATA));
else if (!app.isPackaged) app.setPath('userData', path.join(app.getPath('appData'), 'Cheyenne-dev'));

// Where saved keys are kept: 'system' encrypts them with the operating system's key store,
// 'file' writes them to a file only this user can read. See desktop/README.md, "Where keys are kept".
const KEY_STORE = ['system', 'file'].includes(process.env.CHEYENNE_KEY_STORE) ? process.env.CHEYENNE_KEY_STORE
  : (config.systemKeyStore === false ? 'file' : 'system');

const APP_FILES = pathToFileURL(__dirname + path.sep).href;
const BACKGROUND = '#010608';
const MIN_WIDTH = 360;
const MIN_HEIGHT = 520;

let store = null;            // keys.KeyStore
let server = null;           // Server
let entitlements = null;
let mainWindow = null;
let setupWindow = null;
let setupSaved = false;
let tray = null;
let quitting = false;
let restarting = false;
let windowState = {};        // { bounds, maximized, zoom, view }

const userFile = (name) => path.join(app.getPath('userData'), name);
const icon = () => nativeImage.createFromPath(path.join(__dirname, 'build', 'icon.png'));

// --------------------------------------------------------------------------- addresses

function boardOrigin() {
  return server && server.port ? `http://127.0.0.1:${server.port}` : null;
}

function isBoardUrl(url) {
  const origin = boardOrigin();
  try {
    return Boolean(origin) && new URL(url).origin === origin;
  } catch (_e) {
    return false;
  }
}

/** Open a web link in the user's own browser. Nothing but http and https ever leaves the app this way. */
function openExternal(url) {
  try {
    const u = new URL(url);
    if (u.protocol === 'https:' || u.protocol === 'http:') shell.openExternal(u.href);
  } catch (_e) { /* not a link */ }
}

// --------------------------------------------------------------------------- window size and zoom

function readWindowState() {
  try {
    windowState = JSON.parse(fs.readFileSync(userFile('window.json'), 'utf8')) || {};
  } catch (_e) {
    windowState = {};
  }
}

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  windowState.maximized = mainWindow.isMaximized();
  if (!windowState.maximized && !mainWindow.isMinimized() && !mainWindow.isFullScreen()) windowState.bounds = mainWindow.getBounds();
  try {
    const u = new URL(mainWindow.webContents.getURL());
    if (isBoardUrl(u.href) && (u.pathname === '/' || u.pathname === '/index.html')) windowState.view = u.search + u.hash;
  } catch (_e) { /* still on the loading page */ }
  try {
    fs.mkdirSync(app.getPath('userData'), { recursive: true });
    fs.writeFileSync(userFile('window.json'), JSON.stringify(windowState));
  } catch (_e) { /* not worth stopping for */ }
}

/** Saved bounds if they still fit on a connected display, otherwise most of the main display. */
function startBounds() {
  const b = windowState.bounds;
  if (b && [b.x, b.y, b.width, b.height].every(Number.isFinite)) {
    const area = screen.getDisplayMatching(b).workArea;
    const visible = b.x < area.x + area.width - 80 && b.x + b.width > area.x + 80 && b.y >= area.y - 10 && b.y < area.y + area.height - 80;
    if (visible) return { x: b.x, y: b.y, width: Math.max(MIN_WIDTH, Math.min(b.width, area.width)), height: Math.max(MIN_HEIGHT, Math.min(b.height, area.height)) };
  }
  const area = screen.getPrimaryDisplay().workArea;
  return { width: Math.max(MIN_WIDTH, Math.min(1600, Math.round(area.width * 0.9))), height: Math.max(MIN_HEIGHT, Math.min(1000, Math.round(area.height * 0.9))) };
}

function applyZoom(win = mainWindow) {
  if (!win || win.isDestroyed()) return;
  const z = Number.isFinite(windowState.zoom) ? windowState.zoom : automaticZoom(...win.getContentSize());
  if (Math.abs(win.webContents.getZoomFactor() - z) > 0.001) win.webContents.setZoomFactor(z);
}

function setManualZoom(step) {
  if (!mainWindow) return;
  if (step === 0) delete windowState.zoom;
  else windowState.zoom = steppedZoom(mainWindow.webContents.getZoomFactor(), step);
  applyZoom();
  saveWindowState();
}

// --------------------------------------------------------------------------- windows

function boardWindowOptions(extra = {}) {
  return {
    backgroundColor: BACKGROUND,
    minWidth: MIN_WIDTH,
    minHeight: MIN_HEIGHT,
    icon: process.platform === 'linux' ? icon() : undefined,
    webPreferences: { preload: path.join(__dirname, 'preload-board.js'), contextIsolation: true, nodeIntegration: false, sandbox: true },
    ...extra,
  };
}

function createMainWindow() {
  const win = new BrowserWindow(boardWindowOptions({ ...startBounds(), title: 'Cheyenne', show: false }));
  if (windowState.maximized) win.maximize();
  win.once('ready-to-show', () => win.show());
  let resizeTimer = null;
  win.on('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => applyZoom(win), 150);
  });
  win.webContents.on('did-finish-load', () => applyZoom(win));
  win.on('close', (event) => {
    saveWindowState();
    if (quitting) return;
    event.preventDefault();
    closeRequested();
  });
  win.on('closed', () => { mainWindow = null; });
  return win;
}

function showMainWindow() {
  if (!mainWindow) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

// Every page in the app: links to the outside open in the user's browser, and no page may be
// taken anywhere but the board and the app's own files.
app.on('web-contents-created', (_event, contents) => {
  contents.setWindowOpenHandler(({ url }) => {
    if (isBoardUrl(url)) return { action: 'allow', overrideBrowserWindowOptions: boardWindowOptions({ width: 1100, height: 760 }) };
    openExternal(url);
    return { action: 'deny' };
  });
  contents.on('will-navigate', (event, url) => {
    if (isBoardUrl(url) || url.startsWith(APP_FILES)) return;
    event.preventDefault();
    openExternal(url);
  });
  contents.on('will-attach-webview', (event) => event.preventDefault());
});

function setPermissions() {
  // What the board uses: desktop notifications for alerts, copying a share card, full screen.
  const allowed = new Set(['notifications', 'clipboard-sanitized-write', 'fullscreen']);
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((contents, permission, callback, details) => {
    callback(allowed.has(permission) && isBoardUrl((details && details.requestingUrl) || contents.getURL()));
  });
  ses.setPermissionCheckHandler((_contents, permission, origin) => allowed.has(permission) && isBoardUrl(origin));
}

// --------------------------------------------------------------------------- the server

async function serverEnv() {
  const needsLook = keys.NAMES.some((name) => !store.has(name));
  const detected = needsLook ? await keys.detect() : {};
  const env = keys.serverEnvironment(process.env, keys.resolve(store, detected));
  env.CHEYENNE_FEATURES = entitlementsLib.enabledList(entitlements);
  return env;
}

function createServer() {
  const { command, args } = serverCommand({ packaged: app.isPackaged, resourcesPath: process.resourcesPath, desktopDir: __dirname });
  const s = new Server({
    command, args,
    cacheDir: userFile('cache'),
    stateDir: userFile('board'),
    logFile: path.join(app.getPath('userData'), 'logs', 'server.log'),
    preferredPort: config.port,
    portTries: config.portTries,
  });
  s.onUnexpectedExit = () => {
    if (quitting || restarting) return;
    serverFailed(new Error(`The part of Cheyenne that fetches data stopped unexpectedly.\n\n${s.logTail(8)}`));
  };
  return s;
}

async function serverFailed(err) {
  if (quitting) return;
  const options = {
    type: 'error', buttons: ['Try again', 'Show the log', 'Quit'], defaultId: 0, cancelId: 2,
    title: 'Cheyenne', message: 'Cheyenne could not start its board.', detail: String((err && err.message) || err).slice(0, 1500),
  };
  for (;;) {
    const r = mainWindow && !mainWindow.isDestroyed() ? await dialog.showMessageBox(mainWindow, options) : await dialog.showMessageBox(options);
    if (r.response === 0) return startBoard();
    if (r.response !== 1) return quit();
    shell.showItemInFolder(server.logFile);
  }
}

/** The page shown while the server starts. On a Mac it explains the key-store question the system may ask. */
function showLoading() {
  const hint = process.platform === 'darwin' && KEY_STORE === 'system' ? { hash: 'mac' } : {};
  return mainWindow.loadFile(path.join(__dirname, 'loading.html'), hint);
}

/** Start the server and show the board. Used at launch and again after the keys change. */
async function startBoard(view) {
  if (!mainWindow) mainWindow = createMainWindow();
  restarting = true;
  try {
    if (!mainWindow.webContents.getURL().startsWith(APP_FILES)) await showLoading();
    await server.stop();
    const url = await server.start(await serverEnv());
    const suffix = typeof view === 'string' ? view : (windowState.view || '');
    await mainWindow.loadURL(url + (/^[?#]/.test(suffix) ? suffix : ''));
  } catch (err) {
    restarting = false;
    if (quitting) return undefined;
    return serverFailed(err);
  }
  restarting = false;
  return undefined;
}

// --------------------------------------------------------------------------- the key dialog

/** Show the key dialog. Resolves to true if the user saved, false if they skipped or closed it. */
function openSetup() {
  if (setupWindow) {
    setupWindow.focus();
    return Promise.resolve(false);
  }
  const area = screen.getPrimaryDisplay().workArea;
  setupSaved = false;
  setupWindow = new BrowserWindow({
    width: Math.min(760, area.width), height: Math.min(860, area.height), minWidth: MIN_WIDTH, minHeight: 420,
    parent: mainWindow || undefined, title: 'Cheyenne: data sources', backgroundColor: BACKGROUND, show: false,
    minimizable: false, maximizable: false, fullscreenable: false,
    icon: process.platform === 'linux' ? icon() : undefined,
    webPreferences: { preload: path.join(__dirname, 'preload-setup.js'), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  setupWindow.setMenuBarVisibility(false);
  setupWindow.once('ready-to-show', () => setupWindow.show());
  setupWindow.loadFile(path.join(__dirname, 'setup', 'setup.html'));
  return new Promise((resolve) => {
    setupWindow.on('closed', async () => {
      setupWindow = null;
      if (!store.setupDone) await store.skip().catch(() => {});     // dismissed: do not ask again
      resolve(setupSaved);
    });
  });
}

/** From the menu or the board: change the keys, then restart the server so it reads them. */
async function changeKeys() {
  if (await openSetup()) {
    saveWindowState();
    await startBoard();
  }
}

const fromSetup = (event) => Boolean(setupWindow) && event.sender === setupWindow.webContents;

ipcMain.handle('setup:load', async (event) => {
  if (!fromSetup(event)) return null;
  const detected = await keys.detect();
  return {
    firstRun: !store.setupDone,
    encrypted: store.encrypted,
    anthropicLogin: keys.hasAnthropicLogin(),
    keys: keys.DEFINITIONS.map((d) => {
      const saved = store.has(d.name);
      const value = saved ? store.values[d.name] : (detected[d.name] || '');
      return { ...d, value, source: value ? (saved ? 'saved' : 'environment') : null, inEnvironment: Boolean(detected[d.name]) && detected[d.name] !== value };
    }),
  };
});

ipcMain.handle('setup:save', async (event, answers) => {
  if (!fromSetup(event) || !answers || typeof answers !== 'object') return { ok: false, errors: {} };
  const cleaned = {};
  const errors = {};
  for (const name of keys.NAMES) {
    cleaned[name] = keys.clean(answers[name]);
    const why = keys.problem(name, cleaned[name]);
    if (why) errors[name] = why;
  }
  if (Object.keys(errors).length) return { ok: false, errors };
  try {
    await store.save(cleaned);
  } catch (err) {
    return { ok: false, errors: {}, message: `The keys could not be saved: ${err.message}` };
  }
  setupSaved = true;
  setImmediate(() => { if (setupWindow) setupWindow.close(); });
  return { ok: true };
});

ipcMain.handle('setup:skip', (event) => {
  if (!fromSetup(event)) return;
  setImmediate(() => { if (setupWindow) setupWindow.close(); });
});

ipcMain.handle('setup:open-link', (event, name) => {
  if (!fromSetup(event)) return;
  const def = keys.DEFINITIONS.find((d) => d.name === name);
  if (def) openExternal(def.url);
});

// What the board's pages may ask for (see preload-board.js).
ipcMain.on('desktop:info', (event) => {
  event.returnValue = { version: app.getVersion(), platform: process.platform, edition: entitlements.edition, features: entitlements.features };
});
ipcMain.on('desktop:open-keys', (event) => { if (isBoardUrl(event.sender.getURL())) changeKeys(); });
ipcMain.on('desktop:check-updates', (event) => { if (isBoardUrl(event.sender.getURL())) updates.check(true); });

// --------------------------------------------------------------------------- closing and quitting

/** How many AIS recording areas are on, as the board's server reports them. 0 if it cannot say. */
async function recordingAreas() {
  if (!mainWindow || !isBoardUrl(mainWindow.webContents.getURL())) return 0;
  const ask = mainWindow.webContents.executeJavaScript(
    "fetch('/api/ais/areas').then((r) => r.ok ? r.json() : null).then((d) => (d && Array.isArray(d.areas) ? d.areas.length : 0)).catch(() => 0)", true);
  const timeout = new Promise((resolve) => setTimeout(() => resolve(0), 1500));
  try {
    return Number(await Promise.race([ask, timeout])) || 0;
  } catch (_e) {
    return 0;
  }
}

/**
 * Closing the window quits the app, as people expect of a single-window program. The exception is
 * AIS recording, which exists to run unattended: then the user chooses.
 */
async function closeRequested() {
  if (setupWindow) return setupWindow.focus();          // answer the key dialog first
  const areas = await recordingAreas();
  if (!areas) return quit();
  const r = await dialog.showMessageBox(mainWindow, {
    type: 'question', buttons: ['Keep recording in the background', 'Stop recording and quit', 'Cancel'], defaultId: 0, cancelId: 2,
    title: 'Cheyenne', message: `AIS recording is on in ${areas} area${areas === 1 ? '' : 's'}.`,
    detail: 'Recording only runs while Cheyenne is open. Keep it running in the background to go on recording ship positions, or quit to stop.',
  });
  if (r.response === 1) return quit();
  if (r.response === 0) runInBackground();
}

function runInBackground() {
  if (!mainWindow) return;
  if (process.platform === 'linux') return mainWindow.minimize();      // a tray icon is not shown on every Linux desktop
  mainWindow.hide();
  if (process.platform === 'darwin' || tray) return;                   // on a Mac the Dock icon brings it back
  tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'build', 'tray.png')));
  tray.setToolTip('Cheyenne is recording AIS');
  tray.setContextMenu(Menu.buildFromTemplate([{ label: 'Open Cheyenne', click: showMainWindow }, { type: 'separator' }, { label: 'Quit', click: quit }]));
  tray.on('click', showMainWindow);
}

function quit() {
  quitting = true;
  app.quit();
}

// --------------------------------------------------------------------------- menu

function buildMenu() {
  const mac = process.platform === 'darwin';
  const appItems = [
    { label: 'API Keys…', accelerator: 'CmdOrCtrl+,', click: changeKeys },
    { label: 'Check for Updates…', click: () => updates.check(true) },
  ];
  const template = [
    ...(mac ? [{
      label: app.name,
      submenu: [{ role: 'about' }, { type: 'separator' }, ...appItems, { type: 'separator' }, { role: 'services' }, { type: 'separator' },
        { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }, { label: 'Quit Cheyenne', accelerator: 'Cmd+Q', click: quit }],
    }] : [{
      label: 'File',
      submenu: [...appItems, { type: 'separator' }, { label: 'Quit', accelerator: 'Ctrl+Q', click: quit }],
    }]),
    { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    {
      label: 'View',
      submenu: [
        { label: 'Reload the Board', accelerator: 'CmdOrCtrl+R', click: () => { if (mainWindow) mainWindow.webContents.reload(); } },
        { type: 'separator' },
        { label: 'Larger', accelerator: 'CmdOrCtrl+Plus', click: () => setManualZoom(0.1) },
        { label: 'Larger', accelerator: 'CmdOrCtrl+=', visible: false, acceleratorWorksWhenHidden: true, click: () => setManualZoom(0.1) },
        { label: 'Smaller', accelerator: 'CmdOrCtrl+-', click: () => setManualZoom(-0.1) },
        { label: 'Automatic Size', accelerator: 'CmdOrCtrl+0', click: () => setManualZoom(0) },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        ...(app.isPackaged ? [] : [{ type: 'separator' }, { role: 'toggleDevTools' }]),
      ],
    },
    { role: 'windowMenu' },
    {
      role: 'help',
      submenu: [
        { label: 'Cheyenne on GitHub', click: () => openExternal(config.projectPage) },
        { label: 'Show the Data Folder', click: () => shell.openPath(app.getPath('userData')) },
        { label: 'Show the Log', click: () => shell.showItemInFolder(server.logFile) },
        ...(mac ? [] : [{ type: 'separator' }, { role: 'about' }]),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// --------------------------------------------------------------------------- start

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => (setupWindow ? setupWindow.focus() : showMainWindow()));

  app.whenReady().then(async () => {
    if (process.platform === 'win32') app.setAppUserModelId('io.github.mjcruickshank.cheyenne');
    app.setAboutPanelOptions({
      applicationName: 'Cheyenne', applicationVersion: app.getVersion(), copyright: 'Copyright (c) 2026 Michael Cruickshank. MIT License.',
      website: config.projectPage, iconPath: path.join(__dirname, 'build', 'icon.png'),
    });
    entitlements = entitlementsLib.load(app.getPath('userData'));
    readWindowState();
    server = createServer();
    setPermissions();
    buildMenu();
    // The window comes first. Reading saved keys can make the system ask the user for permission
    // (macOS does, after an update to an unsigned build), and that must not happen with nothing on screen.
    mainWindow = createMainWindow();
    await showLoading();
    store = await new keys.KeyStore(userFile('keys.json'), {
      // On Linux with no keyring, "encryption" is a fixed, published key: say plainly that it is a plain file.
      available: async () => KEY_STORE === 'system'
        && (process.platform !== 'linux' || safeStorage.getSelectedStorageBackend() !== 'basic_text')
        && await safeStorage.isAsyncEncryptionAvailable(),
      encrypt: (text) => safeStorage.encryptStringAsync(text),
      decrypt: async (buffer) => (await safeStorage.decryptStringAsync(buffer)).result,
    }).init();
    if (quitting) return;
    if (!store.setupDone) await openSetup();
    if (quitting) return;
    await startBoard();
    updates.init(config, () => mainWindow);
  });

  app.on('activate', () => {
    if (mainWindow) showMainWindow();
  });
  app.on('before-quit', () => { quitting = true; });
  app.on('window-all-closed', () => {
    // Deliberately nothing: on first run the key dialog closes before the board's window opens.
    // quit() and closeRequested() decide when the app ends.
  });
  app.on('will-quit', () => { if (server) server.killNow(); });
}
