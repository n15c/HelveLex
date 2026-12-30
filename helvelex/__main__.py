"""Kommandozeile: python -m helvelex build | canton GL  (siehe README)"""

import argparse
from pathlib import Path

from .build import build, build_cantons
from .lexwork import CANTONS


def main() -> None:
    p = argparse.ArgumentParser(prog="helvelex", description="Bundesrecht und kantonales Recht laden")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="Bundesrecht laden")
    b.add_argument("--out", type=Path, default=Path("recht/bund"), help="Zielordner")
    b.add_argument("--lang", default="de", choices=["de", "fr", "it"])
    b.add_argument("--workers", type=int, default=8, help="parallele Downloads")
    b.add_argument("--sr", action="append", help="nur diese SR-Nummer(n), z.B. --sr 220 --sr 210")
    b.add_argument("--limit", type=int, help="nur die ersten N Erlasse (zum Testen)")
    b.add_argument("--include-international", action="store_true",
                   help="auch Staatsverträge (SR 0.x), Vereinbarungen und Genehmigungsbeschlüsse aufnehmen")
    b.add_argument("--cache", type=Path, help="Cache-Ordner für XML-Dateien")
    b.add_argument("--full-refresh", action="store_true", help="alle Fassungen neu nachschlagen statt nur Änderungen")
    k = sub.add_parser("canton", help="kantonale Gesetzessammlungen (LexWork) laden")
    k.add_argument("codes", nargs="+", metavar="KANTON", help=f"Kantonskürzel oder «all» ({', '.join(sorted(CANTONS))})")
    k.add_argument("--out", type=Path, default=Path("recht"), help="Datenordner; Pakete landen in kanton-<code>/")
    k.add_argument("--workers", type=int, default=3, help="parallele Abrufe pro Kanton")
    k.add_argument("--parallel", type=int, default=4, help="Kantone gleichzeitig")
    k.add_argument("--limit", type=int, help="nur die ersten N Erlasse pro Kanton (zum Testen)")
    k.add_argument("--cache", type=Path, help="Cache-Ordner (darin pro Kanton ein Unterordner)")
    a = p.parse_args()
    if a.cmd == "canton":
        codes = sorted(CANTONS) if [c.lower() for c in a.codes] == ["all"] else [c.upper() for c in a.codes]
        unknown = [c for c in codes if c not in CANTONS]
        if unknown:
            p.error(f"unbekannte Kantone: {', '.join(unknown)}")
        results = build_cantons(codes, a.out, parallel=a.parallel, workers=a.workers, cache_root=a.cache, limit=a.limit)
        if all(r.startswith("FEHLER") for r in results.values()):
            raise SystemExit(1)
    if a.cmd == "build":
        build(a.out, lang=a.lang, workers=a.workers, only_sr=a.sr, limit=a.limit,
              include_international=a.include_international, cache=a.cache, full_refresh=a.full_refresh)


if __name__ == "__main__":
    main()
