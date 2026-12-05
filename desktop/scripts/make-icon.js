'use strict';
/*
 * Draws the app icon from the board's own mark (scripts/icon.html) and writes build/icon.png
 * (1024 px, from which electron-builder makes the .icns and .ico) and build/tray.png.
 * Run with:  npm run icon
 */

const fs = require('fs');
const path = require('path');
const { app, BrowserWindow } = require('electron');

app.disableHardwareAcceleration();
app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1024, height: 1024, show: false, frame: false, transparent: true, useContentSize: true,
    webPreferences: { offscreen: true } });
  await win.loadFile(path.join(__dirname, 'icon.html'));
  await new Promise((r) => setTimeout(r, 400));
  const shot = await win.webContents.capturePage();
  const out = path.join(path.dirname(__dirname), 'build');
  fs.mkdirSync(out, { recursive: true });
  fs.writeFileSync(path.join(out, 'icon.png'), shot.resize({ width: 1024, height: 1024, quality: 'best' }).toPNG());
  // The tray shows the mark without its margin, so it reads at 16 to 32 px.
  const size = shot.getSize();
  const k = size.width / 1024;
  const mark = shot.crop({ x: Math.round(100 * k), y: Math.round(100 * k), width: Math.round(824 * k), height: Math.round(824 * k) });
  fs.writeFileSync(path.join(out, 'tray.png'), mark.resize({ width: 32, height: 32, quality: 'best' }).toPNG());
  console.log(`icon.png and tray.png written to ${out} (captured at ${size.width} px)`);
  app.quit();
});
