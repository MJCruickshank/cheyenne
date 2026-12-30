# Cheyenne

*Runs as a [desktop app](#desktop-app) or in a [browser tab](#in-a-browser).*

An OSINT tracking board for open-source investigators of conflict, humanitarian crises and
natural disasters. An interactive globe shows where imaging satellites are right now, what they
have already imaged over a place, and what they are scheduled to image next.

- **See the satellite imagery.** Free scenes, from Sentinel and Landsat to sub-metre disaster
  releases, on the globe or as a time-lapse.
- **Cross-check it with live layers.** Fires, ships, aircraft, earthquakes, weather, cameras and
  Telegram reports on the same map.
- **Analyse and share it.** Find ships that were not broadcasting, map ground burnt by fires,
  graph night lights and vegetation over years, and make a card to post on social media.
- **Build an investigation.** Lay the cards and graphs out in order, from a question to your
  conclusions, and export them as a numbered series of images or a PDF.

![The board with the globe in natural-colour weather-satellite imagery: located Intel reports across Europe and the Middle East, and Sentinel-2A tracked over East Africa with its details card](docs/screenshots/overview.png)

## Contents

- [Installation](#installation)
- [Features](#features)
- [Setup in detail](#setup-in-detail)
- [Using the board](#using-the-board)
- [AIS: ship tracking](#ais-ship-tracking)
- [ADS-B: aircraft tracking](#ads-b-aircraft-tracking)
- [Earthquakes](#earthquakes)
- [Ground: live cameras](#ground-live-cameras)
- [Weather: METEO and point forecasts](#weather-meteo-and-point-forecasts)
- [Intel: Telegram monitor](#intel-telegram-monitor)
- [Data sources](#data-sources)
- [Limitations](#limitations)
- [Project layout](#project-layout)
- [Development](#development)
- [Credits and licences](#credits-and-licences)

## Installation

There are two ways to run the board. Both are the same board, on your own computer. The optional
keys and everything else are in [Setup in detail](#setup-in-detail).

### Desktop app

No terminal needed. Download the installer for macOS, Windows or Linux from the
[latest release](https://github.com/MJCruickshank/cheyenne/releases/latest), install it and
open Cheyenne. macOS and Windows show a warning the first time:
[the steps for each system](#desktop-app-step-by-step) say how to get past it.

### In a browser

Run the board from its source code, with Python 3.9 or newer:

```sh
git clone https://github.com/MJCruickshank/cheyenne.git
cd cheyenne
./run.sh
```

Then open <http://localhost:8642/>. On Windows, run `python server.py` instead of `./run.sh`.

## Features

| | |
| --- | --- |
| ![Sentinel-2 scene of Khartoum in false-colour infrared with the download list](docs/screenshots/optical.png) Optical: a Sentinel-2 scene in false-colour infrared | ![Sentinel-1 radar scene of ships at anchor off Suez](docs/screenshots/sar.png) Radar: ships at anchor off Suez in a Sentinel-1 scene |
| ![FIRMS thermal detections across central Africa](docs/screenshots/firms.png) FIRMS thermal detections, last 24 hours | ![GeoColour imagery from the geostationary weather satellites on the globe, with the map key](docs/screenshots/meteo-imagery.png) `METEO`: imagery from the geostationary weather satellites |
| ![A Vantor Legion image of the Bhote Koshi valley after the August 2026 flood](docs/screenshots/releases.png) Free releases: a 38 cm Vantor image after the 2026 Nepal flood | ![A Sentinel-2 time-lapse of Khartoum being built in the mission panel](docs/screenshots/timelapse.png) Time-lapse: 21 Sentinel-2 dates over Khartoum |

### Satellites

- **Live tracking** of 23 fleets of imaging satellites, with ground tracks and sensor swaths. The
  clock can be jumped or sped up to see where they will be.
- **Past and future passes.** Every Sentinel-2, Sentinel-1, Landsat 8/9 and NISAR scene taken over
  a place, ESA's published acquisition plans, and predicted passes for every other fleet.

### Imagery

- **Scenes on the globe**, in visualisations suited to the sensor: true and false colour, burn,
  vegetation and water indices, radar backscatter, Landsat thermal.
- **Free very-high-resolution releases.** The 30 to 80 cm imagery that Vantor (formerly Maxar) and
  Planet release free for major disasters, from 2017 onwards.
- **Time-lapse GIFs** of one place through every scene in the search window.
- **Downloads** as cloud-optimised GeoTIFF bands or as a PNG of the rendering.

### Analysis

- **[Ship detection and dark vessels](#ship-detection-and-dark-vessels).** Finds ships in
  Sentinel-1 radar scenes and marks those that no AIS broadcast accounts for.
- **[Burn scars](#burn-scars).** Maps burnt ground from Sentinel-2, by date or by severity.
- **[Coherent change detection](#nisar-coherent-change-detection).** Shows where the ground was
  disturbed between two NISAR radar passes.
- **[Night lights over time](#night-lights-over-time).** NASA's Black Marble nightly imagery on
  the globe, and a graph of an area's mean radiance from 2012 to last night.
- **[Vegetation over time](#vegetation-ndvi-and-its-anomaly).** A graph of an area's NDVI and
  its anomaly: how far each 16 days sits from the normal for that time of year.

### Live layers

- **[Ships](#ais-ship-tracking).** AIS positions and tracks from four free feeds, and recording
  areas that keep a week of AIS on disk.
- **[Aircraft](#ads-b-aircraft-tracking).** ADS-B positions from the adsb.fi network, with military
  aircraft and emergency squawks listed.
- **Fires.** NASA FIRMS thermal detections for the last 24 hours, 48 hours or 7 days.
- **[Earthquakes](#earthquakes).** The USGS real-time feeds, with an alert for every earthquake of
  magnitude 5 or more.
- **[Cameras](#ground-live-cameras).** About 6,000 public traffic and road-weather cameras.
- **[Weather](#weather-meteo-and-point-forecasts).** Geostationary satellite imagery, wind and
  temperature on the globe, and the forecast or history for any point.
- **[Intel](#intel-telegram-monitor).** Public Telegram channels, with each post placed on the map
  and an alert for new located reports.

### Map and sharing

- **[Share cards](#share-cards).** PNG images for social media: the current map, an Intel report,
  or a before / after pair of scenes.
- **[Investigations](#investigations).** Collect cards and graphs as traces, arrange them into a
  line of inquiry from a question to your conclusions, and export it as numbered images, one
  image or a PDF.
- **[Map tools](#layers-focus-and-map-tools).** Focus points and areas, a ruler, notes and
  drawings, and a list of everything on the map.
- **Shareable views.** The address bar records the view and what is switched on.
- **[Phones and tablets](#phones-and-tablets).** A layout for narrow screens, with press and hold
  for right-click.

## Setup in detail

The desktop app and the version run from the source code can be installed side by side. Each keeps
its own settings and downloads. Either way the board needs an internet connection, for orbital
elements, map tiles and imagery.

### Desktop app, step by step

1. Open the [latest release](https://github.com/MJCruickshank/cheyenne/releases/latest) and
   download the file for your computer:

   | Computer | File |
   | --- | --- |
   | Mac with Apple silicon (M1 or later) | [`Cheyenne-mac-arm64.dmg`](https://github.com/MJCruickshank/cheyenne/releases/latest/download/Cheyenne-mac-arm64.dmg) |
   | Mac with an Intel processor | [`Cheyenne-mac-x64.dmg`](https://github.com/MJCruickshank/cheyenne/releases/latest/download/Cheyenne-mac-x64.dmg) |
   | Windows | [`Cheyenne-windows-setup.exe`](https://github.com/MJCruickshank/cheyenne/releases/latest/download/Cheyenne-windows-setup.exe) |
   | Linux, any distribution | [`Cheyenne-linux-x86_64.AppImage`](https://github.com/MJCruickshank/cheyenne/releases/latest/download/Cheyenne-linux-x86_64.AppImage) |
   | Linux: Debian, Ubuntu, Mint | [`Cheyenne-linux-amd64.deb`](https://github.com/MJCruickshank/cheyenne/releases/latest/download/Cheyenne-linux-amd64.deb) |

2. Install it:
   - **macOS:** open the `.dmg` and drag Cheyenne into Applications.
   - **Windows:** run the installer. It installs for your user account alone, with no administrator
     password, and adds Cheyenne to the Start menu and the desktop.
   - **Linux:** open the `.deb` with your software installer, or allow the `.AppImage` to run as a
     program (in its Properties, or `chmod +x`) and open it. On Ubuntu 24.04 and newer, prefer the
     `.deb`.

3. Open Cheyenne. The installers do not yet carry a publisher's signature, so the first time:
   - **macOS** says the app cannot be opened. Open System Settings > Privacy & Security, scroll
     down and choose `Open Anyway`. This is needed once.
   - **Windows** shows a blue "Windows protected your PC" box. Choose `More info`, then
     `Run anyway`.

4. The first time it opens, the app lists the optional keys, with a `?` beside each explaining what
   the key adds and how to get one. Any key already set on the computer is filled in. Every key is
   optional: `SKIP FOR NOW` opens the board without them, and the dialog can be opened again from
   `OPTIONS` > `API`.

The app contains everything it needs, including Python and the [optional packages](#optional-extras).
It keeps its keys, settings and downloads in a folder of its own, and it runs the same server as
the version run from the source code, on `127.0.0.1`, shown in a window instead of a browser tab.
How it is built and released is described in [desktop/README.md](desktop/README.md).

The app tells you when a new version is out. On Windows and with the Linux AppImage it installs the
update itself; on macOS and with the `.deb` it takes you to the download page.

### Nix and rootless Podman

On x86_64 or aarch64 Linux, enable Nix flakes. In the checkout, use
`nix build` to build the Python package and `nix build --rebuild` to compare a second build.

| Task | Nix | Rootless Podman |
| --- | --- | --- |
| Start the Python board | `nix run .#board` | `nix run .#podman -- dev` |
| Start the globe with 16 regions | `nix run .#world` | `nix run .#podman -- world` |
| Use saved maps and reports | `nix run .#world -- --offline` | `nix run .#podman -- world-offline` |
| Replace both passwords | `nix run .#world -- --reset-logins` | `nix run .#podman -- world-reset` |

Open the board at `http://localhost:8642/`. For a static export, see `nix run .#publish -- --help`.

Start the globe in a terminal with Internet access the first time.
Save the separate `reader` and `writer` passwords. At `https://localhost:9443/dynamic/world/`,
check the SHA-256 fingerprint of the local certificate against the terminal before you sign in as `reader`.
Collection pauses after two minutes without a viewer.

Nix uses `cheyenne-world` in the XDG state and cache directories.
Podman uses the `cheyenne-world-state` and `cheyenne-world-cache` volumes.
With rootless Podman, use `nix develop -c make test` for the Python tests.
With Git, Make, and rootless Podman, use `make world` to start the globe.
Use `make nix-check` to test the flake at the current commit without a host Nix installation.

### From the source code

You need Python 3.9 or newer (3.10 or newer for the optional extras) and a current desktop browser
with WebGL (Chrome, Edge, Firefox or Safari). `./run.sh` starts the server; on Windows run
`python server.py` (or `.venv\Scripts\python server.py` once you have installed the optional
extras). To update, `git pull`.

Options of `server.py` and `run.sh`:

| Option | Default | Meaning |
| --- | --- | --- |
| `--port` | `8642` | Port to serve on |
| `--host` | `127.0.0.1` | Interface to bind. `0.0.0.0` exposes the board to your network |
| `--allow-host` | none | Another host name to serve the board under, such as `mybox.local`. Repeat for more. `localhost` and IP addresses always work |
| `--intel-budget` | `0.65` | Default daily spending cap, in US dollars, for Intel place extraction |
| `--cache-max-mb` | `1024` | Size cap for downloads kept in `.cache`, not counting the gazetteer (see [Development](#development)) |

### Optional extras

In the desktop app the packages below are already installed and the keys go in its key dialog, so
only the "how to get it" parts of this section apply. The rest is for the version run from the
source code.

The core board works with Python alone. Two features need a Python package and a free account, and
NISAR coherent change detection needs a free account only:

| Feature | Package | Account |
| --- | --- | --- |
| AIS ship tracking | `websockets` (every feed except Fintraffic, which works without it) | None for Fintraffic and Open Waters. Optional free keys for the other feeds (below) |
| Intel place extraction | `anthropic` | An Anthropic API login (`ant auth login`) or `ANTHROPIC_API_KEY` |
| NISAR coherent change detection | None | A free [NASA Earthdata](https://urs.earthdata.nasa.gov) login, as a token in `EARTHDATA_TOKEN` (below) |

For NISAR coherent change detection: register at [urs.earthdata.nasa.gov](https://urs.earthdata.nasa.gov),
log in once at [search.asf.alaska.edu](https://search.asf.alaska.edu) to approve the Alaska Satellite
Facility's access, then use **Generate Token** on your Earthdata profile page and store it as
`EARTHDATA_TOKEN` like the keys below. Tokens last 60 days; generate a new one when the board says
Earthdata refused it.

AIS keys, all optional, read from environment variables when the server starts:

| Variable | Feed | How to get it |
| --- | --- | --- |
| `AISSTREAM_API_KEY` | aisstream.io, the only whole-globe feed | Sign in at [aisstream.io](https://aisstream.io) with GitHub and create a key |
| `OPENWATERS_TOKEN` | Open Waters (raises its limits; works without) | [openwaters.io/ais/token](https://openwaters.io/ais/token/), free, no account |
| `PELYR_API_KEY` | Pelyr | Sign in at [dashboard.pelyr.com](https://dashboard.pelyr.com/stream); the key needs the `stream` capability |

Install both packages into a project environment:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`./run.sh` uses `.venv` automatically when it exists. If you start the server another way, use
`.venv/bin/python server.py`.

To store a key on macOS or Linux (zsh shown; use `~/.bashrc` for bash), run this, paste the key
when asked, then open a new terminal. Change the variable name for the other keys:

```sh
read -s "KEY?Paste key: " && echo "export AISSTREAM_API_KEY='$KEY'" >> ~/.zshrc && unset KEY
```

The server reads keys when it starts, so start it from a terminal that has them set.
Without the Anthropic login, the Intel tab still lists posts, but only those containing written
coordinates are placed on the map.

## Using the board

1. **Pick a fleet.** The `TRACKABLE ASSETS` tab of the left panel has four sections, closed until
   you click their heading: every satellite fleet under `ORBITAL`, the live ship and aircraft layers
   under `SEA AND AIR`, public cameras under `GROUND`, and fires and earthquakes under `HAZARDS`. A
   closed heading says which of its layers are on. The coloured lamp shows or hides a fleet on the globe. Clicking the name selects it: its ground tracks and sensor swaths are
   drawn and the mission panel opens on the right.
2. **Choose an area.** A scan covers the current view once you have zoomed in, or the focus: a
   point or a drawn area. Right-click the globe and choose `SET FOCUS POINT HERE` or
   `DRAW FOCUS AREA FROM HERE`, or use `POINT` and `AREA` in the scan panel. `LOCATE` finds a place
   name or `lat, lon`. A focus area is searched as a polygon (Sentinel, Landsat and NISAR) or by its
   bounding box (free releases and tasking plans), and ship detection, burn mapping and the graphs
   over time offer it as their area.
3. **Scan.** For Sentinel-2, Sentinel-1, Landsat 8/9 and NISAR the scan lists scenes already
   acquired in the lookback window (or an explicit date range) under `ACQUIRED`, and upcoming passes
   under `TASKING`. For the Vantor and Planet fleets, `ACQUIRED` lists their free releases from all
   dates. Footprints appear on the globe and on the timeline along the bottom.
4. **Open a footprint.** Click one on the globe, in the list or on the timeline. From there you
   can pick a visualisation, `RENDER ON BOARD`, save bands as GeoTIFF, or save the rendering as a
   PNG. Up to six scenes stay on the board at once.
5. **Move the clock.** The board runs in real time. The `TIME` buttons in the top bar jump it back
   or forward and `LIVE` returns to real time; `OPTIONS` holds the clock speeds (`1X`, `60X`,
   `600X`). `RUN CLOCK TO PASS` on an upcoming pass moves the board to that moment.
6. **Make a time-lapse.** After a Sentinel-2, Sentinel-1, Landsat or NISAR scan, the `TIME-LAPSE`
   section under the results builds a GIF of the focus point (2 to 25 km around it) or of the
   scanned view (up to 160 km across). Choose the visualisation, width and speed; for the radars
   (Sentinel-1 and NISAR), choose ascending or descending passes so the viewing geometry stays the
   same. Use the lookback and cloud limit to choose which scenes go in. Frames are reprojected to
   the same grid, so every frame lines up; dates that barely cover the area are left out. `SAVE GIF`
   keeps it. NISAR frames are cut from each product's browse image (about 120 m per pixel, about
   4 MB to fetch each), so a 10 km or wider radius works best, and brightness varies between dates
   because each browse image is contrast-stretched on its own.
7. **Make a share card.** `CARD` in the top bar (the current view), `SHARE CARD` on an Intel
   report, or the `BEFORE / AFTER` section under the scan results makes a PNG for social media. See
   [Share cards](#share-cards).
8. **Find ships.** In a Sentinel-1 scene's detail, `DETECT SHIPS` searches the open water around
   the focus point, or inside a polygon you draw, and compares what it finds with recorded AIS. See
   [Ship detection and dark vessels](#ship-detection-and-dark-vessels).
9. **Map burn scars.** After a Sentinel-2 scan, the `BURN SCARS` section compares a baseline date
   with later ones over a square, a drawn polygon or a whole tile. See [Burn scars](#burn-scars).
10. **Detect change with NISAR.** After a NISAR scan, the `COHERENT CHANGE` section compares two or
    three passes. See [NISAR coherent change detection](#nisar-coherent-change-detection).
11. **Graph an area over time.** Open `VIIRS (JPSS)` for `NIGHT LIGHTS OVER TIME` or
    `MODIS (TERRA/AQUA)` for `VEGETATION OVER TIME`, or right-click the globe and choose
    `NIGHT LIGHTS GRAPH HERE` or `VEGETATION (NDVI) GRAPH HERE`. See
    [Night lights over time](#night-lights-over-time) and
    [Vegetation (NDVI) and its anomaly](#vegetation-ndvi-and-its-anomaly).
12. **Watch long jobs.** Ship detection, burn mapping, time-lapses, coherent change detection and
    the graphs over time show their progress in the `ACTIVE PROCESSES` bar above the timeline, where each can be
    cancelled; a finished job stays there briefly with its result.
13. **Build an investigation.** `ADD TO INVESTIGATION` on a share card, a graph or a time-lapse
    keeps it as a trace. `INVESTIGATIONS` in the top bar opens the space where traces are put in
    order between your question and your conclusions, and exported. See
    [Investigations](#investigations).

**Drawing.** Focus areas, drawn search areas, the ruler and annotations are all drawn the same way:
click on the globe to add points. Double-click, press Enter or (for an area) click the first point
to finish; Backspace removes the last point and Escape cancels. The bar at the top shows the size,
or for lines the length and bearing, as you go.

### Layers, focus and map tools

![The Layers tab listing a focus area, scan footprints, a Sentinel-2 scene, FIRMS, satellite tracks and four annotations over Suez](docs/screenshots/layers.png)

- **Layers tab.** The third tab of the left panel lists everything drawn on the map, grouped as
  focus, scan, imagery, analysis (ship detection, burn scars, graphs over time), overlays (FIRMS, earthquakes, AIS,
  aircraft, cameras, Intel, satellite tracks) and annotations. Click a name to go to it; `X` removes it.
  `CLEAR ALL LAYERS` removes everything except annotations, which have their own `CLEAR`. Intel
  markers can be hidden here while the monitor keeps running. The tab's counter shows how many
  layers are on the map.
- **Right-click menu.** Right-click (or Ctrl-click) the globe, or press and hold it on a touch screen, for: set the focus point here, draw a
  focus area from here, clear the focus, the weather here (now and forecast, or history), a night
  lights or vegetation graph here, measure from here, a note, line, arrow or outline from here, copy the coordinates, and zoom in. A
  right-drag still rotates the globe.
- **Ruler.** `RULER` under `OPTIONS` in the top bar (or the right-click menu) measures along one or more legs, following great
  circles, with each leg's length and bearing and the total in kilometres and nautical miles.
  Measurements stay on the map until removed.
- **Annotations.** `NOTE`, `LINE`, `ARROW` and `OUTLINE` (in the Layers tab or the menu) draw in
  the chosen colour. Click one to edit its text or colour, see its length or area, copy it as
  GeoJSON, or delete it. Annotations are saved in this browser, appear on share cards (which list
  measurements), and can be exported and imported as GeoJSON from the Layers tab.

Other controls:

- **Visualisation.** `VECTOR`, `IMAGERY` and `METEO` switch what the globe is drawn with.
  `IMAGERY` is the Esri World Imagery mosaic. `METEO` is described under
  [Weather](#weather-meteo-and-point-forecasts).
- **Fires.** The `FIRMS THERMAL DETECTIONS` lamp under `HAZARDS` switches the overlay on.
  Hover a detection for its details; click it to designate it as the focus and scan for imagery.
- **Options.** `OPTIONS` in the top bar opens a menu with `GRID`, `NIGHT` and `CRT` (the graticule,
  the day/night terminator and the scanline effect), the clock speed, the `RULER` and the `GUIDE`.
  When the clock runs faster than real time, the speed shows on the button.
- **Data links.** The `LINKS` lamp beside the title shows the worst state of every data link
  (orbital elements, archive, tasking, imagery, Intel, AIS, ADS-B, cameras and earthquake alerts):
  a green square when all is well, amber when one is working or a triangle when degraded, and a red
  cross when one is down, with a count. Click it for each link's state. An optional extra that has
  not been set up, such as Intel place extraction without the Anthropic library, shows as a hollow
  square marked `NOT SET UP` and does not count as a fault.

### Guide, map key and keyboard

![The field guide on first run: numbered markers on the top bar, panels, globe and timeline, with the list of what each does](docs/screenshots/guide.png)

- **Guide.** The first time the board opens, the guide numbers its main controls and says what each
  does, with the keyboard shortcuts and a few tips. Open it again with `?` in the top bar, the `?`
  key or `OPTIONS` > `GUIDE`.
- **Map key.** The `KEY` panel at the bottom right explains whatever is switched on: aircraft types
  or altitude colours, ship types and AIS coverage, Intel report icons, fire radiative power,
  earthquake age and size, the camera kinds, and the `METEO` imagery times or colour scale. Its
  heading folds it to one line, and its `X` takes it off the map altogether; `K` or `OPTIONS` >
  `KEY` brings it back. The board remembers which.
- **Moving cards.** Drag a pop-up card (a report, an earthquake, a fire, a ship or aircraft, the
  weather card or the camera viewer) by its heading to move it out of the way. Once moved, a dashed
  line joins it to the place it describes and follows as the globe turns; for an aircraft it
  follows the aircraft. A moved card stays open while you pan, and the camera viewer stays where
  you put it when you open the next camera. On a phone the cards stay docked at the bottom.
- **Keyboard.** Press a key when no text box has the cursor:

  | Key | Does | Key | Does |
  | --- | --- | --- | --- |
  | `?` | Guide | `/` | Find a place |
  | `K` | Map key on or off | `1` `2` `3` | Assets, Intel or Layers panel |
  | `A` | Aircraft on or off | `S` | Ships on or off |
  | `F` | Fires on or off | `E` | Earthquakes on or off |
  | `C` | Cameras on or off | `V` `I` `M` | Vector, imagery or `METEO` |
  | `[` `]` | Clock back or forward an hour | `L` | Clock back to live |
  | `G` | Grid | `N` | Night shading |
  | `R` | Ruler | `Esc` | Close the open menu, card or viewer |

  Tab reaches every button and list row; Enter or Space opens a row. Lamps differ in shape as well
  as colour, and so do the camera kinds on the map (a filled dot for live video, a ring for a clip
  and a small dot for a still).

### Phones and tablets

![Cheyenne on a phone: cameras over London, the Trackable Assets drawer with fires and earthquakes, and a TfL camera clip in the viewer](docs/screenshots/phone.png)

At 820 pixels wide and below (phones, and tablets held upright), the top bar folds onto two rows and
the left panel becomes a drawer: `ASSETS`, `INTEL` and `LAYERS` along the bottom open it, and
tapping the same button again, or the grip at its top, closes it. `KEY` opens the map key. The
mission panel, camera viewer, weather card and other cards dock along the bottom edge, full width.
Press and hold the globe for the right-click menu. The time steps, the timeline and the readouts
are left out on a phone; the share card moves into `OPTIONS`.

### Share cards

| | |
| --- | --- |
| ![Alert card: an unverified Telegram claim of a strike at Ras Tanura, Saudi Arabia, on the imagery basemap beside the report text](docs/screenshots/card-alert.png) Alert card: an unverified claim from a Telegram channel, on the imagery basemap | ![Before / after card: two Sentinel-2 images of a storage-tank site on the Saudi Red Sea coast, three days apart, the second with a smoke plume](docs/screenshots/card-before-after.png) Before / after card: two Sentinel-2 images three days apart |

Cards are PNG images drawn in the board's own style, for posting on social media.

![A map card in the light paper look: fires, earthquakes and cameras across northern California beside a white details panel](docs/screenshots/card-light.png)

- **Map card.** `CARD` in the top bar captures the middle of the board as it is drawn now, beside
  a panel listing what is on it: the rendered scenes, fire detections, ships, Intel reports,
  ship-detection results, burn scars and NISAR coherent change, with the view's centre and width. With ship detections on the map, the
  card shows the counts in large figures and a key to the colours.
- **Alert card.** `SHARE CARD` on a placed Intel report captures the board around it as it is
  drawn now, so switch on FIRMS or AIS, or render a scene, first to include them. Beside the map go
  the report text, source, time and place, counts of the fire detections, ships and other reports
  in the picture, the scenes shown, and a notice that the report is unverified. `MAP` widens or
  tightens the picture. The board's focus marker, scan outline and footprints are left out.
- **Before / after card.** Two scenes of the same area side by side (stacked in the taller sizes),
  each with its date, time, sensor, visualisation, resolution and cloud cover. The `BEFORE / AFTER`
  section under the scan results picks them: by default the clearest older and newer scenes, or
  the newest pre- and post-event images of a free release. Any scene's detail also has
  `SET AS BEFORE` and `SET AS AFTER`, so the two can come from different fleets, for example
  Sentinel-2 before and Vantor after. Each image is fetched afresh at card resolution over the same
  area, centred on the focus point or the scanned area; `AREA` sets its size. Same-day scenes are
  stitched, and the card always reads in date order.
- **Options.** Three sizes (16:9, 1:1 and 4:5), an optional headline, and the look: `DARK BOARD`
  as on screen (with the scanline effect if wanted) or `LIGHT PAPER`, dark text on a light page for
  reports and print. The map itself is drawn as on the board either way.
  Each card comes with suggested post text, including the credits. `SAVE PNG`, `COPY IMAGE` and,
  where the browser offers it, `SHARE…` send it on.
- **Credits and licences.** Every card credits its data along the bottom. Cards that include
  Vantor, Maxar or Planet imagery also say that it is licensed for non-commercial use only.

### Investigations

![An investigation of the explosion in Barič, Serbia: a Sentinel-2 before / after, NISAR coherent change and a night-lights graph on the line of inquiry between the question and the conclusions, with the tray of traces on the left](docs/screenshots/investigations.png)

An investigation is a piece of analysis laid out in order: the question it asks, the pictures
that answer it, and what you conclude. `INVESTIGATIONS` in the top bar opens it over the board
(on a phone it is in the Options menu); Escape or `X` closes it and the board is as you left it.

The example here asks how much damage the explosion at the Prva Iskra explosives plant in Barič,
Serbia, did on 12 December 2026. Three traces answer it: a Sentinel-2 before / after card, a map
card of the NISAR coherent change across the date, and the night lights over the town for the
three months around it.

- **Traces.** A trace is a picture made on the board, kept with an investigation.
  `ADD TO INVESTIGATION` adds one from:
  - any share card: the map view, an Intel alert, or a before / after pair. A map card of the
    board with ship detections, burn scars or coherent change on it is how those become traces;
  - a night-lights or NDVI graph;
  - a finished time-lapse (its first frame, as a still).

  Inside the investigation, `+ THE MAP VIEW` goes to the map card of the board as it is now and
  comes back when the card is added or closed. A trace goes to the investigation that was open
  last, and waits in the tray on the left.
- **The line of inquiry.** Drag a trace from the tray into the main space, or press `PLACE`, to
  put it on the line. The line runs from the question through each trace in turn to the
  conclusions, with an arrow between one trace and the next; where a row is full it turns and
  runs back the other way, so each trace sits beside the one before it. Drag a trace along the
  line to change the order, and the others move aside to show where it will land. `◀` and `▶`
  move it one place without dragging. `X`, or dragging it off the space, sends it back to the
  tray; `DELETE` in the tray removes it for good.
- **Text.** Each trace on the line has a title and a note under its picture for what it shows
  or why it matters. `THE QUESTION` opens the investigation and `CONCLUSIONS` closes it.
- **Your name on it.** Beside the title go your social media handle and a logo or display
  picture. They appear on every exported image, and a new investigation starts with the ones
  you used last.
- **Several investigations.** `NEW` starts another, the list beside it switches between them,
  and `DELETE` (pressed twice) removes the open one with its traces. Everything is saved as you
  type, in this browser.

![The Barič investigation exported as a single image: the question, three traces joined by arrows, and the conclusions, with the author's handle and picture](docs/screenshots/investigation-export.png)

`EXPORT` makes the investigation into something to post or send:

- **Series.** A numbered set of images: the question, one for each trace with its note, and
  the conclusions. Each carries the title, its number ("02 / 05"), the line of inquiry along the
  bottom with the current step lit, and your handle and picture. Sizes are 16:9, 1:1 and 4:5, as
  for share cards. `SAVE IMAGES (ZIP)` saves them as numbered PNG files in one ZIP; `SHARE…`,
  where the browser offers it, hands them to another app.

  ![The Barič investigation as a series of five square images: the question, the three traces with their notes, and the conclusions](docs/screenshots/investigation-series.png)
- **Single.** One tall image of the whole line, three traces across (1600 px wide) or two
  (1080 px, for phones).
- **PDF.** The series as the pages of one document.
- **Look.** `DARK BOARD` or `LIGHT PAPER`, as for share cards. The traces themselves stay as
  they were made, so choose a card's look before adding it.

Only traces on the line are exported; those still in the tray are left out.

### Ship detection and dark vessels

![Sentinel-1 ship detection in Suez Bay: 96 objects found in the anchorage; with no AIS recorded at the pass, open-water detections are marked not compared and those by the shore near shore](docs/screenshots/ship-detection.png)

Open a Sentinel-1 scene (`IW` mode) and use the `SHIP DETECTION` section:

- **Area and settings.** The search covers 10, 20 or 40 km square around the focus point (or the
  middle of the view), `DRAWN`: a polygon up to 50 km across, so a harbour mouth, a shipping lane or
  an anchorage can be searched without the land around it, or `FULL SCENE`: the whole footprint
  of about 250 × 170 km. `SENSITIVITY` trades missed ships against false alarms. `FIXED` also
  searches up to two earlier passes from the scan results.
- **Full scenes.** A whole scene is searched in pieces, two at a time, at `10 M` (full detail, up
  to about 2.5 GB) or `20 M` (a quarter of the data, averaged as radar power; ships under about
  40 m are often missed). A coarse land map is read first, so pieces that are all land are skipped
  without fetching their radar: a coastal scene over the Gulf of Suez took under two minutes at
  20 m. The board asks before any search of more than about 400 MB.
- **How ships are found.** The co-polarised backscatter is fetched at its full 10 m resolution from
  the Planetary Computer, and ESA WorldCover marks the land. Only open water at least 60 m from the
  shore is searched. Sea clutter is estimated locally, and groups of pixels far brighter than the
  sea around them become detections, each with a rough length. A 20 km square takes about 25 MB
  and 15 to 40 seconds per pass.
- **How detections are classed.** Each is compared with where AIS ships said they were at the
  moment of the pass, allowing for the radar displacement of moving ships (about 120 m for each
  metre per second of speed towards or away from the satellite):

  | Class | Meaning |
  | --- | --- |
  | `AIS MATCH` | An AIS ship reported being here |
  | `DARK CANDIDATE` | No AIS ship accounts for it, although AIS was being received here at the time |
  | `NEAR SHORE` | Unmatched, but within 150 m of land: often a pier, breakwater or moored craft |
  | `PERSISTENT` | Unmatched, and found at the same spot on every earlier pass: probably a platform, turbine or ship at long-term anchor |
  | `NOT COMPARED` | No AIS was recorded here at the time, so it could not be checked |
  | `AIS, NO RADAR RETURN` | An AIS ship over the searched water with no detection: usually a small craft; for a large ship, check for a false (spoofed) position |

- **Results.** Detections appear on the globe and in a list (dark candidates first); click one for
  its size, brightness, the matched ship and whether it was seen on earlier passes. `SAVE GEOJSON`
  exports them, and `SHARE CARD` makes a map card.

**Recording AIS for comparison.** Free AIS feeds are live only, and Sentinel-1 scenes reach the
archive 6 to 12 hours after the pass, so there is no AIS to compare with unless this board
recorded it. Use `RECORD VIEW` or `DRAW AREA` in the AIS panel, or `RECORD AIS HERE` after a detection.
While any area is recording, the server keeps the feeds running with no browser open and keeps a
week of positions on disk. The `TASKING` tab lists the next Sentinel-1 passes. The board only
compares a pass with AIS if at least two ships reported in the recording area within 30 minutes of
it, so a recording area that the running feeds do not reach is not mistaken for an empty sea.

Detections are leads, not findings. A dark candidate may be a ship with AIS switched off or
spoofed, a ship the feeds did not hear, or something that is not a ship (a wreck, a buoy, ice,
breaking waves or a radar artefact). Ships under about 15 m, and ships alongside a quay, are
usually missed, and lengths are rough. AIS coverage is the main limit: with free feeds it is good
off Europe and North America and thin or absent in much of the world (see [AIS](#ais-ship-tracking)).

### Burn scars

![Burn scars on Flinders Island, Tasmania, in November 2026: patches first seen burnt on 24 November, inside a drawn polygon](docs/screenshots/burn-scars.png)

After a Sentinel-2 scan, the `BURN SCARS` section maps burnt ground and follows it through time:

- **Area.** 10, 20 or 50 km square around the focus point (or the middle of the view), a `DRAWN`
  polygon up to 60 km across, or `FULL TILE`: the whole 110 km Sentinel-2 tile under the focus or
  the middle of the view. Areas up to about 40 km are mapped at 20 m pixels, larger ones a little
  coarser, and a full tile at 40 m (about 0.5 GB for five dates, a minute or two). A full tile
  covers that tile only: a fire across a tile edge is cut at the edge, so use a drawn area there.
- **Dates.** Tick the dates to compare, up to eight. The earliest ticked date is the baseline,
  before the fire; each later date is compared with it. By default the board ticks the clearest
  early date, the newest reasonably clear one and the clearest dates in between. The cloud figure
  in the list is for the whole scene.
- **Method.** For each date the near-infrared (B08) and shortwave-infrared (B12) bands are fetched
  as raw reflectance, and Sentinel-2's own scene classification masks cloud, cloud shadow (with a
  40 m margin), water and snow. The Normalized Burn Ratio, NBR = (B08 − B12) / (B08 + B12), falls
  sharply when vegetation burns. A pixel counts as burnt when its drop from the baseline (dNBR)
  passes the threshold and the ground afterwards is dark and has a low NBR, as charred ground is.
  That second test keeps out most fields that were harvested or dried out between the dates.
  Patches under half a hectare are dropped.

  | Sensitivity | dNBR at least | Use |
  | --- | --- | --- |
  | `STRICT` | 0.44 | Moderate-high severity and above; fewest false alarms |
  | `NORMAL` | 0.27 | Moderate-low severity and above |
  | `LENIENT` | 0.10 | Includes low severity; also catches more harvested or cleared fields |

- **Results.** The burn map is drawn on the globe, coloured by the date each patch was first seen
  burnt or, with `COLOUR BY` `SEVERITY`, by the USGS dNBR severity classes. A chart and table give
  the new and total burnt area for each date and how much of the land was clear of cloud. A burn
  hidden by cloud on one date appears on the next clear one, and dates with less than half the
  land clear are marked. `SAVE CSV` exports the figures and `SHARE CARD` makes a map card.

A 20 km square takes 10 to 30 seconds per date and about 10 MB per Sentinel-2 tile. Check results
against the imagery itself (the `SHORTWAVE INFRARED` and `NBR BURN RATIO` visualisations show burn
scars clearly) and against FIRMS detections.

### NISAR coherent change detection

![Map card of NISAR coherent change in Kyiv: coherence loss in red over part of the Ukrplastik factory between passes on 10 and 22 November 2026, which bracket the strike reported there on 17 November](docs/screenshots/ccd-kyiv.png)

*Coherence loss over part of the Ukrplastik factory in Kyiv between NISAR passes on 10 and 22
November 2026, with a 29 October to 10 November reference pair. News reports put a strike on the
site on 17 November.*

After a NISAR scan, the `COHERENT CHANGE` section compares NISAR passes over the focus or the
middle of the view.

- **What it shows.** Coherence measures how much the radar "texture" (phase) of the ground stayed
  the same between two dates, from 0 to 1. Buildings, roads and bare ground stay coherent for months;
  anything that disturbs the surface (vehicles, digging, demolition, cratering, ploughing, fire,
  flooding) destroys coherence, often where nothing can be seen in the imagery.
- **Scenes.** The section finds NISAR geocoded SLC (GSLC) scenes for the scan area and its lookback
  (at least 60 days), grouped by track and frame: only scenes from one track and frame share a
  grid and can be compared. Pick `AFTER`, `BEFORE` and optionally an earlier `REFERENCE`; by
  default the newest three. Choose the polarisation (HH where available) and the area: 5, 10 or
  20 km square, or the focus area up to 30 km across.
- **Two scenes.** The map shows their coherence. Low coherence marks change, but also water,
  forests and fields, which never stay coherent for long.
- **With a reference.** The reference and before scenes show what is normally coherent. Coherence
  loss is ground that was coherent then (0.5 or more) and dropped by at least 0.3 between before
  and after: the classic coherent change detection product, drawn in red. `SHOW` switches between
  the loss, the before/after coherence and the reference coherence.
- **How.** Each GSLC product is an HDF5 file of 12 to 13 GB on NASA Earthdata. The server reads
  only the compressed blocks covering the area (roughly 20 to 100 MB a scene) over HTTP range
  requests, with its own small HDF5 reader, and the browser computes coherence over a window of
  about 50 to 70 m. Calm water, radar shadow and pixels without data are left out.
- **Access.** Needs `EARTHDATA_TOKEN` (see [Optional extras](#optional-extras)). Without it the
  section lists the scenes but cannot read them.

`SAVE PNG` saves the overlay and `SHARE CARD` makes a map card.

### Night lights over time

![Night lights over Khartoum: the Black Marble image for a night in July 2022 on the globe, and the mean radiance of a 50 km square from 2012 to 2026 in the VIIRS panel](docs/screenshots/night-lights.png)

Lights seen from orbit at night follow people and power: they fall with blackouts, damage,
displacement and curfews, and rise with reconstruction, new camps and gas flaring. Open
`VIIRS (JPSS)` in the `ORBITAL` list (group `DAILY GLOBAL`), or right-click the globe and choose
`NIGHT LIGHTS GRAPH HERE`.

- **Imagery.** The `DAILY GLOBAL MOSAIC` list has three kinds of night image for any date:
  - `BLACK MARBLE (NIGHTLY)` from NOAA-20, NOAA-21 or Suomi NPP: NASA's Black Marble product
    (VNP46A2 and its equivalents), the Day/Night Band corrected for moonlight, atmosphere and
    viewing angle, with cloudy nights filled from the last clear one. This is the layer to compare
    between dates.
  - `NIGHT LIGHTS (DNB)`: the uncorrected radiance of one night, with cloud and moonlight in it.
  - `NIGHT LIGHTS + CLOUD (BLUE/YELLOW)`: lights in yellow over cloud in blue, to tell a blackout
    from an overcast night.
- **Graph.** `NIGHT LIGHTS OVER TIME` graphs the mean radiance, in nW/cm²/sr, of every pixel in
  the area on each night.
  - **Area.** A 10, 20, 50 or 100 km square around the focus point (or the middle of the view), a
    `DRAWN` polygon, or the `FOCUS AREA` when there is one. Pixels are about 500 m at the equator
    and each is weighted by the ground it covers. At most four map tiles are read per night, so
    an area more than about 150 km across is read at a coarser zoom; the panel shows the pixel
    size before you start.
  - **Satellite.** `NOAA-20` (from January 2018, usually up to last night), `SUOMI NPP` (from
    January 2012, the longest record, but weeks behind the others) or `NOAA-21` (from February 2023).
  - **Period.** The last 90 days, 1 year, 3 years or `ALL` of the satellite's record, ending at
    the board time, so winding the clock back graphs an earlier period. At most 400 nights are
    read: a longer period is sampled evenly (every 3 nights for 3 years, about every 9 for
    NOAA-20's whole record) and gets a monthly mean drawn over the nightly line.
- **Results.** The mean of the latest 30 nights with data, against the first 30 nights of the
  period and, when the period reaches back that far, against the same nights a year earlier; the
  dimmest and brightest nights; and how many nights were left out and why. Hover the graph for a
  night's figure; click it to put that night's Black Marble image on the globe. `SAVE CSV` exports
  the series and `SAVE PNG` a 1600 × 900 picture of the graph.

A year, or a satellite's whole record, takes 20 to 40 seconds. Nothing needs a key.

**Reading it.** Compare like seasons: snow brightens winter nights, and vegetation, haze and dust
change through the year. Fires and gas flares are light too. Because cloudy nights repeat the last
clear one, a change can show a few days late and a long overcast spell draws a flat line. Check a
fall against the images either side of it before reporting it.

### Vegetation (NDVI) and its anomaly

![NDVI of a 100 km square in southern Zambia from 2022 to 2026 against its 2011 to 2020 normal, with the 2024 drought as a run of bars below normal, and the NDVI image for April 2024 on the globe](docs/screenshots/ndvi-anomaly.png)

NDVI, the Normalized Difference Vegetation Index, (NIR − red) / (NIR + red), measures how green
the ground is: near 0 for bare soil, 0.2 to 0.5 for grass and crops, up to 0.9 for dense forest.
What matters is usually not the value but how it compares with a normal year. Open
`MODIS (TERRA/AQUA)` in the `ORBITAL` list, or right-click the globe and choose
`VEGETATION (NDVI) GRAPH HERE`.

- **Imagery.** `TERRA NDVI (16-DAY)` and `AQUA NDVI (16-DAY)` in the `DAILY GLOBAL MOSAIC` list
  show NASA's MODIS vegetation index (MOD13 and MYD13) for any 16-day period since 2000; the date
  buttons step 16 days at a time.
- **Graph.** `VEGETATION OVER TIME` graphs the area's mean NDVI in every 16-day composite.
  - **Area.** As for night lights. Pixels are about 250 m at the equator, coarser for an area
    more than about 80 km across.
  - **Satellite.** `TERRA` (composites from day 1, 17, 33... of each year, from 2000) or `AQUA`
    (from day 9, 25, 41..., from 2002). The two are 8 days out of step, so one can check the other.
  - **Show.** The last 1, 2 or 5 years, ending at the board time.
  - **Normal.** The baseline: the 5, 10 or 20 years before the first year shown (fewer when the
    satellite's record is shorter). For each composite, the normal is the mean NDVI of the same
    composite in those years, so a March value is compared only with other Marches. The years
    shown are never part of their own baseline.
- **Results.** The upper graph shows NDVI as a white line over its normal (dashed) and the range
  of the baseline years (shaded). The lower graph shows the anomaly, NDVI minus normal, as bars:
  green above normal, brown below. The readout and the CSV also give the anomaly as a percentage
  of normal and as a z-score, the anomaly divided by the standard deviation of the baseline years
  (given when there are at least five). Hover for a composite's figures; click to put that
  composite on the globe. `SAVE CSV` and `SAVE PNG` export the series and the graph.

Two years against a ten-year normal reads about 275 composites and takes 20 to 40 seconds.

**Reading it.** A run of negative anomalies through a growing season points to drought, crops
that failed or were not planted, clearing or fire; a single low composite is more often cloud.
A z-score beyond about ±2 is unusual for the place. Snow and persistent cloud lower NDVI, so
winter values in snowy places say little about plants. Over a large or mixed area the mean hides
detail: draw the area around the fields, forest or rangeland in question.

### Free releases and NISAR

- **Vantor WorldView / Legion.** Selecting the fleet lists every disaster with free imagery under
  `RELEASED EVENTS`; click one to fly there. Zoomed in, `ACQUIRED` lists the images over the view:
  the Vantor Open Data Program since late 2025, and the Maxar Open Data Program archive from 2017 to
  2025. Pre-event and post-event images are marked.
- **Planet SkySat / Pelican.** The same for Planet's Crisis Response releases: SkySat and Pelican
  (50 to 80 cm) and PlanetScope (3 to 4 m) scenes, before and after each event.
- **Rendering.** `RENDER ON BOARD` streams the image straight from the provider's cloud-optimised
  GeoTIFF at full resolution: only the parts on screen are downloaded. Zoom in to see the detail.
  Each image can also be saved whole (often 0.5 to 1.5 GB). The imagery is licensed CC BY-NC 4.0:
  non-commercial use only, with credit to Vantor or Planet.
- **NISAR.** The NASA-ISRO L-band radar, listed under `OPEN ARCHIVE`. The scan finds geocoded
  backscatter products (GCOV) from the Alaska Satellite Facility, and `RENDER ON BOARD` drapes each
  product's browse image (about 120 m per pixel, polarisations as colour), or the `TIME-LAPSE`
  section animates them. The full-resolution HDF5 product downloads from the detail panel after a
  free NASA Earthdata login. Products from the provisional release (before October 2026) publish
  their browse georeference only behind that login, so the board positions those browse images
  from the product footprint instead, to within about one browse pixel.
- The first scan of each release catalogue indexes it in the background (about 20 s for Vantor,
  40 s for Planet, 2 to 3 minutes for the Maxar archive). The index is kept in `.cache/opendata` and
  refreshed every six hours (weekly for the archive).

### What the future footprints mean

| Label | Source | Reliability |
| --- | --- | --- |
| `PLANNED` | ESA acquisition plans for Sentinel-1 and Sentinel-2 | The operator's published schedule. Revised without notice. |
| `PREDICTED` (Landsat and other fixed-swath sensors) | Computed from current orbital elements and swath width | Good for about a week; Landsat images all daylit land. |
| `PREDICTED` (commercial, steerable sensors) | Same computation, using the sensor's pointing range | Opportunity only. Whether the operator is tasking the area is not public. |

## AIS: ship tracking

![Live AIS positions off the Netherlands with one ship's details open](docs/screenshots/ais.png)

The `AIS SHIPPING` lamp under `SEA AND AIR` in the `TRACKABLE ASSETS` tab shows ships reporting
their position over AIS, the radio transponder system commercial ships are required to carry. While it is on, the server
merges four free feeds into one picture. A ship heard by several feeds appears once, and an older
report from a slower feed never overwrites a newer one.

| Feed | Area | Key | How it is used |
| --- | --- | --- | --- |
| [aisstream.io](https://aisstream.io) | Whole globe, volunteer shore receivers | `AISSTREAM_API_KEY` | One live connection for the whole globe, about 90 messages a second |
| [Fintraffic Digitraffic](https://www.digitraffic.fi/en/marine-traffic/) | Finnish waters: Gulf of Finland, Archipelago Sea, Gulf of Bothnia | None | Polled once a minute, plus ship details every 10 minutes |
| [Open Waters AIS](https://openwaters.io/ais/) | Strongest in Norway (the official BarentsWatch feed) and the Nordics; also relays Fintraffic, AISHub, aisstream and volunteer stations | None (`OPENWATERS_TOKEN` optional) | Follows the board's view, because it cannot take the whole globe |
| [Pelyr](https://pelyr.com) | Community stations and third-party feeds; no coverage table published | `PELYR_API_KEY` | Follows the board's view, like Open Waters |

The panel lists each feed with its state and message rate, and the credits each feed requires.
Feeds that follow the view cover only part of it when you are zoomed out (100 square degrees for
Open Waters without a token, 400 with one, and 3.5 million km² for Pelyr's free plan), centred on
the middle of the screen. The panel says when that is happening.

- **Ships.** Icons point the way each ship is heading and are coloured by type: cargo, tanker,
  passenger, fishing, military and law enforcement, tug and service, leisure, and other. Ships
  appear as they report: moving ones within seconds, moored ones within a few minutes. Ship types
  and names arrive in a separate message every six minutes, so icons stay grey until then.
  Ships not heard for an hour are dropped.
- **A ship.** Click one for its name, MMSI, IMO, call sign, flag (from the MMSI), type, status,
  speed, destination, size and draught, which feeds heard it, and the track this board has
  recorded over the last six hours. `DESIGNATE FOCUS` searches imagery of the ship's position.
- **Coverage.** `COVERAGE` shades 0.5° cells by how many reports per hour this board has received
  there, from all feeds. It keeps accumulating across sessions in `data/ais-coverage.json`, so it
  becomes more reliable the longer you run it. Places covered only by a view-following feed show up
  once you have looked at them.
- **Filters.** `MOVING` hides ships at anchor or moored; the type icons hide or show each type.
- **Recording areas.** `RECORD VIEW` keeps the feeds running for the visible area, and `DRAW AREA`
  for a polygon you draw (each up to 30 square degrees of bounding box, 12 areas), even with no browser open, and saves every ship's position there at
  most once a minute to `data/ais-archive.db`, kept for 7 days. Each area shows how many ships
  reported in it in the last hour; none means the running feeds do not reach it. Recording is what
  makes [dark-vessel comparison](#ship-detection-and-dark-vessels) possible.

![Free AIS coverage recorded over 26 minutes: dense along Europe's coasts, almost none in the Black Sea, Red Sea or Persian Gulf](docs/screenshots/ais-coverage.png)

What to expect:

- **Coverage is coastal and uneven.** All four feeds rely on shore receivers, which hear ships out
  to roughly 15 to 40 nautical miles. Northern Europe, the Mediterranean's northern shore and North
  America are well covered, and Finland and Norway best of all thanks to their official feeds. The
  Black Sea, Red Sea, Persian Gulf and Arabian Sea have little or none, and the open ocean has
  none. Outside the Nordics, Open Waters mostly relays what aisstream already provides.
- **Positions and identities are self-reported.** GPS jamming and spoofing are common in conflict
  areas, so ships can report false positions. Warships rarely broadcast AIS, and some ships switch
  it off or broadcast a false identity. A ship missing from the map proves nothing.
- **No history.** The board only knows what it has heard since it was switched on, plus what its
  recording areas have saved, unless you connect an [AIS logger](#using-an-ais-logger).
- **Terms.** None of the feeds offers an uptime guarantee, and aisstream and Pelyr do not allow
  browsers to connect directly, which is why the server merges the data. Open Waters and Pelyr are
  free for personal, non-commercial use only. Pelyr's terms forbid proxying its service to third
  parties and require its credit wherever the data is shown, so only run the board with your Pelyr
  key for yourself, not as a shared server. Fintraffic's data is CC BY 4.0 and Norway's is NLOD 2.0;
  the panel shows the credits each requires.

### Using an AIS logger

This is optional. Without it the board works as described above. An AIS logger is a separate,
always-on service that records every report from the same free feeds and keeps weeks of
history, on a small server of your own. It must answer the logger API (`/v1/at`, `/v1/ship`,
`/v1/health`). Point the board at one with an environment variable:

```sh
export AIS_LOGGER_URL=http://127.0.0.1:8650
```

With it set:

- **Dark-vessel comparison** uses the logger's history as well as this board's recordings, so a
  Sentinel-1 pass can be compared with AIS anywhere the logger's feeds heard ships, without
  recording the area first. The result names the logger's feeds (`LOGGER: AISSTREAM`) and shows
  their credits, and they are saved in the GeoJSON and printed on share cards.
- **Ship card.** Ships open even when this board no longer has them in memory. The track can be
  fetched for `6 H`, `24 H`, `7 D` or `30 D`. The card also lists every name, call sign and IMO
  number the ship has broadcast, and every destination it has reported.
- **Ships in the past.** With the board clock set more than ten minutes back (`[`, or `CLOCK TO`
  on a pass or report), the ship layer shows where ships were at that time, and its tag changes
  from `LIVE` to `PAST`. Zoom in to about 120 square degrees or less. `L` returns to live ships.
- **The AIS panel** lists `AIS LOGGER` with the feeds, and says how far back its history goes, or
  why it cannot be reached.

If the logger cannot be reached, the board uses its own data and says so, and tries the logger
again after 30 seconds. While a logger is set, the board's own Pelyr subscription is limited to
900,000 km², because Pelyr's free allowance is shared by every connection on the account.

**Your data only.** The logger's data comes under the feeds' terms: Open Waters and Pelyr are for
personal use, and Pelyr forbids passing its data on. So the board uses the logger only while it is
bound to this machine. If it is started with `--host` set to anything other than localhost, the
logger is switched off, unless you also add `--share-ais-logger`.

**Reaching a logger on another machine.** Keep it on that machine's loopback interface and reach it
through an SSH tunnel, run outside the board:

```sh
ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes -L 8650:127.0.0.1:8650 user@your-server
```

To keep the tunnel up across sleep and restarts on macOS, run that command from a launchd agent
with `KeepAlive` set and `ThrottleInterval` set to at least 60. If your server's firewall limits
SSH connections, a tunnel retrying in a tight loop can get your address blocked.

## ADS-B: aircraft tracking

![Live aircraft over southern England coloured by type, with trails and one aircraft's details open](docs/screenshots/adsb.png)

The `AIRCRAFT (ADS-B)` lamp under `SEA AND AIR` in the `TRACKABLE ASSETS` tab shows aircraft
broadcasting their position over ADS-B, as received by volunteer receivers on the ground. While it is on, the server polls a free
community network for the aircraft in view and passes them to the board. No key is needed.

| Feed | Key | How it is used |
| --- | --- | --- |
| [adsb.fi](https://adsb.fi) open data | None | The main feed. The view is covered with circles of up to 250 nautical miles, one request every 1.5 s (adsb.fi allows one a second), and the worldwide list of military aircraft every 30 s |
| [adsb.lol](https://adsb.lol) | None | Stands in only while adsb.fi is failing, because it allows 500 requests a day per address. adsb.fi is tried again every minute |

- **Aircraft.** Icons point along each aircraft's track and are coloured by kind: military, of
  interest (government and other flagged aircraft), airliner, business and regional, light
  aircraft, helicopter, drone and balloon, and other. `ALTITUDE` colours them from orange near the
  ground to violet above 40,000 ft instead. Between updates, airborne aircraft are moved along
  their track once a second, so they glide rather than jump. Callsigns appear when zoomed in, and
  altitude and speed closer still. `ON GROUND` shows or hides aircraft at airports; the type icons
  hide or show each kind.
- **Trails.** `TRAILS` draws each aircraft's path over the last ten minutes, as recorded by this
  board since the layer was switched on.
- **An aircraft.** Click one for its callsign, registration, type, operator, year built, ICAO
  address, category, flags (military, of interest, privacy address, limited display), squawk,
  altitude, vertical rate, speed and track, the source of its position (ADS-B, MLAT, TIS-B or
  others), GPS quality (low integrity values can mean jamming or spoofing), and the trail recorded
  over the last 30 minutes. `FOLLOW` keeps the map centred on it until you drag the map;
  `DESIGNATE FOCUS` searches imagery of its position. Links open it on adsb.fi, ADS-B Exchange and
  Planespotters.
- **Search.** Type a callsign (`BAW462`), flight number (`BA462`), registration (`G-EUXC`) or
  ICAO address (`4CA2B1`) in the box at the top of the panel and press `FIND`. The whole network is
  searched, not just the view, and a single match is flown to and opened. Flight numbers of about
  120 airlines are converted to their radio callsign (`BA` to `BAW`, `FR` to `RYR`), but airlines
  often fly under callsigns that do not follow the flight number (Ryanair's FR1234 may be
  `RYR5JK`), so if a flight number finds nothing, try the callsign or registration. A partial
  callsign (`BAW`) lists matching aircraft the board has already heard, and aircraft heard without
  a position (often military aircraft answering radar) are listed separately.
- **Lists.** The panel lists military aircraft in view (highest first) and any squawking 7500
  (hijack), 7600 (radio failure) or 7700 (emergency) or declaring an emergency, which are also
  ringed in red on the map. Click a row to go to the aircraft.
- **Wide views.** A view needing more than nine 250 NM circles (roughly 1,900 km across) is not
  fetched in full. The board then shows military aircraft worldwide, and aircraft already heard
  until they age out, and says so in the panel.

What to expect:

- **Coverage follows the volunteers.** Europe, North America and much of Asia and Australia are
  well covered. Africa, the Middle East, Russia, the oceans and conflict zones have gaps, and
  aircraft low over remote areas are often out of range. MLAT positions need several receivers.
- **Not every aircraft broadcasts.** Many military and state aircraft fly with their transponder
  off, or send only Mode S replies without a position, so they never appear. An aircraft missing
  from the map proves nothing.
- **Positions are self-reported.** GPS jamming and spoofing can corrupt positions, especially in
  and around conflict areas; the GPS quality line in an aircraft's details helps spot it.
- **Nothing is stored.** Aircraft and trails are kept in memory only while the layer is on.
- **Terms.** adsb.fi open data is for personal, non-commercial use, may not be resold, and must be
  credited with a link to adsb.fi, which the panel shows. Share cards credit it as well.

## Earthquakes

The `EARTHQUAKES (USGS)` lamp under `HAZARDS` in the `TRACKABLE ASSETS` tab shows the US Geological
Survey's real-time earthquake feeds, which cover the whole world and are updated every minute.
The browser fetches them directly; no key is needed.

- **On the map.** Each event is a circle sized by magnitude and coloured by age: red within the
  last hour, orange within a day, yellow within a week, and buff after that. Events in the last
  hour pulse. Magnitudes of 4.5 and above are labelled. Events USGS identifies as something other
  than an earthquake (explosions, quarry blasts, ice quakes and others) are violet.
- **Window and size.** `HOUR`, `DAY`, `WEEK` or `MONTH`, and `ALL`, `M2.5+` or `M4.5+`. The month of
  all events is about 7 MB. The panel lists the largest events in the window.
- **An event.** Click one for its magnitude and type, place, time, depth, epicentre, PAGER impact
  level (USGS's estimate of casualties and damage, from green to red), tsunami flag, ShakeMap
  intensity, Did You Feel It? reports, significance, and whether a seismologist has reviewed it.
  Links open the USGS event page and ShakeMap. `DESIGNATE FOCUS` searches satellite imagery of the
  epicentre, for example to look for damage.
- **Alerts.** Every minute the board checks USGS's list of magnitude 4.5+ events from the last day,
  and raises an alert card (top left) for each new earthquake at or above the `ALERTS` threshold:
  `M5+` by default, or `M6+`, `M7+` or `OFF`. This works whether or not the overlay is shown, and the
  setting is remembered. Clicking a card shows the event. `SOUND` plays a tone with each alert, and
  `DESKTOP` also shows a system notification while the board is in the background (the browser asks
  for permission first). On opening the board, earthquakes from the last three hours that have not
  been alerted before are alerted; each event is alerted once, including when USGS later raises its
  magnitude past the threshold.

What to expect: first locations and magnitudes are automatic and are often revised within minutes
to hours, and small events outside the United States appear only when a network reports them to
USGS (worldwide coverage is complete from about magnitude 4.5). USGS data is public domain.

## Ground: live cameras

![A live Caltrans stream of the I-110 in Los Angeles playing in the camera viewer, with the camera layer around it](docs/screenshots/cameras.png)

The `LIVE CAMERAS` lamp under `GROUND` in the `TRACKABLE ASSETS` tab puts public cameras on the
globe: traffic and road-weather cameras that their operators publish openly, with no key. The
server gathers the camera lists (about 20 seconds the very first time). After that the saved list
is shown at once, and every 12 hours a fresh one is built in the background; the video and images
play straight from each operator.

| Source | Where | Cameras | What you see |
| --- | --- | --- | --- |
| Caltrans | California | about 3,400 | live video (about 2,200 cameras), otherwise a still every 2 to 15 minutes |
| TfL JamCams | London | about 800 | a short video clip, replaced every 5 minutes |
| Fintraffic (Digitraffic) | Finland | about 800 | road-weather stills every 10 minutes, often several views per camera |
| LTA (data.gov.sg) | Singapore | varies | expressway stills every minute |
| HK Transport Department | Hong Kong | about 1,000 | stills every 2 minutes |

- **On the map.** Cameras are blue for live video, violet for clips and white for stills. Where they
  crowd together they are grouped into a numbered circle; click it to zoom in. `SHOW` limits the
  map to `VIDEO` (streams and clips) or `LIVE` (streams only), and each source can be switched off
  in the list.
- **Watching.** Click a camera to open the viewer: the live stream, clip or image, where it is and
  which way it faces, when the image was taken (with a warning if a camera seems frozen), and the
  operator's credit. Cameras with both video and stills, and Finnish cameras with several views,
  have buttons to switch. If a stream is offline the viewer shows the latest still instead and says
  so. Drag the viewer by its title; Escape closes it.
- **A tab of its own.** `OPEN IN NEW TAB` opens the camera full width at `cam.html#<id>`, a page that
  can be kept open or shared with anyone who can reach your board. `SHOW ON THE BOARD` there goes back
  to the globe, centred on the camera.

What to expect: these cameras show the present only, whatever the board clock says. Some streams
and cameras are offline at any moment (about one Caltrans stream in five during testing), and
operators move, rename and retire cameras. Each operator's terms apply to its images.

## Weather: METEO and point forecasts

![METEO wind over the North Atlantic with the weather card for a point off Brittany](docs/screenshots/meteo.png)

`METEO` in the top bar's `VISUALISATION` group shows the weather on the globe. Choose the product
with the picker beside it:

- **Satellite imagery.** `GEOCOLOUR` (true colour by day, infrared with city lights at night),
  `NATURAL` and `INFRARED`, from the geostationary weather satellites: GOES-East and GOES-West
  through NASA GIBS, and Meteosat and the whole-globe mosaics through EUMETSAT. The legend lists
  each satellite's frame time.
- **Model fields.** `WIND` (10 m above the ground), `JET STREAM` (250 hPa, about 10 km up) and
  `TEMPERATURE` (2 m above the ground), from NOAA's GFS model at 1 degree, every 3 hours. Wind is
  drawn as streaks that flow with it over a colour scale of its speed. Hover anywhere for the value
  under the cursor: the temperature, or the wind's speed and the direction it blows from.

In `METEO` the `TIME` buttons look back only: `-1D`, `-1H` and `-10M` appear, the forward steps go,
and the globe shows the weather as it was at the board time. Each satellite shows its newest frame
at or before that time, so the Americas and Europe step in 10-minute frames and the whole-globe
mosaics in 3-hour ones. The model fields show the nearest 3-hourly step of the newest run made
before that time. Run the clock at `60X` or `600X` (in `OPTIONS`) to play the weather as a loop.
The clock returns to `LIVE` when it catches up with the present. Satellite frames go back years,
and model fields go back 30 days.

**Weather at a point.** Right-click anywhere (in any visualisation) and choose
`WEATHER HERE: NOW AND FORECAST` or `WEATHER HISTORY HERE`. The card shows:

- **Now and forecast.** The current conditions (temperature, feels-like, wind and gusts, humidity,
  pressure, cloud and precipitation). If the board clock is set back within the last three days,
  the conditions at that hour are shown instead. Below them, an hourly chart of temperature and
  precipitation from three days ago to a week ahead (hover for values), and a daily forecast.
- **History.** Any dates from 1940 to yesterday, up to a year at a time, with shortcuts for
  yesterday, the last 7 days, 30 days or 12 months, the week around this date last year, and the
  board's date when the clock is set back. It shows the highest and lowest temperatures, mean,
  total precipitation, wettest day and strongest gust; an hourly chart for up to 16 days, or daily
  highs and lows for longer; and a table by day.

Point weather comes from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0, free for non-commercial
use, no key). Forecasts and recent days come from national weather-service models. Older dates
come from the ECMWF ERA5 reanalysis, which runs a few days behind and is on a grid of about 9 to
30 km, so it smooths out mountains, coasts and local extremes.

## Intel: Telegram monitor

![The Intel tab: located reports over Ukraine with one report card open](docs/screenshots/intel.png)

The `INTEL` tab in the left panel follows a list of public Telegram channels. While it is
switched on, the server reads each channel (busy channels every minute, quiet ones every 3 to 10
minutes), keeps the last 24 hours of posts, and places each post on the globe where it can be
located. A new located report raises an alert card, a pulsing ring on the globe and, optionally, a
tone.

![The channel-group prompt shown when the board opens](docs/screenshots/intel-groups.png)

**Channel groups.** When the board opens it asks which groups of channels to follow, with the
expected number of posts and cost per day. Untick `ASK WHEN THE BOARD OPENS` to stop the prompt;
`CHOOSE CHANNEL GROUPS` in the Channels view brings it back. Each group has ten channels, every one
checked to exist and to be posting in November 2026:

| Group | Coverage |
| --- | --- |
| EU | European outlets and the EU's eastern border (Baltics, Belarus, Moldova) |
| Ukraine / Russia | Ukrainian and Russian official, military and independent channels |
| Middle East | Israel, Gaza, Lebanon, Syria, Iran, Yemen and the Gulf |
| South Asia | India, Pakistan, Afghanistan and Bangladesh |
| East Asia | China, Taiwan, Hong Kong, Japan and the Koreas (mostly Chinese-language international outlets) |
| North Africa / Sahel | Sudan, Libya, Egypt, the Maghreb and the Sahel |
| Sub-Saharan Africa | Horn of Africa, East Africa and pan-African outlets |
| North America | United States and Mexico |
| South America | Venezuela, Brazil, Argentina, Peru and regional outlets |
| Cyber / infosec | Attacks, breaches and vulnerabilities worldwide; cyber attacks are placed at the victim |

Every group deliberately mixes official, independent, partisan and state-run sources, including
armed groups' own channels (for example the Russian Ministry of Defence, the IDF, Sudan's Rapid
Support Forces and Russia's Africa Corps). Few mainstream Western outlets publish on Telegram, so the
North America group leans on aggregators and partisan outlets, and the East Asia and South Asia
groups on international broadcasters. The full lists are in `CHANNEL_GROUPS` in `intel.py`. Channels
you add yourself are never changed by the group choice.

- **Feed.** Newest first. Filter by channel or group, placed or unplaced, and category (the row
  of icons). Click a row to fly to the report.
- **A report.** Shows an English summary, the source post, where it was placed and how precisely.
  `DESIGNATE FOCUS` searches imagery of that place with the selected fleet, `FIRMS` checks for
  thermal detections nearby, and `CLOCK TO` moves the board clock to the time of the post.
  `SHARE CARD` makes an image of the report on the map (see [Share cards](#share-cards)).
- **Channels.** Add a channel by `@username` or `t.me` link, pause it with its lamp, or remove
  it.

**Reports are unverified.** The map shows where a post says something happened, as read by a
language model. It is not a confirmed event location. A dashed ring means the report could only
be placed to a district or region, or that the place was not in the gazetteer and the position is
the model's estimate.

How a post is placed:

1. Coordinates written in the post are used as they are.
2. Otherwise the model names the place where the event happened, the kind of event, and a
   one-line English summary.
3. The place name is looked up in an offline GeoNames gazetteer. The model's own rough
   coordinates are only used to choose between places that share a name.

Cost, limits and privacy:

- **Cost.** Analysis costs about $0.09 per 1,000 posts. A typical group produces 200 to 800 posts a
  day; all ten together about 4,700, or roughly $0.40 a day. Extraction stops for the day at the
  daily budget (default $0.65; change it in the Channels view or with `--intel-budget`). The tab
  shows the estimated spend.
- **Only while watched.** Nothing is fetched or spent unless a browser has the monitor switched
  on. Three minutes after the last browser closes, the server stops; it catches up on reopening.
- **Public channels only.** The reader uses Telegram's public web preview
  (`t.me/s/<channel>`), which is not an official API. Private channels and channels with the
  preview turned off cannot be followed, and the reader will need fixing if Telegram changes the
  page.
- **What leaves your machine.** Telegram sees your IP address requesting each channel page; no
  account is involved. Post text and channel names are sent to Anthropic for analysis. Thumbnails
  load from Telegram's servers when you open a report, and stay blurred until clicked.
- **Storage.** Your channel list and seven days of posts are kept in `data/intel.db`. The
  gazetteer (every village in 35 countries of conflict or crisis, towns elsewhere; about 150 MB)
  is built once into `.cache/gazetteer`.

## Data sources

| Data | Source |
| --- | --- |
| Orbital elements | CelesTrak GP data, cached on disk for 3 hours |
| Acquired scenes, tiles, downloads, time-lapse frames | Microsoft Planetary Computer (Sentinel-2 L2A, Sentinel-1 GRD, Landsat C2 L2) |
| NISAR | Alaska Satellite Facility DAAC search API (L2 GCOV); browse images (board and time-lapse) free, products need a NASA Earthdata login |
| NISAR coherent change | NISAR L2 GSLC products from the Alaska Satellite Facility DAAC (NASA Earthdata login), read by range requests |
| Free very-high-resolution releases | Vantor Open Data Program and Maxar Open Data Program (AWS Open Data), Planet Crisis Response (Source Cooperative); CC BY-NC 4.0 |
| Tasking plans | ESA Sentinel acquisition plan KML files |
| Daily global mosaics | NASA GIBS (MODIS, VIIRS) |
| Night lights (imagery and graphs) | NASA Black Marble nightly radiance (VNP46A2, VJ146A2, VJ246A2) and the VIIRS Day/Night Band, as map tiles and colour maps from NASA GIBS (public, no key) |
| NDVI (imagery and graphs) | NASA MODIS vegetation indices, 16-day 250 m (MOD13Q1 from Terra, MYD13Q1 from Aqua), as map tiles and colour maps from NASA GIBS (public, no key) |
| Fire detections | NASA FIRMS near-real-time files (VIIRS on NOAA-20/21, MODIS on Terra/Aqua), cached for 20 minutes |
| METEO satellite imagery | GOES-East/West GeoColor via NASA GIBS; Meteosat and geostationary-ring mosaics via EUMETSAT EUMETView |
| METEO wind and temperature | NOAA GFS 1-degree forecasts from the NOAA Open Data Dissemination bucket on AWS (public, no key), cached on disk |
| Point weather | Open-Meteo forecast and archive APIs (CC BY 4.0, no key); history from ECMWF ERA5 |
| Vector basemap | OpenFreeMap (OpenMapTiles schema, OpenStreetMap data) |
| Imagery basemap | Esri World Imagery |
| Place search | OpenStreetMap Nominatim |
| Burn mapping | Sentinel-2 L2A near-infrared (B08), shortwave-infrared (B12) and scene classification (SCL) from the Microsoft Planetary Computer |
| Ship detection | Sentinel-1 GRD backscatter from the Microsoft Planetary Computer; land mask from ESA WorldCover 2021 (CC BY 4.0) |
| Ship positions | aisstream.io (free key); Fintraffic Digitraffic (CC BY 4.0, no key); Open Waters AIS, including BarentsWatch and the Norwegian Coastal Administration (NLOD 2.0) and AISHub (no key); Pelyr (free key, Pelyr Data Licence 2.0) |
| Earthquakes | USGS Earthquake Hazards Program real-time GeoJSON feeds (public domain, no key) |
| Live cameras | Caltrans CCTV status files; TfL Unified API JamCams; Fintraffic Digitraffic weather cameras (CC BY 4.0); LTA traffic images via data.gov.sg (Singapore Open Data Licence); HK Transport Department via DATA.GOV.HK. All without a key |
| Aircraft positions | adsb.fi open data (no key; personal, non-commercial use), with adsb.lol as a fallback (no key) |
| Intel posts | Public Telegram channel previews (`t.me/s/<channel>`) |
| Intel place names | GeoNames (CC BY 4.0): every place in 35 countries of conflict or crisis, towns over 500 people elsewhere |
| Intel place extraction | Anthropic API, `claude-haiku-5-5` (optional; needs a login or API key) |

No accounts or API keys are needed for any of these except Intel place extraction, some of the ship
feeds, and full-resolution NISAR products.

## Limitations

- **Predicted passes** for commercial satellites show when a satellite could image a place, not
  whether it will.
- **METEO.** `GEOCOLOUR` has colour imagery over the Americas, Atlantic, Europe and Africa; Asia
  and the western Pacific show infrared. The whole-globe mosaics update every 3 hours. Model fields
  are 1-degree (about 110 km) and 3-hourly, so they show weather systems, not local winds. Polar
  caps beyond 85 degrees are not drawn. The wind animation is off when the system asks for reduced
  motion.
- **Live cameras** cover only California, London, Finland, Singapore and Hong Kong, the places whose
  operators publish cameras without a key. They show the present, not the board time, and some are
  offline at any moment.
- **The 7-day FIRMS window** downloads about 60 MB on first use and shows the 150,000 strongest
  detections in view; zoom in to see them all.
- **Downloads are large.** A Sentinel-1 polarisation is roughly 600 MB to 1 GB, and a single
  Vantor or Planet image up to 1.5 GB.
- **Free releases cover disasters only.** Vantor and Planet release imagery of selected natural
  disasters and humanitarian crises, not of armed conflicts, and only for the area and dates they
  choose.
- **Time-lapses** take one frame per date from the scan's results, up to 60 frames, and are encoded
  in the browser; a 720-pixel GIF of 20 to 30 frames is about 10 MB.
- **Share cards** of Intel reports repeat unverified claims from public channels. The card says so,
  but check a report before sharing it. When the report is off screen, or `MAP` is not
  `AS SHOWN`, the board moves briefly to take the picture and then returns.
- **NISAR coherent change detection** has been checked on real GSLC products over Kyiv (the
  example above) and on test files built to the same layout, but not yet over many tracks or
  product versions. If a product does not read, `/api/nisar/inspect?url=<product URL>` lists its
  structure. Only UTM grids are supported (not the polar stereographic grids of Greenland and
  Antarctica). Coherence loss shows that the surface changed, not what changed it: construction,
  vehicles, ploughing, snow and strikes can all look alike. The change area quoted on a card covers
  the whole analysis area, not only the part of it in the picture.
- **Ship detection** runs in the browser on up to 40 × 40 km at a time, or a whole scene. It is a simple
  adaptive-threshold detector, not a trained model, and has not been validated against known ship
  positions. Dark candidates depend entirely on AIS recorded by this board at the time of the pass.
- **Burn mapping** uses a fixed dNBR rule, not a trained model, and has not been validated against
  official fire perimeters. Burns on land that was already bare, under thick smoke, or in areas
  under cloud on every date are missed, and flooding or clearing can look like burns.
- **Night-light and NDVI graphs** are read back from NASA GIBS map tiles, not from the science
  files, which costs some precision:
  - A value is known to the width of one colour in the layer's colour map: 0.1 to 0.6 nW/cm²/sr
    for night lights, 0.005 to 0.01 for NDVI. Means over many pixels are finer than that.
  - Night lights stop at 38.2 nW/cm²/sr. Brighter pixels, the cores of large cities, are counted
    as 38.2, so the mean understates them and changes inside them. The board says what share of
    the area is at that top value; where it is more than a few percent, graph a darker district
    or use the Black Marble files themselves.
  - Black Marble fills cloudy nights from the last clear one, so the nightly line is smoother
    and later than events on the ground. A date with values for under half the area is left out.
  - NDVI at or below zero (water, some snow) is drawn transparent by GIBS and left out of the
    mean. The latest composite appears up to two weeks after its 16 days end.
  - A long night-lights period is sampled, not read in full, so a blackout shorter than the
    sampling step can be missed: graph a shorter period around it.
  - NASA's map service now and then answers "not found" for a tile it has. The board asks again,
    and leaves out any date it cannot read in full instead of averaging part of the area.
- **Investigations** are kept in this browser's storage, with their pictures, and nowhere else.
  They are not shared between browsers or machines, a private window loses them when it closes,
  and clearing the site's data deletes them: export what you want to keep. Also:
  - A trace is a picture, not a link back to the board. It does not update when the data does,
    and it cannot be reopened as a map view.
  - A time-lapse is added as its first frame only; exports hold still images.
  - PDF pages are images, so their text cannot be selected or searched.
  - The series is saved as a ZIP of PNG files, which has to be unpacked before posting.
- **Annotations** live in this browser's storage, so they are not shared between browsers or
  machines; export them as GeoJSON to keep or move them.
- **Local use.** The server has no user accounts. It binds to `127.0.0.1` by default; do not expose
  it to the internet. It turns away other web pages that try to use it:
  - It answers only to `localhost`, IP addresses and names given with `--allow-host`. This blocks
    DNS rebinding, where a site points its own name at your machine.
  - The API accepts only requests from the board's own pages. They must carry the session cookie
    those pages set, and the browser must not mark them as cross-site.
  - Changes must also come from the board's own origin.
  - The cookie's secret is kept in `.cache/session-token`, so pages keep working across restarts.
    If the board reports "forbidden: reload the page", reload it.

## Project layout

```
server.py              Local server: request checks, the /api routes and start-up
access.py              Who may use the server: allowed host names, the session secret, work slots
common.py              Paths, HTTPS context, HTTP helpers and the log, shared by the server's modules
feeds.py               Orbital elements, acquisition plans, FIRMS, geostationary frame times, download links
cachekeeper.py         Keeps .cache in bounds: expired plans, unused fire files, a size cap
meteo.py               METEO model fields: GFS wind and temperature from AWS, with a small GRIB2 decoder
ground.py              Live cameras: the camera lists of five open feeds, merged, rebuilt every 12 hours
intel.py               Intel: the monitor, post database and place extraction
telegram.py            Intel: reads a channel's public web preview into posts
gazetteer.py           Intel: the offline GeoNames gazetteer in SQLite
ais.py                 AIS: the four ship feeds, merged ship state, tracks and coverage counts
aisarchive.py          AIS recording areas: a week of positions on disk, queried by time
aislog.py              Optional AIS logger client: AIS history merged into the board's own answers
adsb.py                ADS-B: polls adsb.fi (or adsb.lol) for the view and the military list; aircraft and trails
nisar.py               NISAR GSLC windows over Earthdata for coherent change detection
h5lite.py              small read-only HDF5 reader that works over HTTP range requests
opendata.py            Index of the Vantor, Maxar and Planet free-release catalogues
run.sh                 Starts the server, using .venv when present
requirements.txt       Optional packages for the AIS and Intel features
web/catalog.json       Fleets: name patterns, sensor geometry, archive collection, colours
web/cam.html           A camera on a page of its own (opened from the camera viewer)
web/js/                Front end as plain ES modules (no bundler)
  main.js                boot and wiring
  globe.js               map, board layers, imagery layers      basemap.js   vector style
  tracker.js             SGP4 propagation, tracks, pass prediction
  archive.js             scene search, plans, access prediction  viz.js       rendering presets
  mission.js             right-hand panel and scan controller    ui.js        top bar, roster, pointer
  board.js               per-frame plotting                      timeline.js  bottom timeline
  firms.js               fire-detection overlay
  meteo.js               METEO view: satellite frames at the board time, model fields, wind streaks, legend
  weather.js             weather card for a point (right-click): now, forecast and history
  intel.js               Intel tab, report markers, cards, alerts and the channel-group prompt
  ais.js                 ship layer, ship card and coverage map
  adsb.js                aircraft layer, aircraft card, trails, lists and follow mode
  quakes.js              USGS earthquake layer, event card and magnitude alerts
  ground.js              live camera layer, camera viewer and the Ground block
  camplayer.js           plays one camera: live stream (hls.js), clip or refreshing still
  sections.js            the collapsible sections of the Trackable Assets tab
  schedule.js            one timer for all repeating work; skips it in a background tab
  tether.js              draggable pop-up cards and the line from a moved card to its place
  legend.js              the map key for whatever is switched on (METEO adds its own section)
  guide.js               the field guide: numbered markers on the controls, the list and the shortcuts
  keys.js                keyboard shortcuts, and Enter or Space on list rows
  mobile.js              phone and narrow-tablet layout: the panel drawer and bottom bar
  desktop.js             the two Options items shown only inside the desktop app
  cog.js                 in-browser reader for cloud-optimised GeoTIFFs and geographic images
  timelapse.js           time-lapse GIF builder
  frames.js              draws any scene over an exact area (time-lapse and share cards)
  cards.js               share cards: board capture, card layouts, before / after picks, dialog
  cardkit.js             share-card drawing kit: the dark and light looks, text, panels, scale bar
  ships.js               Sentinel-1 ship detection, AIS comparison, detection layer and panel
  ccd.js                 NISAR coherent change detection: scene picks, coherence, overlay and panel
  jobs.js                the Active Processes bar
  burns.js               Sentinel-2 burn-scar mapping across dates, overlay, chart and panel
  trends.js              night-light and NDVI graphs of an area over time: dates, statistics and panels
  gibsdata.js            reads values back out of NASA GIBS map tiles: PNG palette decoder, colour maps, area means
  trendchart.js          the time-series chart: on-screen canvas and PNG export
  investigations.js      Investigations: the popover, traces, and the line of inquiry with its dragging
  invstore.js            where investigations and traces are kept (IndexedDB in the browser)
  invexport.js           investigation exports: numbered slides, the single image, and the ZIP and PDF writers
  draw.js                drawing tool for points, lines and polygons; distance and area helpers
  layers.js              Layers tab, map tools and the right-click menu
  annotations.js         notes, lines, arrows, outlines and ruler measurements
web/vendor/            MapLibre GL JS 5, satellite.js 5, gifenc, hls.js, fonts and their licences (no CDN at runtime)
docs/screenshots/      Images used in this README
tests/                 pytest suite: unit, server and browser tests (see Development)
requirements-dev.txt   Tools for the tests: pytest, pyflakes, Playwright
desktop/               The desktop app: an Electron shell around this server (see desktop/README.md)
.github/workflows/     CI: lint and tests on every push; installers of the desktop app
```

Created at runtime and ignored by git:

```
.cache/                Downloaded elements, plans, fire files, model fields, camera lists, release indexes, the gazetteer and the session secret (kept in bounds by cachekeeper.py; safe to delete)
data/                  Intel channel list and stored posts; AIS coverage counts and recording archive
.venv/                 Optional Python environment for the AIS and Intel features
```

Extending it:

- **Add an imagery basemap.** Add an entry to `IMAGERY` in `web/js/basemap.js` for any Web
  Mercator tile source you are licensed to use. A source picker appears once there are two.
- **Add a fleet.** Add an entry to `web/catalog.json`; `match` is a list of regular expressions
  tested against CelesTrak object names.
- **Change the channel groups.** Edit `CHANNEL_GROUPS` in `intel.py`. Choosing a group in the
  start-up prompt adds any of its channels that are missing.
- **Extend the Intel gazetteer to another region.** Add its country codes to `GAZ_COUNTRIES` in
  `gazetteer.py`, raise `GAZ_VERSION`, and restart; the gazetteer rebuilds on next use.

## Development

The tests use pytest. The unit and server tests need nothing beyond the tools; the browser tests
drive the board in headless Chromium with Playwright and need a network connection for map tiles
and orbital elements.

```sh
python3 -m venv .venv-dev && . .venv-dev/bin/activate
pip install -r requirements-dev.txt
python -m playwright install chromium     # only for the browser tests
python -m pyflakes *.py tests             # lint
python -m pytest -m "not browser"         # unit and server tests, about 2 s
python -m pytest -m browser               # the board in Chromium, about a minute
```

- **Unit tests** (`tests/test_units.py`): host checks, the cache rules, the camera list served while
  it rebuilds, Telegram page parsing, written coordinates, gazetteer names and footprint tests.
- **Server tests** (`tests/test_server.py`): start a real server on a free port and check the
  access rules (host names, session cookie, cross-site and origin checks), the status route, error
  answers to malformed requests, and the work slots.
- **Browser tests** (`tests/test_board.py`): the board starts with no page errors, the guide opens
  on first run, the shortcuts and map key work, the phone layout opens its drawer, and share cards
  render in both looks. The night-light and NDVI graphs are tested with NASA GIBS replaced by
  made-up tiles, so their figures are known in advance. An investigation is built, rearranged by
  dragging, reloaded and exported, and the ZIP, PDF and PNG it saves are checked.

Test servers use temporary folders (`CHEYENNE_CACHE` and `CHEYENNE_STATE`), so a test run never
touches `.cache` or `data/`. GitHub Actions runs the lint and the unit and server tests on Python
3.9 and 3.12, and the browser tests on 3.12, on every push and pull request.

**Cache.** `cachekeeper.py` sweeps `.cache` at start-up and every six hours. It deletes acquisition
plans 30 days after they end, FIRMS files not refreshed for three days, and half-written downloads,
then the oldest re-downloadable files if they pass `--cache-max-mb`. The gazetteer and the session
secret are left alone. `/api/status` reports the cache size.

**Timers.** Repeating work in the browser goes through `web/js/schedule.js`, which skips it while
the tab is in the background (except the Intel and earthquake alert checks) and catches up when the
tab is shown again. Satellites are re-plotted as often as they move about a pixel: every 2 seconds
on the whole globe, more often zoomed in or with the clock sped up.

## Credits and licences

Cheyenne's own code is released under the [MIT License](LICENSE). The licence covers the code
only. Satellite imagery, AIS and other data the board shows, the basemaps, and the screenshots in
this README remain under their providers' terms (see below), and some imagery is licensed for
non-commercial use only.

Cheyenne bundles these third-party components; their licence texts are in
[`web/vendor/licenses/`](web/vendor/licenses/):

| Component | Licence |
| --- | --- |
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) 5.24.1 | BSD 3-Clause |
| [satellite.js](https://github.com/shashwatak/satellite-js) 5.0.0 | MIT |
| [gifenc](https://github.com/mattdesl/gifenc) 1.0.3 | MIT |
| [hls.js](https://github.com/video-dev/hls.js) 1.5.17 | Apache 2.0 |
| IBM Plex Mono | SIL Open Font License 1.1 |
| Share Tech Mono | SIL Open Font License 1.1 |

Data is provided by CelesTrak, ESA and the Copernicus programme, USGS, the Microsoft Planetary
Computer, NASA (GIBS and FIRMS), NOAA (including GFS), EUMETSAT, Open-Meteo, ECMWF (ERA5), OpenFreeMap and OpenStreetMap contributors,
Esri, GeoNames, aisstream.io, Fintraffic, Open Waters, BarentsWatch and the Norwegian Coastal
Administration (Kystverket), Pelyr, NASA/JPL and ISRO through the Alaska Satellite Facility, Vantor
(formerly Maxar), Planet Labs PBC, Caltrans, Transport for London, the Singapore Land Transport
Authority and the Hong Kong Transport Department. Each provider's own terms apply to its data; the board
shows the credits each AIS feed requires while that feed is in use.

Cheyenne is not affiliated with or endorsed by any of these providers, or by Telegram or Anthropic.
