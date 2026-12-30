import json

import pytest

from sitrep.history import frames
from sitrep.publish import export, install
from sitrep.store import connect, ingest
from test_regions import sample_region


NOW = 1700002800
NEWS = dict(id='sample', name='Test source', category='news', url='https://example.org/',
            interval=300, license='Test', token='SECRET')
REPORT = dict(id='late', time=NOW - 30, title='Late report')


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))


def publish(path):
    region = sample_region()
    db = connect(path.parent / 'archive.db')
    export(db, region, [NEWS], path, NOW, history=True)
    ingest(db, NEWS, region, [REPORT], NOW + 3600)
    export(db, region, [NEWS], path, NOW + 3600, history=True)
    return db, region


def read(path):
    latest = json.loads((path / 'data/latest.json').read_bytes())
    return json.loads((path / latest['snapshot']).read_bytes())


def test_receipt_time(tmp_path):
    out = tmp_path / 'site'
    db, region = publish(out)
    earlier, later = read(out)['history']
    assert earlier['time'] == NOW and later['time'] == NOW + 3600
    assert not json.loads((out / earlier['snapshot']).read_bytes())['events']
    frame = json.loads((out / later['snapshot']).read_bytes())
    assert frame['events'][0]['title'] == REPORT['title']
    assert 'history' not in frame and 'SECRET' not in str(frame)
    db.execute("INSERT INTO reviews VALUES(?,1,'hidden',NULL,?)", (frame['events'][0]['id'], NOW + 3601))
    export(db, region, [NEWS], out, NOW + 3601, history=True)
    assert len(read(out)['history']) == 1
    assert not (out / later['snapshot']).exists()
    assert not read(out)['events']
    export(db, region, [NEWS], out, NOW + 3602)
    assert 'history' not in read(out)


def test_one_sample_per_hour(tmp_path):
    db = connect(tmp_path / 'archive.db')
    region = sample_region()
    out = tmp_path / 'site'
    for i in range(151):
        now = NOW + i * 1800
        data = dict(airspace=dict(notices=[dict(status='active' if i < 80 else 'cancelled')]))
        history = frames(db, region, [], data, now, out, install)
    assert len(history) == len(list((out / 'data/snapshots').glob('*.json'))) == 73
    assert history[0]['time'] == now - 72 * 3600
    for row in history:
        frame = json.loads((out / row['snapshot']).read_bytes())
        expected = 'active' if row['time'] < NOW + 40 * 3600 else 'cancelled'
        assert frame['airspace']['notices'][0]['status'] == expected
    assert len(frames(db, region, [], data, now + 86400 * 4, out, install)) == 1


@pytest.mark.browser
def test_replay_controls(site):
    api = pytest.importorskip('playwright.sync_api')
    directory, url = site
    publish(directory)
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390, height=800))
        page.goto(url + '?simple')
        page.locator('#layers').click()
        page.locator('#open-replay').click()
        panel = page.locator('#replay')
        panel.locator('output').filter(has_text='Replay').wait_for()
        panel.get_by_role('button', name='Prev').click()
        page.wait_for_function("() => document.querySelector('#replay output').textContent.includes('23:00')")
        panel.locator('#replay-live').click()
        assert panel.is_hidden()
        page.locator('#expand').click()
        page.locator('#feed').get_by_text(REPORT['title']).first.wait_for()
        browser.close()
