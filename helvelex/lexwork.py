"""Kantonale Gesetzessammlungen auf LexWork (Sitrox) lesen, z.B. Glarus (gesetze.gl.ch).

Schnittstellen (öffentlich, ohne Login, aber nicht offiziell dokumentiert):
- /api/{lang}/texts_of_law/lightweight_index   alle Erlasse mit ID der aktuellen Fassung (structured_document_id)
- /api/{lang}/systematic_categories            Systematik (Kapitel der Sammlung)
- /api/{lang}/texts_of_law/{nr}/show_as_json   ein Erlass mit Gliederung, Artikeln und Absätzen als Baum

Ein Erlass wird nur neu geladen, wenn sich seine Fassung (structured_document_id) geändert hat.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from . import akn
from .fedlex import _request

# Erlasstypen, die wie Staatsverträge behandelt und weggelassen werden. Die Typ-Nummern unterscheiden sich
# von Kanton zu Kanton, darum zählt der Name: «Staatsverträge», «Interkantonale Vereinbarungen»,
# «Internationale Verträge», «Andere Verträge», «Rahmenverträge», «Konventionen» …
EXCLUDED_TYPE_NAME = re.compile(r"vertr(ag|äge)|vereinbarung|konvention|konkordat", re.IGNORECASE)

# Kantone mit LexWork (Sitrox). collection: Kürzel der Sammlung vor der Systematiknummer;
# constitution_sr: SR-Nummer der Kantonsverfassung in der Sammlung des Bundes (wird bei installiertem Kanton ausgeblendet).
# Nicht dabei: ZH, GE, VD, TI, NE, JU, SZ (andere Systeme) und GR (Server lehnt Verbindungen aus Rechenzentren ab).
CANTONS = {
    "AG": {"name": "Aargau", "base": "https://gesetzessammlungen.ag.ch", "collection": "SAR", "constitution_sr": "131.227"},
    "AI": {"name": "Appenzell Innerrhoden", "base": "https://ai.clex.ch", "collection": "GS", "constitution_sr": "131.224.2"},
    "AR": {"name": "Appenzell Ausserrhoden", "base": "https://ar.clex.ch", "collection": "bGS", "constitution_sr": "131.224.1"},
    "BE": {"name": "Bern", "base": "https://www.belex.sites.be.ch", "collection": "BSG", "constitution_sr": "131.212"},
    "BL": {"name": "Basel-Landschaft", "base": "https://bl.clex.ch", "collection": "SGS", "constitution_sr": "131.222.2"},
    "BS": {"name": "Basel-Stadt", "base": "https://www.gesetzessammlung.bs.ch", "collection": "SG", "constitution_sr": "131.222.1"},
    "FR": {"name": "Freiburg", "base": "https://bdlf.fr.ch", "collection": "SGF", "constitution_sr": "131.219"},
    "GL": {"name": "Glarus", "base": "https://gesetze.gl.ch", "collection": "GS", "constitution_sr": "131.217"},
    "LU": {"name": "Luzern", "base": "https://srl.lu.ch", "collection": "SRL", "constitution_sr": "131.213"},
    "NW": {"name": "Nidwalden", "base": "https://gesetze.nw.ch", "collection": "NG", "constitution_sr": "131.216.2"},
    "OW": {"name": "Obwalden", "base": "https://gdb.ow.ch", "collection": "GDB", "constitution_sr": "131.216.1"},
    "SG": {"name": "St. Gallen", "base": "https://www.gesetzessammlung.sg.ch", "collection": "sGS", "constitution_sr": "131.225"},
    "SH": {"name": "Schaffhausen", "base": "https://rechtsbuch.sh.ch", "collection": "SHR", "constitution_sr": "131.223"},
    "SO": {"name": "Solothurn", "base": "https://bgs.so.ch", "collection": "BGS", "constitution_sr": "131.221"},
    "TG": {"name": "Thurgau", "base": "https://www.rechtsbuch.tg.ch", "collection": "RB", "constitution_sr": "131.228"},
    "UR": {"name": "Uri", "base": "https://rechtsbuch.ur.ch", "collection": "RB", "constitution_sr": "131.214"},
    "VS": {"name": "Wallis", "base": "https://lex.vs.ch", "collection": "SGS", "constitution_sr": "131.232"},
    "ZG": {"name": "Zug", "base": "https://bgs.zg.ch", "collection": "BGS", "constitution_sr": "131.218"},
}


@dataclass
class Entry:
    sysnum: str  # z.B. "I A/1/1"
    title: str
    version_id: int  # structured_document_id der aktuellen Fassung
    category: str
    root: str = ""  # Hauptgruppe der Systematik (Nummer der obersten Kategorie)


class LexWork:
    def __init__(self, base: str, cache: Path, lang: str = "de"):
        self.base = base.rstrip("/")
        self.lang = lang
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self.fetched = 0  # Anzahl tatsächlich heruntergeladener Erlasse
        self.reused = 0  # Anzahl aus dem Cache übernommener Erlasse
        self.top_categories: list[tuple[str, str]] = []
        self.types: dict[int, str] = {}

    def _get_json(self, path: str, **options):
        return json.loads(_request(f"{self.base}/api/{self.lang}/{path}", accept="application/json", **options))

    def index(self) -> list[Entry]:
        cats: dict[int, str] = {}
        roots: dict[int, str] = {}
        top = self._get_json("systematic_categories", timeout=30, attempts=2)  # nicht erreichbare Server rasch erkennen
        # Hauptgruppen der kantonalen Systematik, z.B. («I», «Verfassung und Rechte des Volkes») oder («1», «Staat …»)
        self.top_categories = [(n["systematic_category"]["systematic_number"], n["systematic_category"]["name"]) for n in top]

        def walk(nodes, root):
            for n in nodes:
                c = n["systematic_category"]
                cats[c["id"]] = f'{c["systematic_number"]} {c["name"]}'
                roots[c["id"]] = root or c["systematic_number"]
                walk(c.get("children") or [], root or c["systematic_number"])

        walk(top, None)
        self.types = {t["text_of_law_type"]["id"]: t["text_of_law_type"]["name"] for t in self._get_json("text_of_law_types")}
        raw = self._get_json("texts_of_law/lightweight_index")
        entries = [
            Entry(sysnum=x["systematic_number"], title=x["title"], version_id=x["structured_document_id"],
                  category=cats.get(x["systematic_category_id"], ""), root=roots.get(x["systematic_category_id"], ""))
            for items in raw.values() for x in items if not x.get("abrogated")
        ]
        entries.sort(key=lambda e: sysnum_key(e.sysnum))
        return entries

    def text(self, entry: Entry) -> dict:
        """Erlass als JSON; aus dem Cache, solange die Fassung gleich ist."""
        safe = re.sub(r"[^A-Za-z0-9]+", "_", entry.sysnum)
        path = self.cache / f"{safe}@{entry.version_id}.json"
        if path.exists():
            self.reused += 1
            return json.loads(path.read_text())
        nr = urllib.parse.quote(entry.sysnum, safe="")
        data = self._get_json(f"texts_of_law/{nr}/show_as_json")["text_of_law"]
        for old in self.cache.glob(f"{safe}@*.json"):  # ältere Fassungen entfernen
            old.unlink()
        tmp = path.with_suffix(".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(path)
        self.fetched += 1
        return data


def short_abbr(abbr: str) -> str:
    """«Kantonales Bürgerrechtsgesetz, KBüG» → «KBüG»; kurze Kürzel bleiben unverändert."""
    abbr = abbr.strip()
    last = abbr.rsplit(",", 1)[-1].strip()
    return last if len(last) <= 16 and re.search(r"[A-Za-zÄÖÜäöü]", last) else ""


def sysnum_key(s: str):
    """Natürliche Sortierung: «I A/1/10» nach «I A/1/2»."""
    roman = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
    out = []
    for tok in re.split(r"[\s/.]+", s):
        if tok in roman:
            out.append((0, roman[tok], ""))
        elif tok.isdigit():
            out.append((1, int(tok), ""))
        else:
            out.append((2, 0, tok))
    return out


# ---------- HTML von LexWork in schlankes HTML umwandeln ----------

class _Cleaner(HTMLParser):
    """Behält nur Text und wenige Auszeichnungen; Änderungsmarken (*) und Links werden entfernt."""

    KEEP = {"b": "b", "strong": "b", "i": "i", "em": "i", "sup": "sup", "sub": "sub"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.stack: list[str | None] = []

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class", "") or ""
        if self.skip or "footnote" in cls or tag in ("script", "style"):
            self.skip += 1
            self.stack.append("skip")
            return
        t = self.KEEP.get(tag)
        self.stack.append(t)
        if t:
            self.out.append(f"<{t}>")
        elif tag in ("br",):
            self.out.append(" ")

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack.pop()
        if t == "skip":
            self.skip -= 1
        elif t:
            self.out.append(f"</{t}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        s = re.sub(r"\s+", " ", "".join(self.out)).strip()
        s = re.sub(r"\s*<b>\s*\*\s*</b>", "", s)  # Änderungsmarke «*»
        s = re.sub(r"<(b|i|sup|sub)>\s*</\1>", "", s)
        return s.strip()


def clean(fragment: str) -> str:
    p = _Cleaner()
    p.feed(fragment or "")
    p.close()
    return p.result()


def plain(fragment: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(clean(fragment))).strip()


def _part(fragment: str, cls: str) -> str:
    """Inneres HTML des ersten Elements mit dieser Klasse (LexWork-Markup ist regelmässig und flach)."""
    m = re.search(rf"<(\w+)[^>]*class=['\"][^'\"]*\b{cls}\b[^'\"]*['\"][^>]*>(.*?)</\1>", fragment or "", re.S)
    return m.group(2) if m else ""


def text_field(node: dict, key: str, lang: str) -> str:
    """Textfeld eines Knotens als reiner Text (ohne HTML, Entities und Änderungsmarken)."""
    return re.sub(r"\s+", " ", plain((node.get(key) or {}).get(lang, "")).replace("\xa0", " ")).strip()


def _h(node: dict, lang: str) -> str:
    return (node.get("html_content") or {}).get(lang, "")


def parse(data: dict, lang: str = "de") -> akn.Law:
    """LexWork-JSON eines Erlasses in das gemeinsame Datenmodell (wie beim Bund) überführen."""
    version = data["selected_version"]
    doc = version["json_content"]["document"]
    header = (doc.get("header") or {}).get(lang, "")
    preamble = " ".join(filter(None, [plain(_part(header, "ingress_foundation")), plain(_part(header, "ingress_action"))]))

    toc: list[akn.TocNode] = []
    articles: list[akn.Article] = []

    def render_block(node: dict) -> tuple[str, str]:
        """(HTML, Text) für Absatz, Aufzählung und unbekannte Knoten samt Kindern."""
        typ = node.get("type")
        frag = _h(node, lang)
        kids = [render_block(c) for c in node.get("children") or []]
        kid_html = "".join(k[0] for k in kids)
        kid_text = " ".join(k[1] for k in kids if k[1])
        if typ == "paragraph":
            num = plain(_part(frag, "number"))
            body = clean(_part(frag, "text_content") or frag)
            sup = f'<sup class="abs">{html.escape(num)}</sup>' if num else ""
            items = f"<ul>{kid_html}</ul>" if kid_html else ""
            return (f'<div class="para" data-abs="{html.escape(num)}">{sup}<p>{body}</p>{items}</div>',
                    " ".join(filter(None, [plain(body), kid_text])))
        if typ == "enumeration":
            cells = re.findall(r"<td[^>]*>(.*?)</td>", frag, re.S)
            lbl = plain(cells[0]) if cells else ""
            body = clean("".join(cells[1:])) if len(cells) > 1 else clean(frag)
            sub = f"<ul>{kid_html}</ul>" if kid_html else ""
            return (f'<li><span class="lbl">{html.escape(lbl)}</span><p>{body}{sub}</p></li>',
                    " ".join(filter(None, [plain(body), kid_text])))
        body = clean(frag)
        return (f"<p>{body}</p>{kid_html}" if body else kid_html, " ".join(filter(None, [plain(body), kid_text])))

    def walk(node: dict, toc_parent: int | None, depth: int) -> None:
        for c in node.get("children") or []:
            typ = c.get("type")
            if typ == "title":
                num = text_field(c, "number", lang)
                # Felder «text»/«number» enthalten teils HTML (Änderungsmarke «<strong>*</strong>», «&nbsp;»)
                heading = text_field(c, "text", lang) or plain(_part(_h(c, lang), "title_text"))
                t = akn.TocNode(idx=len(toc), parent=toc_parent, level=depth, num=num, heading=heading.strip(), eid=c.get("uid", ""))
                toc.append(t)
                walk(c, t.idx, depth + 1)
            elif typ == "article":
                frag = _h(c, lang)
                label = re.sub(r"\s+", " ", plain((c.get("number") or {}).get(lang, "")).replace("\xa0", " ")).strip()
                num = plain(_part(frag, "number")) or re.sub(r"^(Art\.?|§)\s*", "", label)
                heading = plain(_part(frag, "title_text")) or text_field(c, "text", lang)
                blocks = [render_block(k) for k in c.get("children") or []]
                text = " ".join(b[1] for b in blocks if b[1]).strip()
                ordn = len(articles)
                articles.append(akn.Article(
                    ord=ordn, eid=c.get("uid", f"a{ordn}"), num=num.replace(" ", "").lower(), label=label or f"Art. {num}",
                    heading=heading.strip(), marginal="", toc=toc_parent, html="".join(b[0] for b in blocks), text=text,
                    repealed=bool(re.fullmatch(r"(…|\.\.\.)?\s*(aufgehoben).*", text, re.I)) or not text,
                ))
                idx = toc_parent
                while idx is not None:
                    if toc[idx].first_article is None:
                        toc[idx].first_article = ordn
                    idx = toc[idx].parent
            else:
                walk(c, toc_parent, depth)

    walk(doc["content"], None, 0)

    # Anhänge, die LexWork nur als separate Dokumente (meist PDF) führt: Titel und Link übernehmen
    annexes = []
    ad = doc.get("annex_documents") or {}
    for c in (ad.get("children") or []) if isinstance(ad, dict) else []:
        title = text_field(c, "text", lang)
        m = re.search(r'href="([^"]+)"', _h(c, lang))
        if title and m:
            annexes.append({"title": title, "url": html.unescape(m.group(1))})
    date = re.search(r"in Kraft seit:\s*(\d{2})\.(\d{2})\.(\d{4})", version.get("version_dates_str") or "")
    return akn.Law(
        title=plain(data.get("title", "")), abbr=short_abbr(plain(data.get("abbreviation") or "")), sr=data.get("systematic_number", ""),
        date=f"{date.group(3)}-{date.group(2)}-{date.group(1)}" if date else (data.get("publication_enactment") or ""),
        toc=toc, articles=articles, preamble=preamble, annexes=annexes,
    )
