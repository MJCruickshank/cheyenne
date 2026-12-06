"""
Browser smoke tests: the board in headless Chromium against a real server. They need Playwright
(pip install -r requirements-dev.txt; python -m playwright install chromium) and a network
connection for map tiles and orbital elements. Run them alone with: pytest -m browser
"""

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
    page.click(".c-side button:has-text('LIGHT PAPER')")
    page.wait_for_selector(".c-status.done", timeout=90000)
    assert "PNG" in page.inner_text(".c-status")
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
