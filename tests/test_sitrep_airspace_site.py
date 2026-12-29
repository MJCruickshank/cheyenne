import json

import pytest

from test_sitrep_site import transport_site


def airspace_site(directory, partial=False, stale=False, international=False):
    transport_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    path = directory / latest['snapshot']
    report = json.loads(path.read_bytes())
    now = latest['generated']
    source = dict(id='faa-index' if international else 'faa-tfr', name='Official site',
                  url='https://example.org/', interval=300, checked=now,
                  success=now - 800 if stale else now, error=None)
    route = dict(source, id='faa-route', name='Routes', error='No response')
    notice = dict(id='first', number='0/1001', title='Airport limit', kind='notam' if international else 'tfr',
                  source=source['id'], url='https://example.org/notice', starts=now-120, ends=now+120,
                  status='active', summary='Check the sector.', altitude='Surface to 4500 ft', routine=True)
    records = [notice, dict(notice, id='same', title='Copy'),
               dict(notice, id='rolling', number='0/1002', windows=[
                   dict(starts=now-300, ends=now-60), dict(starts=now+240, ends=now+360)]),
               dict(notice, id='indefinite', number='0/1003', permanent=True, ends=None),
               dict(notice, id='past', number='0/1004', ends=now-1),
               dict(notice, id='cancel', number='0/1005', status='cancelled'),
               dict(notice, id='route', number='A1', kind='route', source='faa-route'),
               dict(notice, id='index', number='A2', kind='index', starts=None, ends=None,
                    title='Untimed link', url='javascript:void(0)')]
    report['airspace'] = dict(complete=not partial, sources=[source, route], notices=records)
    report['position_quality'] = dict(time=now, low=1, assessed=3, previous_low=0, previous_assessed=2,
                                      previous_time=now-60)
    for row in report['events']:
        if row.get('classification') == 'military':
            row['rotorcraft'] = True
    path.write_text(json.dumps(report))
    return now


@pytest.mark.browser
@pytest.mark.parametrize('international', [True, False])
def test_local_airspace(site, international):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now = airspace_site(directory, international=international)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(url + '?simple')
        page.wait_for_selector('.simple-map')
        api.expect(page.locator('#hud-air b')).to_have_text('1')
        api.expect(page.locator('#hud-ships b')).to_have_text('1')
        api.expect(page.locator('#hud-notams b')).to_have_text('2')
        api.expect(page.locator('#hud-age b')).to_have_text('0s')
        api.expect(page.locator('#hud-air span')).to_have_text('Mil + gov')
        api.expect(page.locator('#checked')).to_contain_text('Update overdue')
        page.locator('#hud-air').tap()
        api.expect(page.locator('#detail')).to_contain_text('Test flight military')
        page.locator('#close').tap()
        page.locator('#craft').select_option('civilian')
        api.expect(page.locator('#hud-air b')).to_have_text('0')
        page.locator('#fit').tap()
        page.locator('#hud-ships').tap()
        api.expect(page.locator('#detail')).to_contain_text('Test ship')
        page.locator('#close').tap()
        page.locator('#hud-age').tap()
        api.expect(page.locator('.position-quality')).to_contain_text('1/3')
        api.expect(page.locator('.position-quality')).to_contain_text('0/2')
        api.expect(page.locator('.airspace-sources')).to_contain_text('No response')
        page.locator('#close').tap()
        page.locator('#hud-notams').tap()
        api.expect(page.locator('#detail')).to_contain_text('Active NOTAMs / 2')
        api.expect(page.locator('[data-notice-id=same]')).to_have_count(0)
        api.expect(page.locator('[data-notice-id=rolling]')).to_have_attribute('data-status', 'scheduled')
        api.expect(page.locator('[data-notice-id=cancel]')).to_have_attribute('data-status', 'cancelled')
        api.expect(page.locator('[data-notice-id=past]')).to_have_attribute('data-status', 'expired')
        page.locator('[data-notice-id=first]').tap()
        detail = page.locator('#detail')
        for label in ('UTC', '4500 ft', 'Routine', 'Check the sector.'):
            api.expect(detail).to_contain_text(label)
        api.expect(detail.locator('a')).to_have_attribute('href', 'https://example.org/notice')
        page.get_by_role('button', name='All notices').tap()
        page.locator('[data-notice-id=indefinite]').tap()
        api.expect(detail).to_contain_text('Permanent')
        page.get_by_role('button', name='All notices').tap()
        page.locator('[data-notice-id=index]').tap()
        api.expect(detail.locator('a')).to_have_count(0)
        page.evaluate('Date.now = () => %d' % ((now+120)*1000))
        api.expect(page.locator('#hud-notams b')).to_have_text('1')
        page.evaluate('Date.now = () => %d' % ((now+240)*1000))
        api.expect(page.locator('#hud-notams b')).to_have_text('2')
        page.evaluate('Date.now = () => %d' % ((now+721)*1000))
        api.expect(page.locator('#hud-notams b')).to_have_text('--')
        assert not errors
        browser.close()


@pytest.mark.browser
def test_roster_and_feed_expiry(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now = airspace_site(directory)
    latest = json.loads((directory / 'data/latest.json').read_bytes())
    path = directory / latest['snapshot']
    report = json.loads(path.read_bytes())
    report['airspace']['sources'][1].update(interval=30, error=None)
    report['position_quality'].update(low=0, assessed=0, previous_assessed=0)
    for row in report['events']:
        if row.get('classification') == 'unknown':
            row.update(government=True, operator='Example State Police')
    path.write_text(json.dumps(report))
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
        page.add_init_script('Date.now = () => %d' % (now * 1000))
        page.goto(url + '?simple')
        api.expect(page.locator('#hud-air b')).to_have_text('2')
        api.expect(page.locator('#checked')).to_contain_text('Updated')
        page.locator('#hud-notams').tap()
        api.expect(page.locator('#detail')).to_contain_text('Active NOTAMs / 2')
        api.expect(page.locator('#detail')).to_contain_text('Active route advisories / 1')
        page.locator('#close').tap()
        page.locator('#hud-age').tap()
        api.expect(page.locator('.position-quality')).to_contain_text('No data')
        api.expect(page.locator('.position-quality')).not_to_contain_text('0/0')
        page.locator('#close').tap()
        page.locator('#hud-air').tap()
        api.expect(page.locator('.hud-roster')).to_contain_text('The operator name suggests government use.')
        page.evaluate('Date.now = () => %d' % ((now+181)*1000))
        api.expect(page.locator('#checked')).to_contain_text('Update overdue')
        api.expect(page.locator('#hud-notams b')).to_have_text('1')
        page.evaluate('Date.now = () => %d' % ((now+721)*1000))
        api.expect(page.locator('#hud-air b')).to_have_text('--')
        api.expect(page.locator('.hud-roster')).to_contain_text('In view / --')
        api.expect(page.locator('.hud-roster .notice-row')).to_have_count(0)
        browser.close()


@pytest.mark.browser
@pytest.mark.parametrize('stale', [True, False])
def test_missing_notice_count(site, stale):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    airspace_site(directory, partial=not stale, stale=stale)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=320, height=568), is_mobile=True, has_touch=True)
        page.goto(url + '?text')
        api.expect(page.locator('#hud-notams b')).to_have_text('--')
        page.locator('#hud-notams').tap()
        api.expect(page.locator('#detail')).to_contain_text('count is unavailable')
        page.locator('[data-notice-id=first]').tap()
        api.expect(page.locator('#detail')).to_contain_text('Airport limit')
        api.expect(page.locator('#locate-notice')).to_have_count(0)
        browser.close()
