# -*- coding: utf-8 -*-
"""GUI-Flusstest: durchspielt Suche -> Cover-Download -> Verarbeitung
mit einer temporären MP3-Datei in %TEMP% (nie echte Hörbücher).

Prüft insbesondere die frühere Fehlerquelle: _set_cover_image(None) mit
ttk.Label (TclError "unknown option -height") und den Cover-Retry in
start_process.
"""
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from imageio_ffmpeg import get_ffmpeg_exe
from mutagen.id3 import ID3

import audiobook_creator
from audiobook_creator import HoerbuchApp

MP3_PATH = os.path.join(tempfile.gettempdir(), "hb_gui_test_01 - Test Hörbuch.mp3")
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


audiobook_creator.messagebox = _StubMB

# Test-MP3 erzeugen (5 Sekunden Sinuston)
if not os.path.exists(MP3_PATH) or os.path.getsize(MP3_PATH) < 1000:
    subprocess.run([get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                    "-codec:a", "libmp3lame", "-b:a", "128k", MP3_PATH], check=True)
check("Test-MP3 vorhanden", os.path.getsize(MP3_PATH) > 1000)

app = HoerbuchApp()
# Regression (v1.1.1): Fenstergröße muss Inhalt + Cover-Reserve fassen,
# damit Fortschrittsbalken/Statusleiste beim Start immer sichtbar sind.
app.update_idletasks()
_geo_wh = app.geometry().split("+")[0].split("-")[0]  # "BREITExHOEHE"
_geo_h = int(_geo_wh.split("x")[1])
_min_h = app.winfo_reqheight() + audiobook_creator.COVER_PREVIEW_SIZE[1]
check("Fensterhöhe fasst Inhalt + Cover-Reserve (%d >= %d)" % (_geo_h, _min_h),
      _geo_h >= _min_h)
app.input_kind = "mp3"
app.input_path = MP3_PATH
app.query_var.set("Häftling von Freida McFadden")
t0 = time.time()


def finish_search():
    check("Treffer gefunden", len(app.results) > 0)
    check("Cover automatisch heruntergeladen (cover_bytes gefüllt)",
          app.cover_bytes is not None)
    img = str(app.cover_label["image"])
    check("Vorschau-Bild gesetzt (image != '')", img not in ("", "None"))
    check("current_cover_url gesetzt", bool(app.current_cover_url))

    # Root-Cause-Test: _set_cover_image(None) darf keine Exception werfen
    try:
        app._set_cover_image(None)
        check("_set_cover_image(None) ohne Exception (TclError-Fix)", True)
    except Exception as exc:
        check("_set_cover_image(None) ohne Exception (%r)" % exc, False)
    if app.cover_bytes:
        app._set_cover_image(app.cover_bytes)  # Vorschau wiederherstellen

    # Verarbeitung (MP3) mit absichtlich gelöschtem Cover -> Retry-Pfad
    app.cover_bytes = None
    app.format_var.set("mp3")
    t1[0] = time.time()
    app.start_process()
    app.after(300, poll_process)  # Ergebnis abwarten und prüfen


def poll_process():
    try:
        keys = list(ID3(MP3_PATH).keys())
    except Exception:
        keys = []
    if any(k.startswith("APIC") for k in keys):
        check("Verarbeitung: APIC-Cover in MP3 (Retry-Pfad)", True)
        check("Verarbeitung: TIT2 gesetzt", any(k == "TIT2" for k in keys))
        check("Verarbeitung: TPE1 gesetzt", any(k == "TPE1" for k in keys))
        app.destroy()
        return
    if time.time() - t1[0] > 90:
        check("Verarbeitung: APIC-Cover in MP3 (Timeout)", False)
        app.destroy()
        return
    app.after(300, poll_process)


def poll_search():
    if app.results and app.cover_bytes is not None:
        finish_search()
        return
    if time.time() - t0 > 45:
        check("Suche + automatischer Cover-Download innerhalb 45 s", False)
        app.destroy()
        return
    app.after(300, poll_search)


t1 = [time.time()]
app.after(100, app.start_search)
app.after(300, poll_search)
app.mainloop()

try:
    os.remove(MP3_PATH)
except OSError:
    pass

print("GESAMT:", "ALLES OK" if not failures else "FEHLER: %s" % failures)
sys.exit(0 if not failures else 1)