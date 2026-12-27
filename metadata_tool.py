# -*- coding: utf-8 -*-
"""
Kernlogik für das Hörbuch-Metadaten-Tool.

Funktionen:
  * Dateinamen/Verzeichnisnamen auswerten -> Suchbegriff (Titel / Autor raten)
  * Metadaten-Suche im Internet (Google Books API, Fallback: iTunes Search API)
  * Cover herunterladen
  * MP3 nur mit Metadaten anreichern (keine Re-Kodierung)
  * M4A: Umbenennen nach M4B + Metadaten (keine Re-Kodierung)
  * M4B: Metadaten in-place setzen
  * Konvertierung MP3 -> M4B per ffmpeg (AAC 128 kbit/s) inkl. Metadaten/Cover
  * Mehrere MP3-Dateien eines Verzeichnisses zu einer M4B zusammenfügen
"""

import os
import re
import subprocess

import requests
from imageio_ffmpeg import get_ffmpeg_exe
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TIT2, TPE1
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover

__version__ = "1.1.0"

USER_AGENT = {"User-Agent": "HoerbuchMetadataTool/1.0 (Python)"}
REQUEST_TIMEOUT = 20  # Sekunden

# Stille-Entfernung (MP3): Konfiguration
SILENCE_NOISE_DB = -45       # Pegelschwelle: darunter gilt als Stille
SILENCE_MIN_INTERVAL = 0.5   # Stille-Intervalle ab dieser Länge (s) zählen
SILENCE_KEEP = 1.0           # erhaltene Stille je Ende (Sekunden)
SILENCE_MIN_TOTAL = 10.0     # Gesamt-Stille (vorne + hinten), ab der geschnitten wird


# ---------------------------------------------------------------------------
# 1) Dateinamen auswerten
# ---------------------------------------------------------------------------

_NOISE_PATTERNS = [
    r"\bUngek(?:ü|ue)urzt(?:e[nrs]?|cut)?\b",
    r"\bH[oö]rbuch\b",
    r"\bAudio(?:book)?\b",
    r"\bMP3\b",
    r"\bEnglish\b|\bGerman\b|\bDeutsch\b",
    r"\bLesung\b|\bgelesen von\b",
]


def parse_filename(path):
    """Extrahiert einen bereinigten Suchbegriff aus dem Dateinamen.

    Returns:
        (author_guess, title)  -- eines der beiden kann None sein.
    """
    name = os.path.splitext(os.path.basename(path))[0]

    # Track-Nummern-Präfix wie "0123 - ", "0123.", "0123_)" entfernen
    name = re.sub(r"^\s*\d{1,4}\s*[-._)]\s*", "", name)
    # Klammern-Zusätze wie [Ungekürzt], ( ungekuerzt ), {…} entfernen
    name = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]", " ", name)
    # Lese-/Sprachhinweise und anderes Rauschen entfernen
    for pat in _NOISE_PATTERNS:
        name = re.sub(pat, " ", name, flags=re.IGNORECASE)
    # Mehrfach-Leerzeichen und Trenner aufräumen
    name = re.sub(r"\s+", " ", name).strip(" -_")

    author_guess = None
    # "Autor - Titel" oder "Titel - Autor"? Häufigstes Muster: "Autor - Titel"
    parts = [p.strip() for p in re.split(r"\s+-\s+", name) if p.strip()]
    title = name
    if len(parts) == 2:
        first, second = parts
        # Zahlen am Zeilenende deuten eher auf "Titel - Folge/Kapitel" hin
        if re.search(r"\d+$", first):
            title = name
        else:
            author_guess, title = first, second

    return author_guess, title


# ---------------------------------------------------------------------------
# 1b) Dateitypen und Verzeichnis-Unterstützung
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = (".mp3", ".m4a", ".m4b")

_KIND_BY_EXT = {".mp3": "mp3", ".m4a": "m4a", ".m4b": "m4b"}


def file_kind(path):
    """Liefert für einen Pfad 'mp3', 'm4a' oder 'm4b' – sonst None."""
    return _KIND_BY_EXT.get(os.path.splitext(path)[1].lower())


_NATURAL_RE = re.compile(r"(\d+)")


def _natural_key(text):
    """Sortierschlüssel, Ziffernteile als Zahl ('Kapitel 2' vor 'Kapitel 10')."""
    return [int(p) if p.isdigit() else p.lower() for p in _NATURAL_RE.split(text)]


def collect_mp3_files(directory):
    """Alle MP3-Dateien eines Verzeichnisses, natürlich nach Dateinamen sortiert.

    Nicht-MP3-Dateien werden ignoriert. Rückgabe: absolute Pfade in
    Zusammenfügungs-Reihenfolge.
    """
    names = [n for n in os.listdir(directory)
             if n.lower().endswith(".mp3")
             and os.path.isfile(os.path.join(directory, n))]
    names.sort(key=_natural_key)
    return [os.path.join(os.path.abspath(directory), n) for n in names]


def unique_target_path(path):
    """Liefert eine nicht existierende Variante eines Pfades ('Name (1).ext', …)."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 1
    while True:
        candidate = "%s (%d)%s" % (base, n, ext)
        if not os.path.exists(candidate):
            return candidate
        n += 1


# ---------------------------------------------------------------------------
# 2) Suche im Internet
# ---------------------------------------------------------------------------

def search_google_books(query, max_results=10):
    """Sucht bei Google Books. Liefert normalisierte Trefferliste."""
    url = "https://www.googleapis.com/books/v1/volumes"
    resp = requests.get(url, params={"q": query, "maxResults": max_results},
                        headers=USER_AGENT, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    items = resp.json().get("items", [])

    results = []
    for item in items:
        info = item.get("volumeInfo", {})
        title = info.get("title")
        if not title:
            continue
        authors = info.get("authors") or ["Unbekannter Autor"]
        cover_url = None
        thumbnail = info.get("imageLinks", {}).get("thumbnail")
        if thumbnail:
            # http -> https und volle Größe (zoom=1 statt winzigem Thumbnail)
            cover_url = thumbnail.replace("http://", "https://")
            cover_url = re.sub(r"[&?]fife=[^&]*", "", cover_url)
            cover_url = re.sub(r"[&?]w\d+-h\d+", "", cover_url)
            if "zoom=" not in cover_url:
                cover_url += "&zoom=1"
        results.append({
            "title": title,
            "author": ", ".join(authors),
            "cover_url": cover_url,
            "source": "Google Books",
        })
    return results


def search_itunes(query, max_results=10):
    """Sucht bei iTunes (Apple Books / Hörbücher). Fallback zu Google Books."""
    results = []
    for media in ("audiobook", "podcast"):
        url = "https://itunes.apple.com/search"
        resp = requests.get(url, params={"term": query, "media": media,
                                         "limit": max_results},
                            headers=USER_AGENT, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        for item in resp.json().get("results", []):
            title = item.get("collectionName") or item.get("trackName")
            if not title:
                continue
            cover = item.get("artworkUrl100")
            if cover:
                cover = cover.replace("100x100", "600x600")
            results.append({
                "title": title,
                "author": item.get("artistName") or "Unbekannter Autor",
                "cover_url": cover,
                "source": "iTunes (%s)" % media,
            })
        if results:
            break  # Audiobook-Treffer genügen
    return results


def search(query):
    """Sucht Titel/Autor/Cover. Gibt (Trefferliste, Quelle/Fehlerinfo) zurück."""
    errors = []
    try:
        results = search_google_books(query)
        if results:
            return results, "Google Books"
        errors.append("Google Books: keine Treffer")
    except Exception as exc:  # Netzwerkfehler etc.
        errors.append("Google Books: %s" % exc)
    try:
        results = search_itunes(query)
        if results:
            return results, "iTunes"
        errors.append("iTunes: keine Treffer")
    except Exception as exc:
        errors.append("iTunes: %s" % exc)
    return [], "; ".join(errors) or "Keine Treffer"


# ---------------------------------------------------------------------------
# 3) Cover herunterladen
# ---------------------------------------------------------------------------

def _looks_like_image(data):
    return (data[:3] == b"\xff\xd8\xff"          # JPEG
            or data[:8] == b"\x89PNG\r\n\x1a\n"  # PNG
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


def download_cover(url):
    """Lädt ein Cover und liefert (bytes, None) oder (None, Fehlermeldung)."""
    if not url:
        return None, "Keine Cover-URL vorhanden"
    try:
        resp = requests.get(url, headers=USER_AGENT, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.content
        if not data:
            return None, "Cover-Datei ist leer"
        ctype = resp.headers.get("Content-Type", "")
        if "image" not in ctype and not _looks_like_image(data):
            return None, "Antwort ist kein Bild (%s)" % ctype
        return data, None
    except Exception as exc:
        return None, "Cover konnte nicht geladen werden: %s" % exc


def detect_image_format(data):
    """Erkennt JPEG/PNG/WEBP für die Weiterverarbeitung."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
# ---------------------------------------------------------------------------
# 4) MP3 anreichern (Metadaten + Cover, ohne Re-Kodierung)
# ---------------------------------------------------------------------------

def enrich_mp3(path, title, author, cover_bytes=None):
    """Schreibt Titel, Autor und optional Cover direkt in die MP3-Datei (ID3v2)."""
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()

    if title:
        tags["TIT2"] = TIT2(text=title)
    if author:
        tags["TPE1"] = TPE1(text=author)

    if cover_bytes:
        fmt = detect_image_format(cover_bytes)
        if fmt == "jpeg":
            tags["APIC"] = APIC(encoding=3, mime="image/jpeg",
                                type=3, desc="Cover", data=cover_bytes)
        elif fmt == "png":
            tags["APIC"] = APIC(encoding=3, mime="image/png",
                                type=3, desc="Cover", data=cover_bytes)
        # WEBP kann ID3 nicht verlässlich einbetten -> wird übersprungen,
        # statt die Datei zu beschädigen.

    tags.save(path, v2_version=3)  # ID3v2.3 = maximale Kompatibilität


def _encode_audio(ffmpeg, input_args, dst_path, bitrate, encoder,
                  duration, progress_callback):
    """Ein einzelner ffmpeg-Kodierungslauf; gibt den Prozess-Rückgabecode zurück.

    input_args: die ffmpeg-Argumente für die Eingabe(n), z. B. ["-i", quelle]
    oder ["-f", "concat", "-safe", "0", "-i", listdatei].
    """
    cmd = ([ffmpeg, "-y", "-hide_banner", "-nostats", "-progress", "pipe:1"]
           + list(input_args)
           + ["-vn",             # kein Video
              "-map", "0:a:0",   # nur der erste Audiokanal/Stream
              "-c:a", encoder,   # "aac_mf" (schnell) oder "aac" (Fallback)
              "-b:a", bitrate,   # 128 kbit/s: für Sprach-Hörbücher transparent
              "-movflags", "+faststart",
              dst_path])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    last_frac = 0.0
    if proc.stdout is not None:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms=") and duration:
                try:
                    seconds = int(line.split("=", 1)[1]) / 1000000
                    frac = min(seconds / duration, 1.0)
                    if frac - last_frac >= 0.01 and progress_callback:
                        last_frac = frac
                        progress_callback(frac)
                except ValueError:
                    pass
    return proc.wait()


def _encode_with_fallback(ffmpeg, input_args, dst_path, bitrate, duration,
                          progress_callback):
    """Kodierungslauf: erst "aac_mf" (schnell), bei Fehler nativer "aac".

    Gibt den tatsächlich verwendeten Encoder zurück. Schlägt beides fehl,
    wird die Teildatei entfernt und eine Exception ausgelöst.
    """
    returncode = -1
    for encoder in ("aac_mf", "aac"):
        returncode = _encode_audio(ffmpeg, input_args, dst_path, bitrate,
                                   encoder, duration, progress_callback)
        if returncode == 0:
            return encoder
    try:
        os.remove(dst_path)
    except OSError:
        pass
    raise RuntimeError("ffmpeg konnte die Kodierung nicht abschließen "
                       "(Fehlercode %d)" % returncode)


# ---------------------------------------------------------------------------
# 5) Konvertierung MP3 -> M4B
# ---------------------------------------------------------------------------

def convert_to_m4b(src_path, dst_path, title, author, cover_bytes=None,
                   bitrate="128k", progress_callback=None):
    """Konvertiert eine MP3-Datei nach M4B (AAC) und setzt Metadaten + Cover.

    Encoder-Wahl: zuerst "aac_mf" (Windows Media Foundation, ~3.5x schneller),
    bei Fehler automatisch Fallback auf den nativen "aac"-Encoder.

    progress_callback: optional, erhält Fortschritt 0.0..1.0.
    Returns: der tatsächlich verwendete Encoder-Name.
    """
    ffmpeg = get_ffmpeg_exe()

    # Länge für Fortschrittsanzeige ermitteln (falls möglich)
    duration = None
    try:
        duration = MP3(src_path).info.length
    except Exception:
        pass

    used_encoder = _encode_with_fallback(ffmpeg, ["-i", src_path], dst_path,
                                         bitrate, duration, progress_callback)
    if progress_callback:
        progress_callback(1.0)

    set_mp4_metadata(dst_path, title, author, cover_bytes)
    return used_encoder


def set_mp4_metadata(path, title, author, cover_bytes=None):
    """Schreibt Titel, Autor und optional ein Cover in eine M4A/M4B-Datei.

    Ein vorhandenes Cover bleibt erhalten, wenn kein neues Cover übergeben
    wird. Die Media-Kind wird auf Hörbuch gesetzt (Apple-Atom "stik",
    Wert 10 = Audiobook).
    """
    audio = MP4(path)
    if title:
        audio["\xa9nam"] = [title]
    if author:
        audio["\xa9ART"] = [author]
    if cover_bytes:
        fmt = detect_image_format(cover_bytes)
        mp4_fmt = {"jpeg": MP4Cover.FORMAT_JPEG,
                   "png": MP4Cover.FORMAT_PNG}.get(fmt)
        if mp4_fmt is not None:
            audio["covr"] = [MP4Cover(cover_bytes, imageformat=mp4_fmt)]
    audio["stik"] = [10]
    audio.save()


def rename_to_m4b(path, target=None):
    """Benennt eine M4A-Datei in .m4b um und gibt den (neuen) Pfad zurück.

    Die Datei wird NUR umbenannt, nicht konvertiert. Raises ValueError,
    wenn die Zieldatei bereits existiert oder es sich um keine M4A handelt.
    """
    if file_kind(path) != "m4a":
        raise ValueError("Nur M4A-Dateien können umbenannt werden: %s" % path)
    if target is None:
        target = os.path.splitext(path)[0] + ".m4b"
    if os.path.exists(target):
        raise ValueError("Zieldatei existiert bereits: %s" % target)
    os.rename(path, target)
    return target


def concat_mp3_to_m4b(file_list, dst_path, title, author, cover_bytes=None,
                      bitrate="128k", progress_callback=None):
    """Fügt mehrere MP3-Dateien zu einer M4B-Datei zusammen (ein AAC-Lauf).

    Die Dateien werden in der übergebenen Reihenfolge joined; die
    Einzeldateien bleiben unverändert. Für den ffmpeg-Concat-Demuxer wird
    eine temporäre Listdatei benötigt (wird wieder entfernt).

    Returns: der tatsächlich verwendete Encoder-Name.
    """
    if not file_list:
        raise ValueError("Keine Dateien zum Zusammenfügen übergeben")
    ffmpeg = get_ffmpeg_exe()

    # Gesamtlänge für die Fortschrittsanzeige ermitteln
    duration = 0.0
    for f in file_list:
        try:
            duration += MP3(f).info.length
        except Exception:
            pass
    duration = duration or None

    # Concat-Liste schreiben (absolute Pfade in Anführungszeichen, ' escapen)
    list_path = dst_path + ".concat-list.txt"
    lines = []
    for f in file_list:
        escaped = os.path.abspath(f).replace("'", "'\\''")
        lines.append("file '%s'" % escaped)
    with open(list_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    try:
        used = _encode_with_fallback(
            ffmpeg,
            ["-f", "concat", "-safe", "0", "-i", list_path],
            dst_path, bitrate, duration, progress_callback)
    finally:
        try:
            os.remove(list_path)
        except OSError:
            pass

    if progress_callback:
        progress_callback(1.0)
    set_mp4_metadata(dst_path, title, author, cover_bytes)
    return used


def make_output_path(src_path, extension):
    """Erzeugt den Ausgabepfad (gleicher Ordner, gleiche Basis, neue Endung)."""
    base = os.path.splitext(src_path)[0]
    return base + extension


# ---------------------------------------------------------------------------
# 6) Stille am Anfang/Ende entfernen (MP3, ohne Re-Kodierung)
# ---------------------------------------------------------------------------

def detect_silence(path, progress_callback=None):
    """Erkennt zusammenhängende Stille direkt am Datei-Anfang und -Ende.

    Liefert (vorne, hinten, dauer) in Sekunden. `vorne`/`hinten` sind die
    Längen der Stille unterhalb von SILENCE_NOISE_DB am Anfang bzw. Ende der
    Datei. `progress_callback` erhält optional den Fortschritt 0.0..1.0.
    """
    duration = None
    try:
        duration = MP3(path).info.length
    except Exception:
        pass

    cmd = [get_ffmpeg_exe(), "-hide_banner", "-nostats", "-progress", "pipe:1",
           "-i", path,
           "-af", "silencedetect=noise=%sdB:d=%s"
                  % (SILENCE_NOISE_DB, SILENCE_MIN_INTERVAL),
           "-vn", "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    starts, ends = [], []
    last_frac = 0.0
    if proc.stdout is not None:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms="):
                try:
                    sec = int(line.split("=", 1)[1]) / 1000000
                    if duration and progress_callback:
                        frac = min(sec / duration, 1.0)
                        if frac - last_frac >= 0.01:
                            last_frac = frac
                            progress_callback(frac)
                except ValueError:
                    pass
            elif "silence_start:" in line:
                try:
                    starts.append(float(line.split("silence_start:")[1].split()[0]))
                except (IndexError, ValueError):
                    pass
            elif "silence_end:" in line:
                try:
                    ends.append(float(line.split("silence_end:")[1].split()[0]))
                except (IndexError, ValueError):
                    pass
    proc.wait()

    # Anfangsstille: muss direkt bei ~0 beginnen
    vorne = 0.0
    if starts and ends and starts[0] <= 0.1:
        vorne = ends[0]

    # Endstille: muss (fast) bis zum Dateiende reichen
    hinten = 0.0
    if starts and duration:
        last_start = starts[-1]
        if len(ends) >= len(starts):
            last_end = ends[len(starts) - 1]
        else:
            last_end = duration  # offene Stille am Dateiende
        if last_end >= duration - 0.5:
            hinten = duration - last_start

    if progress_callback:
        progress_callback(1.0)
    return vorne, hinten, duration or 0.0


def trim_mp3_silence(path, backup_path, progress_callback=None):
    """Entfernt Stille am Anfang/Ende einer MP3-Datei – ohne Re-Kodierung.

    Erkennt zuerst die Stille (siehe detect_silence). Liegt die Gesamt-Stille
    unter SILENCE_MIN_TOTAL, wird NICHTS geändert und ein Ergebnis mit
    status="skipped" zurückgeliefert (Verhalten wie „Funktion aus").

    Sonst wird die Originaldatei nach `backup_path` umbenannt und unter dem
    ursprünglichen Pfad eine geschnittene Kopie erzeugt; je SILENCE_KEEP
    Sekunden Stille bleiben am Anfang und Ende erhalten. Der Schnitt erfolgt
    per Stream-Copy (keine Re-Kodierung, Qualität bleibt identisch).

    Returns:
        dict: "status" ("skipped"/"trimmed"), erkannte Längen ("leading",
        "trailing", "total"), entfernte Längen ("removed_front",
        "removed_back", "removed_total") und bei Erfolg "backup".
    """
    vorne, hinten, dauer = detect_silence(path, progress_callback)
    gesamt = vorne + hinten
    result = {
        "status": "skipped",
        "leading": vorne,
        "trailing": hinten,
        "total": gesamt,
        "removed_front": 0.0,
        "removed_back": 0.0,
        "removed_total": 0.0,
    }
    if gesamt < SILENCE_MIN_TOTAL:
        return result
    # Datei darf nicht (fast) nur aus Stille bestehen -> nichts Sinnvolles übrig
    if dauer and (dauer - gesamt) < 1.0:
        return result

    removed_front = max(0.0, vorne - SILENCE_KEEP)
    removed_back = max(0.0, hinten - SILENCE_KEEP)
    if removed_front + removed_back <= 0:
        return result  # nichts zu schneiden

    ffmpeg = get_ffmpeg_exe()
    os.rename(path, backup_path)
    try:
        cmd = [ffmpeg, "-y", "-hide_banner", "-nostats",
               "-ss", "%.3f" % removed_front, "-i", backup_path]
        if dauer:
            length = dauer - removed_back - removed_front
            if length > 0:
                cmd += ["-t", "%.3f" % length]
        cmd += ["-c", "copy", path]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(
                "ffmpeg konnte nicht schneiden (Code %d): %s"
                % (proc.returncode, (proc.stderr or "").strip()[-300:]))
    except Exception:
        # Sicherheitsnetz: Original wiederherstellen, falls möglich
        try:
            if os.path.exists(backup_path):
                if os.path.exists(path):
                    os.remove(path)  # unvollständige Teilausgabe verwerfen
                os.rename(backup_path, path)
        except OSError:
            pass
        raise

    result["status"] = "trimmed"
    result["backup"] = backup_path
    result["removed_front"] = removed_front
    result["removed_back"] = removed_back
    result["removed_total"] = removed_front + removed_back
    return result