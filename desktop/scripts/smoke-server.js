'use strict';
/*
 * Checks the frozen server on the system it was built on: it starts, serves the board, and stops
 * when its parent lets go of it. Run after `npm run build:server`:  node scripts/smoke-server.js
 */

const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { Server } = require('../lib/server');

const desktop = path.dirname(__dirname);
const exe = path.join(desktop, 'server-dist', 'cheyenne-server', process.platform === 'win32' ? 'cheyenne-server.exe' : 'cheyenne-server');

function fetchText(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (d) => { body += d; });
      res.on('end', () => resolve({ status: res.statusCode, body }));
    }).on('error', reject);
  });
}

(async () => {
  if (!fs.existsSync(exe)) throw new Error(`${exe} is missing: run npm run build:server first`);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cheyenne-smoke-'));
  const server = new Server({
    command: exe, args: [], cacheDir: path.join(dir, 'cache'), stateDir: path.join(dir, 'state'),
    logFile: path.join(dir, 'logs', 'server.log'), preferredPort: 48700, portTries: 50,
  });
  let unexpected = null;
  server.onUnexpectedExit = (err) => { unexpected = err; };
  try {
    const url = await server.start(process.env, { readyTimeoutMs: 180000 });
    const page = await fetchText(url);
    if (page.status !== 200 || !page.body.includes('CHEYENNE')) throw new Error(`the board page did not load (HTTP ${page.status})`);
    for (const file of ['js/main.js', 'js/desktop.js', 'css/board.css', 'catalog.json', 'vendor/maplibre-gl.js']) {
      const r = await fetchText(url + file);
      if (r.status !== 200 || !r.body.length) throw new Error(`${file} did not load (HTTP ${r.status})`);
    }
    const api = await fetchText(url + 'api/status');
    if (api.status !== 403) throw new Error(`the API answered a request without the board's cookie (HTTP ${api.status})`);
    if (!fs.existsSync(path.join(dir, 'cache', 'session-token'))) throw new Error('the server did not use the cache folder it was given');
    const t0 = Date.now();
    await server.stop();
    if (server.child) throw new Error('the server is still running after stop()');
    if (unexpected) throw unexpected;
    console.log(`Frozen server OK on ${process.platform}/${process.arch}: served the board on port ${server.port}, stopped in ${Date.now() - t0} ms.`);
  } catch (err) {
    console.error(`Frozen server check FAILED: ${err.message}\n--- server log ---\n${server.logTail(30)}`);
    server.killNow();
    process.exit(1);
  }
})();
