# Regional maps

**Regional map**

Copy `regions/jamaica.json` to `private/region.json`. Keep the Natural Earth files `ne_10m_land.zip` and `ne_10m_populated_places_simple.zip` in `.cache/sitrep/`.
Add country, border, lake, and river files from the same 1:10 million data set for more detail.

```sh
python3 -m pip install 'pyshp>=2.3,<3' 'shapely>=2,<3'
python3 tools/prepare_map.py --region private/region.json
```

**Regional sources**

Select the sources in the region profile. Add optional RSS or Atom links to `feeds`.

**BGP**

Set `bgp` to `true` in the profile with the `internet` layer. RIPEstat counts can show route changes without an outage.

**Traffic**

Select `aviation` for aircraft and `maritime` for ships. For private, noncommercial use, set `compare_aircraft` to `true` to compare adsb.fi with adsb.lol.

**Aircraft associations**

Use `--flight-groups FILE` for unverified links from a saved [Widely Reported export](https://widelyreported.org/api/adsb/exportGroups).
Use `--flight-confirmations FILE` for a JSON list of reviewed links. Set `reviewed` to `true` for each link.
Include `icao`, `tail`, `label`, `source`, and an independent HTTPS `url`. Use YYYY-MM-DD for `date`, `from`, and `through`.
Keep the files outside the site and use the same files for overlapping regions. Matching links are public in exported snapshots even with both layers off, and older copies can retain them.

**Hazards**

The `hazards` layer shows USGS earthquake reports for seven days and NASA FIRMS heat detections for 24 hours.

**Image times**

The `imagery` layer shows the time and link for the latest available NASA GIBS image.

**Tracks**

Set `publish_tracks` to `true` to show recent positions. Repeated turns can indicate loitering.

**Last position**

Set `publish_last_seen` to `true` to mark an aircraft after later checks cover its area without a new report.

**Ship registration**

The first three digits of the ship radio identity can indicate the country of registration.

**Phone reader**

Serve only the export directory over HTTPS. Add `--offline` to use saved reports without source requests.

```sh
python3 publish.py --region private/region.json --output dist/region
```

**World map**

Export each region to a separate directory under `dist/world` with `--world`. The globe shows only the regions you publish.

```sh
python3 tools/prepare_world.py --output dist/world --land .cache/sitrep/ne_10m_land.zip
```

**Airspace**

Select FAA sources in `airspace` by state, control center, or country section. Do not use this map to plan a flight.

**Satellite map**

Install Pillow. Set `satellite` to `true` to add a daily image from NASA GIBS.

**Report age**

Set `show_saved_traffic` to `true` to keep old positions on the map. A clock marks a stale position.

**Traffic counts**

Set `compact_controls` to `true` to use **Stats**. The counts change with the view and filters.

**Map tools**

Use **Search and tools** to find reports, measure distances, or export marks as GeoJSON. View links omit notes and marks.

**Investigations**

Save reports and notes in the browser. Clear them after use on a shared device.

**Scene comparison**

Use `--products DIR` to compare or play images by date. Put `products.json` and the images in that directory.

**Satellite passes**

Set `orbits` to `true` and supply orbital elements in `.cache/sitrep/orbits/<id>.tle`. The reader estimates passes above the region center for 24 hours.

**Image history**

Set `satellite_history` to a value from 1 to 7, including the current image. Dates can have gaps.

**Trends**

Use `--trends DIR` with Cheyenne CSV files to show charts for night lights, vegetation, and burned areas.

**WebGL recovery**

The board resumes updates when the browser restores the graphics context.

**Map symbols**

Select **In view** to inspect individual points in groups. A square outline marks groups that include military craft.

**Radar**

Use `--detections FILE` with a Cheyenne GeoJSON file. The radar layer compares ship reports at image time.

**Static site limits**

The reader shows exported reports and images. Use the full board to search archives, analyze images, and monitor live services.

**Place index**

Set `CHEYENNE_GAZ_COUNTRIES` to a list of two-letter country codes with commas between them. Each set uses a separate cache.

**Wide regions**

Set `wide_traffic` to `true` to allow up to 21 aircraft searches. Reduce the area if the grid exceeds this limit.

**Overlapping regions**

The world map counts each craft and location once where regions overlap.

**Camera and flight paths**

Select **3D** to see a flight path above the ground track. A missing altitude leaves a gap. Select the compass to turn north up.

**Satellites**

Use the region ID as the name of a TLE, GP JSON, or OMM CSV file. For updates, set `CHEYENNE_ORBIT_SOURCE=celestrak` or set `CHEYENNE_SSN_URL` to an HTTPS feed. Local files take priority.

Use the map center to find satellites above the horizon. A satellite can be too dim to see.

**Area selection**

Select **Draw area** and tap two corners, or select **Use view**. The map filters published reports only.

**Source status**

Open **Sources** to check the latest sample, coverage, and time of the next check.

**Examples**

Copy a profile from `regions/` to a private directory. The examples have no news feeds.

**Country borders**

Use `tools/prepare_world.py --borders` with the Natural Earth country and boundary files in the land file directory.

**World images**

Install Pillow and use `--satellite` with `tools/prepare_world.py` to add NASA Blue Marble.

**Infrared images**

Use `--infrared` to add recent GOES and Himawari images where available. After three hours, the map shows Blue Marble alone.

**Static transfer**

Run `python3 tools/sync_world.py --source DIR --host HOST --path DIR` with a trusted SSH host. Use cron for scheduled transfers. Require a password on the server.

**Scheduled updates**

Run `python3 tools/collect_regions.py PROFILE ...` from one timer per state directory. Use `--activity FILE` to pause after two minutes without a file update.

**Flight archive**

Use `publish.py --flight-archive` to save reports outside the site for up to 180 days or 2 GiB.
Use a registration, ICAO address, or callsign and Unix times in UTC.
Use one registration or ICAO address with `--case` to save the records and their SHA-256 digest as JSON. Case JSON keeps full reports. They can include data from other times or regions.

```sh
python3 tools/flight_log.py ID --start S --end E
```

**Route comparison**

Run `python3 tools/flight_route.py flight CALLSIGN` to compare 72 hours of tracks with the previous 30 days.
For airline codes, put a JSON map such as `{"XX":"XXX"}` in `airlines.json` beside `flights.db`.
A deviation does not show the cause.

**Watchlist**

Run `python3 tools/flight_watch.py add flight CALLSIGN` to watch a flight.
Use `tail` for a registration or `hex` for an ICAO address.
Use `list` to get an ID for `detail`, `pause`, or `resume`.

**Evidence**

Each archive update saves reports, revisions, and deviations for active watches until the separate database reaches 2 GiB.
Run `python3 tools/flight_watch.py evidence ID` to read one page.
For later pages, use `next` as `--after` and the first `through` as `--through`.

**Flight information regions**

Save each GeoJSON Feature as `.cache/sitrep/airspace/ID/CODE.geojson`.
Use a Polygon or MultiPolygon with `code`, `name`, `attribution`, and an HTTPS `url` in `properties`.
Check the FAA notice for the applicable flights and exceptions.

**Globe controls**

Select **Hide** to expand the map.
If the globe does not start, select **Use flat map**.
Move two fingers apart to enlarge the flat map.

**HTTPS server**

Use a separate port and keep the TLS files and accounts outside the site.
Open `/dynamic/world/` with the reader account.
Add `--flights` to let all readers see the archive and the writer change watches.

```sh
python3 tools/serve_world.py --accounts FILE --init-accounts
python3 tools/serve_world.py --accounts FILE --root dist/world --cert CERT --key KEY --activity STAMP
```

## Review reports

Use `--history` to include search areas. Select Search coverage in Layers and open Sources for results. A search does not show the limits of radio reception.

Open Layers and select Replay. Step through hourly samples from the last 72 hours or select Play. Select Live to see current reports.

Open Identity in the flight log to compare dates, aircraft, and sources. A reviewed link does not identify a passenger.

Select Wind to compare model estimates for two routes. A gap means that no applicable wind data is in the cache.

Save a shape in Measure and draw. Open Analysis and use a writer account to set entry, exit, and dwell alerts.

Open Sources to compare the last full hour with the same local hour and weekday in the last eight weeks. The comparison needs four hours with similar coverage.

Select Evidence ZIP to save reports, tracks, and available notices. Use `--verify` in `tools/flight_log.py` to compare the file contents against the manifest.

Open Notice revisions to compare two versions. Read the original notice before flight.

Select ADS-B comparison to compare positions and altitudes from two sources. Circles and crosses identify the sources.

Select Approaches to find a descent, a climb, and a second descent. The track cannot establish a go-around.

Use separate area rules for an anchorage and a berth. Port calls show time in each area and gaps in AIS reports.

Open News sources to see which sites each feed cites. A count of sites cannot establish independent reports.

Open Outage timeline to compare seven UTC days. For night lights, supply `mean_clear_radiance_nW_cm2_sr` in CSV column two and `cloud_free_pct` in column five. Both data coverage and clear sky must be at least 80 percent.

Enter one registration or ICAO address and both UTC dates. Select Records TXT or Records JSON to save only the filtered reports.

**Development**

Use Git, Make, and rootless Podman on Linux. The image includes Python, uv, Poe, and Node.js.
If Podman is absent, Make uses local uv. Use `BACKEND=uv` to select it. Install the system tools for each local task.

Use `make help` to list the tasks. Use `make dev` to start the board on port 8642. Use `make clean` to remove the task images or Python environments.

Use `make test` for Python 3.9 and 3.12. Use `make browser` for Chromium and `make desktop-test` for Node.js. Use `make desktop` to build the app on a supported system.
The AppImage and update file use the Git commit time unless you set `SOURCE_DATE_EPOCH` in Unix seconds.

Set `REGION` to a region ID. The default is `jamaica`. Use `make prepare-map` with the local map files.

Use `make collect` to get reports. Use `make static` to write the site to `dist/world` from local files.
For a repeat build, use the same inputs and an empty output directory. Set `SOURCE_DATE_EPOCH` to the snapshot time in Unix seconds.

Use `make accounts` once. Put `cert.pem` and `key.pem` in `private/reader`. Use `make serve` to start the local HTTPS server on port 8443.

For Podman, put `id_ed25519` and `known_hosts` in `private/transfer`. With local uv, install rsync and configure SSH. Use `make deploy HOST=user@host DEST=path` to send the site.

Use `make package` in a Git checkout to build the Flit source archive and wheel in `dist/python`.
Use `cheyenne` for the board and `cheyenne publish` for a regional export.
