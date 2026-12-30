from datetime import date
from pathlib import Path
import re

from .products import _read


COLUMNS = {
    'lights': 'date,mean_radiance_nW_cm2_sr,area_with_values_pct,at_top_value_pct',
    'ndvi': ('composite_start,days,ndvi,normal_mean,normal_min,normal_max,normal_sd,normal_years,'
             'anomaly,anomaly_pct,z_score,area_with_values_pct'),
    'burn': 'date,scenes,cloud_free_pct,new_burnt_km2,cumulative_burnt_km2',
}
CLEAR_LIGHTS = COLUMNS['lights'].replace('mean_radiance', 'mean_clear_radiance') + ',cloud_free_pct'
SEVERITY = 'severity,min_dNBR,km2'


def _number(value, low=-1e12, high=1e12):
    if not re.fullmatch(r'-?[0-9]{1,13}(?:[.][0-9]{1,12})?', value) or not low <= float(value) <= high:
        raise ValueError('Check the values in the trend file.')


def _sample(kind, values, first):
    if len(values) != len(COLUMNS[kind].split(',')) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', values[0]):
        raise ValueError('Check the columns and dates in the trend file.')
    stamp = date.fromisoformat(values[0])
    if kind == 'lights':
        _number(values[1], 0)
        _number(values[2], 0, 100)
        _number(values[3], 0, 100)
    elif kind == 'ndvi':
        if values[1] != '16' or not re.fullmatch(r'[0-9]{1,3}', values[7]):
            raise ValueError('Check the NDVI period and the number of years.')
        _number(values[2], -1, 1)
        for value in values[3:6]:
            if value:
                _number(value, -1, 1)
        if values[6]:
            _number(values[6], 0)
        if values[9] in ('Infinity', '-Infinity', 'NaN'):
            values[9] = ''
        for value in values[8:11]:
            if value:
                _number(value)
        _number(values[11], 0, 100)
    else:
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._: -]{0,2047}', values[1]):
            raise ValueError('Check the scene IDs in the burn file.')
        _number(values[2], 0, 100)
        if first and values[3:] != ['', '']:
            raise ValueError('Start the burn series with a reference scene.')
        if not first:
            _number(values[3], 0)
            _number(values[4], 0)
    return stamp


def _series(path, raw):
    lines = raw.decode('utf-8-sig').splitlines()
    kind = next((name for name, header in COLUMNS.items() if lines and lines[0] == header), None)
    screened = bool(lines and lines[0] == CLEAR_LIGHTS)
    if screened:
        kind = 'lights'
    if not kind:
        raise ValueError('Use a Cheyenne night lights, NDVI or burn CSV file.')
    severity = []
    if kind == 'burn':
        if lines[-6:-4] != ['', SEVERITY]:
            raise ValueError('Check the burn severity table.')
        severity = [line.split(',') for line in lines[-4:]]
        for row, name in zip(severity, ('LOW', 'MODERATE-LOW', 'MODERATE-HIGH', 'HIGH')):
            if len(row) != 3 or row[0] != name:
                raise ValueError('Check the burn severity classes.')
            _number(row[1], 0, 2)
            _number(row[2], 0)
        lines = lines[:-6]
    if not 2 <= len(lines) - 1 <= 512:
        raise ValueError('Use 2 to 512 dates per graph.')
    rows = []
    previous = None
    for line in lines[1:]:
        values = line.split(',')
        if screened:
            _number(values[-1], 0, 100)
        stamp = _sample(kind, values[:-1] if screened else values, not rows)
        if previous and stamp <= previous:
            raise ValueError('Use distinct dates in time order.')
        previous = stamp
        rows.append(values)
    match = re.fullmatch(r'cheyenne_(?:night_lights|ndvi)_([0-9]{2}[.][0-9]{2}[NS])_'
                         r'([0-9]{3}[.][0-9]{2}[WE])_[0-9_-]+[.]csv', path.name)
    center = ' '.join(match.groups()) if match else ''
    return dict(kind=kind, center=center, columns=lines[0], rows=rows, severity=severity)


def load_trends(directory, output):
    if directory is None:
        return []
    folder = Path(directory)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Select a local trend directory without a link.')
    folder, target = folder.resolve(), Path(output).resolve()
    if folder.is_relative_to(target) or target.is_relative_to(folder):
        raise ValueError('Keep the trend files and the output in separate directories.')
    paths = []
    for path in folder.glob('*.csv'):
        paths.append(path)
        if len(paths) > 12:
            raise ValueError('Use up to 12 trend files.')
    if not paths:
        raise ValueError('Select a directory with Cheyenne CSV files.')
    series = []
    total = 0
    for path in sorted(paths):
        try:
            raw = _read(path, 256 * 1024)
        except (ValueError, OSError) as error:
            raise ValueError('Use regular trend files of at most 256 KiB without links.') from error
        total += len(raw)
        if total > 1024 * 1024:
            raise ValueError('Use at most 1 MiB of trend files.')
        series.append(_series(path, raw))
    return series
