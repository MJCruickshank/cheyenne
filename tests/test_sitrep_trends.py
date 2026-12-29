import os

import pytest

from sitrep.publish import export
from sitrep.trends import load_trends
from test_sitrep_site import SOURCE, TIME, build


LIGHTS = """date,mean_radiance_nW_cm2_sr,area_with_values_pct,at_top_value_pct
2025-01-03,0.000,70.0,0.0
2025-01-04,3.015,93.1,3.0
2025-01-09,5.900,97.3,1.0"""
NDVI = """composite_start,days,ndvi,normal_mean,normal_min,normal_max,normal_sd,normal_years,anomaly,anomaly_pct,z_score,area_with_values_pct
2025-01-01,16,0.3310,,,,,2,,,,72.1
2025-01-17,16,0.3000,0.5000,0.5000,0.5000,0.0000,5,-0.2000,-40.0,,88.5
2025-02-18,16,0.5100,0.5000,0.4000,0.6000,0.0700,5,0.0100,2.0,0.14,97.5"""
BURN = """date,scenes,cloud_free_pct,new_burnt_km2,cumulative_burnt_km2
2025-01-04,S2A_01,80,,
2025-01-19,S2B_02 S2B_03,90,1.500,1.500

severity,min_dNBR,km2
LOW,0.1,0.000
MODERATE-LOW,0.27,0.000
MODERATE-HIGH,0.44,0.500
HIGH,0.66,1.000"""


def write_series(folder):
    folder.mkdir()
    for filename, data in [('cheyenne_night_lights_18.10N_076.70W_2025-01-03_2025-01-09.csv', LIGHTS),
                           ('vegetation.csv', NDVI), ('wildfire.csv', BURN)]:
        (folder / filename).write_text(data, encoding='ascii')


def test_load_trends(tmp_path):
    folder = tmp_path / 'series'
    output = tmp_path / 'dist'
    assert load_trends(None, output) == []
    write_series(folder)
    (folder / 'secrets.txt').write_text('private')
    lights, ndvi, burn = load_trends(folder, output)
    assert lights['center'] == '18.10N 076.70W'
    assert lights['rows'][0][1] == '0.000'
    assert ndvi['rows'][0][3] == ''
    assert ndvi['rows'][1][8] == '-0.2000'
    assert burn['severity'][-1] == ['HIGH', '0.66', '1.000']
    assert burn['center'] == ''
    assert 'wildfire' not in str(burn)


@pytest.mark.parametrize('bad', [
    LIGHTS.replace('93.1', '101.0'), LIGHTS.replace('3.015', '=7+9'),
    LIGHTS.replace('01-04', '01-03'), LIGHTS.replace('01-04', '02-30'),
    LIGHTS.replace('01-04', '01-02'), LIGHTS.replace('date,', 'id,'),
    NDVI.replace('0.3310', 'NaN'), NDVI.replace('0.5000', '-1.1'),
    NDVI.replace('16,', '32,'), BURN.replace('S2A_01', '+SUM(A1)'),
    BURN.replace('LOW,0.1', 'HIGH,0.1'), BURN.replace('0.66', '=cmd'),
    'x' * (256 * 1024 + 1),
])
def test_bad_trend(tmp_path, bad):
    source = tmp_path / 'input'
    source.mkdir()
    (source / 'bad.csv').write_text(bad)
    with pytest.raises(ValueError):
        load_trends(source, tmp_path / 'site')


def test_trend_files(tmp_path):
    source = tmp_path / 'input'
    write_series(source)
    target = tmp_path / 'site'
    link = source / 'alias.csv'
    with pytest.raises(ValueError):
        load_trends(source, source / 'site')
    link.symlink_to(source / 'vegetation.csv')
    with pytest.raises(ValueError):
        load_trends(source, target)
    link.unlink()
    os.link(source / 'vegetation.csv', link)
    with pytest.raises(ValueError):
        load_trends(source, target)


@pytest.mark.browser
def test_trends_viewer(site, monkeypatch):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    monkeypatch.setattr('common.CACHE', str(directory.parent / 'cache'))
    series = directory.parent / 'trends'
    write_series(series)
    db, region = build(directory)
    export(db, region, [SOURCE], directory, TIME, trends_dir=series)
    db.close()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=750), is_mobile=True, has_touch=True)
        page.set_default_timeout(10000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url + '?simple')
        page.wait_for_selector('.simple-map')
        page.locator('#board').tap()
        page.locator('#trends').tap()
        panel = page.locator('#trend-view')
        graph = page.locator('#trend-graph')
        api.expect(graph.locator('circle')).to_have_count(3)
        api.expect(graph.locator('.gap')).to_have_count(1)
        assert graph.locator('path.observed').get_attribute('d').count('M') == 2
        api.expect(panel).to_contain_text('5.900 nW')
        api.expect(panel).to_contain_text('3/30 nights')
        page.locator('#trend-date').press('Home')
        api.expect(panel.locator('time')).to_have_text('2025-01-03')
        api.expect(panel).to_contain_text('0.000 nW')
        page.locator('#trend-series').select_option('1')
        api.expect(graph.locator('rect.normal')).to_have_count(2)
        api.expect(panel).to_contain_text('Difference 0.0100')
        api.expect(panel).to_contain_text('Intervals over 16 days')
        with page.expect_download() as download:
            page.locator('#trend-csv').tap()
        assert download.value.path().read_text() == NDVI
        page.locator('#trend-series').select_option('2')
        api.expect(panel).to_contain_text('1.500 km')
        panel.locator('summary').tap()
        api.expect(panel.locator('details')).to_contain_text('High / 1.000 km')
        api.expect(graph.locator('circle')).to_have_count(1)
        assert not errors
        browser.close()
