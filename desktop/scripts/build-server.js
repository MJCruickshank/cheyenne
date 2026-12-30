'use strict';
/*
 * Freezes the board's server into server-dist/cheyenne-server with PyInstaller, for this system and
 * processor. PyInstaller cannot build for another system, which is why the installers are built on
 * each one (see .github/workflows/desktop.yml).
 *
 * Uses the Python in CHEYENNE_BUILD_PYTHON, else desktop/.venv-build, else python3 / python. That
 * Python needs requirements-build.txt installed.
 */

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const desktop = path.dirname(__dirname);
const win = process.platform === 'win32';
const venv = path.join(desktop, '.venv-build', win ? 'Scripts' : 'bin', win ? 'python.exe' : 'python');
const python = process.env.CHEYENNE_BUILD_PYTHON || (fs.existsSync(venv) ? venv : (win ? 'python' : 'python3'));

for (const dir of ['server-dist', 'server-build']) fs.rmSync(path.join(desktop, dir), { recursive: true, force: true });

console.log(`Freezing the server with ${python}`);
const run = spawnSync(python, ['-m', 'PyInstaller', '--noconfirm', '--log-level', 'WARN',
  '--distpath', 'server-dist', '--workpath', 'server-build', 'cheyenne-server.spec'],
  { cwd: desktop, stdio: 'inherit', env: { ...process.env, PYTHONHASHSEED: '0' } });
if (run.error) {
  console.error(`Could not run ${python}: ${run.error.message}\nCreate the build environment first:\n` +
    '  python3 -m venv .venv-build && .venv-build/bin/pip install -r requirements-build.txt');
  process.exit(1);
}
if (run.status !== 0) process.exit(run.status || 1);

const exe = path.join(desktop, 'server-dist', 'cheyenne-server', win ? 'cheyenne-server.exe' : 'cheyenne-server');
if (!fs.existsSync(exe)) {
  console.error(`PyInstaller finished but ${exe} is missing.`);
  process.exit(1);
}
if (!fs.existsSync(path.join(desktop, 'server-dist', 'cheyenne-server', '_internal', 'web', 'index.html'))) {
  console.error('The frozen server does not contain the board (web/index.html).');
  process.exit(1);
}
console.log(`Server ready: ${exe}`);
