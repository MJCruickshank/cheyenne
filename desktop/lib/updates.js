'use strict';
/*
 * Updates, from the project's GitHub releases.
 *
 * Where the system lets an app replace itself (Windows, a Linux AppImage, and a signed Mac build)
 * a new version is downloaded in the background and installed when the user restarts. Elsewhere
 * (an unsigned Mac build, a .deb install) the user is told and taken to the download page.
 */

const { app, dialog, shell } = require('electron');

let autoUpdater = null;
let config = null;
let getWindow = () => null;
let asked = false;            // the user asked by hand: say so when there is nothing new
let prompted = null;          // the version already offered this session

/** True if this install can download and apply an update by itself. */
function canSelfInstall() {
  if (process.platform === 'win32') return true;
  if (process.platform === 'linux') return Boolean(process.env.APPIMAGE);
  if (process.platform === 'darwin') return Boolean(config.macAutoInstall);
  return false;
}

function box(options) {
  const win = getWindow();
  return win ? dialog.showMessageBox(win, options) : dialog.showMessageBox(options);
}

async function offerDownloadPage(version) {
  const r = await box({
    type: 'info', buttons: ['Open the download page', 'Later'], defaultId: 0, cancelId: 1,
    title: 'Update available', message: `Cheyenne ${version} is available.`,
    detail: `You have ${app.getVersion()}. Download the new version and install it over this one. Your settings, keys and data are kept.`,
  });
  if (r.response === 0) shell.openExternal(config.releasesPage);
}

function init(appConfig, windowGetter) {
  config = appConfig;
  getWindow = windowGetter;
  if (!app.isPackaged) return;
  try {
    ({ autoUpdater } = require('electron-updater'));
  } catch (_e) {
    return;
  }
  const self = canSelfInstall();
  autoUpdater.autoDownload = self;
  autoUpdater.autoInstallOnAppQuit = self;
  autoUpdater.allowPrerelease = false;

  autoUpdater.on('update-available', (info) => {
    if (self || prompted === info.version) return;
    prompted = info.version;
    offerDownloadPage(info.version);
  });
  autoUpdater.on('update-not-available', () => {
    if (!asked) return;
    asked = false;
    box({ type: 'info', buttons: ['OK'], title: 'Up to date', message: `Cheyenne ${app.getVersion()} is the newest version.` });
  });
  autoUpdater.on('update-downloaded', async (info) => {
    asked = false;
    if (prompted === info.version) return;
    prompted = info.version;
    const r = await box({
      type: 'info', buttons: ['Restart now', 'Later'], defaultId: 0, cancelId: 1,
      title: 'Update ready', message: `Cheyenne ${info.version} has been downloaded.`,
      detail: 'Restart to finish installing it. Otherwise it is installed the next time you quit.',
    });
    if (r.response === 0) autoUpdater.quitAndInstall();
  });
  autoUpdater.on('error', (err) => {
    if (!asked) return;                // a failed background check is not worth a dialog
    asked = false;
    box({
      type: 'warning', buttons: ['Open the download page', 'Close'], defaultId: 0, cancelId: 1,
      title: 'Could not check for updates', message: 'Cheyenne could not check for updates.',
      detail: String((err && err.message) || err).split('\n')[0].slice(0, 300),
    }).then((r) => { if (r.response === 0) shell.openExternal(config.releasesPage); });
  });

  setTimeout(() => check(false), 15000);                       // after start-up has settled
  setInterval(() => check(false), 6 * 3600 * 1000).unref();
}

/** Look for a new version. `byHand` is true when the user chose the menu item. */
function check(byHand) {
  if (!autoUpdater) {
    if (byHand) {
      box({
        type: 'info', buttons: ['Open the download page', 'Close'], defaultId: 0, cancelId: 1,
        title: 'Updates', message: 'This is a development build, which does not update itself.',
      }).then((r) => { if (r.response === 0) shell.openExternal(config.releasesPage); });
    }
    return;
  }
  asked = byHand;
  if (byHand) prompted = null;
  autoUpdater.checkForUpdates().catch(() => { /* reported through the error event */ });
}

module.exports = { init, check };
