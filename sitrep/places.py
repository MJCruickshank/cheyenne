import json
from collections import defaultdict

from gazetteer import norm
from .regions import contains


def mark_references(data, map_data, aliases):
    region = data['region']
    names = defaultdict(list)
    for feature in json.loads(map_data)['features']:
        place = feature['properties']
        geometry = feature['geometry']
        if geometry['type'] != 'Point' or place['country'] != region['country']:
            continue
        if not contains(region['boundary'], geometry['coordinates']):
            continue
        name = place['name']
        for alias in [name] + aliases.get(name, []):
            key = norm(alias)
            if len(key) >= 5:
                names[key].append((name, geometry))
    for row in data['events']:
        if row['category'] != 'news' or row['precision'] != 'unlocated':
            continue
        headline = ' ' + norm(row['title']) + ' '
        matches = {items[0][0]: items[0][1] for key, items in names.items()
                   if len(items) == 1 and ' ' + key + ' ' in headline}
        if len(matches) == 1:
            name, geometry = next(iter(matches.items()))
            row.update(location=name, geometry=geometry, precision='mention')
