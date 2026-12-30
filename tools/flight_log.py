import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sitrep import flight_analysis, flight_archive


def main():
    parser = argparse.ArgumentParser(description='Read saved flight reports without contacting the sources.')
    parser.add_argument('term', nargs='?', default='', help='Find a registration, ICAO address, or callsign.')
    parser.add_argument('--archive', type=Path, default=flight_archive.directory())
    parser.add_argument('--region', default='', help='Use one region ID.')
    parser.add_argument('--anomalies', action='store_true', help='Show only reports with flags.')
    parser.add_argument('--start', type=int, help='First Unix second in UTC.')
    parser.add_argument('--end', type=int, help='Last Unix second in UTC.')
    parser.add_argument('--limit', type=int, help='Show 1 to 1000 reports.')
    parser.add_argument('--before', help='Use the next cursor from the previous page.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--identities', action='store_true', help='List dated identifiers by aircraft and source.')
    mode.add_argument('--case', action='store_true', help='Print the records and their SHA-256 digest as JSON.')
    mode.add_argument('--approaches', action='store_true', help='Find possible go-arounds in the selected reports.')
    mode.add_argument('--pairs', action='store_true', help='Compare reports from two sources by time.')
    mode.add_argument('--records', choices=('json', 'text'), help='Write aircraft records as text or JSON.')
    mode.add_argument('--package', action='store_true', help='Write a case ZIP file to standard output.')
    mode.add_argument('--verify', type=Path, help='Check a saved ZIP file offline.')
    parser.add_argument('--world', type=Path, help='Include saved regional coverage and notices in the package.')
    args = parser.parse_args()
    try:
        if args.world and not args.package:
            parser.error('Use --world with --package.')
        if args.verify:
            from sitrep.products import _read
            from sitrep.flight_package import LIMIT
            page = flight_analysis.verify_package(_read(args.verify, LIMIT + 65536))
        elif args.case or args.package or args.pairs or args.approaches or args.records:
            if args.anomalies or args.limit is not None or args.before is not None:
                parser.error('Omit --anomalies, --limit, and --before for a case.')
            page = flight_archive.case_export(args.archive, args.term, start=args.start, end=args.end,
                                              region=args.region)
            if args.records:
                sys.stdout.buffer.write(flight_analysis.records(page, args.records))
                return
            if args.approaches:
                page = flight_analysis.approaches(page)
            if args.pairs:
                page = flight_analysis.paired_tracks(page)
            if args.package:
                context = flight_analysis.package_context(args.world, page) if args.world else None
                sys.stdout.buffer.write(flight_analysis.package(page, archive=args.archive, context=context))
                return
        else:
            page = flight_archive.search(args.archive, args.term, start=args.start or 0,
                                         end=args.end,
                                         region=args.region, anomalies=args.anomalies,
                                         limit=200 if args.limit is None else args.limit, before=args.before)
            if args.identities:
                page = flight_analysis.identity_history(page, archive=args.archive)
        print(json.dumps(page, ensure_ascii=True, allow_nan=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
