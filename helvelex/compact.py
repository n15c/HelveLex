"""Kompakte Fassung einer fertigen Datenbank: gleicher Inhalt und gleiche Suche, rund ein Drittel so gross.

`articles` hat statt `html`, `notes` und `text` die Spalte `body`: rohes Deflate (RFC 1951) von html, notes und text in UTF-8,
getrennt durch ein Nullbyte. Das Wörterbuch dazu (preset dictionary) steht in `dictionary`. Ein leeres Feld steht für NULL.
Ist `body` selbst NULL, liegt der Text dieses Artikels nicht bei. `articles_fts` liefert nur Treffer, keinen Text (contentless).
Steht in `meta` der Schlüssel `online` («41,42»), sind Erlasse mit diesen Anfängen der Nummer nur in `laws` enthalten, siehe online.py.
"""

import contextlib
import sqlite3
import zlib
from pathlib import Path

from .build import SCHEMA
from .online import online_laws

COMPACT_SCHEMA_VERSION = 4  # eigene Nummer: 3 ist das gewöhnliche Format, dessen nächste wäre 5
WINDOW = 32_768  # mehr nutzt Deflate nicht

_BODY = "  html TEXT,\n  notes TEXT,\n  repealed INTEGER NOT NULL DEFAULT 0,\n  text TEXT\n"
_CONTENT = "  content='articles', content_rowid='id',\n"
assert _BODY in SCHEMA and _CONTENT in SCHEMA
COMPACT_SCHEMA = (SCHEMA.replace(_BODY, "  repealed INTEGER NOT NULL DEFAULT 0,\n  body BLOB\n").replace(_CONTENT, "  content='',\n")
                  + "CREATE TABLE dictionary (id INTEGER PRIMARY KEY, data BLOB NOT NULL);\n")
_COLUMNS = "id, law_id, ord, eid, num, label, heading, marginal, toc, repealed"


def pack(fields: tuple[str | None, ...], dictionary: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zdict=dictionary)
    return c.compress("\0".join(f or "" for f in fields).encode()) + c.flush()


def unpack(body: bytes, dictionary: bytes) -> list[str | None]:
    """html, notes und text eines Artikels."""
    return [f or None for f in zlib.decompressobj(-15, zdict=dictionary).decompress(body).decode().split("\0")]


def _dictionary(db: sqlite3.Connection) -> bytes:
    """Anfänge von gleichmässig verteilten Artikeln: enthalten die üblichen Auszeichnungen und Wörter."""
    n = db.execute("SELECT count(*) FROM articles").fetchone()[0]
    step = max(1, n // 200)
    sample = b"".join((h or "").encode()[:400] for (h,) in db.execute("SELECT html FROM articles WHERE id % ? = 0 ORDER BY id", (step,)))
    return sample[-WINDOW:] or b" "


def compact(source: Path, target: Path, online: tuple[str, ...] = ()) -> None:
    """Schreibt die kompakte Fassung von `source` nach `target` und prüft, dass kein Text verändert wurde.

    `online` sind Anfänge von Nummern: Solche Erlasse bleiben ohne Gliederung, Artikel und Volltext.
    """
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with contextlib.closing(sqlite3.connect(tmp)) as db:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;")
        db.executescript(COMPACT_SCHEMA)
        db.execute("ATTACH ? AS src", (str(source),))
        db.execute("CREATE TEMP TABLE away (law_id INTEGER PRIMARY KEY)")
        for table in ("meta", "laws", "categories"):
            db.execute(f"INSERT INTO {table} SELECT * FROM src.{table}")
        db.executemany("INSERT INTO away VALUES (?)", [(i,) for i in online_laws(db, online)])
        if online:
            db.execute("INSERT INTO meta VALUES ('online', ?)", (",".join(online),))
        db.execute("INSERT INTO toc SELECT * FROM src.toc WHERE law_id NOT IN away")
        db.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(COMPACT_SCHEMA_VERSION),))
        with contextlib.closing(sqlite3.connect(source)) as src:
            d = _dictionary(src)
            away = {i for (i,) in db.execute("SELECT law_id FROM away")}
            db.execute("INSERT INTO dictionary VALUES (1, ?)", (d,))
            db.executemany(
                f"INSERT INTO articles ({_COLUMNS}, body) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ((*r[:-3], pack(r[-3:], d)) for r in src.execute(f"SELECT {_COLUMNS}, html, notes, text FROM articles ORDER BY id") if r[1] not in away))
        db.execute("INSERT INTO articles_fts(rowid, heading, text) SELECT id, heading, text FROM src.articles WHERE repealed = 0 AND law_id NOT IN away ORDER BY id")
        db.execute("INSERT INTO articles_fts(articles_fts) VALUES('optimize')")
        db.commit()
        n = 0
        for body, *fields in db.execute("SELECT a.body, s.html, s.notes, s.text FROM articles a JOIN src.articles s USING (id)"):
            if unpack(body, d) != [f or None for f in fields]:
                raise ValueError(f"{source.name}: Text beim Komprimieren verändert")
            n += 1
        if n != db.execute("SELECT count(*) FROM src.articles WHERE law_id NOT IN away").fetchone()[0]:
            raise ValueError(f"{source.name}: Artikel beim Komprimieren verloren")
        db.execute("DETACH src")
        db.execute("VACUUM")
    tmp.replace(target)
