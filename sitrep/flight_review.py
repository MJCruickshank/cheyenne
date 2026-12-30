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
    else:
        raise ValueError('Select a flight analysis.')
    return 'application/json', encode(result).encode('ascii')
