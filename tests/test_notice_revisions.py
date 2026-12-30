from contextlib import closing
import sqlite3

from sitrep import airspace, regional_analysis as ra


def test_revisions():
    def report(stamp, status, error=None, **values):
        entry = dict(notice, status=status, **values)
        data = dict(sources=[dict(id='authority', success=stamp, error=error)], notices=[entry])
        result = {}
        ra._revisions(db, 'sample', data, stamp, result)
        return result['revisions']

    notice = dict(number='X 123', kind='notam', source='authority', starts=110, ends=300,
                  altitude='SFC - FL 120', exceptions='Except rescue')
    with closing(sqlite3.connect(':memory:')) as db:
        assert not report(100, 'scheduled')
        assert not report(110, 'active')
        assert not report(115, 'unknown', ends=None)
        assert not report(120, 'active', error='No response.', ends=500)
        rows = report(130, 'active', ends=340, altitude='SFC - FL 140', exceptions='Except fire crews')
        assert rows[0]['earlier'] == 110
        assert rows[0]['changes'] == [['altitude', 'SFC - FL 120', 'SFC - FL 140'], ['ends', 300, 340],
                                      ['exceptions', 'Except rescue', 'Except fire crews']]
        rows = report(140, 'cancelled')
        assert ['cancelled', False, True] in rows[0]['changes']
        assert len(report(140, 'cancelled')) == 2


def test_exceptions_and_cancellation():
    doc = 'KICZ A0001/24 SFC - UNL, 1 JAN 12:00 2024 UNTIL PERM. EXCEPT RESCUE.'
    assert airspace.security_period(doc, 'A0001/24')['exceptions'] == 'EXCEPT RESCUE.'
    assert airspace.security_period('KICZ A0001/24 CANCELLED', 'A0001/24')['status'] == 'cancelled'
