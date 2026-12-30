from pathlib import Path
import time

from . import flight_analysis, flight_archive
from .store import encode


def review(archive, world, args):
    if not isinstance(args, dict) or set(args) - {'op', 'q', 'start', 'end', 'region', 'kind'}:
        raise ValueError('Check the flight filters.')
    op, term = args['op'], args['q'].strip()
    start, end = int(args['start']), int(args['end'])
    region = args.get('region', '')
    if not term or not 0 <= start <= end <= flight_archive.MAX_TIME:
        raise ValueError('Select one aircraft and a UTC interval.')
    filters = dict(start=start, end=end, region=region)
    if op == 'identity':
        page = flight_archive.search(archive, term, limit=500, **filters)
        result = flight_analysis.identity_history(page, archive=archive)
        result['more'] = bool(page['next'])
    elif op == 'wind':
        from .flight_routes import compare
        analysis = compare(Path(archive) / 'flights.db', args['kind'], term, min(end, int(time.time())))
        result = flight_analysis.route_weather(analysis)
        result.update(status=analysis['status'], reason=analysis['reason'])
    elif op == 'package':
        case = flight_archive.case_export(archive, term, **filters)
        context = flight_analysis.package_context(world, case)
        return 'application/zip', flight_analysis.package(case, archive=archive, context=context)
    elif op == 'paired':
        result = flight_analysis.paired_tracks(flight_archive.case_export(archive, term, **filters))
    elif op == 'approaches':
        result = flight_analysis.approaches(flight_archive.case_export(archive, term, **filters))
    elif op in ('json', 'text'):
        case = flight_archive.case_export(archive, term, **filters)
        mime = 'application/json' if op == 'json' else 'text/plain; charset=utf-8'
        return mime, flight_analysis.records(case, op)
    else:
        raise ValueError('Select a flight analysis.')
    return 'application/json', encode(result).encode('ascii')
