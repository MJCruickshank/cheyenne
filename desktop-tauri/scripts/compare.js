'use strict';
/* Prints the two probe results side by side, as a Markdown table:
     node scripts/compare.js <tauri.json> <electron.json> [title] */

const fs = require('node:fs');

const read = (file) => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (_e) { return null; } };
const [tauri, electron] = [read(process.argv[2]), read(process.argv[3])];
const pick = (o, dotted) => dotted.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
const show = (v) => (v == null ? 'no result' : Array.isArray(v) ? (v.length ? v.join('; ') : 'none') : String(v));

const rows = [
  ['Web view', 'userAgent'],
  ['WebGL 2', 'webgl.webgl2'],
  ['Graphics renderer', 'webgl.renderer'],
  ['Map loaded', 'map.loaded'],
  ['Seconds to load the map', 'map.secondsToLoad'],
  ['Turning the globe: frames per second', 'globeSpin.fps'],
  ['Turning the globe: median frame (ms)', 'globeSpin.frameMs.median'],
  ['Turning the globe: 95th percentile frame (ms)', 'globeSpin.frameMs.p95'],
  ['Turning the globe: worst frame (ms)', 'globeSpin.frameMs.worst'],
  ['Turning the globe: frames over 50 ms', 'globeSpin.framesOver50ms'],
  ['Zoomed-in pan: frames per second', 'zoomedPan.fps'],
  ['Zoomed-in pan: median frame (ms)', 'zoomedPan.frameMs.median'],
  ['Zoomed-in pan: 95th percentile frame (ms)', 'zoomedPan.frameMs.p95'],
  ['Zoomed-in pan: worst frame (ms)', 'zoomedPan.frameMs.worst'],
  ['Zoomed-in pan: frames over 50 ms', 'zoomedPan.framesOver50ms'],
  ['Map image export blank', 'capture.blank'],
  ['H.264 video', 'video.mp4H264'],
  ['Media Source (needed by hls.js)', 'video.mediaSource'],
  ['Media Source with H.264', 'video.mediaSourceH264'],
  ['Native HLS', 'video.hlsNative'],
  ['window.open (camera in own window)', 'features.windowOpen'],
  ['Notifications', 'features.notification'],
  ['Page errors', 'errors'],
  ['Probe failure', 'fatal'],
];

console.log(`### ${process.argv[4] || 'Probe results'}\n`);
console.log('| | Tauri (system web view) | Electron (Chromium) |');
console.log('| --- | --- | --- |');
for (const [label, key] of rows) {
  const cell = (o) => (o ? show(pick(o, key)).replace(/\|/g, '/').slice(0, 160) : 'did not run');
  console.log(`| ${label} | ${cell(tauri)} | ${cell(electron)} |`);
}
