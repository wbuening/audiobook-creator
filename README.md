# Audiobook Creator

Python-Programm mit grafischer Oberfläche (Tkinter), das Hörbücher aus
MP3-, M4A- oder M4B-Dateien ausliest, den Titel aus dem Datei- bzw.
Verzeichnisnamen ableitet, im Internet nach dem korrekten Titel, dem Autor
und dem Cover sucht und die Datei je nach Eingabetyp nur mit diesen
Metadaten anreichert, zu M4B konvertiert oder mehrere MP3-Dateien zu einer
M4B zusammenfügt.

*In English: a small Tkinter GUI that reads audiobook files (MP3, M4A, M4B
or a folder of MP3 chapters), looks up title, author and cover online
(Google Books / iTunes – no API key required), and either enriches the
metadata in place or converts/concatenates the result into an M4B
audiobook.*

**Aktuelle Version:** 1.1.0

## Funktionen

1. **Eingabe wählen** über den Dialog – unterstützt werden:
   - **Audio-Datei:** MP3, M4A oder M4B
   - **Verzeichnis:** alle MP3-Dateien darin werden zu einer gemeinsamen
     M4B-Datei verarbeitet
2. **Datei-/Verzeichnisnamen auswerten** – Track-Nummern, Klammerzusätze
   (z. B. `[Ungekürzt]`) und Sprachhinweise werden entfernt,
   `Autor - Titel` wird erkannt. Bringt der Dateiname keine Treffer,
   sucht das Programm automatisch noch einmal über den Überordner-Namen
   (hilft bei kryptischen Namen wie `2026-02-17 23.33.20.mp3`)
3. **Internetsuche** nach Titel, Autor und Cover
   (Quelle: Google Books API, Fallback: iTunes/Apple-Books-Suche – beide ohne
   API-Key kostenlos nutzbar)
4. **Vorschau & Korrektur** – Cover-Bild, Titel und Autor werden angezeigt und
   können manuell bearbeitet werden. Beim Verzeichnis-Modus wird die
   Zusammenfügungs-Reihenfolge (natürliche Sortierung: `2` vor `10`)
   angezeigt
5. **Ausgabe wählen** (abhängig von der Eingabe):
   - **MP3-Eingabe:**
     - **MP3:** Die Datei wird **nur** mit Metadaten (Titel, Autor, Cover)
       angereichert – keine Re-Kodierung, die Audioqualität bleibt identisch.
     - **M4B:** Konvertierung zu AAC mit **128 kbit/s** (für Sprach-Hörbücher
       qualitätserhaltend) inkl. eingebettetem Cover und Hörbuch-Metadaten
       (`©nam`, `©ART`, `covr`, `stik=10`). Die Originaldatei bleibt erhalten;
       die neue `.m4b` entsteht im selben Ordner. Die Kodierung nutzt den
       schnellen Media-Foundation-Encoder (`aac_mf`, ~60× Echtzeit); steht er
       nicht zur Verfügung, wird automatisch auf den Standard-AAC-Encoder
       zurückgefallen.
     - **Optional – Stille entfernen:** Eine Checkbox (nur bei MP3-Eingabe)
       schneidet vorhandene Stille am Anfang und Ende der MP3-Datei weg; es
       bleiben je **1 Sekunde** Stille erhalten. Geschnitten wird nur, wenn
       insgesamt **mindestens 10 Sekunden** Stille (vorne + hinten) vorliegen –
       sonst passiert nichts (Verhalten wie „Funktion aus"). Der Schnitt
       erfolgt **ohne Re-Kodierung** (Qualität bleibt identisch). Die
       Originaldatei wird mit Suffix **`_original`** gesichert, die geschnittene
       Datei trägt den ursprünglichen Namen; im Ergebnis wird die entfernte
       Stille-Länge ausgegeben.
   - **M4A-Eingabe:** Die Datei wird **umbenannt** (`.m4a` → `.m4b`) und erhält
     die Metadaten – **keine Re-Kodierung**, die Qualität bleibt 1:1.
     Existiert die Zieldatei schon, wird nach Überschreiben /
     neuem Namen / Abbrechen gefragt. Eine Umwandlung nach MP3 ist nicht
     möglich (die Option ist deaktiviert).
   - **M4B-Eingabe:** Die Metadaten werden **in-place** geschrieben (vorhandene
     Covers bleiben erhalten, wenn kein neues gefunden wird). Auch hier ist
     MP3-Ausgabe nicht möglich.
   - **Verzeichnis:** Alle enthaltenen MP3-Dateien werden in natürlich
     sortierter Reihenfolge **zu einer M4B-Datei** zusammengefügt und erhalten
     Metadaten + Cover. Name: `<Verzeichnisname>.m4b`, angelegt im Verzeichnis
     selbst. Die Einzeldateien bleiben unverändert. Der Suchbegriff wird aus
     dem Verzeichnisnamen abgeleitet.

## Voraussetzungen

- Python 3.8+ (getestet mit 3.9)
- Pakete: `pip install -r requirements.txt`
  (`imageio-ffmpeg` bringt die ffmpeg-Binary mit – es muss **kein** separates
  ffmpeg installiert sein)

## Start

```
python audiobook_creator.py
```

## Tests

```
python tests/test_metadata.py   # Kernlogik: Parsing, Metadaten, Konvertierung (inkl. ffmpeg)
python tests/test_gui_flow.py   # GUI-Ablauf für MP3-Eingabe (benötigt Internet)
python tests/test_gui_dir.py    # GUI-Ablauf für Verzeichnis-Modus (offline)
```

Die GitHub-Actions-CI (`.github/workflows/tests.yml`) führt bei jedem Push
`test_metadata.py` unter Windows aus.

## Dateien

| Datei/Ordner | Inhalt |
|---|---|
| `audiobook_creator.py` | Grafische Oberfläche (Startpunkt) |
| `metadata_tool.py` | Kernlogik: Parsing, Websuche, Cover, Metadaten, Konvertierung |
| `tests/` | Funktionstests (siehe oben) |
| `requirements.txt` | Python-Abhängigkeiten mit getesteten Versionen |
| `icon.ico` | Programm-Icon |
| `Audiobook-Creator.spec` | PyInstaller-Baukasten (für rebuilds) |
| `.github/workflows/tests.yml` | CI-Konfiguration (Tests bei jedem Push) |

## Windows-Exe erstellen (neu bauen)

```
pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed ^
  --name "Audiobook-Creator" --icon icon.ico ^
  --collect-all imageio_ffmpeg audiobook_creator.py
```

`--collect-all imageio_ffmpeg` ist wesentlich – sie bettet die ffmpeg-Binary ein.
Alternativ einfach `pyinstaller Audiobook-Creator.spec` ausführen (enthält
dieselben Optionen).

**Selbsttest der fertigen Exe** (prüft ohne GUI, ob ffmpeg/M4B-Konvertierung in
der Exe funktionieren; Bericht in `%TEMP%\hb_selftest.log`):

```
dist\Audiobook-Creator.exe --selftest
```

**Hinweis:** Die Exe ist unsigniert – Windows SmartScreen oder Virenscanner
können trotzdem warnen („Unbekannter Herausgeber"). Das ist bei PyInstaller-
Builds üblich.

**Achtung:** Älter gebaute Exes (z. B. unter dem alten Namen
`Hoerbuch-Metadaten-Konverter.exe`) enthalten nicht die neuesten Funktionen
(M4A/M4B-Eingabe, Verzeichnis-Modus) – bei Bedarf mit dem obigen Befehl neu
bauen oder direkt `python audiobook_creator.py` starten.

## Hinweise

- Google Books und iTunes werden ohne Schlüssel verwendet; ist kein
  Internet verfügbar, können Titel/Autor manuell eingetragen werden.
- Covers werden in JPEG oder PNG in die Dateien eingebettet.
- Bei der M4B-Konvertierung zeigt die Fortschrittsleiste den Stand an.
- **Konvertierungsgeschwindigkeit:** Mit `aac_mf` (Windows Media Foundation)
  werden rund 60× Echtzeit erreicht – ein 9-stündiges Hörbuch dauert damit
  etwa 8–9 Minuten statt ~30 Minuten (mit dem nativen Encoder). Die Ausgabe
  ist identisch (AAC, 128 kbit/s).

## Lizenz

MIT-Lizenz – siehe [LICENSE](LICENSE).