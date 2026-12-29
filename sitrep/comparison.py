import json

from .layers import AIR_FEEDS, compare_aircraft, paired_at
from .rotation import covers, next_area
from .store import check, encode, scope, timeline


def _comparison_scope(region):
    return scope(region) + ('-rotate' if region.get('rotate_comparisons') else '')


def record_sample(db, source, region, items):
    key = source['id']
    previous = {}
    if key == 'adsblol' and hasattr(items, 'area'):
        previous = samples_for(db, region).get(key, {}).get('excluded_by_area', {})
    quality = getattr(items, 'quality', None)
    if quality:
        prior = samples_for(db, region).get(key, {}).get('quality')
        if prior and 0 < quality['time'] - prior['time'] <= 3600:
            quality = dict(quality, previous_time=prior['time'], previous_low=prior['low'],
                           previous_assessed=prior['assessed'])
    db.execute('DELETE FROM aircraft_samples WHERE source=?', (key,))
    if (quality or region.get('compare_aircraft') or region.get('publish_last_seen')) and hasattr(items, 'stamp'):
        sample = dict(stamp=items.stamp, end=items.end, seen=sorted(items.seen),
                      excluded=sorted(items.excluded))
        if quality:
            sample['quality'] = quality
        if hasattr(items, 'area'):
            sample.update(area=items.area, first=items.first, selected=items.selected)
            if key == 'adsblol':
                previous[str(items.area['index'])] = sample['excluded']
                sample['excluded_by_area'] = previous
                sample['excluded'] = sorted({item for group in previous.values() for item in group})
        db.execute('INSERT INTO aircraft_samples VALUES(?,?,?)', (key, scope(region), encode(sample)))


def samples_for(db, region):
    rows = db.execute('SELECT source, payload FROM aircraft_samples WHERE area=?', (scope(region),))
    samples = {key: json.loads(data) for key, data in rows}
    if bool(samples.get('adsblol', {}).get('area')) != bool(region.get('rotate_comparisons')):
        samples.pop('adsblol', None)
    return samples


def save_comparison(db, region, sources, now):
    samples = samples_for(db, region)
    status = [dict(s, **check(db, s['id'])) for s in sources]
    stamp = paired_at(status, now, samples)
    with db:
        db.execute('DELETE FROM aircraft_comparison')
        if stamp is None or (region.get('rotate_comparisons') and not samples['adsblol'].get('area')):
            return
        rows = compare_aircraft(timeline(db, region, sources, now), status, now, samples)
        missing = {r['identity']: r['missing_feed'] for r in rows if r.get('missing_feed')}
        if region.get('rotate_comparisons'):
            flights = [r for r in rows if r.get('compared_at') == stamp and not r.get('ground')]
            stats = dict(samples['adsblol']['area'], compared=stamp,
                         shared=sum(len(r['feeds']) == 2 for r in flights),
                         only_fi=sum(r.get('missing_feed') == 'adsblol' for r in flights),
                         only_lol=sum(r.get('missing_feed') == 'adsbfi' for r in flights))
            missing = dict(stats=stats, missing=missing)
        db.execute('INSERT INTO aircraft_comparison VALUES(?,?,?)', (_comparison_scope(region), stamp, encode(missing)))


def combine(db, region, report, now):
    sources = [s for s in report['sources'] if s['category'] == 'aviation' and s['id'] in AIR_FEEDS]
    if not set(AIR_FEEDS).issubset(s['id'] for s in sources):
        return
    samples = samples_for(db, region)
    hidden = {r[0].partition('-')[2] for r in db.execute(
        "SELECT id FROM reviews WHERE status='hidden' AND (id LIKE 'adsbfi-%' OR id LIKE 'adsblol-%')")}
    rows = (r for r in report['events'] if r['category'] != 'aviation' or r['source'] not in AIR_FEEDS or (
        r['source'] in samples and r['id'].partition('-')[2] not in hidden))
    events = compare_aircraft(rows, sources, now, samples, check_missing=False)
    report['events'] = events
    error = next((s['error'] for s in sources if s.get('error')), None)
    area = next_area(region, samples) if region.get('rotate_comparisons') else None
    if area:
        due = max(check(db, key).get('due', 0) for key in AIR_FEEDS)
        report['air_check'] = dict(area, next=due or now, error=error)
    if error:
        return
    last = db.execute('SELECT compared, missing FROM aircraft_comparison WHERE area=?',
                      (_comparison_scope(region),)).fetchone()
    interval = max(s['interval'] for s in sources)
    if not last or not 0 <= now - last['compared'] <= interval + 60:
        return
    stamp = last['compared']
    missing = json.loads(last['missing'])
    if region.get('rotate_comparisons'):
        if not area:
            return
        report['air_check'].update(missing['stats'])
        area = missing['stats']
        missing = missing['missing']
    report['compared_at'] = stamp
    for row in events:
        if row['category'] != 'aviation' or row['source'] not in AIR_FEEDS:
            continue
        absent = missing.get(row['identity'])
        if absent and absent not in row['feeds'] and (not area or covers(area, row)):
            row.update(missing_feed=absent, comparison_feed=row['source'], compared_at=stamp)
