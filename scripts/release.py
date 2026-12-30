"""Packt die geladenen Sammlungen für ein Release: <name>.sqlite.gz und katalog.json. Bricht ab, wenn etwas fehlt.

Aufruf: python scripts/release.py <Ordner mit den Sammlungen> <Zielordner>
"""

import gzip
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helvelex import CANTONS  # noqa: E402


def manifest(src: Path, name: str) -> dict:
    p = src / name / "manifest.json"
    return json.loads(p.read_text()) if p.exists() else {"failed": "alle", "laws": 0}


def incomplete(m: dict) -> bool:
    return bool(m["failed"]) or not m["laws"]


def main(src: Path, out: Path, codes: list[str]) -> None:
    # Unvollständige Kantone einmal wiederholen: Geladenes liegt im Cache, nur das Fehlende wird neu geholt
    again = [c for c in codes if incomplete(manifest(src, f"kanton-{c}"))]
    if again:
        print("Zweiter Versuch:", *again, flush=True)
        subprocess.run([sys.executable, "-B", "-m", "helvelex", "canton", *again, "--out", str(src.resolve())], cwd=ROOT, check=False)
    found = {n: manifest(src, n) for n in ["bund"] + [f"kanton-{c}" for c in codes]}
    errors = [f"{n}: {m['failed']} Erlasse konnten nicht geladen werden" for n, m in found.items() if incomplete(m)]
    if errors:
        sys.exit("\n".join(errors))
    out.mkdir(parents=True, exist_ok=True)
    catalog = []
    for name, m in found.items():
        packed = gzip.compress((src / name / m["file"]).read_bytes(), 9, mtime=0)
        (out / (m["file"] + ".gz")).write_bytes(packed)
        catalog.append({**m, "gz_size": len(packed)})
        print(f"{m['title']}: {m['laws']} Erlasse, {m['size'] / 1e6:.1f} MB, gepackt {len(packed) / 1e6:.1f} MB")
    (out / "katalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sorted(c.lower() for c in CANTONS))
