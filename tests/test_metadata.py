# -*- coding: utf-8 -*-
"""Schneller Funktionstest für metadata_tool (ohne GUI)."""
import io
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image
from imageio_ffmpeg import get_ffmpeg_exe
from mutagen.id3 import ID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

import metadata_tool as mt

TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_tmp")
if os.path.isdir(TMP):  # Altbestände entfernen -> Test ist wiederholbar
    shutil.rmtree(TMP)
os.makedirs(TMP, exist_ok=True)
ok = True


def check(label, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        ok = False


# 0) Versionsnummer
check("Versionsnummer '%s' (Schema X.Y.Z)" % mt.__version__,
      bool(re.match(r"^\d+\.\d+\.\d+$", mt.__version__)))

# 1) Dateinamen-Parsing
cases = [
    (r"D:\Hörbücher\0123 - Die drei Fragezeichen - Folge 42 [Ungekürzt].mp3",
     "Die drei Fragezeichen - Folge 42"),
    (r"C:\tmp\JK Rowling - Harry Potter 01.mp3", "JK Rowling - Harry Potter 01"),
    (r"C:\tmp\Der Herr der Ringe (Ungekürzte Lesung).mp3", "Der Herr der Ringe"),
]
for path, expected_fragment in cases:
    author, title = mt.parse_filename(path)
    full = (author + " " + title) if author else title
    check("parse_filename(%r) -> %r" % (os.path.basename(path), full),
          expected_fragment.replace(" - ", " ") in full.replace(" - ", " ")
          or expected_fragment in full)

# 2) Test-MP3 erzeugen (8 Sekunden Sinuston)
mp3_path = os.path.join(TMP, "0001 - Test Hörbuch - Ungekürzt.mp3")
ffmpeg = get_ffmpeg_exe()
subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
                "-codec:a", "libmp3lame", "-b:a", "128k", mp3_path], check=True)
check("Test-MP3 erzeugt (%d Bytes)" % os.path.getsize(mp3_path),
      os.path.getsize(mp3_path) > 1000)

# 3) Test-Cover (kleines JPEG) erzeugen
cover_buf = io.BytesIO()
Image.new("RGB", (120, 120), (200, 30, 30)).save(cover_buf, "JPEG")
cover_bytes = cover_buf.getvalue()
check("Test-Cover erkannt (jpeg)", mt.detect_image_format(cover_bytes) == "jpeg")

# 4) MP3 anreichern
mt.enrich_mp3(mp3_path, "Das große Hörbuch", "Erika Mustermann", cover_bytes)
tags = ID3(mp3_path)
check("MP3-Titel gesetzt", str(tags.get("TIT2")) == "Das große Hörbuch")
check("MP3-Autor gesetzt", str(tags.get("TPE1")) == "Erika Mustermann")
apic = [k for k in tags.keys() if k.startswith("APIC")]
check("MP3-Cover eingebettet (%s)" % apic,
      bool(apic) and len(tags[apic[0]].data) > 500)
check("MP3-Audio unverändert lesbar", abs(MP3(mp3_path).info.length - 8.0) < 0.5)

# 5) M4B-Konvertierung
m4b_path = mt.make_output_path(mp3_path, ".m4b")
progress_seen = []
mt.convert_to_m4b(mp3_path, m4b_path, "Das große Hörbuch", "Erika Mustermann",
                  cover_bytes,
                  progress_callback=lambda f: progress_seen.append(f))
check("M4B erzeugt (%d Bytes)" % os.path.getsize(m4b_path),
      os.path.getsize(m4b_path) > 1000)
audio = MP4(m4b_path)
check("M4B-Titel gesetzt", audio.get("\xa9nam") == ["Das große Hörbuch"])
check("M4B-Autor gesetzt", audio.get("\xa9ART") == ["Erika Mustermann"])
check("M4B-Cover gesetzt", audio.get("covr") is not None)
check("M4B-Hörbuch-Kind gesetzt", audio.get("stik") == [10])
check("Fortschritt gemeldet (%d Werte, letzter=%s)"
      % (len(progress_seen), progress_seen[-1] if progress_seen else "-"),
      progress_seen and progress_seen[-1] >= 0.99)

# 6) file_kind / SUPPORTED_EXTENSIONS
check("file_kind mp3/m4a/m4b/txt",
      mt.file_kind("a.mp3") == "mp3" and mt.file_kind("a.M4A") == "m4a"
      and mt.file_kind("a.m4b") == "m4b" and mt.file_kind("a.txt") is None)

# 7) M4A: Metadaten setzen + Umbenennen zu .m4b
m4a_path = os.path.join(TMP, "m4a test.m4a")
subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=550:duration=5",
                "-ac", "2", "-codec:a", "aac", "-b:a", "128k", m4a_path],
               check=True)
check("Test-M4A erzeugt (%d Bytes)" % os.path.getsize(m4a_path),
      os.path.getsize(m4a_path) > 500)
mt.set_mp4_metadata(m4a_path, "M4A Titel", "M4A Autor", cover_bytes)
a4 = MP4(m4a_path)
check("M4A: Titel/Autor gesetzt",
      a4.get("\xa9nam") == ["M4A Titel"] and a4.get("\xa9ART") == ["M4A Autor"])
check("M4A: Cover eingebettet", a4.get("covr") is not None)
check("M4A: Länge lesbar (%.1f s)" % a4.info.length, a4.info.length > 0)
renamed = mt.rename_to_m4b(m4a_path)
check("Umbenennen zu .m4b", renamed.lower().endswith(".m4b")
      and os.path.exists(renamed) and not os.path.exists(m4a_path))
check("Umbenannte Datei lesbar (%.1f s)" % MP4(renamed).info.length,
      MP4(renamed).info.length > 0)
try:
    mt.rename_to_m4b(renamed)  # keine M4A -> muss ablehnen
    check("Umbenennen lehnt Nicht-M4A ab", False)
except ValueError:
    check("Umbenennen lehnt Nicht-M4A ab", True)
m4a_again = os.path.join(TMP, "m4a test.m4a")
subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=550:duration=2",
                "-ac", "2", "-codec:a", "aac", "-b:a", "128k", m4a_again],
               check=True)
try:
    mt.rename_to_m4b(m4a_again)  # "m4a test.m4b" existiert schon -> Konflikt
    check("Umbenennen: Konflikt Erkennung", False)
except ValueError:
    check("Umbenennen: Konflikt Erkennung", True)
os.remove(m4a_again)
uniq = mt.unique_target_path(renamed)
check("unique_target_path -> 'm4a test (1).m4b'",
      os.path.basename(uniq) == "m4a test (1).m4b" and not os.path.exists(uniq))

# 8) M4B: Metadaten in-place
m4b_in = os.path.join(TMP, "inplace.m4b")
subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=700:duration=4",
                "-ac", "2", "-codec:a", "aac", "-b:a", "128k", m4b_in],
               check=True)
mt.set_mp4_metadata(m4b_in, "In-Place Titel", "In-Place Autor", cover_bytes)
a5 = MP4(m4b_in)
check("M4B in-place: Tags gesetzt",
      a5.get("\xa9nam") == ["In-Place Titel"] and a5.get("stik") == [10]
      and a5.get("covr") is not None)

# 9) Verzeichnis: MP3 einsammeln (natürliche Sortierung) + zusammenfügen
mdir = os.path.join(TMP, "dir test")
os.makedirs(mdir, exist_ok=True)
for name, freq in (("Kapitel 10.mp3", 660), ("Kapitel 2.mp3", 550),
                   ("Kapitel 1.mp3", 440)):
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi",
                    "-i", "sine=frequency=%d:sample_rate=44100:duration=3" % freq,
                    "-ac", "2", "-codec:a", "libmp3lame", "-b:a", "128k",
                    os.path.join(mdir, name)], check=True)
with open(os.path.join(mdir, "notiz.txt"), "w", encoding="utf-8") as fh:
    fh.write("wird ignoriert")
files = mt.collect_mp3_files(mdir)
order = [os.path.basename(f) for f in files]
check("Verzeichnis: natürliche Sortierung (1, 2, 10)",
      order == ["Kapitel 1.mp3", "Kapitel 2.mp3", "Kapitel 10.mp3"])
check("Verzeichnis: Nicht-MP3 ignoriert", len(order) == 3)
concat_out = os.path.join(mdir, "dir test.m4b")
used = mt.concat_mp3_to_m4b(files, concat_out, "Dir Titel", "Dir Autor",
                            cover_bytes)
check("Zusammenfügen: M4B erzeugt, Encoder '%s' (%d Bytes)"
      % (used, os.path.getsize(concat_out)), os.path.getsize(concat_out) > 1000)
a6 = MP4(concat_out)
check("Zusammenfügen: Tags/Cover/Kind gesetzt",
      a6.get("\xa9nam") == ["Dir Titel"] and a6.get("\xa9ART") == ["Dir Autor"]
      and a6.get("covr") is not None and a6.get("stik") == [10])
check("Zusammenfügen: Länge ca. 9 s (%.1f s)" % a6.info.length,
      abs(a6.info.length - 9.0) < 1.5)
check("Zusammenfügen: Listdatei aufgeräumt",
      not os.path.exists(concat_out + ".concat-list.txt"))
check("Zusammenfügen: Einzeldateien unverändert",
      all(os.path.getsize(f) > 500 for f in files))

# 9b) Stille-Entfernung (MP3): Erkennung + Schnitt mit 1 s Puffer + Schwelle
def _make_silence_mp3(path, pre, tone, post):
    """MP3 mit Stille(pre) + Sinuston(tone) + Stille(post) erzeugen."""
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=%s" % pre,
           "-f", "lavfi", "-i",
           "sine=frequency=440:sample_rate=44100:duration=%s" % tone,
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=%s" % post,
           "-filter_complex",
           "[0:a]aformat=sample_rates=44100:channel_layouts=stereo[a0];"
           "[1:a]aformat=sample_rates=44100:channel_layouts=stereo[a1];"
           "[2:a]aformat=sample_rates=44100:channel_layouts=stereo[a2];"
           "[a0][a1][a2]concat=n=3:v=0:a=1[a]",
           "-map", "[a]", "-codec:a", "libmp3lame", "-b:a", "128k", path]
    subprocess.run(cmd, check=True)

# Fall 1: 5 s + 3 s + 5 s -> 10 s Stille gesamt (>= 10) -> wird geschnitten
sil = os.path.join(TMP, "stille test.mp3")
_make_silence_mp3(sil, "5", "3", "5")
vorne, hinten, dauer = mt.detect_silence(sil)
check("Stille erkannt: vorne ca. 5 s (%.2f)" % vorne, abs(vorne - 5.0) < 0.6)
check("Stille erkannt: hinten ca. 5 s (%.2f)" % hinten, abs(hinten - 5.0) < 0.6)
sil_backup = os.path.join(TMP, "stille test_original.mp3")
res = mt.trim_mp3_silence(sil, sil_backup)
check("Stille-Schnitt: status trimmed", res["status"] == "trimmed")
check("Stille-Schnitt: Original als _original gesichert (~13 s)",
      os.path.exists(sil_backup)
      and abs(MP3(sil_backup).info.length - 13.0) < 1.0)
check("Stille-Schnitt: geschnittene Datei am alten Pfad (~5 s, %.2f)"
      % MP3(sil).info.length, abs(MP3(sil).info.length - 5.0) < 0.8)
vorne2, hinten2, _ = mt.detect_silence(sil)
check("Stille-Schnitt: je ca. 1 s bleibt (%.2f/%.2f)" % (vorne2, hinten2),
      abs(vorne2 - 1.0) < 0.6 and abs(hinten2 - 1.0) < 0.6)
check("Stille-Schnitt: Bericht entfernt ~4 s/~4 s (%.2f/%.2f)"
      % (res["removed_front"], res["removed_back"]),
      abs(res["removed_front"] - 4.0) < 0.6 and abs(res["removed_back"] - 4.0) < 0.6)

# Fall 2: 1 s + 3 s + 1 s -> 2 s Stille gesamt (< 10) -> wird NICHT geschnitten
sil2 = os.path.join(TMP, "stille klein.mp3")
_make_silence_mp3(sil2, "1", "3", "1")
sil2_backup = os.path.join(TMP, "stille klein_original.mp3")
res2 = mt.trim_mp3_silence(sil2, sil2_backup)
check("Stille-Schwelle: < 10 s -> skipped", res2["status"] == "skipped")
check("Stille-Schwelle: Original unverändert (kein _original angelegt)",
      os.path.exists(sil2) and not os.path.exists(sil2_backup))
check("Stille-Schwelle: Länge unverändert (~5 s, %.2f)" % MP3(sil2).info.length,
      abs(MP3(sil2).info.length - 5.0) < 0.8)

# 10) Internet-Suche (kann ohne Netzwerk fehlschlagen -> nur informativ)
try:
    results, info = mt.search("Die drei Fragezeichen")
    if results:
        r = results[0]
        print("INFO Suche OK: %r – %r [%s], Cover: %s"
              % (r["title"], r["author"], r["source"],
                 "ja" if r["cover_url"] else "nein"))
        if r["cover_url"]:
            data, err = mt.download_cover(r["cover_url"])
            check("Cover geladen (%s)" % (err or "ok"), data is not None)
    else:
        print("INFO Suche ohne Treffer (evtl. kein Internet): %s" % info)
except Exception as exc:
    print("INFO Suche nicht testbar (Netzwerk?): %s" % exc)

print("GESAMT:", "ALLES OK" if ok else "FEHLER VORHANDEN")
sys.exit(0 if ok else 1)