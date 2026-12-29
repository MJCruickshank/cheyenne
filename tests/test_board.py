"""
Browser smoke tests: the board in headless Chromium against a real server. They need Playwright
(pip install -r requirements-dev.txt; python -m playwright install chromium) and a network
connection for map tiles and orbital elements. Run them alone with: pytest -m browser
"""

import math
import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser
SEEN = "try { localStorage.setItem('cheyenne.guide', 'seen'); } catch (e) {}"


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_board(browser, board, hash_="", seen=True, **ctx):
    context = browser.new_context(**({"viewport": {"width": 1440, "height": 900}} | ctx))
    if seen:
        context.add_init_script(SEEN)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(board.url + hash_)
    page.wait_for_function("window.cheyenne && window.cheyenne.S", timeout=90000)
    return context, page, errors


def dismiss_intel_prompt(page, wait=15000):
    """A fresh board asks which Intel channel groups to follow; say not now."""
    try:
        page.wait_for_selector("#modal:not([hidden]) .modal-box", timeout=wait)
        page.click("#modal button:has-text('NOT NOW')")
    except sync_api.TimeoutError:
        pass


def test_board_starts_cleanly(browser, board):
    context, page, errors = open_board(browser, board)
    dismiss_intel_prompt(page)
    page.wait_for_selector("#boot", state="detached", timeout=30000)
    assert page.is_visible("#btn-links")
    assert page.eval_on_selector_all("#pane-assets .asect", "s => s.every(x => !x.classList.contains('open'))")
    assert errors == []
    context.close()


def test_coherence_ignores_pixels_without_data(browser, board):
    """NISAR products mark pixels with no data as NaN: they must not spread through the window sums."""
    context, page, errors = open_board(browser, board)
    got = page.evaluate("""async () => {
      const { coherence } = await import('/js/ccd.js');
      const W = 40, H = 30, a = new Float32Array(2 * W * H), b = new Float32Array(2 * W * H);
      for (let i = 0; i < W * H; i++) {                   // b is a with its phase turned: fully coherent
        const re = 1 + (i % 7), im = (i % 5) - 2;
        a[2 * i] = re; a[2 * i + 1] = im; b[2 * i] = -im; b[2 * i + 1] = re;
      }
      a[0] = NaN; b[2 * (15 * W + 20) + 1] = NaN;      // a corner and a pixel in the middle without data
      const { gamma } = coherence(a, b, W, H, 5);
      let nan = 0, low = 0;
      for (const g of gamma) { if (Number.isNaN(g)) nan++; else if (g < 0.999) low++; }
      return { nan, low, corner: gamma[0], middle: gamma[15 * W + 20] };
    }""")
    assert got["nan"] == 2 and got["low"] == 0                # only the two empty pixels lack a value
    assert math.isnan(got["corner"]) and math.isnan(got["middle"])
    assert errors == []
    context.close()


def test_guide_opens_on_first_run_and_once_only(browser, board):
    context, page, errors = open_board(browser, board, seen=False)
    dismiss_intel_prompt(page)
    page.wait_for_selector("#guide", timeout=30000)
    shown = page.eval_on_selector_all(".gd-list li:not([hidden]) strong", "els => els.map(e => e.textContent)")
    assert "LINKS" in shown and "THE GLOBE" in shown
    page.keyboard.press("Escape")
    assert page.query_selector("#guide") is None
    assert page.evaluate("localStorage.getItem('cheyenne.guide')") == "seen"
    assert errors == []
    context.close()


def test_shortcuts_and_map_key(browser, board):
    context, page, errors = open_board(browser, board)
    dismiss_intel_prompt(page)
    for key in ("f", "e", "c"):
        page.keyboard.press(key)
    page.wait_for_function("document.querySelectorAll('#legend .lg-sec-head').length >= 3", timeout=15000)
    heads = page.eval_on_selector_all("#legend .lg-sec-head", "els => els.map(e => e.textContent)")
    assert {"FIRES (FIRMS)", "EARTHQUAKES", "LIVE CAMERAS"} <= set(heads)
    page.click("#legend-head")                       # the heading folds it to one line
    assert "FIRES" in page.inner_text("#legend-sum")
    page.keyboard.press("k")                         # K opens a folded key...
    assert page.is_visible("#legend-body")
    page.keyboard.press("k")                         # ...and takes an open one off the map
    assert not page.is_visible("#legend")
    page.keyboard.press("k")
    assert page.is_visible("#legend")
    page.keyboard.press("3")
    assert page.get_attribute("#tab-layers", "class") == "on"
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement.id") == "gaz-input"
    assert errors == []
    context.close()


def test_phone_layout(browser, board):
    context, page, errors = open_board(browser, board, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    dismiss_intel_prompt(page)
    assert not page.evaluate("document.querySelector('#topbar').scrollWidth > document.querySelector('#topbar').clientWidth")
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")
    page.click("#mnav [data-pane='assets']")
    assert page.evaluate("document.body.classList.contains('drawer-open')")
    page.click("#mnav [data-pane='assets']")
    assert not page.evaluate("document.body.classList.contains('drawer-open')")
    assert errors == []
    context.close()


def test_share_card_in_both_looks(browser, board):
    context, page, errors = open_board(browser, board)
    dismiss_intel_prompt(page)
    page.wait_for_selector("#boot", state="detached", timeout=30000)
    page.click("#btn-card")
    page.wait_for_selector(".c-status.done", timeout=90000)
    preview = page.locator(".c-preview img")
    previous = preview.get_attribute("src")
    assert previous
    page.click(".c-side button:has-text('LIGHT PAPER')")
    sync_api.expect(preview).not_to_have_attribute("src", previous, timeout=90000)
    sync_api.expect(page.locator(".c-status.done")).to_contain_text("PNG", timeout=90000)
    page.click("#modal button:text-is('ADD TO INVESTIGATION')")       # the card becomes a trace, and the dialog closes
    page.wait_for_selector("#modal", state="hidden")
    page.click("#btn-inv")
    page.wait_for_selector("#inv .inv-tray-card")
    assert page.inner_text("#inv .inv-tray-card .kind") == "SHARE CARD" and page.inner_text("#inv .inv-tray-card b") == "MAP VIEW"
    assert errors == []
    context.close()


def test_cards_move_and_keep_a_line_to_their_place(browser, board):
    context, page, errors = open_board(browser, board, "#ll=35,-100&z=3")
    held = []
    page.route("https://api.open-meteo.com/**", lambda route: held.append(route))    # the forecast waits until the card is mid-drag
    dismiss_intel_prompt(page)
    page.wait_for_selector("#boot", state="detached", timeout=30000)
    page.mouse.click(720, 450, button="right")
    with page.expect_request("https://api.open-meteo.com/**"):
        page.click("#ctxmenu button:has-text('WEATHER HERE: NOW')")
    page.wait_for_selector("#wxcard .panel-head")
    head = page.locator("#wxcard .panel-head").bounding_box()
    top = page.locator("#wxcard").bounding_box()["y"]
    x, y = head["x"] + 60, head["y"] + head["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 200, y + 40, steps=5)
    # The forecast arrives while the card is being dragged. The card redraws, heading and all, and
    # the drag carries on.
    while not held:
        page.wait_for_timeout(50)
    held[0].continue_()
    page.wait_for_function("!document.querySelector('#wxcard .wx-meta').textContent.includes('CONTACTING')")
    page.mouse.move(x + 380, y + 80, steps=5)
    page.mouse.up()
    assert abs(page.locator("#wxcard").bounding_box()["y"] - (top + 80)) < 1
    page.wait_for_function("document.querySelectorAll('#tethers .tt-top line').length === 1")
    first = page.evaluate("+document.querySelector('#tethers .tt-top line').getAttribute('x1')")
    page.evaluate("window.cheyenne.map.panBy([80, 0], { duration: 0 })")
    page.wait_for_function("+document.querySelector('#tethers .tt-top line').getAttribute('x1') !== %r" % first)
    page.click("#wxcard .panel-head .x")
    page.wait_for_function("document.querySelectorAll('#tethers .tt-top line').length === 0")
    assert errors == []
    context.close()


def test_the_key_can_be_removed_and_brought_back(browser, board):
    context, page, errors = open_board(browser, board, "#eq=day-2.5")
    dismiss_intel_prompt(page)
    page.wait_for_selector("#legend:not([hidden])", timeout=15000)
    page.click("#legend-close")
    assert not page.is_visible("#legend")
    page.click("#btn-options")
    page.click("#btn-key")
    assert page.is_visible("#legend")
    assert errors == []
    context.close()


# ---------------------------------------------------------------- graphs over time (NASA GIBS stubbed)

def _chunk(kind, data):
    import struct
    import zlib
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def palette_png(rows, palette, clear=(), filters=(0,)):
    """An 8-bit palette PNG, the form NASA GIBS serves its value layers in. `rows` are bytes of
    palette indexes, each written with the next PNG filter type in `filters`; `clear` lists the
    transparent indexes."""
    import struct
    import zlib
    w, raw, prior = len(rows[0]), bytearray(), bytes(len(rows[0]))
    for y, row in enumerate(rows):
        f = filters[y % len(filters)]
        raw.append(f)
        for x in range(w):
            a, b, c = (row[x - 1] if x else 0), prior[x], (prior[x - 1] if x else 0)
            if f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else:
                pred = (0, a, b, (a + b) // 2)[f]
            raw.append((row[x] - pred) & 255)
        prior = row
    alpha = bytes(0 if i in clear else 255 for i in range(len(palette)))
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, len(rows), 8, 3, 0, 0, 0))
            + _chunk(b"PLTE", bytes(v for rgb in palette for v in rgb)) + _chunk(b"tRNS", alpha)
            + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b""))


def colour_map(units, entries):
    """A GIBS colour map: entries are (rgb, value range, no data)."""
    rows = "".join('<ColorMapEntry rgb="%d,%d,%d" transparent="%s" value="%s"%s/>'
                   % (*rgb, "true" if nodata else "false", value, ' nodata="true"' if nodata else "")
                   for rgb, value, nodata in entries)
    return '<?xml version="1.0"?><ColorMaps><ColorMap title="v" units="%s"><Entries>%s</Entries></ColorMap></ColorMaps>' % (units, rows)


# Palette index -> value: 0 no data, then the middles of these ranges.
LIGHTS = [((0, 0, 160), "[-999.9,-999.9]", True), ((7, 7, 7), "[0,0.1)", False), ((60, 60, 60), "[2.0,2.1)", False),
          ((200, 200, 200), "[10.0,10.2)", False), ((255, 255, 255), "[38.2,999999.0)", False)]
NDVI = [((0, 26, 105), "[-0.3,-0.2)", True), ((200, 180, 120), "[0.295,0.305)", False), ((40, 140, 40), "[0.495,0.505)", False)]
_tiles = {}


def flat_tile(entries, index):
    """A tile with one palette index everywhere."""
    key = (id(entries), index)
    if key not in _tiles:
        _tiles[key] = palette_png([bytes([index]) * 256] * 256, [e[0] for e in entries], clear=[0])
    return _tiles[key]


def stub_gibs(context, tile_for):
    """Answers every NASA GIBS request from the test: colour maps, and tiles from
    tile_for(layer, date, column), which returns PNG bytes or None for a 404. Returns the list of
    (layer, date) asked for."""
    asked = []

    def answer(route):
        parts = route.request.url.split("?")[0].split("/")
        cors = {"access-control-allow-origin": "*"}
        if "colormaps" in parts:
            body = colour_map("nW/(cm² sr)", LIGHTS) if "DayNightBand" in parts[-1] else colour_map("", NDVI)
            return route.fulfill(status=200, headers=cors, content_type="text/xml", body=body)
        layer, date = parts[parts.index("best") + 1], parts[parts.index("default") + 1]
        asked.append((layer, date))
        png = tile_for(layer, date, int(parts[-1].split(".")[0]))
        if png is None:
            return route.fulfill(status=404, headers=cors, body="")
        return route.fulfill(status=200, headers=cors, content_type="image/png", body=png)

    context.route("https://gibs.earthdata.nasa.gov/**", answer)
    return asked


def days_ago(n):
    import datetime
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=n)).strftime("%Y-%m-%d")


def test_values_are_read_back_out_of_gibs_tiles(browser, board):
    import base64
    rows = [bytes((x * 7 + y * 13 + (x * y) % 5) % 5 for x in range(256)) for y in range(256)]
    png = palette_png(rows, [e[0] for e in LIGHTS], clear=[0], filters=(0, 1, 2, 3, 4))
    stripes = palette_png([bytes([2 + y % 2]) * 256 for y in range(256)], [e[0] for e in LIGHTS], clear=[0])
    context = browser.new_context()
    once = set()

    def tile(layer, date, col):
        if date == "2020-01-03":
            return None                                               # a date NASA has nothing for
        if date == "2020-01-04" and (date, col) not in once:
            once.add((date, col))
            return None                                               # GIBS's occasional 404 for a tile it has
        if date == "2020-01-05" and col == 150:
            return None                                               # half the area never arrives
        return stripes if date == "2020-01-02" else flat_tile(LIGHTS, 3)

    stub_gibs(context, tile)
    context.add_init_script(SEEN)
    page = context.new_page()
    page.goto(board.url)
    got = page.evaluate("""async ([b64, xml]) => {
      const g = await import('/js/gibsdata.js');
      const png = await g.decodePalettePng(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
      const map = g.parseColourMap(xml);
      const at = (r, gr, b) => map.byRgb.get((r << 16) | (gr << 8) | b);
      const box = [30, 50, 30.3, 50.2], ring = [[30, 50], [30.3, 50], [30, 50.2], [30, 50]];
      const whole = g.gridOver(null, box, 8), half = g.gridOver(ring, box, 8);
      const days = ['2020-01-01', '2020-01-02', '2020-01-03', '2020-01-04', '2020-01-05'];
      const layer = { layer: 'TEST_DayNightBand', level: 8 };
      const rows = await g.seriesOver(layer, 'TEST_DayNightBand', days, whole);
      const wide = g.gridOver(null, [30.8, 50, 31.1, 50.2], 8);                 // across the edge between tile columns 149 and 150
      const split = await g.seriesOver(layer, 'TEST_DayNightBand', days.slice(3), wide);
      return { w: png.w, h: png.h, idx: Array.from(png.idx), alpha0: png.alpha[0], alpha1: png.alpha[1], rgb3: png.rgb[3],
        nodata: at(0, 0, 160).skip, mid: at(60, 60, 60).v, top: at(255, 255, 255), units: map.units, capAt: map.top,
        tiles: whole.tiles.length, share: half.total / whole.total, rows, split, cols: wide.tiles.map((t) => t.col) };
    }""", [base64.b64encode(png).decode(), colour_map("nW/(cm² sr)", LIGHTS)])
    assert (got["w"], got["h"]) == (256, 256)
    assert got["idx"] == [v for row in rows for v in row]            # every PNG filter type undone
    assert (got["alpha0"], got["alpha1"], got["rgb3"]) == (0, 255, 200 << 16 | 200 << 8 | 200)
    assert got["nodata"] is True and abs(got["mid"] - 2.05) < 1e-9
    assert got["top"]["cap"] is True and got["top"]["v"] == 38.2 and got["capAt"] == 38.2 and got["units"] == "nW/(cm² sr)"
    assert 1 <= got["tiles"] <= 4 and 0.45 < got["share"] < 0.55      # a triangle is half its box
    flat, striped, none, flaky, _ = got["rows"]
    assert abs(flat["mean"] - 10.1) < 1e-5 and abs(flat["valid"] - 1) < 1e-6 and flat["capped"] == 0
    assert abs(striped["mean"] - (2.05 + 10.1) / 2) < 0.15           # each pixel row read, not one value per tile
    assert none is None
    assert abs(flaky["mean"] - 10.1) < 1e-5 and abs(flaky["valid"] - 1) < 1e-6     # a 404 is asked for again
    assert set(got["cols"]) == {149, 150}
    assert abs(got["split"][0]["mean"] - 10.1) < 1e-5 and abs(got["split"][0]["valid"] - 1) < 1e-6
    assert got["split"][1] == {"date": "2020-01-05", "failed": True}  # part of an area is never averaged as the whole
    context.close()


def test_night_lights_are_graphed_over_the_focus(browser, board):
    once = set()

    def tile(layer, date, col):
        if date == days_ago(10):
            return None                                               # a night NASA has nothing for
        if date == days_ago(30) and (date, col) not in once:
            once.add((date, col))
            return None                                               # a 404 that comes right when asked again
        if date == days_ago(20):
            return flat_tile(LIGHTS, 0)                               # a night of no-data pixels
        return flat_tile(LIGHTS, 2 if date > days_ago(45) else 3)     # 10.1 before the blackout, 2.05 after

    context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    asked = stub_gibs(context, tile)
    context.add_init_script(SEEN)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(board.url + "#c=viirs&tgt=30.5,50.4")
    page.wait_for_function("window.cheyenne && window.cheyenne.S", timeout=90000)
    dismiss_intel_prompt(page)
    page.wait_for_selector("#sect-lights", timeout=30000)
    page.click("#sect-lights .seg button:text-is('90 D')")
    assert "90 NIGHTS TO READ" in page.inner_text("#sect-lights .aoi-note")
    page.click("#sect-lights button:has-text('GRAPH NIGHT LIGHTS')")
    page.wait_for_selector("#sect-lights .tr-chart", timeout=60000)
    text = " ".join(page.inner_text("#sect-lights").split())
    assert re.search(r"30 NIGHTS TO \d\d \w{3} \d{4} 2\.05 NW/CM²/SR", text)      # the latest nights...
    assert re.search(r"30 NIGHTS FROM \d\d \w{3} \d{4} 10\.1 \(−80% SINCE\)", text)  # ...against the first
    assert "1 NIGHT WITH NO DATA, 1 NIGHT WITH VALUES FOR UNDER HALF THE AREA: LEFT OUT." in text
    assert {layer for layer, _ in asked} == {"VIIRS_NOAA20_GapFilled_BRDF_Corrected_DayNightBand_Radiance"}
    assert len({date for _, date in asked}) == 90

    page.click("#tab-layers")                                         # the graph is listed with what is on the map
    page.wait_for_function("document.querySelector('#pane-layers').innerText.includes('NIGHT LIGHTS GRAPH')", timeout=10000)

    with page.expect_download() as csv:
        page.click("#sect-lights button:text-is('SAVE CSV')")
    lines = open(csv.value.path()).read().splitlines()
    assert lines[0] == "date,mean_radiance_nW_cm2_sr,area_with_values_pct,at_top_value_pct"
    assert len(lines) == 1 + 88 and lines[1].endswith(",10.100,100.0,0.0") and lines[-1].endswith(",2.050,100.0,0.0")
    with page.expect_download() as png:
        page.click("#sect-lights button:text-is('SAVE PNG')")
    assert open(png.value.path(), "rb").read(8) == b"\x89PNG\r\n\x1a\n"

    page.locator("#sect-lights .tr-chart").click()                    # a click puts that night on the map
    page.wait_for_function("document.querySelector('#mission .viz.on .vn')?.textContent === 'NOAA-20 BLACK MARBLE (NIGHTLY)'", timeout=10000)

    page.click("#sect-lights button:text-is('ADD TO INVESTIGATION')")  # the graph becomes a trace of an investigation
    page.wait_for_function("document.querySelector('#toasts').textContent.includes('ADDED TO')", timeout=10000)
    page.click("#btn-inv")
    page.wait_for_selector("#inv .inv-tray-card")
    assert page.inner_text("#inv .inv-tray-card .kind") == "GRAPH" and page.inner_text("#inv .inv-tray-card b") == "NIGHT LIGHTS OVER TIME"
    assert errors == []
    context.close()


def test_ndvi_is_graphed_against_its_normal(browser, board):
    recent = days_ago(366 + 16)                                       # every composite shown starts after this

    context = browser.new_context(viewport={"width": 1440, "height": 900})
    asked = stub_gibs(context, lambda layer, date, col: flat_tile(NDVI, 1 if date > recent else 2))   # 0.5 in the past, 0.3 now
    context.add_init_script(SEEN)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(board.url + "#c=modis&tgt=30.5,50.4")
    page.wait_for_function("window.cheyenne && window.cheyenne.S", timeout=90000)
    dismiss_intel_prompt(page)
    page.wait_for_selector("#sect-ndvi", timeout=30000)
    page.click("#sect-ndvi .ctl .seg:nth-of-type(3) button:text-is('1 Y')")
    page.click("#sect-ndvi .ctl .seg:nth-of-type(4) button:text-is('5 Y')")
    page.click("#sect-ndvi button:has-text('GRAPH NDVI')")
    page.wait_for_selector("#sect-ndvi .tr-chart", timeout=60000)
    text = " ".join(page.inner_text("#sect-ndvi").split())
    assert "NDVI 0.300" in text and "AGAINST NORMAL −0.200 (−40%)" in text
    below, shown = map(int, re.search(r"BELOW NORMAL (\d+) OF (\d+) COMPOSITES", text).groups())
    assert below == shown and 21 <= shown <= 23
    assert {layer for layer, _ in asked} == {"MODIS_Terra_L3_NDVI_16Day"}
    dates = {date for _, date in asked}
    assert len(dates) == shown * 6                                    # the year shown and the same composites of five more
    assert {d[5:] for d in dates if d[5:7] == "01"} == {"01-01", "01-17"}     # Terra's composites start on day 1, 17, 33...
    assert errors == []
    context.close()


# ---------------------------------------------------------------- investigations

ADD_TRACE = """async ([title, hue]) => {
  const m = await import('/js/investigations.js');
  const canvas = Object.assign(document.createElement('canvas'), { width: 800, height: 450 });
  const g = canvas.getContext('2d');
  g.fillStyle = `hsl(${hue} 60% 30%)`; g.fillRect(0, 0, 800, 450);
  await m.addTrace({ kind: 'card', title, detail: 'A TEST PLACE', canvas });
}"""


def line_of(page):
    """The traces on the line of inquiry, in order: [number shown, title]."""
    page.wait_for_timeout(350)                                        # saves and the tray follow a change
    cards = page.eval_on_selector_all("#inv .inv-card", "els => els.map(e => [e.querySelector('.n').textContent, e.querySelector('.t').value])")
    return [title for _, title in sorted(cards)]


def png_size(data):
    import struct
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_an_investigation_is_built_arranged_kept_and_exported(browser, board, tmp_path):
    import io
    import zipfile
    context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    context.add_init_script(SEEN)
    context.route("**/api/intel/groups", lambda route: route.fulfill(json={"ask": False}))
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(board.url)
    page.wait_for_function("window.cheyenne && window.cheyenne.S", timeout=90000)
    page.wait_for_selector("#boot", state="detached", timeout=30000)
    for title, hue in (("FIRST", 0), ("SECOND", 120), ("THIRD", 240)):
        page.evaluate(ADD_TRACE, [title, hue])

    page.click("#btn-inv")                                            # the popover: traces wait in the tray
    page.wait_for_selector("#inv:not([hidden]) .inv-title")
    assert page.locator("#inv .inv-tray-card").count() == 3 and page.locator("#inv .inv-card").count() == 0
    assert page.is_visible("#inv .inv-hint")
    page.fill("#inv .inv-title", "Test case")
    page.fill("#inv .inv-handle", "@tester")
    page.fill("#inv-question", "Does it work?")
    page.fill("#inv-conclusions", "It does.\n\nMostly.")
    logo = tmp_path / "logo.png"
    logo.write_bytes(palette_png([bytes([1]) * 32] * 32, [(0, 0, 0), (255, 179, 0)]))
    page.set_input_files("#inv .inv-byline input[type=file]", str(logo))
    page.wait_for_selector("#inv .inv-logo img")
    assert page.inner_text("#inv .inv-tools select option:checked") == "TEST CASE"     # the picker follows the title

    def place(title):
        page.click("#inv .inv-tray-card:has(b:text-is('%s')) button:text-is('PLACE')" % title)

    place("FIRST")
    place("SECOND")
    assert line_of(page) == ["FIRST", "SECOND"]
    thumb = page.locator("#inv .inv-tray-card:has(b:text-is('THIRD')) img").bounding_box()
    first = page.locator("#inv .inv-card:has(.n:text-is('01'))").bounding_box()   # drag the third from the tray onto the first slot
    page.mouse.move(thumb["x"] + 30, thumb["y"] + 20)
    page.mouse.down()
    page.mouse.move(thumb["x"] + 60, thumb["y"] + 50, steps=3)
    page.mouse.move(first["x"] + first["width"] / 2, first["y"] + first["height"] / 2, steps=8)
    assert page.locator("#inv .inv-card.ghost").count() == 1          # its place is shown before it is dropped
    page.mouse.up()
    assert line_of(page) == ["THIRD", "FIRST", "SECOND"]
    third, second = (page.locator("#inv .inv-card:has(.n:text-is('%s'))" % n).bounding_box() for n in ("01", "03"))
    page.mouse.move(third["x"] + 140, third["y"] + 100)               # drag along the line by its picture: first to last
    page.mouse.down()
    page.mouse.move(third["x"] + 180, third["y"] + 110, steps=3)
    page.mouse.move(second["x"] + 140, second["y"] + 130, steps=8)
    page.mouse.up()
    assert line_of(page) == ["FIRST", "SECOND", "THIRD"]
    page.click("#inv .inv-card:has(.n:text-is('03')) button[title='Earlier in the line']")
    assert line_of(page) == ["FIRST", "THIRD", "SECOND"]
    page.click("#inv .inv-card:has(.n:text-is('03')) button[title^='Take off the line']")
    assert line_of(page) == ["FIRST", "THIRD"]
    assert page.locator("#inv .inv-tray-card.placed").count() == 2    # the one taken off stays in the tray
    page.fill("#inv .inv-card:has(.n:text-is('02')) textarea", "What the third trace shows.")
    path = page.get_attribute("#inv .inv-path > path", "d")
    assert path.count("L") == 3                                       # question, two traces, conclusions: one line

    page.keyboard.press("Escape")                                     # closing saves; a reload brings it all back
    assert not page.is_visible("#inv")
    page.reload()
    page.wait_for_function("window.cheyenne && window.cheyenne.S", timeout=90000)
    page.click("#btn-inv")
    page.wait_for_selector("#inv .inv-card >> nth=1")
    assert line_of(page) == ["FIRST", "THIRD"] and page.locator("#inv .inv-tray-card").count() == 3
    assert page.input_value("#inv .inv-title") == "Test case" and page.input_value("#inv-question") == "Does it work?"
    assert page.input_value("#inv .inv-card:has(.n:text-is('02')) textarea") == "What the third trace shows."
    assert page.input_value("#inv .inv-handle") == "@tester" and page.locator("#inv .inv-logo img").count() == 1

    page.click("#inv button:text-is('EXPORT')")                       # a numbered series, as a ZIP of PNGs
    page.wait_for_selector("#modal .c-status.done", timeout=60000)
    assert "4 IMAGES, 1600 × 900" in page.inner_text("#modal .c-status")
    with page.expect_download() as got:
        page.click("#modal button:has-text('SAVE IMAGES')")
    z = zipfile.ZipFile(io.BytesIO(open(got.value.path(), "rb").read()))
    assert z.testzip() is None
    names = z.namelist()
    assert [n.split("_", 3)[3] for n in names] == ["01_question.png", "02_trace-01.png", "03_trace-02.png", "04_conclusions.png"]
    assert all(png_size(z.read(n)) == (1600, 900) for n in names)

    page.click("#modal .seg button:text-is('4:5')")                   # the same as a PDF, one page an image
    page.click("#modal .seg button:text-is('PDF')")
    page.wait_for_selector("#modal .c-status.done", timeout=60000)
    with page.expect_download() as got:
        page.click("#modal button:text-is('SAVE PDF')")
    pdf = open(got.value.path(), "rb").read()
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert pdf.count(b"/Type /Page ") == 4 and pdf.count(b"/MediaBox [0 0 648 810]") == 4 and pdf.count(b"/Filter /DCTDecode") == 4
    xref = int(pdf[pdf.rindex(b"startxref") + 9:].split()[0])
    rows = pdf[xref:].split(b"\n")
    assert rows[0] == b"xref" and rows[1] == b"0 16"
    for n in range(1, 16):                                            # every object is where the table says
        at = int(rows[2 + n].split()[0])
        assert pdf[at:at + len(b"%d 0 obj" % n)] == b"%d 0 obj" % n

    page.click("#modal .seg button:text-is('SINGLE')")                # and the whole line as one image
    page.wait_for_selector("#modal .c-status.done", timeout=60000)
    with page.expect_download() as got:
        page.click("#modal button:text-is('SAVE PNG')")
    w, h = png_size(open(got.value.path(), "rb").read())
    assert w == 1600 and h > 700
    page.keyboard.press("Escape")
    assert page.is_visible("#inv") and not page.is_visible("#modal")  # Esc closes the export first, then the popover

    page.click("#inv button:text-is('NEW')")                          # a second investigation starts empty, with the same byline
    page.wait_for_function("document.querySelectorAll('#inv .inv-tools option').length === 2")
    assert page.locator("#inv .inv-tray-card").count() == 0 and page.input_value("#inv .inv-handle") == "@tester"
    page.select_option("#inv .inv-tools select", label="TEST CASE")
    page.wait_for_selector("#inv .inv-card >> nth=1")
    assert line_of(page) == ["FIRST", "THIRD"]
    assert errors == []
    context.close()


def test_with_an_ais_logger_ships_show_at_the_board_time_and_open_with_their_history(browser, tmp_path_factory):
    import threading
    from http.server import ThreadingHTTPServer
    from conftest import launch, shut
    from test_logger import SHIP, Stub
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    proc, board = launch(tmp_path_factory, {"AIS_LOGGER_URL": "http://127.0.0.1:%d" % httpd.server_address[1]})
    try:
        context, page, errors = open_board(browser, board)
        dismiss_intel_prompt(page)
        page.wait_for_selector("#boot", state="detached", timeout=30000)
        page.evaluate("window.cheyenne.map.jumpTo({center: [10.6, 59.3], zoom: 9})")
        page.keyboard.press("s")
        page.wait_for_function("document.querySelector('#ais-block').textContent.includes('HISTORY FROM')", timeout=20000)
        page.evaluate("window.cheyenne.clock.set(Date.now() - 2 * 3600e3)")
        page.wait_for_function("document.querySelector('#ais-block .ov-head .tag').textContent === 'PAST'", timeout=20000)
        page.wait_for_function("window.cheyenne.map.querySourceFeatures('cy-ais').some(f => f.properties.m === %d)" % SHIP, timeout=10000)
        page.evaluate("import('/js/ais.js').then(m => m.openShip(%d, 700, 400))" % SHIP)
        page.wait_for_selector("#picker:not([hidden]) .track-span", timeout=10000)
        text = page.inner_text("#picker")
        assert "FROM THE AIS LOGGER" in text and "2 IDENTITIES BROADCAST" in text and "AIS HISTORY:" in text
        page.click("#picker .track-span button:has-text('7 D')")
        page.wait_for_function("document.querySelector('#picker .track-span .on').textContent === '7 D'", timeout=10000)
        page.evaluate("window.cheyenne.clock.goLive()")
        page.wait_for_function("document.querySelector('#ais-block .ov-head .tag').textContent === 'LIVE'", timeout=20000)
        assert errors == []
        context.close()
    finally:
        shut(proc)
        httpd.shutdown()
