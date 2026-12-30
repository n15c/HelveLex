import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from helvelex import lexwork  # noqa: E402


def node(typ, uid, html="", number=None, text=None, children=None):
    return {"type": typ, "uid": uid, "html_content": {"de": html}, "number": {"de": number} if number else {},
            "text": {"de": text} if text else {}, "children": children or []}


DATA = {
    "systematic_number": "I A/1/1", "title": "Verfassung des Kantons Glarus", "abbreviation": "Kantonsverfassung, KV",
    "selected_version": {
        "version_dates_str": "Aktuelle Version in Kraft seit: 01.01.2026 (Beschlussdatum: 04.05.2025)",
        "json_content": {"document": {
            "header": {"de": "<div class='ingress_foundation'><p>Das Volk des Landes Glarus gibt sich folgende</p></div><div class='ingress_action'>Verfassung:</div>"},
            "content": node("title", "t-0", children=[
                node("title", "t-1", number="2.", text="Öffentliche Aufgaben&nbsp;<strong>*</strong>", children=[
                    node("article", "a-37", number="Art.&nbsp;37",
                         html="<div class='article'><div class='article_number'><span class='article_symbol'>Art.</span> "
                              "<span class='number'>37</span></div><div class='article_title'><span class='title_text'>Schulwesen</span></div></div>",
                         children=[
                             node("paragraph", "p-1", html="<div class='paragraph'><span class='number'>1</span><p><span class='text_content'>"
                                  "Der Kanton nimmt folgende Aufgaben wahr:&nbsp;<strong>*</strong></span></p></div>", children=[
                                 node("enumeration", "l-a", html="<table class='enumeration_item'><tr><td class='number'>a.</td>"
                                      "<td class='left_col last'>er f&uuml;hrt eine Kantonsschule;</td></tr></table>"),
                             ]),
                         ]),
                    node("article", "a-38", number="Art.&nbsp;38 <strong>*</strong>", text="Schluss&nbsp;<strong>*</strong>",
                         html="<div class='article'><span class='number'>38</span></div>",
                         children=[node("paragraph", "p-1", html="<div class='paragraph'><p><span class='text_content'>Aufgehoben.</span></p></div>")]),
                ]),
            ]),
        }},
    },
}


class LexWorkParseTest(unittest.TestCase):
    def setUp(self):
        self.law = lexwork.parse(DATA)

    def test_meta(self):
        self.assertEqual(self.law.abbr, "KV")
        self.assertEqual(self.law.date, "2026-01-01")
        self.assertEqual(self.law.preamble, "Das Volk des Landes Glarus gibt sich folgende Verfassung:")
        self.assertEqual([(t.num, t.heading, t.first_article) for t in self.law.toc], [("2.", "Öffentliche Aufgaben", 0)])

    def test_article(self):
        a, b = self.law.articles
        self.assertEqual((a.label, a.num, a.heading, a.toc), ("Art. 37", "37", "Schulwesen", 0))
        self.assertIn('<sup class="abs">1</sup><p>Der Kanton nimmt folgende Aufgaben wahr:</p>', a.html)  # ohne «*»
        self.assertIn('<li><span class="lbl">a.</span><p>er führt eine Kantonsschule;</p></li>', a.html)
        self.assertEqual(a.text, "Der Kanton nimmt folgende Aufgaben wahr: er führt eine Kantonsschule;")
        self.assertEqual((b.label, b.heading), ("Art. 38", "Schluss"))
        self.assertTrue(b.repealed)

    def test_helpers(self):
        self.assertEqual(lexwork.short_abbr("Kantonales Bürgerrechtsgesetz, KBüG"), "KBüG")
        self.assertEqual(lexwork.short_abbr("6.2.2013"), "")
        self.assertLess(lexwork.sysnum_key("I A/1/2"), lexwork.sysnum_key("I A/1/10"))
        self.assertLess(lexwork.sysnum_key("IV B/1"), lexwork.sysnum_key("X A/1"))


if __name__ == "__main__":
    unittest.main()
