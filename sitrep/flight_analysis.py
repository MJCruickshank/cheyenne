from . import flight_archive
def reports(row):
    return [s for s in row.get('source_reports') or [row]
            if s.get('source') in flight_archive.FEEDS and s.get('identity') == row['identity']]


