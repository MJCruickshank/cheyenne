from sitrep.history import coverage, record_check
from sitrep.store import connect, failure, ingest, snapshot
from test_regions import sample_region


NOW = 1700000000
AIR = dict(category='aviation', id='adsbfi', interval=60, name='Source A',
           url='https://example.org/', license='Example', _circles=[(22, -79, 10)])


def test_empty_and_failed_checks(tmp_path):
    db = connect(tmp_path / 'store.db')
    region = sample_region()
    other = dict(AIR, id='adsblol', _circles=[(22, -79, 20)])
    sources = [AIR, other]
    ingest(db, AIR, region, [], NOW)
    failure(db, other, NOW, 'HTTP 429', region=region)
    first, second = coverage(db, region, sources, NOW)
    assert first['status'] == 'empty' and first['count'] == 0
    assert second['status'] == 'failed' and second['count'] is None
    assert not snapshot(db, region, sources, NOW)['events']
    assert all(row['status'] == 'idle' for row in coverage(db, region, sources, NOW + 300))
    assert coverage(db, region, [AIR], NOW - 1)[0]['status'] == 'unknown'
    assert coverage(db, dict(region, aviation_bbox=[0, 0, 1, 1]), [AIR], NOW)[0]['status'] == 'unknown'


def test_recent_areas_only(tmp_path):
    db = connect(tmp_path / 'store.db')
    region = sample_region()
    for i in range(100):
        source = dict(AIR, _area=dict(total=2), _circles=[(22, -79, i % 2 + 5)])
        record_check(db, region, source, NOW + i, 3)
    rows = coverage(db, region, [AIR], NOW + 100)
    assert [row['time'] for row in rows] == [NOW + 99, NOW + 98]
    assert all(row['status'] == 'partial' for row in rows)
    assert coverage(db, region, [AIR], NOW + 86500)[0]['status'] == 'unknown'
    assert not coverage(db, region, [], NOW)
    sea = dict(AIR, id='example', category='maritime', _circles=None)
    record_check(db, region, sea, NOW, 2)
    assert coverage(db, region, [sea], NOW)[0]['boxes'] == [region['maritime_bbox']]
