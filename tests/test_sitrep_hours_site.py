import pytest

from sitrep.publish import export
from test_regions import sample_region
from sitrep.store import connect, ingest
from test_sitrep_site import SOURCE, TIME


@pytest.mark.browser
def test_time_ranges(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    region = sample_region()
    source = dict(SOURCE, category='hazards')
    ages = [0, 3600, 3601, 7200, 10800, 21600, 43200, 86400, 86401]
    reports = [dict(id=str(n), title='Report ' + str(n), time=TIME - age, precision='point',
                    geometry=dict(type='Point', coordinates=[-82 + n / 2, 22]))
               for n, age in enumerate(ages)]
    db = connect(directory.parent / 'hours.db')
    ingest(db, source, region, reports, TIME)
    export(db, region, [source], directory, TIME)
    db.close()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=320, height=568), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        page.goto(url + '?simple')
        page.wait_for_selector('.simple-map')
        api.expect(page.locator('#fit')).to_be_visible()
        page.locator('#fit').tap()
        periods = page.locator('#periods button')
        api.expect(periods).to_have_count(7)
        api.expect(page.locator('#day')).to_have_attribute('aria-pressed', 'true')
        assert periods.evaluate_all('''buttons => buttons.every(b => {
            const box = b.getBoundingClientRect();
            return box.top === buttons[0].getBoundingClientRect().top && box.height >= 44 &&
                box.left >= 0 && box.right <= innerWidth && b.scrollWidth <= b.clientWidth;
        })''')
        page.get_by_role('button', name='Show list').tap()
        page.locator('#new').tap()
        for value, count in [('1', 2), ('2', 4), ('3', 5), ('6', 6), ('12', 7), ('day', 8), ('week', 9)]:
            page.locator('#periods [value="%s"]' % value).tap()
            api.expect(page.locator('#periods [aria-pressed=true]')).to_have_attribute('value', value)
            api.expect(page.locator('#all')).to_have_attribute('aria-pressed', 'true')
            api.expect(page.locator('#feed .row')).to_have_count(count)
            api.expect(page.locator('.simple-map [role=button]')).to_have_count(count)
        page.set_viewport_size(dict(width=390, height=844))
        days = page.locator('#days button')
        api.expect(days).to_have_count(7)
        days.last.tap()
        api.expect(days.last).to_have_attribute('aria-pressed', 'true')
        api.expect(page.locator('#periods [aria-pressed=true]')).to_have_count(0)
        page.locator('#layers').tap()
        page.locator('#lang').tap()
        api.expect(page.locator('#periods [value="1"]')).to_have_attribute('aria-label', '1 hora')
        browser.close()
