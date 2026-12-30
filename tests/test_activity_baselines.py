from sitrep.baselines import compare
from sitrep.history import record_check
from sitrep.store import WEEK, connect
from test_regions import sample_region


def test_repeated_hour_and_outage(tmp_path):
    db = connect(tmp_path / 'archive.db')
    region = sample_region()
    source = dict(id='sample', category='aviation', interval=90)
    for week in range(10):
        start = 1700002800 + week * WEEK
        count = 11 if week == 8 else 3
        for offset in range(0, 3600, 900):
            now = start + offset + 60
            record_check(db, region, source, now, None if week == 9 else count)
            rows = [dict(identity='Test %s' % i, category='aviation', metric='transport', time=now)
                    for i in range(count)]
            compare(db, region, [source], dict(events=rows + rows), now)
        result, = compare(db, region, [source], dict(events=[]), start + 3600)
        assert result['count'] == count
        if week == 9:
            assert result['status'] == 'gap'
        elif week == 8:
            assert result['samples'] == 8 and result['range'] == [3, 3]
            assert result['status'] == 'high' and result['mad'] == 0
        else:
            assert result['status'] == ('limited' if week < 4 else 'typical')
    assert db.execute('SELECT count(*) FROM activity_seen').fetchone()[0] == 3
