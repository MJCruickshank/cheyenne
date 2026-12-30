import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sitrep import flight_analysis, flight_archive, flight_routes


def main():
    parser = argparse.ArgumentParser(description='Compare recent tracks with earlier tracks for the same flight.')
    parser.add_argument('kind', choices=('flight', 'tail', 'hex'))
    parser.add_argument('value', help='Use a callsign, registration, or ICAO address.')
    parser.add_argument(
        '--archive',
        type=Path,
        default=flight_archive.directory(),
        help='Read flights.db and optional code pairs from airlines.json in this directory.',
    )
    parser.add_argument('--at', type=int, help='Use this Unix second as the end of the 72-hour period.')
    parser.add_argument('--weather', choices=('wind10', 'wind250'), help='Include cached surface or upper winds.')
    args = parser.parse_args()
    try:
        result = flight_routes.compare(args.archive / 'flights.db', args.kind, args.value, args.at)
        if args.weather:
            result['weather'] = flight_analysis.route_weather(result, field=args.weather)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
