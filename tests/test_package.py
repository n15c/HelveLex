import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from helvelex import akn, build  # noqa: E402

FIXTURE = (Path(__file__).parent / "fixture_act.xml").read_bytes()


class PackageTest(unittest.TestCase):
    def test_package(self):
        with tempfile.TemporaryDirectory() as d:
            data = Path(d)
            law = akn.parse(FIXTURE, sr="999.1")
            info = build.PackageInfo(id="gl", title="Kanton Glarus", short="GL", collection="GS",
                                     source_label="gesetze.gl.ch", source_url="https://gesetze.gl.ch")
            rec = build.LawRecord(sr="I A/1/1", abbr="TG", title="Testgesetz", eli="https://example.invalid", law=law, category="I")
            man = build.write_package([rec], data / "kanton-gl", name="kanton-gl-de", lang="de", info=info,
                                      categories=[("I", "Verfassung"), ("II", "Leer")])
            self.assertEqual(man["id"], "gl")
            db = sqlite3.connect(data / "kanton-gl" / "kanton-gl-de.sqlite")
            meta = dict(db.execute("SELECT key, value FROM meta"))
            self.assertEqual((meta["pkg_id"], meta["pkg_collection"], meta["schema"]), ("gl", "GS", str(build.SCHEMA_VERSION)))
            self.assertEqual(db.execute("SELECT code, name FROM categories").fetchall(), [("I", "Verfassung")])  # nur genutzte
            self.assertEqual(db.execute("SELECT category FROM laws").fetchone(), ("I",))
            self.assertEqual(json.loads((data / "kanton-gl" / "manifest.json").read_text()), man)
            again = build.write_package([rec], data / "zwei", name="x", lang="de", info=info, categories=[("I", "Verfassung"), ("II", "Leer")])
            self.assertEqual(again["content"], man["content"])
            rec.title = "Geändert"
            self.assertNotEqual(build.write_package([rec], data / "zwei", name="x", lang="de", info=info)["content"], man["content"])
            self.assertEqual((man["laws"], man["failed"], man["size"]), (1, 0, (data / "kanton-gl" / man["file"]).stat().st_size))


if __name__ == "__main__":
    unittest.main()
