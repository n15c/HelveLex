# Kantonales Recht

Stand: 18 Kantone mit LexWork sind eingebunden (AG, AI, AR, BE, BL, BS, FR, GL, LU, NW, OW, SG, SH, SO, TG, UR, VS, ZG).
Jeder Kanton ist ein eigenes Paket. Konfiguration: `CANTONS` in
`helvelex/lexwork.py`; alle laden: `python -m helvelex canton all --out recht`.

## Kantone und Quellen

| Kanton | Sammlung | Adresse | Verfassung im SR |
|---|---|---|---|
| AG | SAR | gesetzessammlungen.ag.ch | 131.227 |
| AI | GS | ai.clex.ch | 131.224.2 |
| AR | bGS | ar.clex.ch (bgs.ar.ch leitet weiter) | 131.224.1 |
| BE | BSG | www.belex.sites.be.ch | 131.212 |
| BL | SGS | bl.clex.ch | 131.222.2 |
| BS | SG | www.gesetzessammlung.bs.ch | 131.222.1 |
| FR | SGF | bdlf.fr.ch (deutsche Fassungen vorhanden) | 131.219 |
| GL | GS | gesetze.gl.ch | 131.217 |
| LU | SRL | srl.lu.ch | 131.213 |
| NW | NG | gesetze.nw.ch | 131.216.2 |
| OW | GDB | gdb.ow.ch | 131.216.1 |
| SG | sGS | www.gesetzessammlung.sg.ch | 131.225 |
| SH | SHR | rechtsbuch.sh.ch | 131.223 |
| SO | BGS | bgs.so.ch | 131.221 |
| TG | RB | www.rechtsbuch.tg.ch | 131.228 |
| UR | RB | rechtsbuch.ur.ch | 131.214 |
| VS | SGS | lex.vs.ch (deutsche Fassungen vorhanden) | 131.232 |
| ZG | BGS | bgs.zg.ch | 131.218 |

**Bern** nimmt aus Rechenzentren keine Verbindungen an (geprüft am 30.12.2026). Aus einem normalen Schweizer Netz lässt sich der Kanton
mit `helvelex canton BE` selbst laden, in den Releases fehlt er vorläufig.

Noch nicht dabei:
- **GR** (gr-lex.gr.ch, LexWork): Der Server nimmt aus Rechenzentren keine Verbindungen an, deshalb lässt sich der Kanton nicht automatisch laden.
- **JU** (rsju.jura.ch) und **NE** (rsn.ne.ch): andere Systeme, keine LexWork-Schnittstelle.
- **ZH**, **GE**, **VD**, **TI**, **SZ**: eigene Systeme; brauchen je einen eigenen Adapter.

Weggelassen werden pro Kanton Erlasstypen, deren Name auf Verträge hinweist («Staatsverträge», «Interkantonale
Vereinbarungen/Verträge», «Internationale Verträge», «Andere Verträge», «Rahmenverträge», «Konventionen»; die
Typ-Nummern unterscheiden sich je Kanton), Erlasse mit Vertrags- oder Konkordatstitel und reine PDF-Dokumente.

## Quelle

Die 18 Kantone führen ihre Sammlung mit LexWork. Dessen JSON-Schnittstelle ist ohne Anmeldung erreichbar, aber nicht offiziell
dokumentiert und kann sich ändern:

- `/api/de/texts_of_law/lightweight_index`: alle Erlasse mit der ID der aktuellen Fassung
- `/api/de/systematic_categories` und `/api/de/text_of_law_types`
- `/api/de/texts_of_law/<Nr>/show_as_json`: ein Erlass mit Gliederung, Artikeln und Absätzen

Ein Erlass wird nur neu geladen, wenn sich die ID seiner Fassung ändert. Ohne Änderung fragt ein Lauf pro Kanton nur diese Listen ab.

## Einschränkungen

- Fussnoten und Änderungsverlauf der Kantone sind noch nicht übernommen.
- Viele Kantone führen Anhänge nur als PDF. Sie stehen als Links in `laws.annexes`.
- Freiburg und Wallis sind nur auf Deutsch enthalten.

## Einen Kanton ergänzen

- **Mit LexWork:** Eintrag in `CANTONS` (`helvelex/lexwork.py`) genügt.
- **Mit eigenem System:** ein Modul wie `helvelex/lexwork.py`, das Erlasse als `akn.Law` liefert, und eine Funktion wie `build_canton`
  in `helvelex/build.py`. Datenbank und Paketformat bleiben gleich.

Vor einer regelmässigen Abfrage die Nutzungsbedingungen des Portals prüfen.
