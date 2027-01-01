"""Release: ausgefallene Kantone aus dem letzten Stand übernehmen oder weglassen."""

import contextlib
import gzip
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release  # noqa: E402


def package(folder: Path, name: str, failed: int = 0) -> dict:
    raw = name.encode()
    m = {"id": name.removeprefix("kanton-"), "title": name, "file": f"{name}-de.sqlite", "sha256": hashlib.sha256(raw).hexdigest(),
         "size": len(raw), "laws": 1, "failed": failed, "built": "2026-01-02T00:00:00", "content": name}
    (folder / name).mkdir(parents=True)
    (folder / name / m["file"]).write_bytes(raw)
    (folder / name / "manifest.json").write_text(json.dumps(m))
    return m


class ReleaseTests(unittest.TestCase):
    def run_release(self, loaded: dict[str, int], old: list[str] = ()) -> tuple[list[str], str]:
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(release.subprocess, "run"), \
                mock.patch.object(release, "write_online") as online, \
                mock.patch.object(release, "compact", lambda full, small, online: small.write_bytes(b"kompakt " + full.read_bytes())):
            t = Path(t)
            for name, failed in loaded.items():
                package(t / "recht", name, failed)
            entries = [package(t / "vorher", n) for n in old]
            (t / "alt").mkdir()
            for e in entries:
                (t / "alt" / (e["file"] + ".gz")).write_bytes(gzip.compress(e["title"].encode()))
            if entries:
                (t / "alt/katalog.json").write_text(json.dumps(entries))
            release.main(t / "recht", t / "release", ["ag", "be", "gl", "lu", "zg"], t / "alt")
            ids = [m["id"] for m in json.loads((t / "release/katalog.json").read_text())]
            self.assertEqual(len(list((t / "release").glob("*.gz"))), 2 * len(ids))
            small = json.loads((t / "release/katalog-4.json").read_text())
            self.assertEqual([m["id"] for m in small], ids)
            self.assertEqual([c.args[1] for c in online.call_args_list], ["bund-de"])
            self.assertEqual([m["id"] for m in small if m["content"].endswith("+online=41,42")], ["bund"])
            for m in small:
                raw = gzip.decompress((t / "release" / (m["file"] + ".gz")).read_bytes())
                self.assertEqual((raw, m["schema"], m["size"]), (b"kompakt " + m["title"].encode(), "4", len(raw)))
                self.assertEqual(m["sha256"], hashlib.sha256(raw).hexdigest())
            return ids, (t / "release.md").read_text()

    FULL = {"bund": 0, "kanton-ag": 0, "kanton-be": 0, "kanton-gl": 0, "kanton-lu": 0, "kanton-zg": 0}

    def test_complete(self):
        ids, notes = self.run_release(self.FULL)
        self.assertEqual(ids, ["bund", "ag", "be", "gl", "lu", "zg"])
        self.assertNotIn("nicht erreichbar", notes)

    def test_missing_canton(self):
        without = {k: v for k, v in self.FULL.items() if k != "kanton-be"}
        ids, notes = self.run_release(without)
        self.assertNotIn("be", ids)
        self.assertIn("Bern war nicht erreichbar und fehlt.", notes)
        ids, notes = self.run_release(without, old=["bund", "kanton-be"])
        self.assertIn("be", ids)
        self.assertIn("Stand vom 2026-01-02", notes)
        self.assertNotIn("be", self.run_release({**self.FULL, "kanton-be": 2})[0])  # unvollständig zählt als ausgefallen

    def test_abort(self):
        with self.assertRaises(SystemExit):
            self.run_release({**self.FULL, "bund": 1}, old=["bund"])
        with self.assertRaises(SystemExit):
            self.run_release({"bund": 0, "kanton-gl": 0})

    def test_missing_laws(self):
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(release, "write_online"), \
                mock.patch.object(release, "compact", lambda a, b, online: b.write_bytes(b"")):
            t = Path(t)
            m = package(t / "recht", "bund")
            path = t / "recht/bund/manifest.json"
            path.write_text(json.dumps({**m, "laws": 100, "missing": ["941.10"]}))
            release.main(t / "recht", t / "release", [])
            self.assertIn("SR 941.10", (t / "release.md").read_text())
            path.write_text(json.dumps({**m, "laws": 100, "missing": ["1", "2", "3"]}))
            with self.assertRaises(SystemExit):
                release.main(t / "recht", t / "release", [])


if __name__ == "__main__":
    unittest.main()
