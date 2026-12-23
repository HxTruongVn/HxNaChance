import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.pipeline_store import PipelineStore


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = PipelineStore(Path(folder.name) / "studio.db")
        self.steps = [{"workshop_id": "photo", "state": {"quality": 95}}]

    def test_missing_update(self):
        for steps in ([], self.steps):
            with self.assertRaises(ValueError):
                self.store.save("missing", steps, 77)
        with self.store._connect() as con:
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_cascade(self):
        key = self.store.save("first", self.steps)
        with self.store._connect() as con:
            con.execute("DELETE FROM pipelines WHERE id=?", (key,))
            self.assertEqual(con.execute("SELECT * FROM pipeline_steps").fetchall(), [])

    def test_rollback(self):
        key = self.store.save("before", self.steps)
        before = self.store.get(key)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save("after", [{"workshop_id": None}], key)
        self.assertEqual(self.store.get(key), before)
