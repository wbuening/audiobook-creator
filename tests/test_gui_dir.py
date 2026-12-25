# -*- coding: utf-8 -*-
"""GUI-Test für den Verzeichnis-Modus (offline: kein Netzwerk nötig).

Erzeugt ein temporäres Verzeichnis mit MP3-Dateien (in absichtlich
verwirrter Benennung für den Sortier-Test), simuliert die Suche und
läuft die komplette Zusammenfügung-Verarbeitung durch.
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from imageio_ffmpeg import get_ffmpeg_exe
from mutagen.mp4 import MP4
from PIL import Image

import audiobook_creator
import metadata_tool as mt
from audiobook_creator import HoerbuchApp

failures = []


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


# Messagebox stummschalten (keine modalen Dialoge im Test)
class _StubMB(object):
    @staticmethod
    def showinfo(title, msg):
        print("INFO-Dlg:", title, "|", msg.splitlines()[0])

    @staticmethod
    def showerror(title, msg):
        print("FEHLER-Dlg:", title, "|", msg)

    @staticmethod
    def showwarning(title, msg):
        print("WARN-Dlg:", title, "|", msg)

    @staticmethod
    def askyesno(title, msg):
        return True

    @staticmethod
    def askyesnocancel(title, msg):
        return False  # Konfliktfall: unter neuem Namen speichern


audiobook_creator.messagebox = _StubMB

# --- Temporäres Verzeichnis mit 3 MP3-Dateien vorbereiten ---
mdir = tempfile.mkdtemp(prefix="hb_dir_test_")
ffmpeg = get_ffmpeg_exe()
for name, freq in (("02 - Kapitel 2.mp3", 550),
                   ("01 - Kapitel 1.mp3", 440),
                   ("10 - Kapitel 10.mp3", 660)):
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi",
                    "-i", "sine=frequency=%d:sample_rate=44100:duration=3" % freq,
                    "-ac", "2", "-codec:a", "libmp3lame", "-b:a", "128k",
                    os.path.join(mdir, name)], check=True)
with open(os.path.join(mdir, "notes.txt"), "w", encoding="utf-8") as fh:
    fh.write("ignore me")

check("collect_mp3_files: natürliche Sortierung (1, 2, 10)",
      [os.path.basename(f) for f in mt.collect_mp3_files(mdir)]
      == ["01 - Kapitel 1.mp3", "02 - Kapitel 2.mp3", "10 - Kapitel 10.mp3"])

# Kleines Test-Cover
cover_buf = io.BytesIO()
Image.new("RGB", (100, 100), (30, 90, 160)).save(cover_buf, "JPEG")
cover_bytes = cover_buf.getvalue()

# --- App starten und Auswahl simulieren (wie nach 'Verzeichnis wählen…') ---
app = HoerbuchApp()
check("Fenstertitel enthält Version %s" % mt.__version__,
      mt.__version__ in app.title())
app.input_kind = "dir"
app.input_path = mdir
app.dir_files = mt.collect_mp3_files(mdir)
app.title_var.set("Dir Hörbuch")
app.author_var.set("Dir Autor")
app.cover_bytes = cover_bytes
app.current_cover_url = None
app.format_var.set("m4b")

expected_out = os.path.join(mdir, os.path.basename(mdir) + ".m4b")
t0 = time.time()


def poll():
    if os.path.exists(expected_out):
        try:
            audio = MP4(expected_out)
        except Exception:
            audio = None
        if audio is not None and audio.get("covr") is not None:
            check("M4B erzeugt: %s" % os.path.basename(expected_out), True)
            check("Titel gesetzt", audio.get("\xa9nam") == ["Dir Hörbuch"])
            check("Autor gesetzt", audio.get("\xa9ART") == ["Dir Autor"])
            check("Cover eingebettet", audio.get("covr") is not None)
            check("Hörbuch-Kind gesetzt", audio.get("stik") == [10])
            dur = audio.info.length
            check("Länge ca. 9 s (%.1f s)" % dur, abs(dur - 9.0) < 1.5)
            app.destroy()
            return
    if time.time() - t0 > 90:
        check("M4B erzeugt (Timeout)", False)
        app.destroy()
        return
    app.after(300, poll)


app.after(100, app.start_process)
app.after(300, poll)
app.mainloop()

shutil.rmtree(mdir, ignore_errors=True)

print("GESAMT:", "ALLES OK" if not failures else "FEHLER: %s" % failures)
sys.exit(0 if not failures else 1)