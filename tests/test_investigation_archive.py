import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from netsim.investigation_archive import (CHECKPOINT_LIMIT, REPORT_LIMIT, CheckpointConflict,
                                          ReportArchive, invitation_digest)
from netsim.model import LabError


class ReportArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'report.sqlite3'
        self.tokens = {'soc': 'soc-training-token', 'networking': 'networking-training-token',
                       'owner': 'owner-training-token'}

    def test_retention_authorization_and_integrity(self):
        archive = ReportArchive(self.path)
        self.assertIsNone(archive.read('run-0', self.tokens['soc']))
        self.assertFalse(self.path.exists())
        for index in range(REPORT_LIMIT + 1):
            archive.record(f'run-{index}', 'Training', self.tokens, {'score': index})
        newest = f'run-{REPORT_LIMIT}'
        reopened = ReportArchive(self.path)
        self.assertIsNone(reopened.read('run-0', self.tokens['soc']))
        self.assertIsNone(reopened.read(newest, self.tokens['networking']))
        report = reopened.read(newest, self.tokens['soc'])
        self.assertEqual(report['archive']['report']['score'], REPORT_LIMIT)
        self.assertEqual(report, reopened.read(newest, self.tokens['owner']))
        for token in self.tokens.values():
            self.assertNotIn(token.encode(), self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("UPDATE reports SET data = ? WHERE run_id = ?", (b'{}', newest))
        with self.assertRaisesRegex(LabError, 'integrity check'):
            reopened.read(newest, self.tokens['soc'])

    def test_distinct_writers_keep_each_report(self):
        def record(index):
            ReportArchive(self.path).record(f'run-{index}', 'Training', self.tokens, {'score': index})

        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(record, range(8)))
        reopened = ReportArchive(self.path)
        for index in range(8):
            report = reopened.read(f'run-{index}', self.tokens['soc'])
            self.assertEqual(report['archive']['report']['score'], index)

    def test_checkpoint_revision_authorization_and_corruption(self):
        archive = ReportArchive(self.path)
        digests = {role: invitation_digest(token) for role, token in self.tokens.items()}
        archive.write_checkpoint('running', 1, digests, {'time': 60})
        restored = ReportArchive(self.path)
        self.assertIsNone(restored.read('running', self.tokens['soc']))
        self.assertIsNone(restored.read_checkpoint('running', 'another-token'))
        for role in self.tokens:
            self.assertEqual(restored.read_checkpoint('running', self.tokens[role]), (1, digests, {'time': 60}))
        for token in self.tokens.values():
            self.assertNotIn(token.encode(), self.path.read_bytes())
        restored.write_checkpoint('running', 2, digests, {'time': 75}, expected_revision=1)
        with self.assertRaises(CheckpointConflict):
            archive.write_checkpoint('running', 3, digests, {'time': 61}, expected_revision=1)
        with self.assertRaises(CheckpointConflict):
            archive.remove_checkpoint('running', 1)
        self.assertEqual(archive.checkpoint_revision('running'), 2)
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("UPDATE investigation_checkpoints SET data=? WHERE run_id=?", (b'corrupt', 'running'))
        self.assertIsNone(restored.read_checkpoint('running', 'another-token'))
        with self.assertRaisesRegex(LabError, 'integrity'):
            restored.read_checkpoint('running', self.tokens['owner'])

    def test_completed_report_and_checkpoint_removal_commit_together(self):
        archive = ReportArchive(self.path)
        digests = {role: invitation_digest(token) for role, token in self.tokens.items()}
        archive.record('older-report', 'Training', self.tokens, {'score': 100})
        archive.write_checkpoint('running', 7, digests, {'time': 80})
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("CREATE TRIGGER fail_report BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'test'); END")
        with self.assertRaisesRegex(LabError, 'could not retain'):
            archive.record_with_digests('running', 'Training', digests, {'score': 92}, checkpoint_revision=7)
        self.assertEqual(archive.read_checkpoint('running', self.tokens['owner'])[0], 7)
        self.assertIsNone(archive.read('running', self.tokens['soc']))
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("DROP TRIGGER fail_report")
        archive.record_with_digests('running', 'Training', digests, {'score': 92}, checkpoint_revision=7)
        self.assertIsNone(archive.read_checkpoint('running', self.tokens['owner']))
        self.assertEqual(archive.read('running', self.tokens['soc'])['archive']['report']['score'], 92)
        self.assertIsNone(archive.read('running', self.tokens['networking']))

    def test_full_checkpoint_store_preserves_existing_cases(self):
        archive = ReportArchive(self.path)
        digests = {role: invitation_digest(token) for role, token in self.tokens.items()}
        for index in range(CHECKPOINT_LIMIT):
            archive.write_checkpoint(f'case-{index}', 1, digests, {'clock': index})
        with self.assertRaisesRegex(LabError, 'before keeping another'):
            archive.write_checkpoint('another', 1, digests, {'clock': 0})
        self.assertEqual(archive.read_checkpoint('case-0', self.tokens['soc'])[2], {'clock': 0})
        self.assertIsNone(archive.read_checkpoint('another', self.tokens['soc']))
