import json
import tempfile
import unittest
from unittest.mock import patch

from sitrep import airspace as air

PROFILE = dict(id='sample', country='XX', airspace=True)
START = 1704070800
END = START + 3600
URL = air.FAA + '/notice.pdf'
TITLE = 'KICZ NOTAM A0001/24 - Prohibition Against Certain Flights in the Example Flight Information Region (XXXX)'
HTML = ('<h2 id="restrictXX">Example</h2><a href="' + URL + '">' + TITLE + '</a>'
        'Last updated: Monday, January 1, 2024').encode()
TEXT = ('KICZ A0001/24 PROHIBITION AGAINST CERTAIN FLIGHTS IN THE EXAMPLE FLIGHT INFORMATION REGION (XXXX) '
        'OPERATORS ARE PROHIBITED FROM OPERATING AT ALL ALTITUDES IN THE EXAMPLE '
        'FLIGHT INFORMATION REGION (XXXX) DUE TO AN EMERGENCY. '
        'SFC - UNL: 01 JAN 0100 UTC 2024 UNTIL 01 JAN 0200 UTC 2024.')


class TestFIR(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        original = patch.object(air.common, 'CACHE', cache.name)
        original.start()
        self.addCleanup(original.stop)
        self.file = air.cache_dir(PROFILE) / 'XXXX.geojson'
        self.file.parent.mkdir(parents=True)
        self.feature = dict(type='Feature', properties=dict(code='XXXX', name='Example',
                            attribution='Source', url='https://example.org/region'),
                            geometry=dict(type='Polygon', coordinates=[[[0, 0], [1, 1], [0, 1], [0, 0]]]))
        self.file.write_text(json.dumps(self.feature))

    def test_scope_and_expiry(self):
        with patch.object(air, 'pdf_text', return_value=TEXT):
            air.refresh_airspace(PROFILE, END-500, {air.FAA: HTML, URL: b'notice'}.__getitem__)
        data = air.read_airspace(PROFILE, END-1)
        self.assertEqual(data['sources'][0]['interval'], 3600)
        self.assertEqual(data['firs'][0]['code'], 'XXXX')
        self.assertEqual(data['notices'][0]['status'], 'active')
        self.assertEqual(data['notices'][0]['whole_fir'], 'XXXX')
        self.assertEqual(air.read_airspace(PROFILE, END)['notices'][0]['status'], 'expired')
        self.assertEqual(air.read_airspace(PROFILE, END+7600)['notices'][0]['status'], 'unknown')
        self.file.unlink()
        self.assertEqual(air.read_airspace(PROFILE, END)['firs'], [])

    def test_partial_or_mismatched_fir(self):
        for text in ('', TEXT.replace('ALL ALTITUDES', 'LOW ALTITUDES'), TEXT.replace('XXXX', 'YYYY'),
                     TEXT.replace('A0001', 'A0011'), TEXT.replace('UNL', 'FL250'), TEXT + ' KICZ A0002/24',
                     TEXT.replace('XXXX', 'YYYY', 1)):
            with patch.object(air, 'pdf_text', return_value=text):
                record = air.security(PROFILE, {air.FAA: HTML, URL: b'notice'}.__getitem__)[0]
            self.assertNotIn('whole_fir', record)

    def test_ambiguous_index(self):
        for title in (TITLE.replace('XXXX', 'YYYY'), TITLE.replace('Prohibition', 'Advisory'),
                      TITLE + ' KICZ A0002/24', TITLE + ' and Flight Information Region (YYYY)'):
            page = HTML.replace(TITLE.encode(), title.encode())
            with patch.object(air, 'pdf_text', return_value=TEXT):
                record = air.security(PROFILE, {air.FAA: page, URL: b'notice'}.__getitem__)[0]
            self.assertNotIn('whole_fir', record)

    def test_bad_geometry(self):
        for ring in ([[0, 0], [0, 1], [1, 1], [1, 0]], [[0, 0], [0, 1], [200, 0], [0, 0]],
                     [[False, 0]]*4, [[None, 1]]*5, [[0, 0]]*4, [[0, 0], [1, 1], [2, 2], [0, 0]],
                     [[-179, 0], [179, 1], [179, 0], [-179, 0]]):
            self.feature['geometry']['coordinates'] = [ring]
            self.file.write_text(json.dumps(self.feature))
            self.assertIsNone(air.fir_boundary(self.file))

    def test_multiple_polygons(self):
        shape = self.feature['geometry']
        shape.update(type='MultiPolygon', coordinates=[shape['coordinates']])
        self.file.write_text(json.dumps(self.feature))
        self.assertEqual(air.fir_boundary(self.file)['geometry'], shape)

    def test_file_limits(self):
        self.file.write_bytes(b' ' * 256001 + json.dumps(self.feature).encode())
        self.assertIsNone(air.fir_boundary(self.file))
        original = self.file.rename(self.file.with_suffix('.orig'))
        self.file.symlink_to(original)
        self.assertIsNone(air.fir_boundary(self.file))

    def test_bad_metadata(self):
        for key, value in (('code', 'YYYY'), ('url', 'file:///tmp/other'), ('attribution', '')):
            old = self.feature['properties'][key]
            self.feature['properties'][key] = value
            self.file.write_text(json.dumps(self.feature))
            self.assertIsNone(air.fir_boundary(self.file))
            self.feature['properties'][key] = old
