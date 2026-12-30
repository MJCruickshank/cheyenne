from contextlib import closing
import json
import sqlite3

from . import flight_archive
from .flight_links import observed_day, tail


def _links(records, archive):
    if archive is None:
        return {}
    uri = flight_archive._database(archive).absolute().as_uri() + '?mode=ro'
    result = {}
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_links'").fetchone():
            return result
        remaining, count = 2 * 1024 * 1024, 0
        for row in records:
            copies = max(1, len(reports(row)))
            match = db.execute('SELECT CASE WHEN length(CAST(l.body AS BLOB)) <= ? THEN l.body END '
                               'FROM reports r JOIN report_links l ON l.item=r.id '
                               'WHERE r.observed=? AND r.fingerprint=?',
                               (remaining // copies, row['time'], flight_archive.fingerprint(row))).fetchone()
            if match:
                if match[0] is None:
                    raise ValueError('Use a shorter period to list aircraft links.')
                remaining -= copies * len(match[0].encode('utf-8'))
                items = json.loads(match[0])
                count += copies * len(items)
                if count > 2000:
                    raise ValueError('Use a shorter period to list aircraft links.')
                result[id(row)] = items
    return result


def reports(row):
    return [s for s in row.get('source_reports') or [row]
            if s.get('source') in flight_archive.FEEDS and s.get('identity') == row['identity']]


def identity_history(page, *, archive=None):
    records = page['records']
    links = _links(records, archive)
    start, end = page.get('start', 0), page.get('end', flight_archive.MAX_TIME)
    fields = ('identity', 'source', 'registration', 'flight', 'operator')
    periods, current, seen = [], {}, set()
    for row in sorted(records, key=lambda r: r['time']):
        for source in reports(row):
            details = {key: source.get(key) for key in fields}
            stamp = source['time']
            sample = (stamp, *details.values())
            if not start <= stamp <= end or sample in seen:
                continue
            seen.add(sample)
            details.update(confirmed=[], unverified=[])
            if tail(source.get('registration')) == tail(row.get('registration')) and not row.get('registration_conflict'):
                day = observed_day(source)
                for link in links.get(id(row), ()):
                    if link['status'] == 'unverified':
                        details['unverified'].append(link)
                    elif (day and link['status'] == 'confirmed' and link['from'] <= day <= link['through']
                          and link['date'] <= day and tail(source.get('registration'))):
                        details['confirmed'].append(link)
                owners = {item['label'] for item in details['confirmed'] if item.get('relationship') == 'owner'}
                if len(owners) == 1:
                    details['owner'] = owners.pop()
            key = source['identity'], source['source']
            prior = current.get(key)
            if (not prior or not 0 <= stamp - prior['last'] <= 600
                    or any(prior.get(k) != v for k, v in details.items())):
                prior = dict(details, first=stamp, last=stamp, count=0)
                periods.append(prior)
                current[key] = prior
            prior.update(last=stamp, count=prior['count'] + 1)
    return dict(periods=sorted(periods, key=lambda r: r['last'], reverse=True),
                partial=bool(page.get('partial')), next=page.get('next'))
