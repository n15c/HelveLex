"""Kompakte Fassung: gleicher Inhalt, gleiche Treffer."""

import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helvelex import compact as c
from helvelex.build import SCHEMA


def source(path: Path) -> None:
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO meta VALUES ('schema', '3'), ('pkg_id', 'xx')")
        db.execute("INSERT INTO laws (id, sr, title, sort) VALUES (1, '1', 'Gesetz', 1)")
        rows = [("<p>Für Zelte gilt dies.</p>", '["Fassung"]', 0, "Für Zelte gilt dies."), ("<p>…</p>", None, 1, None), (None, None, 0, "Brücke")]
        db.executemany("INSERT INTO articles (law_id, ord, num, label, html, notes, repealed, text) VALUES (1, 1, '1', 'Art. 1', ?, ?, ?, ?)", rows)
        db.execute("INSERT INTO articles_fts(rowid, heading, text) SELECT id, heading, text FROM articles WHERE repealed = 0")
        db.commit()


class CompactTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.full, self.small = Path(t.name) / "a.sqlite", Path(t.name) / "b.sqlite"
        source(self.full)

    def test_same_content(self):
        c.compact(self.full, self.small)
        with contextlib.closing(sqlite3.connect(self.small)) as db, contextlib.closing(sqlite3.connect(self.full)) as old:
            d = db.execute("SELECT data FROM dictionary").fetchone()[0]
            self.assertEqual([tuple(c.unpack(b, d)) for (b,) in db.execute("SELECT body FROM articles ORDER BY id")],
                             old.execute("SELECT html, notes, text FROM articles ORDER BY id").fetchall())
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()[0], "4")
            for word, hits in (("zelte", [(1,)]), ("brucke", [(3,)]), ("fehlt", [])):
                self.assertEqual(db.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?", (word,)).fetchall(), hits)

    def test_changed_text_is_rejected(self):
        with mock.patch.object(c, "unpack", lambda b, d: ["anders", None, None]), self.assertRaises(ValueError):
            c.compact(self.full, self.small)
        self.assertFalse(self.small.exists())


if __name__ == "__main__":
    unittest.main()
