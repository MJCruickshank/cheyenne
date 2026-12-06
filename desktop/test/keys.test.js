'use strict';
/* Tests of the key handling that need no Electron: run with `npm test` (node --test). */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const keys = require('../lib/keys');
const { serverCommand, choosePort, portFree } = require('../lib/server');
const entitlements = require('../lib/entitlements');

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'cheyenne-keys-'));

// A stand-in for safeStorage: reversible, and visibly not the plain text.
const fakeCrypto = (available = true) => ({
  available: async () => available,
  encrypt: async (text) => Buffer.from('ENC:' + [...text].reverse().join('')),
  decrypt: async (buffer) => {
    const s = buffer.toString();
    if (!s.startsWith('ENC:')) throw new Error('not ours');
    return [...s.slice(4)].reverse().join('');
  },
});

test('every definition says what is gained and lost', () => {
  assert.equal(new Set(keys.NAMES).size, keys.NAMES.length);
  for (const d of keys.DEFINITIONS) {
    for (const field of ['name', 'title', 'purpose', 'withKey', 'without', 'how', 'url']) assert.ok(d[field], `${d.name}.${field}`);
    assert.match(d.url, /^https:\/\//);
  }
  for (const name of ['AISSTREAM_API_KEY', 'OPENWATERS_TOKEN', 'PELYR_API_KEY', 'ANTHROPIC_API_KEY', 'EARTHDATA_TOKEN', 'AIS_LOGGER_URL']) {
    assert.ok(keys.NAMES.includes(name), name);
  }
});

test('parseEnvDump reads only the wanted names, between the markers', () => {
  const text = [
    'Last login: noise', 'OPENWATERS_TOKEN=before-the-marker', '__CHEYENNE_ENV_START__',
    'PATH=/usr/bin', 'OPENWATERS_TOKEN=ak1.abc=def', 'EARTHDATA_TOKEN=  eyJ0.x.y  ', 'PELYR_API_KEY=', 'SECRET_OTHER=nope',
    '__CHEYENNE_ENV_END__', 'AISSTREAM_API_KEY=after-the-marker',
  ].join('\n');
  assert.deepEqual(keys.parseEnvDump(text), { OPENWATERS_TOKEN: 'ak1.abc=def', EARTHDATA_TOKEN: 'eyJ0.x.y' });
  assert.deepEqual(keys.parseEnvDump('no markers at all\nOPENWATERS_TOKEN=x'), {});
});

test('detect prefers this process, then asks the shell', { skip: process.platform === 'win32' }, async () => {
  const dir = tmp();
  const shell = path.join(dir, 'fakesh');
  fs.writeFileSync(shell, '#!/bin/sh\necho __CHEYENNE_ENV_START__\necho PELYR_API_KEY=from-shell\necho OPENWATERS_TOKEN=shell-loses\necho __CHEYENNE_ENV_END__\n', { mode: 0o755 });
  const found = await keys.detect({ env: { SHELL: shell, OPENWATERS_TOKEN: ' from-process ', PATH: process.env.PATH }, platform: 'linux' });
  assert.deepEqual(found, { OPENWATERS_TOKEN: 'from-process', PELYR_API_KEY: 'from-shell' });
});

test('a shell that fails or hangs finds nothing and does not block', { skip: process.platform === 'win32' }, async () => {
  assert.deepEqual(await keys.shellEnvironment({ env: { SHELL: '/nonexistent/shell' }, platform: 'linux' }), {});
  const dir = tmp();
  const shell = path.join(dir, 'slowsh');
  fs.writeFileSync(shell, '#!/bin/sh\nsleep 30\n', { mode: 0o755 });
  const t0 = Date.now();
  assert.deepEqual(await keys.shellEnvironment({ env: { SHELL: shell, PATH: process.env.PATH }, platform: 'linux', timeoutMs: 400 }), {});
  assert.ok(Date.now() - t0 < 5000);
  assert.deepEqual(await keys.shellEnvironment({ platform: 'win32' }), {});
});

test('clean and problem', () => {
  assert.equal(keys.clean('  abc \n second line'), 'abc');
  assert.equal(keys.clean(null), '');
  assert.equal(keys.problem('PELYR_API_KEY', ''), null);
  assert.equal(keys.problem('PELYR_API_KEY', 'abc123'), null);
  assert.ok(keys.problem('PELYR_API_KEY', 'abc 123'));
  assert.equal(keys.problem('AIS_LOGGER_URL', 'http://127.0.0.1:8650'), null);
  assert.ok(keys.problem('AIS_LOGGER_URL', 'not a url'));
  assert.ok(keys.problem('AIS_LOGGER_URL', 'ftp://example.org'));
});

test('the store keeps values encrypted and reads them back', async () => {
  const file = path.join(tmp(), 'nested', 'keys.json');
  const store = await new keys.KeyStore(file, fakeCrypto()).init();
  assert.equal(store.setupDone, false);
  assert.equal(store.encrypted, true);
  await store.save({ OPENWATERS_TOKEN: ' ak1.secret ', PELYR_API_KEY: '', NOT_A_KEY: 'ignored' });
  const onDisk = fs.readFileSync(file, 'utf8');
  assert.ok(!onDisk.includes('ak1.secret'), 'the value must not be on disk in the clear');
  assert.ok(!onDisk.includes('NOT_A_KEY'));
  if (process.platform !== 'win32') assert.equal(fs.statSync(file).mode & 0o777, 0o600);

  const again = await new keys.KeyStore(file, fakeCrypto()).init();
  assert.equal(again.setupDone, true);
  assert.equal(again.values.OPENWATERS_TOKEN, 'ak1.secret');
  assert.equal(again.values.PELYR_API_KEY, '');
  assert.equal(again.has('ANTHROPIC_API_KEY'), false);
});

test('without system encryption the store still works, in a private file', async () => {
  const file = path.join(tmp(), 'keys.json');
  const store = await new keys.KeyStore(file, fakeCrypto(false)).init();
  assert.equal(store.encrypted, false);
  await store.save({ EARTHDATA_TOKEN: 'tok' });
  assert.equal((await new keys.KeyStore(file, fakeCrypto(false)).init()).values.EARTHDATA_TOKEN, 'tok');
});

test('a value that can no longer be decrypted counts as not saved', async () => {
  const file = path.join(tmp(), 'keys.json');
  fs.writeFileSync(file, JSON.stringify({ version: 1, setupDone: true, keys: { PELYR_API_KEY: { enc: Buffer.from('garbage').toString('base64') }, EARTHDATA_TOKEN: { plain: 'ok' } } }));
  const store = await new keys.KeyStore(file, fakeCrypto()).init();
  assert.equal(store.has('PELYR_API_KEY'), false);
  assert.equal(store.values.EARTHDATA_TOKEN, 'ok');
  assert.equal(store.setupDone, true);
});

test('skip marks set-up done and keeps using the environment', async () => {
  const file = path.join(tmp(), 'keys.json');
  const store = await new keys.KeyStore(file, fakeCrypto()).init();
  await store.skip();
  const again = await new keys.KeyStore(file, fakeCrypto()).init();
  assert.equal(again.setupDone, true);
  assert.deepEqual(keys.resolve(again, { PELYR_API_KEY: 'env' }), { PELYR_API_KEY: 'env' });
});

test('a saved value wins over the environment, and a saved empty value switches the key off', async () => {
  const store = await new keys.KeyStore(path.join(tmp(), 'keys.json'), fakeCrypto()).init();
  await store.save({ OPENWATERS_TOKEN: 'saved', PELYR_API_KEY: '' });
  const resolved = keys.resolve(store, { OPENWATERS_TOKEN: 'env', PELYR_API_KEY: 'env', EARTHDATA_TOKEN: 'env' });
  assert.deepEqual(resolved, { OPENWATERS_TOKEN: 'saved', EARTHDATA_TOKEN: 'env' });
  const env = keys.serverEnvironment({ PATH: '/bin', PELYR_API_KEY: 'inherited', OPENWATERS_TOKEN: 'inherited' }, resolved);
  assert.deepEqual(env, { PATH: '/bin', OPENWATERS_TOKEN: 'saved', EARTHDATA_TOKEN: 'env' });
});

test('an Anthropic login is found in its config folder', () => {
  const dir = tmp();
  assert.equal(keys.hasAnthropicLogin({ env: { ANTHROPIC_CONFIG_DIR: dir } }), false);
  fs.mkdirSync(path.join(dir, 'configs'));
  fs.writeFileSync(path.join(dir, 'configs', 'default.json'), '{}');
  assert.equal(keys.hasAnthropicLogin({ env: { ANTHROPIC_CONFIG_DIR: dir } }), true);
  const home = tmp();
  fs.mkdirSync(path.join(home, '.config', 'anthropic', 'configs'), { recursive: true });
  fs.writeFileSync(path.join(home, '.config', 'anthropic', 'configs', 'work.json'), '{}');
  assert.equal(keys.hasAnthropicLogin({ env: {}, platform: 'darwin', home }), true);
});

test('the packaged app runs the frozen server from its resources', () => {
  const mac = serverCommand({ packaged: true, resourcesPath: '/Apps/Cheyenne.app/Contents/Resources', desktopDir: '/x', platform: 'darwin' });
  assert.equal(mac.command, path.join('/Apps/Cheyenne.app/Contents/Resources', 'server', 'cheyenne-server'));
  assert.deepEqual(mac.args, []);
  const win = serverCommand({ packaged: true, resourcesPath: 'C:\\Cheyenne\\resources', desktopDir: 'x', platform: 'win32' });
  assert.ok(win.command.endsWith('cheyenne-server.exe'));
  const dev = serverCommand({ packaged: false, resourcesPath: '', desktopDir: path.join(tmp(), 'desktop'), env: { CHEYENNE_PYTHON: '/usr/bin/python3' }, platform: 'linux' });
  assert.equal(dev.command, '/usr/bin/python3');
  assert.ok(dev.args[0].endsWith('server_entry.py'));
});

test('choosePort skips a port that is taken', async () => {
  const net = require('node:net');
  const taken = net.createServer();
  await new Promise((r) => taken.listen(0, '127.0.0.1', r));
  const port = taken.address().port;
  assert.equal(await portFree(port), false);
  const chosen = await choosePort(port, 10);
  assert.ok(chosen > port && chosen < port + 10);
  await new Promise((r) => taken.close(r));
});

test('every feature of the free edition is on', () => {
  const e = entitlements.load(tmp());
  assert.equal(e.edition, 'free');
  assert.ok(Object.keys(e.features).length >= 1);
  assert.ok(Object.values(e.features).every(Boolean));
  assert.equal(entitlements.enabledList(e), Object.keys(e.features).join(','));
  assert.throws(() => { e.features.board = false; });
});

test('the board is enlarged only where there is far more room than it was drawn for', () => {
  const { automaticZoom, steppedZoom } = require('../lib/zoom');
  assert.equal(automaticZoom(1366, 768), 1);          // small laptop
  assert.equal(automaticZoom(1920, 1080), 1);
  assert.equal(automaticZoom(2048, 1100), 1);         // a little more room: leave it alone
  assert.equal(automaticZoom(2560, 1440), 1.35);      // 1440p at 100%
  assert.equal(automaticZoom(3440, 1440), 1.35);      // ultrawide: the height decides
  assert.equal(automaticZoom(3840, 2160), 1.5);       // 4K at 100%: capped
  assert.equal(automaticZoom(360, 520), 1);           // never shrunk
  assert.equal(automaticZoom(0, 0), 1);
  assert.equal(steppedZoom(1, 0.1), 1.1);
  assert.equal(steppedZoom(2.5, 0.1), 2.5);
  assert.equal(steppedZoom(0.6, -0.1), 0.6);
});
