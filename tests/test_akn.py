import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from helvelex import akn, build, fedlex  # noqa: E402

FIXTURE = (Path(__file__).parent / "fixture_act.xml").read_bytes()


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.law = akn.parse(FIXTURE, sr="999.1")

    def test_metadata(self):
        self.assertEqual(self.law.abbr, "TG")
        self.assertTrue(self.law.title.startswith("Testgesetz"))
        self.assertEqual(self.law.date, "2026-01-01")

    def test_toc(self):
        self.assertEqual([(t.level, t.num, t.heading) for t in self.law.toc],
                         [(0, "1. Kapitel", "Allgemeines"), (1, "1. Abschnitt", "Grundsatz"), (0, "2. Kapitel", "Schluss")])
        self.assertEqual(self.law.toc[0].first_article, 0)

    def test_articles(self):
        a1, a2, a3 = self.law.articles
        self.assertEqual((a1.num, a1.label, a1.heading), ("1", "Art. 1", "Zweck"))
        self.assertEqual(a1.toc, 1)
        self.assertEqual(a1.text, "Dieses Gesetz regelt Tests. Es gilt für: alle Fälle; Ausnahmen.")
        self.assertIn('<sup class="abs">1</sup>', a1.html)
        self.assertIn("<li>", a1.html)
        self.assertEqual(a1.notes, ["Fussnote eins."])
        self.assertIn('data-fn="1"', a1.html)
        # Randtitel statt eigener Sachüberschrift
        self.assertEqual((a2.num, a2.heading, a2.marginal), ("1a", "Begriffe", "A. Begriffe"))
        self.assertTrue(a3.repealed)

    def test_marginal_without_number(self):
        raw = FIXTURE.replace(b"<num>A. </num><heading>Begriffe</heading>", b"<heading>Verletzung der Regeln</heading>")
        a = akn.parse(raw, sr="999.1").articles[1]
        self.assertEqual((a.heading, a.marginal), ("Verletzung der Regeln", "Verletzung der Regeln"))


class BuildDbTest(unittest.TestCase):
    def test_fts(self):
        with tempfile.TemporaryDirectory() as d:
            db = sqlite3.connect(Path(d) / "t.sqlite")
            db.executescript(build.SCHEMA)
            law = akn.parse(FIXTURE, sr="999.1")
            for a in law.articles:
                db.execute("INSERT INTO articles (law_id, ord, eid, num, label, heading, html, text, repealed) VALUES (1,?,?,?,?,?,?,?,?)",
                           (a.ord, a.eid, a.num, a.label, a.heading, a.html, a.text, int(a.repealed)))
            db.execute("INSERT INTO articles_fts(rowid, heading, text) SELECT id, heading, text FROM articles")
            rows = db.execute("SELECT a.label FROM articles_fts f JOIN articles a ON a.id = f.rowid WHERE articles_fts MATCH '\"falle\"*'").fetchall()
            self.assertEqual(rows, [("Art. 1",)])


class FedlexTextTest(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(fedlex.clean_text("Reduktion der CO<sub>2</sub>-Emissionen (CO<sub>2</sub>-Gesetz)"),
                         "Reduktion der CO2-Emissionen (CO2-Gesetz)")
        self.assertEqual(fedlex.clean_text("gemäss Artikel 26<i>a</i>&nbsp; Absatz 2"), "gemäss Artikel 26a Absatz 2")


class VersionTest(unittest.TestCase):
    def test_dates_compared_as_text(self):
        """Mit xsd:date lässt Fedlex Fassungen aus, z.B. beim WZG (SR 941.10)."""
        queries = []
        with mock.patch.object(fedlex, "sparql", side_effect=lambda q: queries.append(q) or []):
            fedlex.current_version("https://example.org/eli/cc/1", today="2027-01-01")
            fedlex.changed_since("2026-11-01", "2027-01-01")
        for q in queries:
            self.assertNotIn("xsd:date", q)
            self.assertIn('STR(?d) <= "2027-01-01"', q)

    def test_acts_without_status(self):
        """Ohne Status zählen die Daten, z.B. beim TabPG (SR 818.32)."""
        row = {"abbr": "", "title": "Testgesetz", "status": "", "start": "", "end": ""}
        rows = [{**row, "cc": "a", "sr": "1", "status": fedlex.IN_FORCE}, {**row, "cc": "b", "sr": "2", "start": "2024-10-01"},
                {**row, "cc": "entwurf", "sr": "3"}, {**row, "cc": "spaeter", "sr": "4", "start": "2027-02-01"},
                {**row, "cc": "vorbei", "sr": "5", "start": "2024-01-01", "end": "2027-01-01"},
                {**row, "cc": "vorgaenger", "sr": "2", "start": "2024-01-01"}]
        with mock.patch.object(fedlex, "sparql", return_value=rows):
            self.assertEqual([a.cc for a in fedlex.list_acts(today="2027-01-01")], ["a", "b"])

    def test_old_lookups_are_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "versions.json"
            path.write_text('{"checked": "2026-12-30", "acts": {"a": {"xml_url": "x"}}}')
            state = build.VersionState(path)
            self.assertEqual((state.checked, state.acts), (None, {}))
            state.acts = {"a": {"xml_url": "y"}}
            state.save("2027-01-01")
            self.assertEqual(build.VersionState(path).acts, state.acts)

    def test_missing_version_is_reported(self):
        acts = [fedlex.Act(cc=f"https://example.org/eli/cc/{n}", sr=f"999.{n}", abbr="", title="Testgesetz") for n in (1, 2)]
        version = fedlex.Version(uri="u", date="2026-01-01", xml_url="x")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fedlex, "list_acts", return_value=acts), \
                mock.patch.object(fedlex, "current_version", side_effect=lambda cc, *a: version if cc.endswith("/1") else None), \
                mock.patch.object(fedlex, "download", return_value=FIXTURE), mock.patch.object(build, "log"):
            m = build.build(Path(d) / "out", cache=Path(d) / "cache")
        self.assertEqual((m["laws"], m["failed"], m["missing"]), (1, 0, ["999.2"]))


class FilterTest(unittest.TestCase):
    def test_treaty_like(self):
        f = build.is_treaty_like
        self.assertTrue(f("0.101", "Konvention vom 4. November 1950 zum Schutze der Menschenrechte"))
        self.assertTrue(f("410.21", "Vereinbarung vom 16. Dezember 2016 zwischen dem Bund und den Kantonen"))
        self.assertTrue(f("672.913.6", "Bundesbeschluss vom 17. Juni 2011 über die Genehmigung eines Protokolls"))
        self.assertTrue(f("653.241.6", "Bundesbeschluss\tvom 14. Dezember 2018 über die Genehmigung des Abkommens"))
        self.assertFalse(f("220", "Bundesgesetz vom 30. März 1911 betreffend die Ergänzung des Schweizerischen Zivilgesetzbuches"))
        self.assertFalse(f("101", "Bundesverfassung der Schweizerischen Eidgenossenschaft vom 18. April 1999"))
        self.assertFalse(f("814.20", "Bundesgesetz vom 24. Januar 1991 über den Schutz der Gewässer"))


ANNEX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act>
<meta><identification><FRBRWork><FRBRname xml:lang="de" value="Testverordnung" shortForm="TV"/></FRBRWork></identification></meta>
<body><article eId="art_1"><num><b>Art. 1</b></num><paragraph><content><p>Die Bussen stehen im Anhang.</p></content></paragraph></article></body>
<components><component><doc name="annex"><preface><container name="headerOfAnnex"><block name="num">Anhang 1<authorialNote><p>Bereinigt.</p></authorialNote></block></container></preface>
<mainBody><p>(Art. 1)</p>
<level eId="annex_1/lvl_u1"><heading>Bussenliste</heading>
<level eId="annex_1/lvl_u1/lvl_u1"><heading>Strassenverkehr</heading><content><table>
<tr><th>  </th><th colspan="2"><p>Fr.</p></th></tr>
<tr><td><blockList><item><num>1. </num><p>Nichtmitführen des Führerausweises</p></item></blockList></td><td colspan="2"><p>20</p></td></tr>
</table></content></level></level></mainBody></doc></component></components>
</act></akomaNtoso>""".encode()


class AnnexTest(unittest.TestCase):
    def test_annex_sections(self):
        law = akn.parse(ANNEX_XML, sr="999.2")
        self.assertEqual([a.label for a in law.articles], ["Art. 1", "Anhang 1", "Anhang 1"])
        intro, table = law.articles[1], law.articles[2]
        self.assertEqual((intro.text, intro.notes), ("(Art. 1)", ["Bereinigt."]))
        self.assertEqual((table.heading, table.marginal), ("Strassenverkehr", "Bussenliste"))
        self.assertIn('<th colspan="2"><p>Fr.</p></th>', table.html)
        self.assertIn("Nichtmitführen des Führerausweises", table.text)
        self.assertFalse(table.repealed)
        self.assertEqual([(t.num, t.heading, t.level) for t in law.toc], [("Anhang 1", "", 0), ("", "Bussenliste", 1)])


class NumberedTest(unittest.TestCase):
    def test_law_without_articles(self):
        """Nur in Ziffern gegliederte Erlasse wie TAFV 1 behalten ihren Text."""
        xml = ANNEX_XML.replace(ANNEX_XML[ANNEX_XML.index(b"<body>"):ANNEX_XML.index(b"<components>")], """<body>
<level eId="lvl_1"><num>1</num><heading>Allgemeines</heading><level eId="lvl_1_1"><num>1.1</num><heading>Geltungsbereich</heading><p>Gilt für Anhänger.</p></level></level>
<level eId="lvl_2"><num>2.</num><heading>Vollzug</heading><p>Die Kantone vollziehen.</p></level></body>""".encode())
        law = akn.parse(xml, sr="999.3")
        self.assertEqual([(a.num, a.label, a.heading, a.text) for a in law.articles[:2]],
                         [("1.1", "Ziff. 1.1", "Geltungsbereich", "Gilt für Anhänger."), ("2", "Ziff. 2", "Vollzug", "Die Kantone vollziehen.")])
        self.assertEqual([a.label for a in law.articles[2:]], ["Anhang 1", "Anhang 1"])
        self.assertEqual((law.toc[0].num, law.toc[0].heading, law.toc[0].first_article), ("1", "Allgemeines", 0))


if __name__ == "__main__":
    unittest.main()
