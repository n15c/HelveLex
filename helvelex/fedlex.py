"""Zugriff auf Fedlex: Erlass-Liste per SPARQL, aktuelle Fassung pro Erlass, XML-Download."""

from __future__ import annotations

import csv
import html
import re
import io
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SPARQL_ENDPOINT = "https://fedlex.data.admin.ch/sparqlendpoint"
USER_AGENT = "HelveLex/1.0 (+https://github.com/n15c/HelveLex)"

LANG_URI = {
    "de": "http://publications.europa.eu/resource/authority/language/DEU",
    "fr": "http://publications.europa.eu/resource/authority/language/FRA",
    "it": "http://publications.europa.eu/resource/authority/language/ITA",
}

PREFIXES = """
PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""


@dataclass
class Act:
    cc: str  # z.B. https://fedlex.data.admin.ch/eli/cc/27/317_321_377
    sr: str  # z.B. 220
    abbr: str  # z.B. OR (kann leer sein)
    title: str


@dataclass
class Version:
    uri: str  # Konsolidierung, z.B. .../20261001
    date: str  # Anwendbar ab, ISO
    xml_url: str


def _request(url: str, data: bytes | None = None, accept: str = "*/*", timeout: int = 120, attempts: int = 5) -> bytes:
    last_err: Exception | None = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as err:  # Netzwerkfehler: mit Backoff wiederholen
            last_err = err
            if attempt + 1 < attempts:
                time.sleep(2**attempt)
    raise RuntimeError(f"Abruf fehlgeschlagen: {url}: {last_err}")


def clean_text(s: str) -> str:
    """Titel von Fedlex enthalten teils HTML, z.B. «CO<sub>2</sub>» oder «Artikel 26<i>a</i>»."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def sparql(query: str) -> list[dict[str, str]]:
    body = urllib.parse.urlencode({"query": PREFIXES + query}).encode()
    raw = _request(SPARQL_ENDPOINT, data=body, accept="text/csv")
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))


IN_FORCE = "https://fedlex.data.admin.ch/vocabulary/enforcement-status/0"


def list_acts(lang: str = "de", today: str | None = None) -> list[Act]:
    """Alle geltenden Erlasse der Systematischen Rechtssammlung (ein Eintrag pro Erlass).

    Seit 2024 fehlt bei vielen Erlassen der Status, z.B. beim TabPG (SR 818.32). Dann zählen Inkrafttreten und Ausserkrafttreten.
    Entwürfe haben beides nicht und bleiben draussen.
    """
    today = today or time.strftime("%Y-%m-%d")
    rows = sparql(
        f"""
SELECT DISTINCT ?cc ?sr ?abbr ?title ?status ?start ?end WHERE {{
  ?cc a jolux:ConsolidationAbstract ;
      jolux:classifiedByTaxonomyEntry/skos:notation ?sr ;
      jolux:isRealizedBy ?expr .
  ?expr jolux:language <{LANG_URI[lang]}> ; jolux:title ?title .
  OPTIONAL {{ ?expr jolux:titleShort ?abbr }}
  OPTIONAL {{ ?cc jolux:inForceStatus ?status }}
  OPTIONAL {{ ?cc jolux:dateEntryInForce ?start }}
  OPTIONAL {{ ?cc jolux:dateNoLongerInForce ?end }}
  FILTER(!BOUND(?status) || ?status = <{IN_FORCE}>)
}}"""
    )
    latest: dict[str, str] = {}  # jüngstes Inkrafttreten je SR-Nummer
    for r in rows:
        if r["start"] <= today:
            latest[r["sr"]] = max(latest.get(r["sr"], ""), r["start"])
    acts: dict[str, Act] = {}
    for r in rows:
        if not r["status"]:
            ended = r["end"] and r["end"] <= today
            # Vorgänger ohne Ausserkrafttreten: Der neuere Erlass mit derselben Nummer gilt
            if not r["start"] or r["start"] > today or ended or r["start"] < latest[r["sr"]]:
                continue
        if r["cc"] not in acts:
            acts[r["cc"]] = Act(cc=r["cc"], sr=r["sr"].strip(), abbr=clean_text(r.get("abbr") or ""), title=clean_text(r["title"]))
    return sorted(acts.values(), key=lambda a: sr_sort_key(a.sr))


def current_version(cc: str, lang: str = "de", today: str | None = None) -> Version | None:
    """Neueste Fassung, die heute anwendbar ist und als XML vorliegt.

    Daten werden als Text verglichen: Der Vergleich als xsd:date lässt bei Fedlex Fassungen aus, z.B. beim WZG (SR 941.10).
    """
    today = today or time.strftime("%Y-%m-%d")
    rows = sparql(
        f"""
SELECT ?c ?d ?file WHERE {{
  ?c jolux:isMemberOf <{cc}> ; jolux:dateApplicability ?d ; jolux:isRealizedBy ?e .
  FILTER(STR(?d) <= "{today}")
  ?e jolux:language <{LANG_URI[lang]}> ; jolux:isEmbodiedBy ?m .
  ?m jolux:userFormat <https://fedlex.data.admin.ch/vocabulary/user-format/xml> ;
     jolux:isExemplifiedBy ?file .
}} ORDER BY DESC(?d) LIMIT 1"""
    )
    if not rows:
        return None
    r = rows[0]
    return Version(uri=r["c"], date=r["d"], xml_url=r["file"])


def changed_since(since: str, today: str) -> set[str]:
    """Erlasse (cc-URIs) mit einer Fassung, die zwischen «since» und heute anwendbar wurde – eine einzige Abfrage."""
    rows = sparql(
        f"""
SELECT DISTINCT ?cc WHERE {{
  ?c jolux:isMemberOf ?cc ; jolux:dateApplicability ?d .
  FILTER(STR(?d) > "{since}" && STR(?d) <= "{today}")
}}"""
    )
    return {r["cc"] for r in rows}


def download(url: str, cache_dir: Path) -> bytes:
    """XML laden; Dateien sind pro Fassung unveränderlich und werden darum gecacht."""
    name = url.rsplit("/", 1)[-1]
    path = cache_dir / name
    if path.exists():
        return path.read_bytes()
    data = _request(url, timeout=300)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data


def sr_sort_key(sr: str) -> tuple:
    """SR-Nummern in systematischer Reihenfolge: Landesrecht (1–9) vor Staatsverträgen (0.x)."""
    parts = sr.split(".")
    intl = parts[0] == "0"
    if intl:
        parts = parts[1:]
    return (intl, [p for p in parts])
