// Plays one open camera: a live HLS stream, a looping video clip or a refreshing still.
// Shared by the floating viewer on the board (ground.js) and the full-page viewer (cam.html).
// Media comes straight from each operator; none of it passes through the local server.

import { h, hms } from './util.js';

export const KIND_LABEL = ['LIVE VIDEO', 'VIDEO CLIP', 'STILL'];
export const KIND_COLOUR = ['#5ad1ff', '#b89cff', '#dfe8ec'];

const HLS_SRC = new URL('../vendor/hls.min.js', import.meta.url).href;
const NO_CORS = new Set(['lta']);      // stills that refuse cross-origin reads: shown as a plain image
let hlsLoading = null;

function loadHls() {
  if (window.Hls) return Promise.resolve(window.Hls);
  if (!hlsLoading) {
    hlsLoading = new Promise((ok, fail) => {
      const s = document.createElement('script');
      s.src = HLS_SRC;
      s.onload = () => ok(window.Hls);
      s.onerror = () => { hlsLoading = null; fail(new Error('THE VIDEO PLAYER DID NOT LOAD')); };
      document.head.append(s);
    });
  }
  return hlsLoading;
}

export async function getCam(id) {
  const r = await fetch(`/api/cams/cam?id=${encodeURIComponent(id)}`, { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

export const kindOf = (cam) => (cam.video ? (cam.video.type === 'hls' ? 0 : 1) : 2);

const every = (s) => (s >= 120 ? `${Math.round(s / 60)} MIN` : `${s} S`);
const age = (ms) => {
  const s = Math.max(0, (Date.now() - ms) / 1000);
  return s < 90 ? `${Math.round(s)} S` : s < 5400 ? `${Math.round(s / 60)} MIN` : s < 172800 ? `${(s / 3600).toFixed(1)} H` : `${Math.round(s / 86400)} D`;
};
const bust = (url, period) => `${url}${url.includes('?') ? '&' : '?'}t=${Math.floor(Date.now() / (period * 1000))}`;

/**
 * Put a player for `cam` into `box`. onStatus(text, level) reports what is showing, where level is
 * '' | 'warn' | 'bad'; onMode(mode) says when a failed video falls back to the still.
 * Returns { modes, mode, setMode, view, setView, destroy }.
 */
export function mountPlayer(box, camIn, onStatus = () => {}, onMode = () => {}) {
  let cam = camIn;
  let dead = false, timer = null, hls = null, media = null, objUrl = null, token = 0;
  let fellBack = '';           // why the video gave way to the still
  const modes = [cam.video && 'video', (cam.still || cam.views) && 'still'].filter(Boolean);
  const api = { modes, mode: modes[0], view: 0, setMode, setView, destroy };
  const veil = h('div', { class: 'cv-veil' });
  const badge = h('div', { class: 'cv-badge', hidden: true });
  box.replaceChildren(veil, badge);

  const status = (text, level = '') => { if (!dead) onStatus(text, level); };
  const showVeil = (text, cls = '') => { veil.textContent = text || ''; veil.className = `cv-veil ${cls}`.trim(); veil.hidden = !text; };
  const showBadge = (text) => { badge.textContent = text || ''; badge.hidden = !text; };

  function clear() {
    token += 1;
    clearTimeout(timer); timer = null;
    if (hls) { hls.destroy(); hls = null; }
    if (media) {
      if (media.tagName === 'VIDEO') { media.pause(); media.removeAttribute('src'); media.load(); }
      media.remove(); media = null;
    }
    if (objUrl) { URL.revokeObjectURL(objUrl); objUrl = null; }
    showBadge('');
  }

  function videoEl(loop) {
    const v = h('video', { muted: true, autoplay: true, playsinline: true, loop, disablepictureinpicture: true });
    v.muted = true;                  // the attribute alone does not satisfy autoplay rules everywhere
    v.addEventListener('playing', () => showVeil(''));
    v.addEventListener('waiting', () => showVeil('BUFFERING…', 'soft'));
    box.prepend(v);
    media = v;
    return v;
  }

  // A stream or clip that will not play falls back to the still, if there is one.
  function fail(msg) {
    if (dead) return;
    if (api.mode === 'video' && modes.includes('still')) {
      api.mode = 'still';
      fellBack = `${msg}: SHOWING THE LATEST STILL INSTEAD`;
      start();
      onMode(api.mode);
      return;
    }
    clear();
    showVeil(msg, 'bad');
    status(msg, 'bad');
  }

  async function playHls(mine) {
    const v = videoEl(false);
    showVeil('CONNECTING TO THE STREAM…', 'soft');
    v.addEventListener('error', () => fail('STREAM UNAVAILABLE'));
    if (!v.canPlayType('application/vnd.apple.mpegurl')) {
      let Hls;
      try { Hls = await loadHls(); } catch (e) { fail(e.message); return; }
      if (mine !== token) return;
      if (!Hls.isSupported()) { fail('THIS BROWSER CANNOT PLAY HLS VIDEO'); return; }
      // The Caltrans servers refuse a request now and then; retry quietly before giving up.
      hls = new Hls({ liveSyncDurationCount: 2, manifestLoadingMaxRetry: 5, manifestLoadingRetryDelay: 700,
        levelLoadingMaxRetry: 5, fragLoadingMaxRetry: 5, backBufferLength: 30 });
      let recovered = false;
      hls.on(Hls.Events.ERROR, (_, d) => {
        if (!d.fatal) return;
        if (d.type === Hls.ErrorTypes.MEDIA_ERROR && !recovered) { recovered = true; hls.recoverMediaError(); return; }
        fail('STREAM UNAVAILABLE');
      });
      hls.loadSource(cam.video.url);
      hls.attachMedia(v);
    } else {
      v.src = cam.video.url;           // Safari plays HLS itself
    }
    showBadge('● LIVE');
    status('LIVE VIDEO STREAM, NO SOUND');
  }

  async function playClip(mine) {
    const period = cam.video.every || 300;
    const url = bust(cam.video.url, period);
    const v = videoEl(true);
    showVeil('LOADING THE CLIP…', 'soft');
    v.addEventListener('error', () => fail('CLIP UNAVAILABLE'));
    v.src = url;
    showBadge('CLIP');
    let when = null;
    if (cam.still) {                 // the still is taken with the clip and, unlike the clip, can be read
      try {
        const r = await fetch(bust(cam.still.url, period), { cache: 'no-store' });
        const lm = r.ok && r.headers.get('last-modified');
        when = lm ? Date.parse(lm) : null;
      } catch { /* the time is a nicety */ }
    }
    if (mine !== token) return;
    status(when ? `CLIP RECORDED ${hms(when).slice(0, 5)}Z, ${age(when)} AGO. A NEW CLIP EVERY ${every(period)}, LOOPED`
      : `SHORT CLIP, LOOPED. A NEW CLIP EVERY ${every(period)}`, when && Date.now() - when > 3 * period * 1000 ? 'warn' : '');
    timer = setTimeout(() => { if (mine === token) start(); }, period * 1000);
  }

  function stillUrl() {
    if (cam.views && cam.views.length) return cam.views[Math.min(api.view, cam.views.length - 1)].url;
    return cam.still.url;
  }

  async function playStill(mine, again) {
    const period = (cam.still && cam.still.every) || 600;
    if (again && cam.still && cam.still.fresh) {      // links that change with every image: ask for the current one
      try { cam = await getCam(cam.id); } catch { /* keep the old link */ }
      if (mine !== token) return;
    }
    const url = bust(stillUrl(), Math.min(period, 60));
    let img = media && media.tagName === 'IMG' ? media : null;
    if (!img) {
      img = h('img', { alt: cam.name, decoding: 'async' });
      box.prepend(img);
      media = img;
      showVeil('LOADING THE IMAGE…', 'soft');
    }
    let when = null, src = url;
    if (!NO_CORS.has(cam.src)) {
      try {
        const r = await fetch(url, { cache: 'no-store' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const lm = r.headers.get('last-modified');
        when = lm ? Date.parse(lm) : null;
        const blob = await r.blob();
        if (mine !== token) return;
        if (objUrl) URL.revokeObjectURL(objUrl);
        objUrl = URL.createObjectURL(blob);
        src = objUrl;
      } catch { /* fall back to a plain image request */ }
    }
    if (mine !== token) return;
    img.onload = () => showVeil('');
    img.onerror = () => { showVeil('IMAGE UNAVAILABLE', 'bad'); status('THE OPERATOR DID NOT RETURN AN IMAGE. IT MAY BE OFFLINE', 'bad'); };
    img.src = src;
    showBadge('STILL');
    const old = when && Date.now() - when > Math.max(3 * period, 1800) * 1000;
    if (fellBack) { status(fellBack, 'warn'); return arm(mine, period); }
    status(when ? `IMAGE TAKEN ${hms(when).slice(0, 5)}Z, ${age(when)} AGO${old ? ' (THE CAMERA MAY BE FROZEN)' : ''}. REFRESHES EVERY ${every(period)}`
      : `LATEST IMAGE, LOADED ${hms(Date.now()).slice(0, 5)}Z. REFRESHES EVERY ${every(period)}`, old ? 'warn' : '');
    arm(mine, period);
  }

  // Refresh the still on its schedule, waiting while the page is in the background.
  function arm(mine, period) {
    const next = () => {
      if (mine !== token) return;
      if (document.hidden) timer = setTimeout(next, 5000);
      else playStill(mine, true);
    };
    timer = setTimeout(next, Math.min(period, 300) * 1000);
  }

  function start() {
    clear();
    const mine = token;
    if (api.mode === 'video') {
      if (cam.video.type === 'hls') playHls(mine); else playClip(mine);
    } else {
      playStill(mine, false);
    }
  }

  function setMode(m) {
    if (!modes.includes(m) || m === api.mode) return;
    api.mode = m;
    fellBack = '';
    start();
  }

  function setView(i) {
    api.view = i;
    if (media && media.tagName === 'IMG') { media.remove(); media = null; }
    start();
  }

  function destroy() {
    dead = true;
    clear();
  }

  if (!modes.length) { showVeil('NO MEDIA FOR THIS CAMERA', 'bad'); return api; }
  start();
  return api;
}
