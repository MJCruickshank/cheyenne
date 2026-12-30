import json

import pytest

from test_sitrep_saved_traffic_site import publish
from test_sitrep_site import transport_site


@pytest.mark.browser
def test_source_samples(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    transport_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    report = json.loads((directory / latest['snapshot']).read_bytes())
    now = latest['generated']
    report['region']['compact_controls'] = True
    air, sea = report['sources']
    air.update(id='adsbfi', name='Primary', count=3)
    for row in report['events']:
        if row['category'] == 'aviation':
            row['source'] = air['id']
    sample = dict(air, id='adsblol', name='Comparison', count=2, success=now-600, error='HTTP 429')
    empty = dict(sea, id='empty', name='Empty sample', count=0)
    missing = dict(sea, id='missing', name='No sample', count=None, success=None, error='HTTP 503')
    report['sources'].extend([sample, empty, missing])
    report['air_check'] = dict(index=2, total=3, lat=0, lon=0, radius_nm=80, next=now+120, error='HTTP 429')
    publish(directory, report, now)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=320, height=670), is_mobile=True, has_touch=True, locale='en')
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        page.locator('#stats-toggle').tap()
        page.locator('.map-stats').get_by_role('button', name='Sources').tap()
        sections = page.locator('#detail .source-status')
        primary = sections.filter(has_text='Primary')
        api.expect(primary).to_contain_text('Updated')
        api.expect(primary).to_contain_text('Latest sample / 3 / Full area')
        comparison = sections.filter(has_text='Comparison')
        for label in ('Latest sample / 2 / Sample area', 'Update overdue', 'Rate limit / HTTP 429',
                      'Last success', 'Earliest next check'):
            api.expect(comparison).to_contain_text(label)
        api.expect(comparison).not_to_contain_text('No data')
        empty_box = sections.filter(has_text='Empty sample')
        api.expect(empty_box).to_contain_text('Latest sample / 0')
        api.expect(empty_box).to_contain_text('No observations')
        missing_box = sections.filter(has_text='No sample')
        api.expect(missing_box).to_contain_text('Earliest next check / No data')
        api.expect(missing_box).not_to_contain_text('Latest sample / 0')
        page.locator('#close').tap()
        page.locator('#layers').tap()
        page.locator('#lang').tap()
        page.locator('#health').tap()
        api.expect(comparison).to_contain_text('\u00daltima muestra / 2 / \u00c1rea de muestra')
        browser.close()
