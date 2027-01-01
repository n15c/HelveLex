"""Erlasse, die in der kompakten Fassung des Bundesrechts nur mit Nummer, Kürzel und Titel stehen. Ihr Text liegt einzeln abrufbar im Release.

`<name>-online.json` ist das Verzeichnis: {SR-Nummer: [Anfang, Länge, SHA-256]}. Die Angaben gelten für `<name>-online.bin`, die man
mit einer HTTP-Anfrage «Range: bytes=Anfang-Ende» stückweise lädt. Ein Stück ist rohes Deflate (RFC 1951) eines JSON-Objekts:
{"law": {...}, "toc": [{...}], "articles": [{...}]}, mit den Spalten der Tabellen aus build.py. Felder ohne Wert fehlen.
"""

import contextlib
import hashlib
import json
import sqlite3
import zlib
from pathlib import Path

# Anfänge von SR-Nummern: 41 Schule, 42 Wissenschaft und Forschung
ONLINE_SR = {"bund": ("41", "42")}

_LAW = "sr, abbr, title, date, eli, annexes"
_TOC = "idx, parent, level, num, heading"
_ARTICLES = "ord, eid, num, label, heading, toc, html, notes, repealed, text"


def online_laws(db: sqlite3.Connection, groups: tuple[str, ...]) -> dict[int, str]:
    """law_id und SR-Nummer der betroffenen Erlasse"""
    return {i: sr for i, sr in db.execute("SELECT id, sr FROM laws ORDER BY sort") if sr.startswith(groups)} if groups else {}


def _rows(db: sqlite3.Connection, columns: str, rest: str, law: int) -> list[dict]:
    names = columns.split(", ")
    return [{k: v for k, v in zip(names, r) if v is not None} for r in db.execute(f"SELECT {columns} FROM {rest}", (law,))]


def write_online(source: Path, stem: str, out: Path, groups: tuple[str, ...]) -> list[Path]:
    """Legt Verzeichnis und Texte der betroffenen Erlasse aus der gewöhnlichen Datenbank `source` ab."""
    index, data = {}, bytearray()
    with contextlib.closing(sqlite3.connect(source)) as db:
        for law, sr in online_laws(db, groups).items():
            if sr in index:
                raise ValueError(f"SR {sr} kommt doppelt vor")
            content = {"law": _rows(db, _LAW, "laws WHERE id = ?", law)[0],
                       "toc": _rows(db, _TOC, "toc WHERE law_id = ? ORDER BY idx", law),
                       "articles": _rows(db, _ARTICLES, "articles WHERE law_id = ? ORDER BY ord", law)}
            c = zlib.compressobj(9, zlib.DEFLATED, -15)
            part = c.compress(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()) + c.flush()
            index[sr] = [len(data), len(part), hashlib.sha256(part).hexdigest()]
            data += part
    files = [out / f"{stem}-online.json", out / f"{stem}-online.bin"]
    files[0].write_text(json.dumps(index, separators=(",", ":")))
    files[1].write_bytes(data)
    return files
