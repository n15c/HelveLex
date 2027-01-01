"""Erlasse laden, zerlegen und als SQLite-Datenbank mit Volltextindex ablegen."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from . import akn, fedlex, lexwork

SCHEMA_VERSION = 3

# Häufig gebrauchte Erlasse erscheinen in der Suche weiter oben.
# Hauptgruppen der Systematischen Rechtssammlung (Landesrecht)
SR_GROUPS = [
    ("1", "Staat – Volk – Behörden"), ("2", "Privatrecht – Zivilrechtspflege – Vollstreckung"),
    ("3", "Strafrecht – Strafrechtspflege – Strafvollzug"), ("4", "Schule – Wissenschaft – Kultur"),
    ("5", "Landesverteidigung"), ("6", "Finanzen"), ("7", "Öffentliche Werke – Energie – Verkehr"),
    ("8", "Gesundheit – Arbeit – Soziale Sicherheit"), ("9", "Wirtschaft – Technische Zusammenarbeit"),
]

POPULAR_SR = {
    "101", "210", "220", "311.0", "272", "312.0", "281.1", "741.01", "822.11", "235.1",
    "231.1", "241", "641.20", "642.11", "831.10", "831.20", "832.10", "173.110", "172.021",
    "142.20", "141.0", "221.213.11", "221.229.1", "830.1", "837.0", "211.112.2", "221.411",
    "251", "232.11", "232.14", "142.31", "161.1", "172.010", "173.32",
}

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE laws (
  id INTEGER PRIMARY KEY,
  sr TEXT NOT NULL,
  abbr TEXT,
  title TEXT NOT NULL,
  date TEXT,
  eli TEXT,
  sort INTEGER NOT NULL,
  popular INTEGER NOT NULL DEFAULT 0,
  article_count INTEGER NOT NULL DEFAULT 0,
  preamble TEXT,
  category TEXT,
  annexes TEXT  -- JSON [{"title","url"}]: Anhänge, die nur als Datei (PDF) vorliegen
);
CREATE TABLE categories (code TEXT PRIMARY KEY, name TEXT NOT NULL, sort INTEGER NOT NULL);
CREATE INDEX laws_sr ON laws(sr);
CREATE INDEX laws_abbr ON laws(abbr COLLATE NOCASE);
CREATE TABLE toc (
  law_id INTEGER NOT NULL,
  idx INTEGER NOT NULL,
  parent INTEGER,
  level INTEGER NOT NULL,
  num TEXT,
  heading TEXT,
  first_article INTEGER,
  PRIMARY KEY (law_id, idx)
) WITHOUT ROWID;
CREATE TABLE articles (
  id INTEGER PRIMARY KEY,
  law_id INTEGER NOT NULL,
  ord INTEGER NOT NULL,
  eid TEXT,
  num TEXT NOT NULL,
  label TEXT NOT NULL,
  heading TEXT,
  marginal TEXT,
  toc INTEGER,
  html TEXT,
  notes TEXT,
  repealed INTEGER NOT NULL DEFAULT 0,
  text TEXT
);
CREATE INDEX articles_law_ord ON articles(law_id, ord);
CREATE INDEX articles_law_num ON articles(law_id, num);
CREATE VIRTUAL TABLE articles_fts USING fts5(
  heading, text,
  content='articles', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2'
);
"""


def is_international(sr: str) -> bool:
    """Internationales Recht: SR-Nummern ab 0 (Staatsverträge, Abkommen, Übereinkommen)."""
    return sr.strip().startswith("0")


# Vertragsähnliche Erlasse im Landesrecht: Verträge/Vereinbarungen (z.B. zwischen Bund und Kantonen)
# und Bundesbeschlüsse, die nur einen Vertrag oder ein Abkommen genehmigen.
TREATY_LIKE = re.compile(
    r"^(Abkommen|Übereinkommen|Übereinkunft|Vereinbarung|Vertrag|Staatsvertrag|Notenaustausch|Konvention|Protokoll"
    r"|Konkordat|Interkantonale Vereinbarung|Interkantonaler Vertrag)\b"
    r"|^Bundesbeschluss\b.{0,80}?\bGenehmigung\b",
    re.IGNORECASE,
)


def is_treaty_like(sr: str, title: str) -> bool:
    return is_international(sr) or bool(TREATY_LIKE.search(" ".join(title.split())))


def log(*args) -> None:
    print(*args, file=sys.stderr, flush=True)


# Neue Fassungen werden gelegentlich erst nach ihrem Anwendungsdatum veröffentlicht: Sicherheitsmarge
RECHECK_DAYS = 60


# Steigt, wenn sich die Abfrage der Fassungen ändert: Gemerktes gilt dann nicht mehr, alles wird einmal neu nachgeschlagen
LOOKUP_VERSION = 2


class VersionState:
    """Merkt sich pro Erlass die zuletzt gefundene Fassung, damit nur Änderungen nachgeschlagen werden."""

    def __init__(self, path: Path):
        self.path = path
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        if data.get("lookup") != LOOKUP_VERSION:
            data = {}
        self.checked: str | None = data.get("checked")
        self.acts: dict[str, dict] = data.get("acts", {})

    def save(self, today: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"lookup": LOOKUP_VERSION, "checked": today, "acts": self.acts}))
        tmp.replace(self.path)


def fetch_law(act: fedlex.Act, lang: str, cache: Path, today: str, known: dict | None = None):
    if known and known.get("xml_url"):
        version = fedlex.Version(uri=known["uri"], date=known["date"], xml_url=known["xml_url"])
    else:
        version = fedlex.current_version(act.cc, lang, today)
    if version is None:
        return act, None, None
    data = fedlex.download(version.xml_url, cache)
    law = akn.parse(data, sr=act.sr, abbr=act.abbr, lang=lang)
    law.date = law.date or version.date
    return act, version, law


def build(out_dir: Path, lang: str = "de", workers: int = 8, only_sr: list[str] | None = None,
          limit: int | None = None, include_international: bool = False, cache: Path | None = None,
          full_refresh: bool = False) -> dict:
    """Bundesrecht (SR) laden und als bund-<lang>.sqlite in out_dir ablegen. Gibt das Manifest zurück."""
    t0 = time.time()
    today = time.strftime("%Y-%m-%d")
    cache = cache or Path.home() / ".cache" / "helvelex" / lang
    out_dir.mkdir(parents=True, exist_ok=True)

    acts = fedlex.list_acts(lang)
    log(f"{len(acts)} geltende Erlasse bei Fedlex")
    if only_sr:
        wanted = set(only_sr)
        acts = [a for a in acts if a.sr in wanted]
    if not include_international:
        # Nur Landesrecht: Staatsverträge, internationales Recht (SR 0.x) und vertragsähnliche Erlasse bleiben draussen
        acts = [a for a in acts if not is_treaty_like(a.sr, a.title)]
        log(f"{len(acts)} Erlasse des Landesrechts (ohne Staatsverträge und Vereinbarungen)")
    if limit:
        acts = acts[:limit]
    order = {a.cc: i for i, a in enumerate(acts)}

    # Nur Erlasse mit (möglicherweise) neuer Fassung bei Fedlex nachschlagen
    state = VersionState(cache / "versions.json")
    if state.checked and not full_refresh:
        since = time.strftime("%Y-%m-%d", time.gmtime(time.mktime(time.strptime(state.checked, "%Y-%m-%d")) - RECHECK_DAYS * 86400))
        changed = fedlex.changed_since(since, today)
        known = {cc: v for cc, v in state.acts.items() if cc not in changed}
    else:
        changed, known = None, {}
    lookups = sum(1 for a in acts if not (known.get(a.cc) or {}).get("xml_url"))
    log(f"{lookups} Erlasse werden nachgeschlagen, {len(acts) - lookups} sind unverändert"
        + (f" ({len(changed)} Änderungen seit {since})" if changed is not None else " (erster Lauf)"))

    results = []
    failed: list[str] = []
    missing: list[str] = []  # geltend, aber ohne XML-Fassung bei Fedlex
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_law, a, lang, cache, today, known.get(a.cc)) for a in acts]
        for n, fut in enumerate(as_completed(futures), 1):
            try:
                act, version, law = fut.result()
            except Exception as err:  # einzelne Erlasse dürfen den Build nicht abbrechen
                failed.append(str(err))
                continue
            state.acts[act.cc] = {"uri": version.uri, "date": version.date, "xml_url": version.xml_url} if version else {}
            if law is None:
                missing.append(act.sr)
                continue
            results.append((act, version, law))
            if n % 250 == 0:
                log(f"  {n}/{len(acts)} verarbeitet")

    if not failed:
        state.save(today)
    results.sort(key=lambda r: order[r[0].cc])
    records = [LawRecord(sr=act.sr, abbr=law.abbr, title=act.title or law.title, eli=act.cc, law=law,
                         popular=act.sr in POPULAR_SR, category=act.sr[:1]) for act, _version, law in results]
    info = PackageInfo(id="bund", title="Bundesrecht", short="Bund", collection="SR",
                       source_label="Fedlex", source_url="https://www.fedlex.admin.ch")
    return write_package(records, out_dir, name=f"bund-{lang}", lang=lang, info=info, categories=SR_GROUPS,
                         failed=failed, missing=sorted(missing), t0=t0)


def build_canton(code: str, data_dir: Path, lang: str = "de", workers: int = 4, cache_root: Path | None = None,
                 limit: int | None = None) -> dict:
    """Kantonale Gesetzessammlung (LexWork) als eigenes Paket data_dir/kanton-<code>/ bauen."""
    t0 = time.time()
    code = code.upper()
    canton = lexwork.CANTONS[code]
    cache_root = cache_root or Path.home() / ".cache" / "helvelex"
    src = lexwork.LexWork(canton["base"], cache_root / f"kanton-{code.lower()}-{lang}", lang)
    entries = src.index()
    log(f"[{code}] {len(entries)} geltende Erlasse im Kanton {canton['name']}")
    if limit:
        entries = entries[:limit]
    excluded_types = {tid: name for tid, name in src.types.items() if lexwork.EXCLUDED_TYPE_NAME.search(name)}

    records: list[LawRecord] = []
    failed: list[str] = []
    skipped: dict[str, int] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(e, pool.submit(src.text, e)) for e in entries]
        for entry, fut in futures:
            try:
                data = fut.result()
                typ = data.get("text_of_law_type_id")
                title = lexwork.plain(entry.title)
                if typ in excluded_types:
                    skip(excluded_types[typ])
                    continue
                if TREATY_LIKE.search(title):
                    skip("Vertrag/Konkordat (Titel)")
                    continue
                if not ((data.get("selected_version") or {}).get("json_content") or {}).get("document"):
                    skip("ohne Text (nur PDF)")
                    continue
                law = lexwork.parse(data, lang)
                if not law.articles:
                    skip("ohne Text (nur PDF)")
                    continue
            except Exception as err:  # einzelne Erlasse dürfen den Build nicht abbrechen
                failed.append(f"{entry.sysnum}: {err}")
                continue
            records.append(LawRecord(sr=entry.sysnum, abbr=law.abbr, title=title, category=entry.root,
                                     eli=data.get("canonical_link") or "", law=law))
    log(f"[{code}] {src.fetched} Erlasse neu geladen, {src.reused} unverändert aus dem Cache; weggelassen: {skipped or 'keine'}")
    info = PackageInfo(id=code.lower(), title=f"Kanton {canton['name']}", short=code,
                       collection=canton.get("collection", code), source_label=canton["base"].split("//", 1)[-1],
                       source_url=canton["base"], shadows=canton.get("constitution_sr", ""))
    return write_package(records, data_dir / f"kanton-{code.lower()}", name=f"kanton-{code.lower()}-{lang}", lang=lang,
                         info=info, categories=src.top_categories, failed=failed, t0=t0)


def build_cantons(codes: list[str], data_dir: Path, parallel: int = 4, **kwargs) -> dict[str, str]:
    """Mehrere Kantone bauen (verschiedene Server parallel). Fehler eines Kantons brechen die anderen nicht ab."""
    results: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futs = {pool.submit(build_canton, c, data_dir, **kwargs): c.upper() for c in codes}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                man = fut.result()
                results[code] = f"ok: {man['laws']} Erlasse, {man['size'] / 1e6:.1f} MB"
            except Exception as err:
                results[code] = f"FEHLER: {err}"
    for code in sorted(results):
        log(f"  {code}: {results[code]}")
    return results


@dataclass
class PackageInfo:
    """Angaben zur Sammlung, stehen in der Tabelle meta und im Manifest."""
    id: str  # «bund», «gl» …
    title: str  # «Bundesrecht», «Kanton Glarus»
    short: str  # «Bund», «GL»
    collection: str  # Kürzel der Sammlung vor der Nummer: «SR», «GS GL»
    source_label: str
    source_url: str
    shadows: str = ""  # SR-Nummer(n) im Bundesrecht, die dieses Paket ersetzt (Kantonsverfassung)


@dataclass
class LawRecord:
    sr: str  # Systematische Nummer (Bund: SR, Kantone: eigene Systematik)
    abbr: str
    title: str
    eli: str  # Link zur amtlichen Quelle
    law: akn.Law
    popular: bool = False
    category: str = ""  # Hauptgruppe der Systematik («2» beim Bund, «I» bei Glarus)


def write_package(records: list[LawRecord], out_dir: Path, name: str, lang: str, info: PackageInfo,
                  categories: list[tuple[str, str]] | None = None, failed: list[str] | None = None,
                  missing: list[str] | None = None, t0: float | None = None) -> dict:
    """Erlasse in eine SQLite-Datenbank mit Volltextindex schreiben, dazu manifest.json."""
    t0 = t0 or time.time()
    failed = failed or []
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / f"{name}.sqlite"
    tmp_path = db_path.with_suffix(".tmp")
    tmp_path.unlink(missing_ok=True)
    db = sqlite3.connect(tmp_path)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;")
    db.executescript(SCHEMA)

    n_articles = 0
    content = hashlib.sha256(f"{SCHEMA_VERSION}|{info}|{categories}".encode())  # ohne Bauzeit: zeigt, ob sich etwas geändert hat
    for law_id, rec in enumerate(records, 1):
        law = rec.law
        content.update(repr(rec).encode())
        db.execute(
            "INSERT INTO laws (id, sr, abbr, title, date, eli, sort, popular, article_count, preamble, category, annexes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (law_id, rec.sr, rec.abbr or law.abbr or None, rec.title or law.title, law.date, rec.eli, law_id,
             int(rec.popular), len(law.articles), law.preamble or None, rec.category or None,
             json.dumps(law.annexes, ensure_ascii=False) if law.annexes else None),
        )
        db.executemany(
            "INSERT INTO toc VALUES (?,?,?,?,?,?,?)",
            [(law_id, t.idx, t.parent, t.level, t.num, t.heading, t.first_article) for t in law.toc],
        )
        db.executemany(
            "INSERT INTO articles (law_id, ord, eid, num, label, heading, marginal, toc, html, notes, repealed, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(law_id, a.ord, a.eid, a.num, a.label, a.heading or None, a.marginal or None, a.toc, a.html,
              json.dumps(a.notes, ensure_ascii=False) if a.notes else None, int(a.repealed),
              None if a.repealed else a.text) for a in law.articles],
        )
        n_articles += len(law.articles)

    db.execute("INSERT INTO articles_fts(rowid, heading, text) SELECT id, heading, text FROM articles WHERE repealed = 0")
    db.execute("INSERT INTO articles_fts(articles_fts) VALUES('optimize')")
    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    used = {r.category for r in records}
    db.executemany("INSERT INTO categories VALUES (?,?,?)",
                   [(code, cname, i) for i, (code, cname) in enumerate(categories or []) if code in used])
    pkg = {f"pkg_{k}": v for k, v in vars(info).items()}
    meta = {"schema": str(SCHEMA_VERSION), "lang": lang, "built": built, "source": info.source_url,
            "laws": str(len(records)), "articles": str(n_articles), **pkg}
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    db.commit()
    db.execute("VACUUM")
    db.close()
    tmp_path.replace(db_path)

    raw = db_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    manifest = {"file": db_path.name, "version": sha[:16], "sha256": sha, "size": len(raw),
                "content": content.hexdigest()}
    manifest.update({"schema": str(SCHEMA_VERSION), "built": built, "lang": lang, "laws": len(records), "articles": n_articles, "failed": len(failed),
                     "missing": missing or [], **vars(info)})
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    log(f"Fertig in {time.time() - t0:.0f}s: {len(records)} Erlasse, {n_articles} Artikel, "
        f"{db_path.stat().st_size / 1e6:.1f} MB, {len(failed)} Fehler")
    for f in failed[:20]:
        log("  Fehler:", f)
    if missing:
        log(f"  Ohne XML-Fassung, fehlen: {', '.join(missing)}")
    return manifest
