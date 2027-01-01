"""Packt die geladenen Sammlungen für ein Release: <name>.sqlite.gz und katalog.json.

Der Bund muss vollständig geladen sein. Erlasse, die Fedlex nicht als XML anbietet, stehen in den Angaben zum Release. Ist ein Kanton nicht erreichbar oder unvollständig, gilt sein Stand aus dem letzten Release;
gibt es keinen, fehlt der Kanton. Fallen mehr als MAX_MISSING Kantone aus, liegt es eher an uns: Abbruch.

Aufruf: python scripts/release.py <Ordner mit den Sammlungen> <Zielordner> [Ordner mit katalog.json des letzten Release]
"""

import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helvelex import CANTONS  # noqa: E402

MAX_MISSING = 3
MAX_MISSING_LAWS = 0.02  # Anteil geltender Bundeserlasse, die ohne XML-Fassung fehlen dürfen


def manifest(src: Path, name: str) -> dict:
    p = src / name / "manifest.json"
    return json.loads(p.read_text()) if p.exists() else {"failed": "alle", "laws": 0}


def incomplete(m: dict) -> bool:
    return bool(m["failed"]) or not m["laws"]


def previous(old: Path | None, name: str) -> tuple[dict, bytes] | None:
    """Eintrag und gepackte Datei aus dem letzten Release, falls vorhanden und unversehrt."""
    if not old or not (old / "katalog.json").exists():
        return None
    entry = next((m for m in json.loads((old / "katalog.json").read_text()) if name.endswith(m["id"])), None)
    if not entry:
        return None
    path = old / (entry["file"] + ".gz")
    if not path.exists():
        subprocess.run(["gh", "release", "download", "--pattern", path.name, "--dir", str(old)], check=True)
    packed = path.read_bytes()
    return (entry, packed) if hashlib.sha256(gzip.decompress(packed)).hexdigest() == entry["sha256"] else None


def main(src: Path, out: Path, codes: list[str], old: Path | None = None) -> None:
    # Unvollständige Kantone einmal wiederholen: Geladenes liegt im Cache, nur das Fehlende wird neu geholt
    again = [c for c in codes if incomplete(manifest(src, f"kanton-{c}"))]
    if again:
        print("Zweiter Versuch:", *again, flush=True)
        subprocess.run([sys.executable, "-B", "-m", "helvelex", "canton", *again, "--out", str(src.resolve())], cwd=ROOT, check=False)
    found = {n: manifest(src, n) for n in ["bund"] + [f"kanton-{c}" for c in codes]}
    missing = [n for n, m in found.items() if incomplete(m)]
    if "bund" in missing or len(missing) > MAX_MISSING:
        sys.exit("Nicht vollständig geladen: " + ", ".join(missing))
    gaps = found["bund"].get("missing", [])
    if len(gaps) > MAX_MISSING_LAWS * found["bund"]["laws"]:
        sys.exit(f"Zu viele Bundeserlasse ohne Fassung ({len(gaps)}): " + ", ".join(gaps))
    out.mkdir(parents=True, exist_ok=True)
    catalog, notes = [], []
    if gaps:
        notes.append("Im Bundesrecht fehlen Erlasse, die Fedlex noch nicht als XML anbietet: SR " + ", ".join(gaps) + ".")
        print(f"::warning::{notes[-1]}")
    for name, m in found.items():
        if name in missing:
            canton = CANTONS[name.removeprefix("kanton-").upper()]["name"]
            if last := previous(old, name):
                entry, packed = last
                (out / (entry["file"] + ".gz")).write_bytes(packed)
                catalog.append(entry)
                notes.append(f"{canton} war nicht erreichbar, enthalten ist der Stand vom {entry['built'][:10]}.")
            else:
                notes.append(f"{canton} war nicht erreichbar und fehlt.")
            print(f"::warning::{notes[-1]}")
            continue
        packed = gzip.compress((src / name / m["file"]).read_bytes(), 9, mtime=0)
        (out / (m["file"] + ".gz")).write_bytes(packed)
        catalog.append({**m, "gz_size": len(packed)})
        print(f"{m['title']}: {m['laws']} Erlasse, {m['size'] / 1e6:.1f} MB, gepackt {len(packed) / 1e6:.1f} MB")
    (out / "katalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
    text = f"Bundesrecht und {len(catalog) - 1} Kantone. Übersicht in katalog.json."
    (out.parent / "release.md").write_text("\n\n".join([text, *notes]) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sorted(c.lower() for c in CANTONS),
         Path(sys.argv[3]) if len(sys.argv) > 3 else None)
