import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sitrep import orbits
from test_sitrep_map_controls_site import compact_page
from test_sitrep_saved_traffic_site import saved_site


REGION = dict(id='sample')
FIRST = '1 99999U 26001A   26100.50000000  .00010000  00000-0  12000-3 0  9995'
SECOND = '2 99999  51.6400 170.0000 0005000  40.0000 320.0000 15.50000000    17'


@pytest.fixture
def elements(tmp_path, monkeypatch):
    monkeypatch.setattr(orbits.common, 'CACHE', tmp_path)
    root = tmp_path / 'sitrep' / 'orbits'
    root.mkdir(parents=True)
    return root / 'sample.tle'


def checksum(line):
    total = sum(int(char) if char.isdigit() else int(char == '-') for char in line[:-1])
    return line[:-1] + str(total % 10)


def test_import_elements(elements):
    assert not orbits.read_orbits(REGION)
    elements.write_text('0 Test satellite\r\n' + FIRST + '\r\n' + SECOND + '\r\n')
    result = orbits.read_orbits(REGION)
    assert result == [dict(name='Test satellite', norad='99999', epoch=1775822400, l1=FIRST, l2=SECOND)]
    elements.write_text(FIRST + '\n' + SECOND)
    assert orbits.read_orbits(REGION)[0]['name'] == 'NORAD 99999'
    fleet = elements.with_suffix('.json')
    fleet.write_text(json.dumps(dict(sats=[dict(name='Test satellite', l1=FIRST, l2=SECOND, private='secret')])))
    with pytest.raises(ValueError):
        orbits.read_orbits(REGION)
    elements.unlink()
    assert orbits.read_orbits(REGION) == result


@pytest.mark.parametrize('bad', [
    FIRST, FIRST + '\n' + SECOND[:-1] + '0',
    FIRST + '\n' + checksum(SECOND.replace('99999', '99998')),
    checksum(FIRST.replace('26100', '26366')) + '\n' + SECOND,
    FIRST + '\n' + checksum(SECOND.replace('51.6400', '91.64X0')),
    FIRST + '\n' + checksum(SECOND.replace('15.50000000', '00.00000000')),
    (FIRST + '\n' + SECOND + '\n') * 2,
])
def test_bad_elements(elements, bad):
    elements.write_text(bad)
    with pytest.raises(ValueError):
        orbits.read_orbits(REGION)


def test_orbit_limits(elements):
    with pytest.raises(ValueError):
        orbits.read_orbits({'id': '../sample'})
    elements.write_bytes(b' ' * (orbits.MAX_BYTES + 1))
    with pytest.raises(ValueError):
        orbits.read_orbits(REGION)
    elements.with_suffix('.json').symlink_to(elements)
    with pytest.raises(ValueError):
        orbits.read_orbits(REGION)


@pytest.mark.skipif(not shutil.which('node'), reason='Node.js is unavailable.')
def test_local_propagation(elements, tmp_path):
    elements.write_text(FIRST + '\n' + SECOND)
    row, = orbits.read_orbits(REGION)
    project = Path(__file__).resolve().parents[1]
    for name in ('orbits.js', 'track.js'):
        shutil.copyfile(project / 'viewer' / name, tmp_path / name)
    shutil.copyfile(project / 'web/vendor/satellite.min.js', tmp_path / 'satellite.min.js')
    (tmp_path / 'package.json').write_text('{"type":"module"}')
    script = """
        import assert from 'node:assert/strict';
        import {orbitState,passes} from './orbits.js';
        const row = JSON.parse(process.argv[1]);
        const t = row.epoch * 1000;
        const state = orbitState(row);
        const first = state(t);
        assert(first.height > 300 && first.height < 500);
        assert.notDeepEqual(first.xy,state(t+60000).xy);
        const hits = passes(state,first.xy,t);
        assert(hits.length > 1);
        assert.equal(hits[0].start,t);
        assert(hits[0].elevation > 89);
        assert(hits.every(x => x.elevation >= 10 && x.start <= x.peak && x.peak <= x.end));
        assert.equal(state(t+31*86400000),null);
        assert.equal(passes(state,first.xy,t+30*86400000),null);
    """
    subprocess.run(['node', '--input-type=module', '-e', script, json.dumps(row)],
                   cwd=tmp_path, check=True, timeout=15)


@pytest.mark.browser
@pytest.mark.parametrize('suffix', ['?simple', ''])
def test_orbit_tracks_and_passes(site, suffix):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    now, report = saved_site(directory)
    date = datetime.fromtimestamp(now, timezone.utc).strftime('%y%j')
    line = checksum(FIRST.replace('26100', date))
    report['orbits'] = [orbits._read(dict(name='Test satellite', l1=line, l2=SECOND))]
    errors = []
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        page = compact_page(browser, directory, url, suffix, errors, (now, report))

        def menu():
            page.locator('#board').tap()
            page.locator('#orbits').tap()
            api.expect(page.locator('#orbit-select')).to_have_value('99999')

        menu()
        passes = page.locator('#orbit-passes button')
        api.expect(passes.first).to_contain_text('UTC')
        api.expect(passes.first.locator('strong')).to_contain_text('\u00b0')
        page.locator('#orbit-track').tap()
        overlay = page.locator('#orbit-layer')
        api.expect(overlay.locator('path')).to_have_count(2)
        api.expect(overlay.locator('text')).to_contain_text('Test satellite')
        assert 'L' in overlay.locator('.past').get_attribute('d')
        assert 'L' in overlay.locator('.future').get_attribute('d')
        menu()
        peak = passes.first.inner_text().split(' UTC')[0]
        passes.first.tap()
        api.expect(overlay.locator('text')).to_contain_text(peak)
        api.expect(overlay.locator('rect')).to_have_count(1)
        menu()
        page.locator('#orbit-hide').tap()
        api.expect(overlay).to_have_count(0)
        assert not errors
        browser.close()
