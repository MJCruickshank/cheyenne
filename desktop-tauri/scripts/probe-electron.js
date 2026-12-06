'use strict';
/* Runs the trial's probe (src-tauri/src/probe.js) in Electron, for comparison with the Tauri app on
   the same machine. Start it with the Electron of ../desktop:
     ../desktop/node_modules/.bin/electron scripts/probe-electron.js <result.json>
   CHEYENNE_PYTHON names the Python that runs the server (default: the board's .venv). */

const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');

const HOST = '127.0.0.1';
const PORT = 48662;
const repo = path.join(__dirname, '..', '..');
const resultFile = path.resolve(process.argv[process.argv.length - 1]);
const probe = fs.readFileSync(path.join(__dirname, '..', 'src-tauri', 'src', 'probe.js'), 'utf8').replace('__REPORT_URL__', '');

const ready = () => new Promise((resolve) => {
  http.get({ host: HOST, port: PORT, path: '/' }, (res) => { res.resume(); resolve(res.statusCode === 200); }).on('error', () => resolve(false));
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (process.platform === 'linux') app.commandLine.appendSwitch('no-sandbox');
app.setPath('userData', fs.mkdtempSync(path.join(os.tmpdir(), 'cheyenne-probe-')));

app.whenReady().then(async () => {
  const data = app.getPath('userData');
  const python = process.env.CHEYENNE_PYTHON
    || path.join(repo, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const server = spawn(python, [path.join(repo, 'desktop', 'server_entry.py'), '--host', HOST, '--port', String(PORT)], {
    env: { ...process.env, CHEYENNE_DESKTOP: '1', CHEYENNE_CACHE: path.join(data, 'cache'), CHEYENNE_STATE: path.join(data, 'board') },
    stdio: ['pipe', 'ignore', 'inherit'],
  });
  let code = 1;
  try {
    for (let i = 0; i < 480 && !(await ready()); i += 1) await sleep(250);
    const win = new BrowserWindow({ width: 1440, height: 900, useContentSize: false });
    await win.loadURL(`http://${HOST}:${PORT}/`);
    const out = await win.webContents.executeJavaScript(probe, true);
    out.shell = `Electron ${process.versions.electron}, Chromium ${process.versions.chrome}`;
    fs.writeFileSync(resultFile, JSON.stringify(out));
    code = 0;
  } catch (e) {
    console.error(e);
  }
  server.stdin.end();
  server.kill();
  app.exit(code);
});
