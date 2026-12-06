// Run inside the board when the app is started with CHEYENNE_PROBE set. Measures what the trial is
// about (the map, video, image export) in this system's web view, and posts the result to the shell.
// scripts/probe-electron.js runs the same code in Electron for comparison: there the report address
// is empty and the result is the script's value.
(async () => {
  if (window.__cheyenneProbe) return null;
  window.__cheyenneProbe = true;
  const REPORT = '__REPORT_URL__';
  const out = { userAgent: navigator.userAgent, errors: [] };
  window.addEventListener('error', (e) => out.errors.push(String(e.message)));
  window.addEventListener('unhandledrejection', (e) => out.errors.push('rejection: ' + String(e.reason)));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(r));

  // Frame times while `step` runs once per frame for `ms` milliseconds.
  async function measure(ms, step) {
    const times = [];
    let renders = 0;
    const onRender = () => { renders += 1; };
    if (step.map) step.map.on('render', onRender);
    const t0 = performance.now();
    let last = t0;
    while (performance.now() - t0 < ms) {
      step(performance.now() - t0);
      const now = await frame();
      times.push(now - last);
      last = now;
    }
    if (step.map) step.map.off('render', onRender);
    times.sort((a, b) => a - b);
    const seconds = (last - t0) / 1000;
    const at = (p) => Math.round(times[Math.min(times.length - 1, Math.floor(times.length * p))] * 10) / 10;
    return {
      fps: Math.round((times.length / seconds) * 10) / 10,
      mapRendersPerSecond: Math.round((renders / seconds) * 10) / 10,
      frameMs: { median: at(0.5), p95: at(0.95), worst: at(1) },
      framesOver50ms: times.filter((t) => t > 50).length,
    };
  }

  try {
    const c = document.createElement('canvas');
    const gl2 = c.getContext('webgl2');
    const gl = gl2 || c.getContext('webgl');
    out.webgl = { webgl2: !!gl2, webgl1: !!gl };
    if (gl) {
      const info = gl.getExtension('WEBGL_debug_renderer_info');
      out.webgl.renderer = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
      out.webgl.vendor = String(gl.getParameter(info ? info.UNMASKED_VENDOR_WEBGL : gl.VENDOR));
      out.webgl.maxTextureSize = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    }

    const v = document.createElement('video');
    const h264 = 'video/mp4; codecs="avc1.42E01E, mp4a.40.2"';
    out.video = {
      mp4H264: v.canPlayType(h264),
      hlsNative: v.canPlayType('application/vnd.apple.mpegurl'),
      webm: v.canPlayType('video/webm; codecs="vp9"'),
      mediaSource: 'MediaSource' in window,
      managedMediaSource: 'ManagedMediaSource' in window,
      mediaSourceH264: 'MediaSource' in window ? MediaSource.isTypeSupported(h264) : null,
    };

    out.features = {
      notification: 'Notification' in window,
      clipboardWrite: !!(navigator.clipboard && navigator.clipboard.write),
      localStorage: (() => { try { localStorage.setItem('__probe', '1'); localStorage.removeItem('__probe'); return true; } catch (_e) { return false; } })(),
      devicePixelRatio: window.devicePixelRatio,
      window: [window.innerWidth, window.innerHeight],
    };
    // A camera can be opened in a window of its own (cam.html).
    try { const w = window.open('about:blank'); out.features.windowOpen = !!w; if (w) w.close(); } catch (_e) { out.features.windowOpen = false; }

    // The board's own map: the same module instance main.js uses.
    const t0 = performance.now();
    let map = null;
    while (performance.now() - t0 < 90000) {
      map = (await import('/js/globe.js')).map;
      if (map && map.loaded()) break;
      await sleep(250);
    }
    out.map = { created: !!map, loaded: !!(map && map.loaded()), secondsToLoad: Math.round((performance.now() - t0) / 100) / 10 };
    if (map && map.loaded()) {
      const canvas = map.getCanvas();
      out.map.canvas = [canvas.width, canvas.height];
      await sleep(3000);                                    // let the first tiles and overlays arrive

      const idle = () => {};
      out.idle = await measure(2000, idle);

      // Turn the globe: every frame is a full redraw of the whole view.
      const start = map.getCenter();
      const spin = (t) => map.jumpTo({ center: [start.lng + t * 0.02, start.lat] });
      spin.map = map;
      out.globeSpin = await measure(6000, spin);

      // Zoomed in over land, panning and rotating: many tiles and labels.
      map.jumpTo({ center: [31.2, 30.0], zoom: 6, bearing: 0 });
      await sleep(5000);
      const pan = (t) => map.jumpTo({ center: [31.2 + t * 0.0004, 30.0], bearing: t * 0.01 });
      pan.map = map;
      out.zoomedPan = await measure(6000, pan);

      // What the share cards do: copy the map's canvas after a render and read it back.
      const copy = await new Promise((resolve) => {
        map.once('render', () => {
          const k = document.createElement('canvas');
          k.width = canvas.width; k.height = canvas.height;
          k.getContext('2d').drawImage(canvas, 0, 0);
          resolve(k);
        });
        map.triggerRepaint();
      });
      const data = copy.getContext('2d').getImageData(0, 0, copy.width, copy.height).data;
      let lit = 0;
      const colours = new Set();
      for (let i = 0; i < data.length; i += 4 * 97) {
        if (data[i] + data[i + 1] + data[i + 2] > 24) lit += 1;
        if (colours.size < 500) colours.add((data[i] << 16) | (data[i + 1] << 8) | data[i + 2]);
      }
      const blob = await new Promise((r) => copy.toBlob(r, 'image/png'));
      out.capture = { litSamples: lit, distinctColours: colours.size, pngBytes: blob ? blob.size : 0, blank: colours.size < 4 };
    }
  } catch (e) {
    out.fatal = String((e && e.stack) || e);
  }
  if (REPORT) {
    try { await fetch(REPORT, { method: 'POST', mode: 'no-cors', body: JSON.stringify(out) }); } catch (e) { console.error('probe report failed', e); }
  }
  return out;
})();
