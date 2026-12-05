'use strict';
/*
 * Starts and stops the board's server (the Python program in the repository root, frozen into the
 * app by PyInstaller) and waits until it answers.
 *
 * The server is always bound to 127.0.0.1. It is given the same port every run when it can be,
 * because the board keeps its settings and annotations in browser storage, and browser storage
 * belongs to an address including its port.
 */

const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');
const { spawn } = require('child_process');

const HOST = '127.0.0.1';
const LOG_MAX_BYTES = 2 * 1024 * 1024;

/** True if nothing is listening on the port. */
function portFree(port) {
  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once('error', () => resolve(false));
    probe.once('listening', () => probe.close(() => resolve(true)));
    probe.listen(port, HOST);
  });
}

/** The first free port from `first`, trying `tries` in a row; the same order every run. */
async function choosePort(first, tries) {
  for (let p = first; p < first + tries; p++) {
    if (await portFree(p)) return p;
  }
  throw new Error(`No free port between ${first} and ${first + tries - 1}. Another program is using them.`);
}

/** The command that runs the server: the frozen program in a packaged app, Python on server_entry.py otherwise. */
function serverCommand({ packaged, resourcesPath, desktopDir, env = process.env, platform = process.platform }) {
  const exe = platform === 'win32' ? 'cheyenne-server.exe' : 'cheyenne-server';
  if (packaged) return { command: path.join(resourcesPath, 'server', exe), args: [] };
  const frozen = path.join(desktopDir, 'server-dist', 'cheyenne-server', exe);
  if (env.CHEYENNE_USE_FROZEN && fs.existsSync(frozen)) return { command: frozen, args: [] };
  const root = path.dirname(desktopDir);
  const venv = platform === 'win32' ? path.join(root, '.venv', 'Scripts', 'python.exe') : path.join(root, '.venv', 'bin', 'python');
  const python = env.CHEYENNE_PYTHON || (fs.existsSync(venv) ? venv : (platform === 'win32' ? 'python' : 'python3'));
  return { command: python, args: [path.join(desktopDir, 'server_entry.py')] };
}

function get(url, timeoutMs) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      res.resume();
      res.on('end', () => resolve(res.statusCode));
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
  });
}

class Server {
  /**
   * @param {object} o
   * @param {string} o.command, o.args      what to run (see serverCommand)
   * @param {string} o.cacheDir, o.stateDir  where the server keeps its cache and its data
   * @param {string} o.logFile               the server's output goes here
   * @param {number} o.preferredPort, o.portTries   the port to use, and how many after it to try if it is taken
   */
  constructor(o) {
    Object.assign(this, o);
    this.child = null;
    this.port = null;
    this.exited = null;        // Promise, resolved when the running child has gone
    this.onUnexpectedExit = null;
    this.stopping = false;
  }

  get url() {
    return `http://${HOST}:${this.port}/`;
  }

  logTail(lines = 12) {
    try {
      return fs.readFileSync(this.logFile, 'utf8').trim().split(/\r?\n/).slice(-lines).join('\n');
    } catch (_e) {
      return '';
    }
  }

  /** Start the server with this environment and resolve once the board answers. */
  async start(env, { readyTimeoutMs = 120000 } = {}) {
    if (this.child) throw new Error('server already running');
    for (const dir of [this.cacheDir, this.stateDir, path.dirname(this.logFile)]) fs.mkdirSync(dir, { recursive: true });
    try {
      if (fs.statSync(this.logFile).size > LOG_MAX_BYTES) fs.renameSync(this.logFile, this.logFile + '.old');
    } catch (_e) { /* no log yet */ }
    this.port = await choosePort(this.preferredPort, this.portTries);
    const log = fs.openSync(this.logFile, 'a');
    fs.writeSync(log, `\n--- ${new Date().toISOString()} starting ${path.basename(this.command)} on port ${this.port}\n`);
    this.stopping = false;
    const child = spawn(this.command, [...this.args, '--host', HOST, '--port', String(this.port)], {
      env: {
        ...env,
        CHEYENNE_DESKTOP: '1',
        CHEYENNE_CACHE: this.cacheDir,
        CHEYENNE_STATE: this.stateDir,
        PYTHONUNBUFFERED: '1',
        PYTHONIOENCODING: 'utf-8',
      },
      stdio: ['pipe', log, log],       // stdin stays open: the server stops when it closes
      windowsHide: true,
    });
    fs.closeSync(log);
    this.child = child;
    let failed = null;
    this.exited = new Promise((resolve) => {
      child.once('error', (e) => { failed = e; resolve(); });
      child.once('exit', (code, signal) => {
        failed = failed || new Error(`the server stopped (${signal || 'code ' + code})`);
        resolve();
      });
    }).then(() => {
      const unexpected = this.child === child && !this.stopping;
      if (this.child === child) this.child = null;
      if (unexpected && this.onUnexpectedExit) this.onUnexpectedExit(failed);
    });
    child.stdin.on('error', () => {});

    const deadline = Date.now() + readyTimeoutMs;
    while (Date.now() < deadline) {
      if (this.child !== child) throw new Error(`${failed ? failed.message : 'The server stopped'} while starting.\n\n${this.logTail()}`);
      try {
        if (await get(this.url, 2000) === 200) return this.url;
      } catch (_e) { /* not up yet */ }
      await new Promise((r) => setTimeout(r, 250));
    }
    await this.stop();
    throw new Error(`The server did not answer within ${Math.round(readyTimeoutMs / 1000)} seconds.\n\n${this.logTail()}`);
  }

  /** Stop the server and resolve when it has gone. Safe to call when it is not running. */
  async stop() {
    const child = this.child;
    if (!child) return;
    this.stopping = true;
    try { child.stdin.end(); } catch (_e) { /* already closed */ }        // the polite way: see server_entry.py
    const gone = this.exited;
    const timer = setTimeout(() => { try { child.kill(); } catch (_e) { /* gone */ } }, 1500);
    const hard = setTimeout(() => { try { child.kill('SIGKILL'); } catch (_e) { /* gone */ } }, 5000);
    await gone;
    clearTimeout(timer);
    clearTimeout(hard);
  }

  /** Stop at once, without waiting: for the moment the app itself is exiting. */
  killNow() {
    this.stopping = true;
    if (this.child) {
      try { this.child.kill(); } catch (_e) { /* gone */ }
    }
  }
}

module.exports = { Server, serverCommand, choosePort, portFree, HOST };
