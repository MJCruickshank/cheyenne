import argparse
import os
import sys
from contextlib import closing
from pathlib import Path

from common import STATE
from sitrep.collector import adapters, collect
from sitrep.publish import check_output, export
from sitrep.regions import load_region
from sitrep.store import connect, review


def main():
    parser = argparse.ArgumentParser(description='Make a static Cheyenne site.')
    parser.add_argument('--region', required=True, help='Use a region name or a JSON file.')
    parser.add_argument('--boundary', help='Use a GeoJSON boundary for the region.')
    parser.add_argument('--output', type=Path, help='Use a separate directory for each region.')
    parser.add_argument('--history', action='store_true', help='Publish search coverage and up to 72 hours of map history.')
    parser.add_argument('--flight-archive', action='store_true',
                        help='Save aircraft reports in the private state directory.')
    parser.add_argument('--flight-groups', type=Path, help='Publish unverified aircraft groups from a JSON file.')
    parser.add_argument('--flight-confirmations', type=Path, help='Publish reviewed aircraft links from a JSON file.')
    parser.add_argument('--detections', type=Path, help='Show a local ship detection GeoJSON file.')
    parser.add_argument('--trends', type=Path, help='Add Cheyenne CSV graphs from a local directory.')
    parser.add_argument('--products', type=Path, help='Add prepared images from a local directory.')
    parser.add_argument('--land', type=Path, help='Use a prepared map file for the region.')
    parser.add_argument('--world', action='store_true', help='Link the reader to a world index one level up.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--collect', action='store_true', help='Check all sources that are due.')
    mode.add_argument('--aircraft-only', action='store_true', help='Check only the aircraft source.')
    mode.add_argument('--traffic-only', action='store_true', help='Check only aircraft and ship sources.')
    mode.add_argument('--airspace-only', action='store_true', help='Check only the configured FAA sources.')
    mode.add_argument('--offline', action='store_true', help='Use saved data without checking any source.')
    parser.add_argument('--review', nargs=2, metavar=('ID', 'STATUS'),
                        help='Set the status to verified, corrected, reported, or hidden.')
    parser.add_argument('--title', help='Set the text for a correction.')
    parser.add_argument('--list', action='store_true', help='Show the last 50 event identifiers.')
    args = parser.parse_args()
    for option in ('history', 'detections', 'trends', 'products', 'flight-archive', 'flight-groups', 'flight-confirmations'):
        if getattr(args, option.replace('-', '_')) and not args.output:
            parser.error(f'Use --{option} with --output.')
    if not (args.output or args.review or args.collect or args.aircraft_only or args.traffic_only or args.airspace_only or args.list):
        parser.error('Select an output directory or an operation.')
    epoch = None
    if args.offline and args.output and 'SOURCE_DATE_EPOCH' in os.environ:
        if args.flight_archive or args.history:
            parser.error('Use the current time to update history and the flight archive.')
        if args.output.exists() and any(args.output.iterdir()):
            parser.error('Use an empty output directory for a fixed build time.')
        epoch = int(os.environ['SOURCE_DATE_EPOCH'])
        if not 0 <= epoch < 253402300800:
            parser.error('Set SOURCE_DATE_EPOCH to a Unix time from 1970 through 9999.')
    region = load_region(args.region, args.boundary)
    pairs = adapters(region)
    sources = [s for s, _ in pairs]
    archive = Path(STATE) / 'data' / 'sitrep' / (region['id'] + '.db')
    if args.output and args.output.resolve() in archive.resolve().parents:
        parser.error('Keep the database outside the output directory.')
    if args.output:
        check_output(args.output)
    with closing(connect(archive)) as db:
        if args.airspace_only:
            if not region.get('airspace'):
                parser.error('Enable airspace in the region profile.')
            from sitrep.airspace import refresh_airspace
            refresh_airspace(region)
        elif args.aircraft_only or args.traffic_only:
            layers = ('aviation',) if args.aircraft_only else ('aviation', 'maritime')
            selected = [(s, worker) for s, worker in pairs if s['category'] in layers]
            if not selected:
                parser.error('Enable a selected layer in the region file.')
            collect(db, region, selected)
        elif args.collect or (args.output and not args.offline):
            collect(db, region, pairs)
            if region.get('airspace'):
                from sitrep.airspace import refresh_airspace
                refresh_airspace(region)
            if region.get('orbits'):
                from sitrep.orbit_feed import refresh_orbits
                refresh_orbits()
            if region.get('satellite'):
                from tools.prepare_imagery import refresh_imagery
                refresh_imagery(region)
        if args.review:
            review(db, *args.review, title=args.title)
        if args.list:
            for row in db.execute('SELECT id,record FROM events ORDER BY observed DESC LIMIT 50'):
                print(row['id'], row['record'])
        if args.output:
            count = export(db, region, sources, args.output, now=epoch, world=args.world,
                           land=args.land, products_dir=args.products, trends_dir=args.trends,
                           detections=args.detections, flight_groups=args.flight_groups,
                           flight_confirmations=args.flight_confirmations,
                           save_flights=args.flight_archive, backfill=args.offline, history=args.history)
            print('%s: %d records in %s' % (region['name'], count, args.output))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit('Check the site configuration. %s' % exc)
