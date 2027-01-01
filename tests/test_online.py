"""Nur online abrufbare Erlasse: Titel in der kompakten Fassung, Text einzeln aus dem Release."""

import contextlib
import hashlib
import json
import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path

from helvelex.build import SCHEMA
from helvelex.compact import compact
from helvelex.online import write_online


class OnlineTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.full = self.dir / "a-de.sqlite"
        with contextlib.closing(sqlite3.connect(self.full)) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO meta VALUES ('schema', '3')")
            for i, sr in enumerate(("142.0", "412.10", "420.1"), 1):
                db.execute("INSERT INTO laws (id, sr, title, sort) VALUES (?, ?, ?, ?)", (i, sr, f"Gesetz {sr}", i))
                db.execute("INSERT INTO toc VALUES (?, 0, NULL, 0, '1.', 'Zweck', NULL)", (i,))
                db.execute("INSERT INTO articles (law_id, ord, eid, num, label, html, text) VALUES (?, 1, 'art_1', '1', 'Art. 1', ?, ?)",
                           (i, f"<p>Für {sr}</p>", f"Lehre Nummer{i}"))
            db.execute("INSERT INTO articles_fts(rowid, heading, text) SELECT id, heading, text FROM articles")
            db.commit()

    def test_titles_stay_and_texts_go(self):
        small = self.dir / "b.sqlite"
        compact(self.full, small, ("41", "42"))
        with contextlib.closing(sqlite3.connect(small)) as db:
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'online'").fetchone()[0], "41,42")
            self.assertEqual([r[0] for r in db.execute("SELECT sr FROM laws ORDER BY sort")], ["142.0", "412.10", "420.1"])
            self.assertEqual(db.execute("SELECT DISTINCT law_id FROM articles").fetchall(), [(1,)])
            self.assertEqual(db.execute("SELECT DISTINCT law_id FROM toc").fetchall(), [(1,)])
            self.assertEqual(db.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'lehre'").fetchall(), [(1,)])

    def test_each_text_can_be_read_alone(self):
        index, data = write_online(self.full, "a-de", self.dir, ("41", "42"))
        entries, raw = json.loads(index.read_text()), data.read_bytes()
        self.assertEqual(list(entries), ["412.10", "420.1"])
        start, length, sha = entries["420.1"]
        part = raw[start:start + length]
        self.assertEqual(hashlib.sha256(part).hexdigest(), sha)
        law = json.loads(zlib.decompress(part, -15))
        self.assertEqual(law["law"], {"sr": "420.1", "title": "Gesetz 420.1"})
        self.assertEqual(law["toc"], [{"idx": 0, "level": 0, "num": "1.", "heading": "Zweck"}])
        self.assertEqual(law["articles"][0]["html"], "<p>Für 420.1</p>")
        self.assertEqual(len(raw), start + length)


if __name__ == "__main__":
    unittest.main()
