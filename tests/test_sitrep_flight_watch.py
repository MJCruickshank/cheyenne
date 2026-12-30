from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sitrep.flight_watch import WatchStore


class Watchlist(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.store = WatchStore.for_archive(self.root)

    def add(self, kind, value):
        return self.store.change(dict(action='add', kind=kind, value=value), 100)

    def test_watch_ids_and_aliases_survive_a_restart(self):
        (self.root / 'airlines.json').write_text('{"KL": "KLM"}', encoding='ascii')
        wid = self.add('flight', 'klm0733')
        self.assertEqual(wid, self.add('flight', 'KL733'))
        self.assertNotEqual(wid, self.add('tail', 'KL-733'))
        self.assertEqual(self.add('hex', 'icao 12345a'), self.add('hex', '12345A'))
        store = WatchStore.for_archive(self.root)
        self.assertEqual(len(store.read('list')['watches']), 3)
        watch = store.read('detail', wid)['watch']
        self.assertEqual(watch['value'], 'KL733')
        self.assertIn('KLM0733', watch['aliases'])
        self.assertTrue(watch['active'])
        store.change(dict(action='pause', id=wid), 110)
        self.assertFalse(self.store.read('detail', wid)['watch']['active'])
        self.store.change(dict(action='resume', id=wid), 120)
        self.assertTrue(store.read('detail', wid)['watch']['active'])
        self.assertEqual(store.read('detail', wid)['watch']['updated'], 120)

    def test_input_limits(self):
        for kind, bad in [
            ('flight', ''),
            ('hex', 'abcdefg'),
            ('other', '123'),
            ('tail', 'UNKNOWN'),
            ('flight', 'ABC*'),
            ('flight', 'AB\n'),
            ('tail', 'A\u212abc'),
        ]:
            with self.assertRaises(ValueError):
                self.add(kind, bad)
        with patch('sitrep.flight_watch.MAX_WATCHES', 1):
            wid = self.add('tail', 'A-123')
            self.assertEqual(wid, self.add('tail', 'a123'))
            with self.assertRaises(ValueError):
                self.add('hex', '012345')
        for change in (
            None,
            {},
            {'action': 'pause', 'id': True},
            {'action': 'resume', 'id': 99},
            {'action': 'add', 'kind': 'flight', 'value': 'AB1', 'active': False},
        ):
            with self.assertRaises(ValueError):
                self.store.change(change)

    def test_linked_files_are_rejected(self):
        original = self.root / 'original'
        original.write_bytes(b'keep')
        try:
            self.store.path.with_name('preserved.db-wal').symlink_to(original)
        except OSError:
            self.skipTest('The system does not allow links.')
        with self.assertRaises(ValueError):
            self.store.read('list')
        self.assertEqual(original.read_bytes(), b'keep')
