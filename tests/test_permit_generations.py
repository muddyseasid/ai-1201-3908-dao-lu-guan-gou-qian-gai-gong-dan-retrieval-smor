from concurrent.futures import ThreadPoolExecutor
import sqlite3

from gridmark.model import Conflict, ContractError, Missing
from tests.fixture import Base, REGISTRY, SAMPLE


class TestCatalog(Base):
    def test_commit_and_restart(self):  # TRAP-41
        written = self.publish()
        self.assertEqual((written['epoch'], written['version']), (1, 1))
        another = self.restart()
        self.assertEqual(another.status()['digest'], written['digest'])
        self.assertEqual(another.catalog.read().rows['first']['title'], SAMPLE['title'])
        with sqlite3.connect(another.catalog.database.path) as handle:
            self.assertEqual(handle.execute('PRAGMA journal_mode').fetchone(), ('wal',))

    def test_adjacent_versions_compare_epoch(self):  # TRAP-26
        self.publish()
        with self.assertRaisesRegex(Conflict, 'STALE_EPOCH'):
            self.publish()
        self.assertEqual([x['epoch'] for x in self.desk.catalog.history()], [1])

    def test_concurrent_publish_single_winner(self):
        def write(ordinal):
            try:
                return self.desk.catalog.promote({'expected_epoch': 0, 'records': [SAMPLE | {'key':str(ordinal)}]})['epoch']
            except Conflict:
                return None
        with ThreadPoolExecutor(2) as work:
            attempts = list(work.map(write, (1,2)))
        self.assertCountEqual(attempts, [1,None])
        self.assertEqual(len(self.desk.catalog.read().rows), 1)

    def test_ambiguity_atomic(self):
        with self.assertRaisesRegex(ContractError, 'AMBIGUOUS_UPSERT'):
            self.desk.catalog.promote({'expected_epoch': 0, 'records': [SAMPLE, SAMPLE | {'title':'other'}]})
        self.assertEqual(self.desk.status()['version'], 0)

    def test_delta_removal_retains_tombstone(self):
        self.publish()
        removed = self.desk.catalog.promote({'expected_epoch': 1, 'remove': [{'key': 'first', 'revision': 2}]})
        self.assertEqual(removed['removed'], 1)
        with self.assertRaisesRegex(Conflict, 'STALE_RECORD'):
            self.desk.catalog.promote({'expected_epoch': 2, 'records': [SAMPLE]})
        self.assertEqual(self.desk.catalog.release_info(2)['tombstones'], 1)

    def test_rollback_does_not_resurrect_hold(self):
        self.publish()
        self.desk.catalog.promote({'expected_epoch': 1, 'records': [SAMPLE | {'revision': 2}]})
        self.hold(2)
        restored = self.desk.catalog.restore({'expected_epoch': 3, 'version': 1})
        snapshot = self.desk.catalog.read()
        self.assertEqual(restored['epoch'], 4)
        self.assertTrue(snapshot.holds['first']['blocked'])
        self.assertEqual(snapshot.rows['first']['revision'], 1)
        self.assertEqual(snapshot.version, restored['version'])

    def test_unknown_release_does_not_change_head(self):
        self.publish()
        with self.assertRaisesRegex(Missing, 'UNKNOWN_GENERATION'):
            self.desk.catalog.restore({'expected_epoch': 1, 'version': 99})
        self.assertEqual(self.restart().status()['epoch'], 1)

    def test_bad_row_is_reported_but_sibling_commits(self):
        outcome = self.desk.catalog.promote({'expected_epoch': 0, 'records': [SAMPLE, {'key': 'bad'}]})
        self.assertEqual(outcome['accepted'], 1)
        self.assertEqual(outcome['rejected'][0]['row'], 1)
        self.assertNotIn('bad', self.desk.catalog.read().rows)
