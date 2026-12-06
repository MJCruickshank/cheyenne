'use strict';
/*
 * The optional API keys: what each one is for, where to find it on this computer, and how the app
 * keeps it. The server reads every key from its environment when it starts (see the README,
 * "Optional extras"), so the shell's whole job is to put the right values there.
 *
 * Nothing here needs Electron: the caller passes in the encryption it has (Electron's safeStorage),
 * which keeps this file testable with plain Node.
 */

const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFile } = require('child_process');

/** Every setting the first-run dialog asks for, in the order shown. */
const DEFINITIONS = [
  {
    name: 'AISSTREAM_API_KEY',
    title: 'aisstream.io',
    purpose: 'Ships worldwide',
    withKey: 'Live ship positions from the only whole-globe AIS feed.',
    without: 'Ships show only in Finnish waters and, when zoomed in, where Open Waters has receivers (mostly Norway and the Nordics).',
    how: 'Free. Sign in at aisstream.io with GitHub and create a key.',
    url: 'https://aisstream.io',
    secret: true,
  },
  {
    name: 'OPENWATERS_TOKEN',
    title: 'Open Waters',
    purpose: 'A wider ship view',
    withKey: 'The Open Waters ship feed covers a view four times larger (400 square degrees instead of 100).',
    without: 'Open Waters still works, over a smaller area around the middle of the map.',
    how: 'Free, no account. Personal, non-commercial use.',
    url: 'https://openwaters.io/ais/token/',
    secret: true,
  },
  {
    name: 'PELYR_API_KEY',
    title: 'Pelyr',
    purpose: 'An extra ship feed',
    withKey: 'Adds ships heard by Pelyr’s community receivers.',
    without: 'This feed stays off. The other ship feeds are not affected.',
    how: 'Free. The key needs the “stream” capability. Personal use only: Pelyr forbids passing its data on.',
    url: 'https://dashboard.pelyr.com/stream',
    secret: true,
  },
  {
    name: 'ANTHROPIC_API_KEY',
    title: 'Anthropic',
    purpose: 'Places Intel reports on the map',
    withKey: 'Telegram posts in the Intel tab are read by Claude and placed on the map with a short English summary. Costs about $0.09 per 1,000 posts, with a daily cap you can change (default $0.65).',
    without: 'The Intel tab still lists posts, but only the few that contain written coordinates appear on the map.',
    how: 'Create a key in the Claude Console. Usage is billed to your Anthropic account.',
    url: 'https://platform.claude.com/settings/keys',
    secret: true,
  },
  {
    name: 'EARTHDATA_TOKEN',
    title: 'NASA Earthdata',
    purpose: 'NISAR change detection',
    withKey: 'Coherent change detection can read NISAR radar products, to map where the ground was disturbed between two passes.',
    without: 'The board lists NISAR scenes but cannot read them, so change detection is unavailable.',
    how: 'Free. Register, sign in once at search.asf.alaska.edu, then use Generate Token on your profile. Tokens last 60 days.',
    url: 'https://urs.earthdata.nasa.gov',
    secret: true,
  },
  {
    name: 'AIS_LOGGER_URL',
    title: 'AIS logger address',
    purpose: 'Weeks of ship history (advanced)',
    withKey: 'Ship history from an AIS logger you run yourself: past positions, longer tracks and wider dark-vessel comparison.',
    without: 'Nothing is lost for most people. The board uses its own live feeds and recordings.',
    how: 'Only if you run your own logger. For example http://127.0.0.1:8650',
    url: 'https://github.com/MJCruickshank/cheyenne#using-an-ais-logger',
    secret: false,
    advanced: true,
  },
];

const NAMES = DEFINITIONS.map((d) => d.name);

// --------------------------------------------------------------------------- finding keys

/** Wanted NAME=value pairs from the text a shell prints for `env`, between the two markers. */
function parseEnvDump(text, names = NAMES) {
  const found = {};
  const start = text.indexOf('__CHEYENNE_ENV_START__');
  const end = text.lastIndexOf('__CHEYENNE_ENV_END__');
  if (start < 0 || end < start) return found;
  for (const line of text.slice(start, end).split(/\r?\n/)) {
    const eq = line.indexOf('=');
    if (eq <= 0) continue;
    const name = line.slice(0, eq);
    const value = line.slice(eq + 1).trim();
    if (names.includes(name) && value) found[name] = value;
  }
  return found;
}

/**
 * Variables set in the user's shell start-up files (~/.zshrc and the like). An app opened from the
 * Dock or a desktop launcher does not inherit those, so the user's own shell is asked once.
 * Resolves to {} on Windows (variables set there reach every app), on any failure and on timeout.
 */
function shellEnvironment({ platform = process.platform, env = process.env, timeoutMs = 5000 } = {}) {
  if (platform === 'win32') return Promise.resolve({});
  const shell = env.SHELL || (platform === 'darwin' ? '/bin/zsh' : '/bin/bash');
  const known = /(^|\/)(zsh|bash|fish)$/.test(shell);
  const script = 'echo __CHEYENNE_ENV_START__; env; echo __CHEYENNE_ENV_END__';
  return new Promise((resolve) => {
    let done = false;
    const finish = (value) => { if (!done) { done = true; resolve(value); } };
    try {
      const child = execFile(shell, [known ? '-ilc' : '-lc', script], {
        timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024, windowsHide: true,
        env: { ...env, DISABLE_AUTO_UPDATE: 'true', CHEYENNE_ENV_PROBE: '1' },
      }, (_err, stdout) => finish(parseEnvDump(String(stdout || ''))));
      if (child.stdin) child.stdin.end();
      child.on('error', () => finish({}));
    } catch (_e) {
      finish({});
    }
  });
}

/** Every key found in the environment: this process's own, then the user's shell. */
async function detect(options = {}) {
  const env = options.env || process.env;
  const found = {};
  for (const name of NAMES) {
    const value = (env[name] || '').trim();
    if (value) found[name] = value;
  }
  if (NAMES.some((name) => !found[name])) {
    const fromShell = await shellEnvironment(options);
    for (const name of NAMES) if (!found[name] && fromShell[name]) found[name] = fromShell[name];
  }
  return found;
}

/** True if an Anthropic login made with `ant auth login` is on this computer: no key is needed then. */
function hasAnthropicLogin({ env = process.env, platform = process.platform, home = os.homedir() } = {}) {
  let dir = (env.ANTHROPIC_CONFIG_DIR || '').trim();
  if (!dir) dir = platform === 'win32' && env.APPDATA ? path.join(env.APPDATA, 'Anthropic') : path.join(home, '.config', 'anthropic');
  try {
    return fs.readdirSync(path.join(dir, 'configs')).some((f) => f.endsWith('.json'));
  } catch (_e) {
    return false;
  }
}

// --------------------------------------------------------------------------- keeping keys

/** Trim a value, and take only the first line: a pasted key sometimes brings a line break with it. */
function clean(value) {
  return String(value == null ? '' : value).split(/\r?\n/)[0].trim().slice(0, 4096);
}

/** Why a value cannot be saved, or null. Keys are opaque; only the logger address has a shape. */
function problem(name, value) {
  if (!value) return null;
  if (name === 'AIS_LOGGER_URL') {
    try {
      const u = new URL(value);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return 'The address must start with http:// or https://';
    } catch (_e) {
      return 'This is not a web address. Example: http://127.0.0.1:8650';
    }
  }
  if (/\s/.test(value)) return 'This contains a space. Paste the value on its own, without quotes or spaces.';
  return null;
}

/**
 * The store on disk: which keys the user has saved (an empty value means "deliberately none") and
 * whether the first-run dialog has been answered. Call init() before anything else.
 *
 * `crypto` is { available(): Promise<boolean>, encrypt(string): Promise<Buffer>,
 * decrypt(Buffer): Promise<string> }. With Electron's safeStorage the values are encrypted with a
 * secret held by the operating system (Keychain, Windows DPAPI, the desktop keyring). Where none is
 * available they are written as they are, to a file only this user can read.
 */
class KeyStore {
  constructor(file, crypto) {
    this.file = file;
    this.crypto = crypto;
    this.encrypted = false;    // true when values are encrypted on disk
    this.setupDone = false;
    this.values = {};          // name -> string, only for names the user has saved
  }

  async init() {
    try {
      this.encrypted = Boolean(this.crypto) && Boolean(await this.crypto.available());
    } catch (_e) {
      this.encrypted = false;
    }
    let raw;
    try {
      raw = JSON.parse(fs.readFileSync(this.file, 'utf8'));
    } catch (_e) {
      return this;
    }
    this.setupDone = Boolean(raw && raw.setupDone);
    for (const name of NAMES) {
      const entry = raw && raw.keys && raw.keys[name];
      if (!entry || typeof entry !== 'object') continue;
      try {
        if (typeof entry.enc === 'string') this.values[name] = clean(await this.crypto.decrypt(Buffer.from(entry.enc, 'base64')));
        else if (typeof entry.plain === 'string') this.values[name] = clean(entry.plain);
      } catch (_e) {
        // Unreadable (for example the system keyring was reset): treat as not saved, so the
        // environment is used again and the dialog can ask for it.
      }
    }
    return this;
  }

  has(name) {
    return Object.prototype.hasOwnProperty.call(this.values, name);
  }

  /** Save the answers of the dialog: { NAME: value } for every name shown. Marks set-up as done. */
  async save(answers) {
    const next = { ...this.values };
    for (const name of NAMES) {
      if (answers && Object.prototype.hasOwnProperty.call(answers, name)) next[name] = clean(answers[name]);
    }
    await this._write(next, true);
    this.values = next;
    this.setupDone = true;
  }

  /** The dialog was dismissed without saving: do not ask again, and keep using the environment. */
  async skip() {
    await this._write(this.values, true);
    this.setupDone = true;
  }

  async _write(values, setupDone) {
    const keys = {};
    for (const [name, value] of Object.entries(values)) {
      keys[name] = value && this.encrypted ? { enc: (await this.crypto.encrypt(value)).toString('base64') } : { plain: value };
    }
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = this.file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify({ version: 1, setupDone, keys }, null, 2), { mode: 0o600 });
    fs.renameSync(tmp, this.file);
    try { fs.chmodSync(this.file, 0o600); } catch (_e) { /* not every file system has modes */ }
  }
}

/**
 * The value of each key for the server: what the user saved wins, even when it is empty; a key
 * never saved falls back to the environment. Returns { NAME: value } with empty values left out.
 */
function resolve(store, detected) {
  const out = {};
  for (const name of NAMES) {
    const value = store.has(name) ? store.values[name] : (detected[name] || '');
    if (value) out[name] = value;
  }
  return out;
}

/** The server's environment: `base` without any of the key names, plus the resolved keys. */
function serverEnvironment(base, resolved) {
  const env = { ...base };
  for (const name of NAMES) delete env[name];
  return { ...env, ...resolved };
}

module.exports = {
  DEFINITIONS, NAMES, parseEnvDump, shellEnvironment, detect, hasAnthropicLogin, clean, problem, KeyStore, resolve, serverEnvironment,
};
