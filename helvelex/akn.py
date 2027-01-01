"""Akoma-Ntoso-XML von Fedlex in Gliederung, Artikel und Fussnoten zerlegen."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

NS = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"
FEDLEX_ROLE = "{http://fedlex.admin.ch/}role"

# Container, die eine Gliederungsebene bilden (alles ausser Artikel und Textbausteinen)
CONTAINERS = {
    "book", "part", "title", "subtitle", "chapter", "subchapter", "section", "subsection",
    "division", "subdivision", "level", "transitional", "hcontainer", "proviso",
}
# Block-Elemente: im reinen Text durch Leerzeichen getrennt
BLOCKS = {"p", "item", "paragraph", "listIntroduction", "blockList", "content", "td", "tr", "heading", "num"}
# Inline-Elemente, deren Text übernommen wird
INLINE_KEEP = {"b": "b", "i": "i", "sup": "sup", "sub": "sub"}


@dataclass
class TocNode:
    idx: int
    parent: int | None
    level: int
    num: str
    heading: str
    eid: str
    first_article: int | None = None  # Ordnungszahl des ersten Artikels darin


@dataclass
class Article:
    ord: int
    eid: str
    num: str  # z.B. "271a"
    label: str  # z.B. "Art. 271a"
    heading: str  # Sachüberschrift bzw. letzter Randtitel
    marginal: str  # Randtitel-Kette, z.B. "A. Anfechtbarkeit der Kündigung · I. Im Allgemeinen"
    toc: int | None
    html: str
    text: str
    notes: list[str] = field(default_factory=list)
    repealed: bool = False


@dataclass
class Law:
    title: str
    abbr: str
    sr: str
    date: str
    toc: list[TocNode]
    articles: list[Article]
    preamble: str
    annexes: list[dict] = field(default_factory=list)  # Anhänge, die nur als Datei vorliegen: [{"title", "url"}]


def _local(tag: str) -> str:
    return tag[len(NS):] if tag.startswith(NS) else tag.split("}")[-1]


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def plain(el: ET.Element | None, notes: bool = False, skip_num: bool = False) -> str:
    """Reiner Text eines Elements; Fussnoten werden weggelassen."""
    if el is None:
        return ""
    out: list[str] = []

    def walk(e: ET.Element) -> None:
        name = _local(e.tag)
        if (name == "authorialNote" and not notes) or (skip_num and name == "num" and e is not el):
            if e.tail:
                out.append(e.tail)
            return
        if name == "br":
            out.append(" ")
        if e.text:
            out.append(e.text)
        for c in e:
            walk(c)
        if name in BLOCKS:
            out.append(" ")
        if e is not el and e.tail:
            out.append(e.tail)

    walk(el)
    return _clean("".join(out))


class _Renderer:
    """Erzeugt schlankes, sicheres HTML (nur eine kleine Menge eigener Tags)."""

    def __init__(self) -> None:
        self.notes: list[str] = []

    def inline(self, el: ET.Element) -> str:
        out = [html.escape(el.text or "")]
        for c in el:
            out.append(self.node(c))
            out.append(html.escape(c.tail or ""))
        return "".join(out)

    def node(self, el: ET.Element) -> str:
        name = _local(el.tag)
        if name == "authorialNote":
            self.notes.append(plain(el, notes=True))
            n = len(self.notes)
            return f'<sup class="fn" data-fn="{n}">{n}</sup>'
        if name == "br":
            return " "
        if name in INLINE_KEEP:
            t = INLINE_KEEP[name]
            return f"<{t}>{self.inline(el)}</{t}>"
        if name == "p":
            return f"<p>{self.inline(el).strip()}</p>"
        if name == "blockList":
            intro = "".join(self.node(c) for c in el if _local(c.tag) == "listIntroduction")
            items = "".join(self.node(c) for c in el if _local(c.tag) != "listIntroduction")
            return f"{intro}<ul>{items}</ul>"
        if name == "listIntroduction":
            return f"<p>{self.inline(el).strip()}</p>"
        if name == "item":
            num = el.find(NS + "num")
            rest = "".join(self.node(c) for c in el if c is not num)
            lbl = html.escape(plain(num)) if num is not None else ""
            return f'<li><span class="lbl">{lbl}</span>{rest}</li>'
        if name == "paragraph":
            num = el.find(NS + "num")
            body = "".join(self.node(c) for c in el if c is not num)
            lbl = plain(num)
            sup = f'<sup class="abs">{html.escape(lbl)}</sup>' if lbl else ""
            return f'<div class="para" data-abs="{html.escape(lbl)}">{sup}{body}</div>'
        if name == "table":
            rows = []
            for tr in el.iter(NS + "tr"):
                cells = []
                for td in tr:
                    tag = _local(td.tag)
                    if tag not in ("td", "th"):
                        continue
                    span = "".join(f' {a}="{int(td.get(a))}"' for a in ("colspan", "rowspan") if (td.get(a) or "").isdigit())
                    inner = re.sub(r">\s+<", "><", self.inline(td)).strip()
                    cells.append(f"<{tag}{span}>{inner}</{tag}>")
                rows.append(f"<tr>{''.join(cells)}</tr>")
            return f'<div class="tbl"><table>{"".join(rows)}</table></div>'
        # content, intro, ref, inline, span, … : Text und Kinder übernehmen
        return self.inline(el)


def _article_num(num_el: ET.Element | None, eid: str) -> tuple[str, str]:
    raw = plain(num_el)
    label = raw if raw else eid
    num = re.sub(r"^(Art\.?|Artikel|§)\s*", "", raw, flags=re.I).replace(" ", "")
    if not num:
        num = eid.rsplit("art_", 1)[-1].replace("_", "")
    return num.lower(), _clean(label)


def parse(xml_bytes: bytes, sr: str = "", abbr: str = "", lang: str = "de") -> Law:
    root = ET.fromstring(xml_bytes)
    act = root.find(NS + "act")
    if act is None:
        act = root.find(NS + "doc")
    if act is None:
        raise ValueError("kein <act> gefunden")

    names = {n.get("{http://www.w3.org/XML/1998/namespace}lang"): n for n in act.iter(NS + "FRBRname")}
    name_el = names.get(lang)
    if name_el is None:  # Achtung: Elemente ohne Kinder sind "falsy"
        name_el = next(iter(names.values()), None)
    title = name_el.get("value", "") if name_el is not None else ""
    abbr = abbr or (name_el.get("shortForm", "") if name_el is not None else "")
    date_el = next((d for d in act.iter(NS + "FRBRdate") if d.get("name") == "jolux:dateApplicability"), None)
    date = date_el.get("date", "") if date_el is not None else ""

    preamble = plain(act.find(NS + "preamble"))
    body = act.find(NS + "body")
    toc: list[TocNode] = []
    articles: list[Article] = []

    def walk(el: ET.Element, toc_parent: int | None, depth: int, marginal: list[tuple[str, str]]) -> None:
        for c in el:
            name = _local(c.tag)
            if name == "article":
                eid = c.get("eId", "")
                num_el = c.find(NS + "num")
                num, label = _article_num(num_el, eid)
                own_heading = plain(c.find(NS + "heading"))
                r = _Renderer()
                parts = [r.node(x) for x in c if _local(x.tag) not in ("num", "heading")]
                html_body = "".join(parts)
                if num_el is not None:
                    # Fussnoten an der Artikelnummer (z.B. "Aufgehoben durch …")
                    for n in num_el.iter(NS + "authorialNote"):
                        r.node(n)
                text = _clean(" ".join(plain(x, skip_num=True) for x in c if _local(x.tag) not in ("num", "heading")))
                heading = own_heading or (_clean(marginal[-1][1] or marginal[-1][0]) if marginal else "")
                ordn = len(articles)
                articles.append(Article(
                    ord=ordn, eid=eid, num=num, label=label, heading=heading,
                    marginal=" · ".join(_clean(f"{n} {h}") for n, h in marginal), toc=toc_parent, html=html_body, text=text,
                    notes=r.notes, repealed=bool(re.fullmatch(r"(…|\.\.\.)?\s*(Aufgehoben|Abrogé|Abrogato).*", text) or text in ("…", "")),
                ))
                for idx in _ancestors(toc, toc_parent):
                    if toc[idx].first_article is None:
                        toc[idx].first_article = ordn
            elif name in CONTAINERS:
                num = plain(c.find(NS + "num"))
                heading = plain(c.find(NS + "heading"))
                if c.get(FEDLEX_ROLE) == "marginal":
                    walk(c, toc_parent, depth, marginal + [(num, heading)])
                elif num or heading:
                    node = TocNode(idx=len(toc), parent=toc_parent, level=depth, num=num.rstrip(": "), heading=heading, eid=c.get("eId", ""))
                    toc.append(node)
                    walk(c, node.idx, depth + 1, [])
                else:
                    walk(c, toc_parent, depth, marginal)

    if body is not None:
        walk(body, None, 0, [])
        if not articles:  # einzelne Verordnungen sind nur in Ziffern gegliedert, z.B. TAFV 1 (SR 741.412)
            toc.clear()
            _parse_sections(body, toc, articles, None, "", "", "body", "ziff", [])
    _parse_annexes(act, toc, articles)
    return Law(title=title, abbr=abbr, sr=sr, date=date, toc=toc, articles=articles, preamble=preamble)


def _ancestors(toc: list[TocNode], idx: int | None):
    while idx is not None:
        yield idx
        idx = toc[idx].parent


ANNEX_DOCS = {"annex", "appendix", "attachment", "schedule"}


def _parse_annexes(act: ET.Element, toc: list[TocNode], articles: list[Article]) -> None:
    """Anhänge (<components><component><doc name="annex">) als eigene Gliederung mit Abschnitten übernehmen.

    Jeder Anhang wird ein Gliederungspunkt («Anhang 1 …»); Text ohne Unterteilung und jede unterste
    Ebene (<level> ohne weitere Ebenen) wird ein lesbarer Abschnitt, der wie ein Artikel durchsucht wird.
    """
    comps = act.find(NS + "components")
    if comps is None:
        return
    for i, comp in enumerate(comps, 1):
        doc = comp.find(NS + "doc")
        if doc is None or doc.get("name", "annex") not in ANNEX_DOCS:
            continue
        preface = doc.find(NS + "preface")
        blocks = {b.get("name"): b for b in preface.iter(NS + "block")} if preface is not None else {}
        label = plain(blocks.get("num")) or f"Anhang {i}"
        title = plain(blocks.get("title")) or plain(blocks.get("heading"))
        eid = f"annex_{i}"
        node = TocNode(idx=len(toc), parent=None, level=0, num=label, heading=title, eid=eid)
        toc.append(node)
        # Fussnoten im Kopf des Anhangs («Bereinigt gemäss …») gehören zum ersten Abschnitt
        head_notes = _Renderer()
        if preface is not None:
            for n in preface.iter(NS + "authorialNote"):
                head_notes.node(n)
        body = doc.find(NS + "mainBody")
        if body is None:
            continue
        _parse_sections(body, toc, articles, node.idx, label, title, eid, f"anh{i}", head_notes.notes)


def _parse_sections(body: ET.Element, toc: list[TocNode], articles: list[Article], root: int | None, label: str,
                    title: str, eid: str, prefix: str, first_notes: list[str]) -> None:
    """Text ohne Artikel in lesbare Abschnitte zerlegen. Ohne «label» ist die Ziffer des Abschnitts seine Bezeichnung."""
    pending: list[ET.Element] = []
    state = {"notes": first_notes}

    def flush(parent: int | None, num: str, heading: str, marginal: list[str], sub_eid: str) -> None:
        if not pending:
            return
        r = _Renderer()
        r.notes = state["notes"]
        state["notes"] = []
        html_body = "".join(r.node(x) for x in pending)
        text = _clean(" ".join(plain(x) for x in pending))
        ordn = len(articles)
        articles.append(Article(
            ord=ordn, eid=sub_eid, num=f"{prefix}-{ordn}" if label else (num.lower() or f"{prefix}-{ordn}"),
            label=label or (f"Ziff. {num}" if num else "Text"), heading=heading,
            marginal=" · ".join(marginal), toc=parent, html=html_body, text=text, notes=r.notes,
            repealed=bool(re.fullmatch(r"(…|\.\.\.)?\s*(Aufgehoben|Abrogé|Abrogato).*", text)),
        ))
        for idx in _ancestors(toc, parent):
            if toc[idx].first_article is None:
                toc[idx].first_article = ordn
        pending.clear()

    def walk(el: ET.Element, parent: int | None, depth: int, marginal: list[str], num: str, heading: str, el_eid: str) -> None:
        n_intro = 0
        for c in el:
            name = _local(c.tag)
            if name in ("num", "heading"):
                continue
            if name in CONTAINERS:
                flush(parent, num, heading, marginal, f"{el_eid}/text{n_intro}")
                n_intro += 1
                c_num, c_head = plain(c.find(NS + "num")), plain(c.find(NS + "heading"))
                full = _clean(f"{c_num} {c_head}")
                c_eid = c.get("eId") or f"{el_eid}/lvl{len(toc)}"
                own = ("", full) if label else (c_num.rstrip(". "), c_head)
                if any(_local(x.tag) in CONTAINERS for x in c):
                    sub = TocNode(idx=len(toc), parent=parent, level=depth, num="" if label else c_num, heading=full if label else c_head, eid=c_eid)
                    toc.append(sub)
                    walk(c, sub.idx, depth + 1, marginal + [full], *own, c_eid)
                else:
                    walk(c, parent, depth, marginal, *own, c_eid)
            else:
                pending.append(c)
        flush(parent, num, heading, marginal, el_eid if n_intro == 0 else f"{el_eid}/text{n_intro}")

    walk(body, root, 0 if root is None else 1, [], "", title, eid)
