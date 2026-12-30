import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()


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
