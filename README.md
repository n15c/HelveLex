# HelveLex

Geltendes Schweizer Recht von Bund und Kantonen als durchsuchbare SQLite-Datenbanken.

*Swiss federal and cantonal law in force as full-text searchable SQLite databases (German). Python library plus ready-made data as [releases](https://github.com/n15c/HelveLex/releases).*

> **Kein amtliches Angebot.** Massgebend ist allein die amtliche Veröffentlichung von Bund und Kantonen. Die Daten können
> Fehler enthalten oder veraltet sein.

## Was enthalten ist

- **Bund:** das Landesrecht der Systematischen Rechtssammlung (SR 1–9) von [Fedlex](https://www.fedlex.admin.ch), mit Fussnoten
  und Anhängen. Staatsverträge (SR 0.x), Vereinbarungen und reine Genehmigungsbeschlüsse fehlen bewusst.
- **18 Kantone:** AG, AI, AR, BE, BL, BS, FR, GL, LU, NW, OW, SG, SH, SO, TG, UR, VS, ZG. Es fehlen interkantonale Verträge und
  Erlasse, die nur als PDF vorliegen.
- **Bern** fehlt vorläufig in den Releases, weil der Kanton Rechenzentren sperrt. Selbst laden geht.
- **Noch nicht dabei:** GE, GR, JU, NE, SZ, TI, VD, ZH. Warum, steht in [docs/kantonales-recht.md](docs/kantonales-recht.md).

## Fertige Daten herunterladen

Unter [Releases](https://github.com/n15c/HelveLex/releases/latest) liegt je Sammlung eine Datei `<name>.sqlite.gz`, dazu `katalog.json`
mit Stand, Anzahl Erlasse und Prüfsummen. Geprüft wird wöchentlich, ein neues Release entsteht nur, wenn sich ein Erlass geändert hat.
Aufbewahrt werden die letzten drei. Bietet Fedlex einen geltenden Erlass nicht als XML an, steht er in `katalog.json` unter `missing` und in den Angaben zum Release. War ein Kanton nicht erreichbar, enthält das Release seinen letzten vollständigen Stand oder lässt ihn weg;
das steht dann in den Angaben zum Release.

Von jeder Sammlung gibt es zusätzlich eine kompakte Fassung `<name>-kompakt.sqlite.gz`, aufgeführt in `katalog-4.json`. Entpackt ist sie
rund ein Drittel so gross (Bund 70 statt 212 MB) und für Apps gedacht. Gelesen wird sie wie in [`helvelex/compact.py`](helvelex/compact.py) beschrieben.
Die Erlasse zu Schule (SR 41) sowie Wissenschaft und Forschung (SR 42) stehen dort nur mit Nummer, Kürzel und Titel. Ihr Text lässt sich
einzeln aus `bund-de-online.bin` abrufen, siehe [`helvelex/online.py`](helvelex/online.py). Die gewöhnliche Fassung enthält weiterhin alles.

```bash
curl -LO https://github.com/n15c/HelveLex/releases/latest/download/bund-de.sqlite.gz
gunzip bund-de.sqlite.gz
sqlite3 bund-de.sqlite "SELECT l.abbr, a.label, a.heading FROM articles_fts f
  JOIN articles a ON a.id = f.rowid JOIN laws l ON l.id = a.law_id
  WHERE articles_fts MATCH 'hausfriedensbruch' LIMIT 5"
```

## Selbst laden

Python 3.10 oder neuer, sonst nichts.

```bash
pip install git+https://github.com/n15c/HelveLex

helvelex build --out recht/bund --sr 220 --sr 210   # nur OR und ZGB, zum Ausprobieren
helvelex build --out recht/bund                     # ganzer Bund
helvelex canton GL BE --out recht                   # einzelne Kantone
helvelex canton all --out recht                     # alle 18
```

```python
from pathlib import Path
import helvelex

m = helvelex.fetch_federal(Path("recht/bund"))
m = helvelex.fetch_canton("GL", Path("recht"))
r = helvelex.fetch_cantons(list(helvelex.CANTONS), Path("recht"))
```

`m["failed"]` zählt Erlasse, die sich nicht laden liessen. Ist der Wert nicht 0, ist die Datenbank unvollständig.

Bitte schone die Server: Nimm wenn möglich die fertigen Daten. Heruntergeladenes liegt in `~/.cache/helvelex`, spätere Läufe holen nur
Erlasse mit neuer Fassung. Lass den Cache deshalb stehen.

## Aufbau der Datenbank

| Tabelle | Inhalt |
|---|---|
| `laws` | Erlasse: Nummer (`sr`), Kürzel, Titel, Datum, Link zur amtlichen Quelle, Anhänge als Links |
| `toc` | Gliederung mit Titeln und erstem Artikel |
| `articles` | Artikel: Bezeichnung, Überschrift, Randtitel, HTML, reiner Text, Fussnoten |
| `articles_fts` | Volltextindex (FTS5) über Überschrift und Text, ohne Rücksicht auf Akzente |
| `categories` | Hauptgruppen der Systematik |
| `meta` | Angaben zur Sammlung, Schemaversion, Bauzeit |

Das genaue Schema steht in [`helvelex/build.py`](helvelex/build.py). Ändert es sich, steigt `meta.schema`. Die kompakte Fassung hat Schema 4: `articles.body` ersetzt HTML, Text und Fussnoten, der Volltextindex ist derselbe.

## Mitmachen

Fehler im Text und fehlende Erlasse bitte als [Issue](https://github.com/n15c/HelveLex/issues) melden, mit Nummer des Erlasses und Link zur
amtlichen Fassung. Willkommen sind besonders Anbindungen für die fehlenden Kantone.

```bash
python -m unittest discover -s tests
```

## Lizenz

Der Code steht unter der [MIT-Lizenz](LICENSE). Erlasse sind nach Art. 5 des Urheberrechtsgesetzes (SR 231.1) nicht urheberrechtlich
geschützt. HelveLex steht in keiner Verbindung zu Bund, Kantonen oder Sitrox, dem Hersteller von LexWork.
