# Tauri trial

A trial to answer one question before deciding whether to move the desktop app from Electron to
[Tauri](https://tauri.app): **does the board work as well in each system's own web view as it does
in Electron's Chromium?** The Electron app in `../desktop` is unchanged and remains the real one.

Electron ships its own browser engine, which is 85% of the installed app. Tauri uses the engine
already on the computer: WebKit on macOS, Edge WebView2 on Windows, WebKitGTK on Linux. That makes
the app much smaller, and means the board runs in three different engines instead of one.

## What is here

A shell that does the least needed to answer the question. It starts the board's server, waits for
it, and shows the board in a window. It has no key dialog, no updates and no menu.

```
src-tauri/src/main.rs     the shell (about 200 lines of Rust)
src-tauri/src/probe.js    measurements run inside the board: map frame rates, video, image export
scripts/probe-electron.js runs the same probe in Electron, for comparison on the same machine
scripts/compare.js        prints the two results side by side
ui/index.html             the loading screen
```

## Run it

Needs Rust (`brew install rust`, or [rustup](https://rustup.rs)), Node 22 and the board's `.venv`.

```sh
cd desktop-tauri
npm install
npx tauri dev            # run from source
npx tauri build          # build the app; needs ../desktop/server-dist (cd ../desktop && npm run build:server)
```

To measure instead of look:

```sh
CHEYENNE_PROBE=/tmp/tauri.json src-tauri/target/release/cheyenne-tauri-trial
../desktop/node_modules/.bin/electron scripts/probe-electron.js /tmp/electron.json
node scripts/compare.js /tmp/tauri.json /tmp/electron.json
```

The **Tauri trial** workflow does all of this on macOS, Windows and two versions of Ubuntu whenever
this branch is pushed, and puts the comparison and installer sizes in the run's summary.

## Results so far

### Size (macOS, Apple silicon, measured)

| | Electron | Tauri |
| --- | --- | --- |
| Download (`.dmg`) | 135 MB | 25 MB |
| Installed | 299 MB | 53 MB |
| Of which the shell | 252 MB | 3 MB |

The rest of the Tauri app is the frozen Python server, which both need.

### The board in the web view (macOS, Apple silicon, measured)

| | Tauri (WebKit) | Electron (Chromium) |
| --- | --- | --- |
| Map loads, WebGL 2 on the graphics card | yes | yes |
| Turning the globe | 56 to 60 frames a second | 60 |
| Zoomed-in pan and rotate | 60 | 60 |
| Worst single frame | usually 20 to 90 ms | 18 ms |
| Map image export (share cards) | works | works |
| H.264 video and Media Source (cameras) | supported | supported |
| `window.open` (a camera in its own window) | blocked until the shell allows it | works |

In one of six Tauri runs the map stopped for 8.7 seconds, once, while the globe was turning. It
did not happen again and the cause is not known: it may be the web view pausing while its window
was covered, or it may be real. It needs watching for when the app is used by hand.

### Not yet known

- **Windows and Linux.** No results until the workflow has run. GitHub's machines have no graphics
  card, so its numbers compare the two shells in software drawing only.
- **Linux with a real graphics card, NVIDIA above all.** This is the main risk (see
  [Tauri's notes](https://v2.tauri.app/develop/debug/linux-graphics/)) and only a person with such
  a machine can check it, by installing the `.deb` or AppImage from the workflow run.
- **Playing a camera stream, making a share card and a time-lapse by hand** in each system's app.
  The probe checks that the pieces are there, not that each feature works end to end.
