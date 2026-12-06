# Cheyenne desktop app

The board as an installable application for macOS, Windows and Linux. People install it like any
other program and never see a terminal: there is no Python to install and no command to run.

It is the same board as the web version. An [Electron](https://www.electronjs.org) shell starts the
board's own server (frozen into the app with [PyInstaller](https://pyinstaller.org)) on
`127.0.0.1`, and shows the board in a window. Nothing in `../web` is forked: the only thing the
board knows about the app is two items in its `OPTIONS` menu (`web/js/desktop.js`).

## What the app adds

- **Installers.** A `.dmg` for macOS, a one-click `.exe` installer for Windows, and an AppImage and
  a `.deb` for Linux.
- **First-run key dialog.** Lists the optional keys (aisstream.io, Open Waters, Pelyr, Anthropic,
  NASA Earthdata, and the AIS logger address under `Advanced`). The `?` beside each opens a short
  note on what the key adds, what is lost without it and how to get one. Keys already set in the
  environment, including the user's shell start-up files such as `~/.zshrc`, are found and filled
  in. The dialog opens again from `OPTIONS` > `API` or the application menu.
- **Updates** from this repository's GitHub releases.
- **Display sizes.** The board's own layouts cover windows down to 360 pixels wide. On a display
  with far more room than the board was drawn for (a 4K monitor left at 100%), the app enlarges
  everything, up to 1.5 times. `View` > `Larger`, `Smaller` and `Automatic Size` override it.
- **Background recording.** Closing the window quits the app, unless an AIS recording area is on:
  then the app asks whether to keep recording in the background.

## Layout

```
main.js                 the shell: windows, menu, start-up, closing
lib/server.js           starts and stops the frozen server; picks the port
lib/keys.js             the optional keys: definitions, finding them, keeping them
lib/entitlements.js     which features are on (all of them today); the hook for paid content
lib/updates.js          updates from GitHub releases
lib/zoom.js             how much to enlarge the board on a very large display
preload-board.js        what the board's pages see of the app (window.cheyenneDesktop); never the keys
preload-setup.js        the key dialog's link to the shell
setup/                  the key dialog
loading.html            shown while the server starts
server_entry.py         entry point of the frozen server: stops when the shell goes away
cheyenne-server.spec    PyInstaller recipe
app-config.json         port, release page, and the two switches described below
features.json           the feature catalogue read by lib/entitlements.js
scripts/                build-server.js, smoke-server.js, make-icon.js, merge-mac-update-files.js
build/                  icon.png (drawn from the board's own mark), tray.png, macOS entitlements
test/                   tests of the shell that need no window (npm test)
```

## Run it from source

Needs Node 22 or newer and the board's own `.venv` (see the main README, "Optional extras").

```sh
cd desktop
npm install
npm start
```

A run from source is named `Cheyenne-dev`. It keeps its settings, keys and data apart from an
installed copy's, and uses the Python in `../.venv` to run the server unfrozen, so changes to the
board show on reload.

## Build the installers

PyInstaller cannot build for another system, so each installer is built on the system it is for.

```sh
cd desktop
python3 -m venv .venv-build && .venv-build/bin/pip install -r requirements-build.txt
npm install
npm run dist          # freezes the server, then builds the installers into dist/
```

`npm run pack` stops at the unpacked app (`dist/mac-arm64/Cheyenne.app` and so on), which is
quicker when testing. `node scripts/smoke-server.js` checks the frozen server by itself.

The **Desktop app** workflow (`.github/workflows/desktop.yml`) builds all of them on GitHub's
machines: macOS on Apple silicon and Intel, Windows, and Linux. It runs on pull requests that touch
the app and keeps the installers as workflow artifacts.

## Releasing an update

The installers carry no version in their file names (`Cheyenne-mac-arm64.dmg`,
`Cheyenne-mac-x64.dmg`, `Cheyenne-windows-setup.exe`, `Cheyenne-linux-x86_64.AppImage`,
`Cheyenne-linux-amd64.deb`), so a link of the form
`https://github.com/MJCruickshank/cheyenne/releases/latest/download/<file name>` always fetches the
newest published release. Use those links on a website; they never need updating.

The app starts at version 0.1.0. Keep it below 1.0.0 until the installers have been tried on every
system (see [Not yet checked](#not-yet-checked)) and carry a publisher's signature.

1. Raise `version` in `package.json` (and `package-lock.json`: `npm version 0.1.1 --no-git-tag-version`).
2. Commit, then push a tag named after it: `git tag desktop-v0.1.1 && git push origin desktop-v0.1.1`.
3. The workflow builds every installer and attaches them to a **draft** GitHub release.
4. Check the installers, then publish the draft. Installed copies find it within six hours, or at
   once from `OPTIONS` > `UPDATE`.

The app asks GitHub for the repository's *latest* release. If this repository ever publishes
releases of anything else, they must not be marked as the latest, or the desktop releases should
move to a repository of their own (change `publish` in `package.json` and the two addresses in
`app-config.json`).

How an update arrives depends on the system:

| System | What happens |
| --- | --- |
| Windows | Downloaded in the background; installed on restart |
| Linux, AppImage | Downloaded in the background; installed on restart |
| Linux, `.deb` | The user is told, and taken to the download page |
| macOS, unsigned (today) | The user is told, and taken to the download page |
| macOS, signed and notarised | Downloaded and installed, once `macAutoInstall` is `true` in `app-config.json` |

## Code signing

The installers are **not signed** with a publisher's certificate. They work, but each system warns
the person installing:

- **macOS** refuses to open the app on a double-click. The user has to open
  System Settings > Privacy & Security and choose `Open Anyway`, once. macOS also only lets a
  signed app replace itself, which is why updates on a Mac open the download page.
- **Windows** shows a blue SmartScreen warning: `More info`, then `Run anyway`.
- **Linux** has no such check.

For people who are not technical this is the main obstacle left, and certificates are the cure:

- **macOS:** an Apple Developer account (99 US dollars a year) gives a `Developer ID Application`
  certificate. Give it to the build as `CSC_LINK` and `CSC_KEY_PASSWORD`, set `mac.identity` in
  `package.json` to the certificate's name instead of `"-"`, add
  [notarisation](https://www.electron.build/code-signing-mac) credentials, and set `macAutoInstall`
  to `true`.
- **Windows:** a code-signing certificate, or Microsoft's Trusted Signing service; see
  [electron-builder's notes](https://www.electron.build/code-signing-win).

Until then the Mac build is signed "ad hoc" (`mac.identity` is `"-"`), which Apple silicon requires
of every program, and which names no person or company.

## Where things are kept

Everything is in the app's own folder for the user (`Help` > `Show the Data Folder`):

| System | Folder |
| --- | --- |
| macOS | `~/Library/Application Support/Cheyenne` |
| Windows | `%APPDATA%\Cheyenne` |
| Linux | `~/.config/Cheyenne` |

Inside it: `cache/` (the server's `.cache`: safe to delete), `board/data/` (Intel posts, AIS
recordings), `keys.json` (the saved keys), `window.json` (window size and last view) and
`logs/server.log`. Uninstalling the app leaves this folder in place.

The board keeps its own settings and annotations in browser storage, which belongs to the address
`http://127.0.0.1:48642`. The app therefore uses port 48642 every time, and only moves to the next
free port if another program has taken it (the board then starts with default settings until the
port is free again).

### Where keys are kept

Saved keys are encrypted with the operating system's key store (the macOS Keychain, Windows DPAPI,
or the desktop keyring on Linux) through Electron's `safeStorage`, and written to `keys.json`. On a
Linux desktop with no keyring they are written as they are, to a file only the user can read; the
dialog says which applies.

A key the user saved always wins over the environment, and a box the user emptied switches that
key off even if the environment sets it. A key never saved falls back to the environment.

One thing to know while the Mac build is unsigned: macOS ties a keychain entry to the signature of
the program that made it. After an update to an unsigned build, macOS asks the user once whether
Cheyenne may use "Cheyenne Safe Storage" (the loading screen explains the question). A signed
build is never asked. To avoid the question altogether in unsigned releases, set `systemKeyStore`
to `false` in `app-config.json`: keys are then kept in the private file on every system, which is
the same protection as the `~/.zshrc` line the main README suggests.

## Paid content later

`features.json` lists the app's features and `lib/entitlements.js` is the one place that answers
whether a feature is on. Today there is one feature, it is free, and no licence is ever accepted.
The answer already reaches all three places that would need it: the shell, the board
(`window.cheyenneDesktop.features`) and the server (`CHEYENNE_FEATURES` in its environment).

To add something paid: add it to `features.json` with `"free": false`, gate it where it lives on
`features.<id>`, and make `verifyLicense()` return the ids a valid licence unlocks. That check
should verify a signature made with a private key that never ships in the app.

Before charging for anything, read the terms of the data it shows: several of the board's feeds
are licensed for personal or non-commercial use only.

## Tests

```sh
npm test                        # key handling, port choice, entitlements, zoom: no window needed
node scripts/smoke-server.js    # the frozen server starts, serves the board and stops
```

The board's own tests are in `../tests` (see the main README).

## Not yet checked

- The Windows, Linux and Intel Mac installers have only been built by recipe: the workflow has not
  run yet, and nobody has installed its output. Install each one on a real machine before
  publishing a release.
- On Ubuntu 24.04 and newer, AppImages of Electron apps can be stopped by the system's sandbox
  rules; the `.deb` is the safer choice there.
- The automatic enlargement has been tested as a rule, not on a physical 4K display.
