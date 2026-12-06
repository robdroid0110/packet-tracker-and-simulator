"""Transactional local storage for private investigations and their reports."""

import json
import os
import sqlite3
import zlib
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

from .model import LabError


REPORT_LIMIT = 12
MAX_REPORT_BYTES = 1_500_000
FORMAT = "packet-tracker.investigation-report"
CHECKPOINT_LIMIT = 4
MAX_CHECKPOINT_BYTES = 6_000_000
INVITATION_ROLES = ("soc", "networking", "owner")


class CheckpointConflict(LabError):
    """The stored investigation moved past the revision being changed."""


def report_path(state_file):
    path = Path(state_file)
    return path.with_name(path.name + ".investigations.sqlite3")


def invitation_digest(token):
    return sha256(token.encode("utf-8")).digest()


def invitation_role(digests, token):
    if not isinstance(token, str) or not 1 <= len(token) <= 128:
        return None
    claim = invitation_digest(token)
    return next((role for role, stored in digests.items() if compare_digest(claim, stored)), None)


def _table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


class ReportArchive:
    def __init__(self, path):
        self.path = Path(path)

    def record(self, run_id, title, invitations, assessment):
        self.record_with_digests(run_id, title, {role: invitation_digest(token) for role, token in invitations.items()},
                                 assessment)

    @contextmanager
    def _write(self, error):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(descriptor)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                yield db
        except (OSError, sqlite3.Error) as exc:
            raise LabError(error) from exc

    @contextmanager
    def _read(self, error):
        try:
            uri = self.path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
                yield db
        except (OSError, sqlite3.Error) as exc:
            raise LabError(error) from exc

    def record_with_digests(self, run_id, title, digests, assessment, *, checkpoint_revision=None):
        report = {"format": FORMAT, "version": 1, "run_id": run_id, "title": title,
                  "completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "report": assessment}
        data = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if len(data) > MAX_REPORT_BYTES:
            raise LabError("the completed investigation report exceeds the archive limit")
        with self._write("could not retain the completed investigation report") as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS reports (
                    sequence INTEGER PRIMARY KEY,
                    run_id TEXT NOT NULL UNIQUE,
                    soc BLOB NOT NULL,
                    owner BLOB NOT NULL,
                    data BLOB NOT NULL,
                    digest TEXT NOT NULL
                )
            """)
            if checkpoint_revision is not None:
                self._delete(db, run_id, checkpoint_revision)
            db.execute("INSERT INTO reports (run_id, soc, owner, data, digest) VALUES (?, ?, ?, ?, ?)",
                       (run_id, digests["soc"], digests["owner"], data, sha256(data).hexdigest()))
            db.execute("""
                DELETE FROM reports WHERE sequence <= (
                    SELECT sequence FROM reports ORDER BY sequence DESC LIMIT 1 OFFSET ?
                )
            """, (REPORT_LIMIT,))

    def read(self, run_id, token):
        if (not isinstance(run_id, str) or not 1 <= len(run_id) <= 64
                or not isinstance(token, str) or not 1 <= len(token) <= 128 or not self.path.is_file()):
            return None
        with self._read("could not read retained investigation reports") as db:
            if not _table_exists(db, "reports"):
                return None
            row = db.execute("SELECT soc, owner, data, digest FROM reports WHERE run_id = ?", (run_id,)).fetchone()
        if row is None or invitation_role({"soc": row[0], "owner": row[1]}, token) is None:
            return None
        data, digest = row[2:]
        if len(data) > MAX_REPORT_BYTES or not compare_digest(sha256(data).hexdigest(), digest):
            raise LabError("the retained investigation report failed its integrity check")
        return {"ok": True, "sha256": digest, "archive": json.loads(data)}

    def write_checkpoint(self, run_id, revision, digests, snapshot, *, expected_revision=None):
        data = json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode()
        if len(data) > MAX_CHECKPOINT_BYTES:
            raise LabError("the investigation checkpoint exceeds the storage limit")
        compressed = zlib.compress(data, level=1)
        checksum = sha256(data).hexdigest()
        with self._write("could not save the investigation checkpoint") as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS investigation_checkpoints (
                    run_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    soc BLOB NOT NULL,
                    networking BLOB NOT NULL,
                    owner BLOB NOT NULL,
                    data BLOB NOT NULL,
                    digest TEXT NOT NULL
                )
            """)
            if expected_revision is None:
                db.execute("BEGIN IMMEDIATE")
                count = db.execute("SELECT count(*) FROM investigation_checkpoints").fetchone()[0]
                if count >= CHECKPOINT_LIMIT:
                    raise LabError("close a saved investigation before keeping another")
                result = db.execute("""
                    INSERT INTO investigation_checkpoints (run_id, revision, soc, networking, owner, data, digest)
                    VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(run_id) DO NOTHING
                """, (run_id, revision, *(digests[role] for role in INVITATION_ROLES), compressed, checksum))
            else:
                result = db.execute("""
                    UPDATE investigation_checkpoints SET revision=?, data=?, digest=? WHERE run_id=? AND revision=?
                """, (revision, compressed, checksum, run_id, expected_revision))
            if result.rowcount != 1:
                raise CheckpointConflict("saved investigation changed; refresh the workstation")

    def checkpoint_revision(self, run_id):
        if not self.path.is_file():
            return None
        with self._read("could not read the investigation checkpoint") as db:
            if not _table_exists(db, "investigation_checkpoints"):
                return None
            row = db.execute("SELECT revision FROM investigation_checkpoints WHERE run_id=?", (run_id,)).fetchone()
        return row[0] if row else None

    def read_checkpoint(self, run_id, token):
        if not self.path.is_file():
            return None
        with self._read("could not read the investigation checkpoint") as db:
            db.execute("BEGIN")
            if not _table_exists(db, "investigation_checkpoints"):
                return None
            row = db.execute("""
                SELECT revision, soc, networking, owner, length(data), digest
                FROM investigation_checkpoints WHERE run_id=?
            """, (run_id,)).fetchone()
            if row is None:
                return None
            revision, *invitations, size, checksum = row
            digests = dict(zip(INVITATION_ROLES, invitations))
            if invitation_role(digests, token) is None:
                return None
            if size > MAX_CHECKPOINT_BYTES + 65_536:
                raise LabError("the investigation checkpoint exceeds the storage limit")
            (compressed,) = db.execute("SELECT data FROM investigation_checkpoints WHERE run_id=?", (run_id,)).fetchone()
        inflater = zlib.decompressobj()
        try:
            data = inflater.decompress(compressed, MAX_CHECKPOINT_BYTES + 1)
        except zlib.error as error:
            raise LabError("the saved investigation failed its integrity check") from error
        if (len(data) > MAX_CHECKPOINT_BYTES or not inflater.eof or inflater.unused_data
                or not compare_digest(sha256(data).hexdigest(), checksum)):
            raise LabError("the saved investigation failed its integrity check")
        return revision, digests, json.loads(data)

    @staticmethod
    def _delete(db, run_id, revision):
        deleted = db.execute("DELETE FROM investigation_checkpoints WHERE run_id=? AND revision=?", (run_id, revision))
        if deleted.rowcount != 1:
            raise CheckpointConflict("saved investigation changed; refresh the workstation")

    def remove_checkpoint(self, run_id, revision):
        with self._write("could not close the saved investigation") as db:
            self._delete(db, run_id, revision)
