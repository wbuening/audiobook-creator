# -*- coding: utf-8 -*-
"""
Audiobook Creator – grafische Oberfläche (Tkinter) für Hörbuch-Metadaten.

Ablauf:
  1. Audiodatei (MP3/M4A/M4B) ODER Verzeichnis mit MP3-Dateien auswählen
     -> Dateinamen/Verzeichnisnamen auswerten
  2. Im Internet nach Titel, Autor und Cover suchen (Google Books, Fallback iTunes)
  3. Treffer prüfen/korrigieren, Cover-Vorschau ansehen
  4. Ausgabeformat wählen (MP3 = nur anreichern, M4B = konvertieren/
     umbenennen/Zusammenfügen – je nach Eingabe)
  5. Verarbeitung starten, Fortschritt im Log verfolgen
"""

import io
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import metadata_tool as mt

COVER_PREVIEW_SIZE = (180, 180)


class HoerbuchApp(tk.Tk):
    """Hauptfenster der Anwendung."""

    def __init__(self):
        super().__init__()
        self.title("Audiobook Creator %s" % mt.__version__)
        self.geometry("820x780")
        self.minsize(760, 700)

        self.input_kind = None      # 'mp3' | 'm4a' | 'm4b' | 'dir' | None
        self.input_path = None      # ausgewählte Datei oder das Verzeichnis
        self.dir_files = []         # MP3-Dateien im Verzeichnis (in Reihenfolge)
        self._fallback_query = None # 2. Suchbegriff (Überordner der Datei)
        self.results = []           # Trefferliste aus dem Netz
        self.cover_bytes = None     # Cover des aktuellen Treffers
        self.current_cover_url = None  # Cover-URL des ausgewählten Treffers
        self._preview_photo = None  # Referenz halten (GC-Schutz für Tk-Bild)
        self._busy = False

        self._build_ui()
        # Fenster an den tatsächlichen Inhaltsbedarf anpassen, damit beim
        # Start alles sichtbar ist (Fortschrittsbalken + Statusleiste). Der
        # Bedarf wird zur Laufzeit gemessen (unabhängig von Schrift/DPI) und
        # um die Höhe des Cover-Bildes (180 px) erweitert, damit auch nach dem
        # Laden des Covers nichts unten abgeschnitten wird.
        self.update_idletasks()
        need_w = self.winfo_reqwidth()
        need_h = self.winfo_reqheight()
        self.geometry("%dx%d" % (max(need_w + 24, 820),
                                 need_h + COVER_PREVIEW_SIZE[1] + 24))
        self.minsize(max(need_w, 760),
                     max(need_h + COVER_PREVIEW_SIZE[1], 700))

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # --- Datei-/Verzeichnis-Auswahl ---
        top = ttk.LabelFrame(self, text="1. Hörbuch-Datei oder -Verzeichnis")
        top.pack(fill="x", **pad)
        self.file_btn = ttk.Button(top, text="Audio-Datei wählen…",
                                   command=self.choose_file)
        self.file_btn.grid(row=0, column=0, padx=8, pady=6)
        self.dir_btn = ttk.Button(top, text="Verzeichnis wählen…",
                                  command=self.choose_dir)
        self.dir_btn.grid(row=0, column=1, padx=4, pady=6, sticky="w")
        self.file_label = ttk.Label(top, text="Noch nichts ausgewählt",
                                    wraplength=640, justify="left")
        self.file_label.grid(row=1, column=0, columnspan=2, sticky="w",
                             padx=8, pady=(0, 8))

        # --- Suche ---
        mid = ttk.LabelFrame(self, text="2. Metadaten im Internet suchen")
        mid.pack(fill="x", **pad)
        ttk.Label(mid, text="Suchbegriff:").grid(row=0, column=0, padx=8, pady=8)
        self.query_var = tk.StringVar()
        self.query_entry = ttk.Entry(mid, textvariable=self.query_var)
        self.query_entry.grid(row=0, column=1, sticky="ew", padx=4, pady=8)
        self.search_btn = ttk.Button(mid, text="Suchen", command=self.start_search)
        self.search_btn.grid(row=0, column=2, padx=8, pady=8)
        mid.columnconfigure(1, weight=1)

        # --- Trefferliste ---
        res = ttk.LabelFrame(self, text="3. Treffer auswählen")
        res.pack(fill="both", expand=True, **pad)
        self.result_list = tk.Listbox(res, height=6, activestyle="dotbox")
        scroll = ttk.Scrollbar(res, orient="vertical",
                               command=self.result_list.yview)
        self.result_list.configure(yscrollcommand=scroll.set)
        self.result_list.pack(side="left", fill="both", expand=True,
                              padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.result_list.bind("<<ListboxSelect>>", self.on_result_selected)

        # --- Details: Cover + Titel/Autor ---
        det = ttk.LabelFrame(self, text="4. Daten prüfen und bearbeiten")
        det.pack(fill="x", **pad)

        self.cover_label = ttk.Label(det, text="kein\nCover")
        self.cover_label.grid(row=0, column=0, rowspan=3, padx=10, pady=10)

        ttk.Label(det, text="Titel:").grid(row=0, column=1, sticky="e",
                                           padx=4, pady=4)
        self.title_var = tk.StringVar()
        ttk.Entry(det, textvariable=self.title_var, width=48).grid(
            row=0, column=2, sticky="ew", padx=4, pady=4)

        ttk.Label(det, text="Autor:").grid(row=1, column=1, sticky="e",
                                           padx=4, pady=4)
        self.author_var = tk.StringVar()
        ttk.Entry(det, textvariable=self.author_var, width=48).grid(
            row=1, column=2, sticky="ew", padx=4, pady=4)

        ttk.Label(det, text="Cover-Quelle:").grid(row=2, column=1, sticky="e",
                                                  padx=4, pady=4)
        self.cover_src_label = ttk.Label(det, text="–")
        self.cover_src_label.grid(row=2, column=2, sticky="w", padx=4, pady=4)
        det.columnconfigure(2, weight=1)

        # --- Ausgabe ---
        out = ttk.LabelFrame(self, text="5. Ausgabeformat und Verarbeitung")
        out.pack(fill="x", **pad)
        self.format_var = tk.StringVar(value="mp3")
        self.mp3_radio = ttk.Radiobutton(
            out, text="MP3 (nur Metadaten anreichern, Qualität bleibt erhalten)",
            variable=self.format_var, value="mp3")
        self.mp3_radio.grid(row=0, column=0, columnspan=2, sticky="w",
                            padx=8, pady=2)
        self.m4b_radio = ttk.Radiobutton(
            out, text="M4B (Konvertierung zu AAC 128 kbit/s)",
            variable=self.format_var, value="m4b")
        self.m4b_radio.grid(row=1, column=0, columnspan=2, sticky="w",
                            padx=8, pady=2)
        self.trim_var = tk.BooleanVar(value=False)
        self.trim_check = ttk.Checkbutton(
            out,
            text="Stille am Anfang/Ende entfernen (je 1 s bleibt erhalten; "
                 "ab 10 s Gesamt-Stille)",
            variable=self.trim_var)
        self.trim_check.grid(row=2, column=0, columnspan=2, sticky="w",
                             padx=8, pady=2)

        self.run_btn = ttk.Button(out, text="Verarbeiten",
                                  command=self.start_process)
        self.run_btn.grid(row=0, column=2, rowspan=3, padx=16, pady=8, sticky="ns")

        # --- Fortschritt / Status ---
        self.progress = ttk.Progressbar(self, maximum=100)
        self.progress.pack(fill="x", padx=12, pady=(8, 2))
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=12, pady=(0, 8))
        self.status_var = tk.StringVar(value="Bereit. Bitte MP3-Datei auswählen.")
        ttk.Label(bottom, textvariable=self.status_var, anchor="w").pack(
            side="left", fill="x", expand=True)
        ttk.Label(bottom, text="Version %s" % mt.__version__,
                  foreground="gray").pack(side="right")
    # ------------------------------------------------------------ Aktionen
    def choose_file(self):
        path = filedialog.askopenfilename(
            title="Hörbuch-Datei auswählen",
            filetypes=[("Hörbuch-Dateien", "*.mp3 *.m4a *.m4b"),
                       ("MP3", "*.mp3"), ("M4A", "*.m4a"), ("M4B", "*.m4b"),
                       ("Alle Dateien", "*.*")])
        if not path:
            return
        kind = mt.file_kind(path)
        if kind is None:
            messagebox.showwarning(
                "Nicht unterstützte Datei",
                "Unterstützt werden MP3, M4A und M4B.\nAusgewählt: %s" % path)
            return
        self.input_kind = kind
        self.input_path = path
        self.dir_files = []
        self.file_label.config(text="Ausgewählt: %s" % path)

        # Dateinamen auswerten und als Suchbegriff vorschlagen
        author, title = mt.parse_filename(path)
        suggestion = " ".join(p for p in (author, title) if p) or title
        self.query_var.set(suggestion)
        self.title_var.set(title or "")
        self.author_var.set(author or "")

        # Fallback: Wenn der Dateiname nichts ergibt, über den Überordner suchen
        self._fallback_query = None
        parent = os.path.basename(os.path.dirname(path))
        _, parent_title = mt.parse_filename(parent)
        if parent_title and parent_title.lower() != suggestion.lower():
            self._fallback_query = parent_title

        self._clear_search_state()
        self._update_format_options()
        self.set_status("Datei geladen. Suche läuft…", indeterminate=True)
        self.start_search()

    def choose_dir(self):
        directory = filedialog.askdirectory(
            title="Verzeichnis mit MP3-Dateien auswählen")
        if not directory:
            return
        files = mt.collect_mp3_files(directory)
        if not files:
            messagebox.showwarning(
                "Keine MP3-Dateien",
                "Das Verzeichnis enthält keine MP3-Dateien:\n%s" % directory)
            return
        self.input_kind = "dir"
        self.input_path = directory
        self.dir_files = files

        # Reihenfolge-Vorschau (natürliche Sortierung) anzeigen
        shown = "\n".join("  %d. %s" % (i, os.path.basename(f))
                          for i, f in enumerate(files[:5], start=1))
        more = "" if len(files) <= 5 else "\n  … und %d weitere" % (len(files) - 5)
        self.file_label.config(
            text="Verzeichnis: %s – %d MP3-Dateien in Zusammenfügungs-Reihenfolge:\n%s%s"
                 % (directory, len(files), shown, more))

        # Suchbegriff aus dem Verzeichnisnamen ableiten
        author, title = mt.parse_filename(directory)
        suggestion = " ".join(p for p in (author, title) if p) or title
        self.query_var.set(suggestion)
        self.title_var.set(title or "")
        self.author_var.set(author or "")
        self._fallback_query = None

        self._clear_search_state()
        self._update_format_options()
        self.set_status("Verzeichnis geladen. %d MP3-Dateien gefunden. "
                        "Suche läuft…" % len(files), indeterminate=True)
        self.start_search()

    def _clear_search_state(self):
        self.results = []
        self.result_list.delete(0, "end")
        self.cover_bytes = None
        self.current_cover_url = None
        self._set_cover_image(None)
        self.cover_src_label.config(text="–")

    def _update_format_options(self):
        """MP3-Ausgabe nur bei MP3-Eingabe freigeben; M4B-Beschriftung anpassen."""
        kind = self.input_kind
        self.mp3_radio.config(state="normal" if kind == "mp3" else "disabled")
        # Stille-Entfernung gibt es nur für MP3-Eingabe
        if kind == "mp3":
            self.trim_check.config(state="normal")
        else:
            self.trim_check.config(state="disabled")
            self.trim_var.set(False)
        texts = {
            "mp3": "M4B (Konvertierung zu AAC 128 kbit/s)",
            "m4a": "M4B (Umbenennen + Metadaten, keine Re-Kodierung)",
            "m4b": "M4B (Metadaten in-place schreiben)",
            "dir": "M4B (alle MP3s zu einer Datei zusammenfügen + Metadaten)",
        }
        self.m4b_radio.config(
            text=texts.get(kind, "M4B (Konvertierung zu AAC 128 kbit/s)"))
        if kind in ("m4a", "m4b", "dir"):
            self.format_var.set("m4b")

    def _resolve_target(self, default_target):
        """Klärt Zielkonflikte; gibt None zurück, wenn der Nutzer abbricht."""
        if not os.path.exists(default_target):
            return default_target
        resp = messagebox.askyesnocancel(
            "Zieldatei existiert",
            "%s existiert bereits.\n\nJa = überschreiben\n"
            "Nein = unter neuem Namen speichern\nAbbrechen = Vorgang beenden"
            % os.path.basename(default_target))
        if resp is None:
            return None
        if resp:  # Überschreiben ausdrücklich bestätigt
            return default_target
        return mt.unique_target_path(default_target)

    def start_search(self):
        query = self.query_var.get().strip()
        if not query:
            messagebox.showwarning("Kein Suchbegriff",
                                   "Bitte zuerst eine Datei wählen oder einen "
                                   "Suchbegriff eingeben.")
            return
        self._set_busy(True)
        self.set_status('Suche nach „%s"…' % query, indeterminate=True)
        fallback = self._fallback_query

        def worker():
            results, info = [], ""
            try:
                results, info = mt.search(query)
            except Exception as exc:
                info = str(exc)
            if not results and fallback:
                # 2. Versuch über den Überordner-Namen (hilft bei kryptischen
                # Dateinamen wie "2026-02-17 23.33.20.mp3")
                try:
                    results2, info2 = mt.search(fallback)
                    if results2:
                        results, info = results2, info2
                    else:
                        info = (info + "; " if info else "") + info2
                except Exception as exc:
                    info = (info + "; " if info else "") + str(exc)
            self.after(0, lambda: self._search_done(results, info))

        threading.Thread(target=worker, daemon=True).start()

    def _search_done(self, results, info):
        self._set_busy(False)
        self.results = results
        self.result_list.delete(0, "end")
        for i, r in enumerate(results, start=1):
            self.result_list.insert("end", "%2d. %s – %s  [%s]"
                                    % (i, r["title"], r["author"], r["source"]))
        if results:
            self.set_status("%d Treffer gefunden. Bitte einen Treffer auswählen."
                            % len(results))
            self.result_list.selection_set(0)
            self.result_list.activate(0)
            self.on_result_selected()
        else:
            self.set_status("Keine Internet-Treffer (%s). Sie können Titel und "
                            "Autor manuell eintragen." % info)

    def on_result_selected(self, event=None):
        sel = self.result_list.curselection()
        if not sel:
            return
        r = self.results[sel[0]]
        self.title_var.set(r["title"])
        self.author_var.set(r["author"])
        self.cover_src_label.config(text=r["cover_url"] or "kein Cover verfügbar")
        self.cover_bytes = None
        self.current_cover_url = r["cover_url"]
        if not r["cover_url"]:
            self._set_cover_image(None)
            return
        self._set_cover_image(None, "Cover wird geladen…")

        url = r["cover_url"]

        def worker():
            data, err = mt.download_cover(url)
            self.after(0, lambda: self._cover_loaded(data, err))

        threading.Thread(target=worker, daemon=True).start()

    def _cover_loaded(self, data, err):
        if err:
            self.cover_src_label.config(text="Cover-Fehler: %s" % err)
            self._set_cover_image(None, "Cover\nFehler")
            return
        self.cover_bytes = data
        self._set_cover_image(data)

    def _set_cover_image(self, data, text=None):
        if data is None:
            # Hinweis: ttk.Label unterstützt width/height NICHT (TclError);
            # das Label passt sich automatisch an Bild bzw. Platzhaltetext an.
            self.cover_label.config(image="", text=text or "kein\nCover")
            self._preview_photo = None
            return
        try:
            img = Image.open(io.BytesIO(data))
            img.thumbnail(COVER_PREVIEW_SIZE)
            self._preview_photo = ImageTk.PhotoImage(img)
            self.cover_label.config(image=self._preview_photo, text="")
        except Exception:
            self.cover_label.config(text="Cover\nunlesbar")
    # ------------------------------------------------------- Verarbeitung
    def start_process(self):
        if self._busy:
            return
        kind = self.input_kind
        src = self.input_path
        if kind is None or not src:
            messagebox.showwarning(
                "Nichts ausgewählt",
                "Bitte zuerst eine MP3/M4A/M4B-Datei oder ein Verzeichnis "
                "wählen.")
            return
        title = self.title_var.get().strip()
        author = self.author_var.get().strip()
        if not title and not author:
            messagebox.showwarning("Keine Metadaten",
                                   "Bitte Titel und/oder Autor angeben "
                                   "(Treffer auswählen oder manuell eingeben).")
            return

        fmt = self.format_var.get()
        if kind != "mp3" and fmt != "m4b":
            messagebox.showwarning(
                "Nicht möglich",
                "Für M4A/M4B-Dateien und Verzeichnisse ist keine Umwandlung "
                "nach MP3 möglich.")
            return

        # Zieldatei bestimmen (Konflikte bereits auf dem Main-Thread klären)
        target = None
        if kind == "m4a":
            target = self._resolve_target(mt.make_output_path(src, ".m4b"))
            if target is None:
                return
        elif kind == "dir":
            dir_name = os.path.basename(src.rstrip("\\/"))
            out = os.path.join(src, dir_name + ".m4b")
            target = self._resolve_target(out)
            if target is None:
                return

        # Backup-Pfad für die optionale Stille-Entfernung (nur MP3-Eingabe);
        # Namenskonflikt wird hier auf dem Main-Thread geklärt.
        trim_enabled = (kind == "mp3" and self.trim_var.get())
        backup_path = None
        if trim_enabled:
            backup_path = self._resolve_target(
                mt.make_output_path(src, "_original.mp3"))
            if backup_path is None:
                return

        self._set_busy(True)
        self.progress.config(mode="determinate", value=0)

        if trim_enabled:
            self.set_status("Stille wird analysiert…")
        elif kind == "mp3" and fmt == "mp3":
            self.set_status("MP3 wird mit Metadaten angereichert…")
        elif kind == "mp3":
            self.set_status("Konvertierung nach M4B gestartet…")
        elif kind == "m4a":
            self.set_status("M4A wird zu M4B umbenannt und mit Metadaten "
                            "versehen…")
        elif kind == "m4b":
            self.set_status("Metadaten werden geschrieben…")
        else:
            self.set_status("%d MP3-Dateien werden zu einer M4B "
                            "zusammengefügt…" % len(self.dir_files))

        cover = self.cover_bytes
        if cover is None and self.current_cover_url:
            # Cover-Download nachholen, bevor verarbeitet wird (Retry),
            # damit keine Datei stillschweigend ohne Cover entsteht.
            self.set_status("Cover wird nachgeladen…")
            cover, err = mt.download_cover(self.current_cover_url)
            if cover is not None:
                self.cover_bytes = cover
                self._set_cover_image(cover)
            elif not messagebox.askyesno(
                    "Cover nicht verfügbar",
                    "Das Cover konnte nicht geladen werden (%s).\n"
                    "Möchten Sie ohne Cover fortfahren?" % err):
                self._set_busy(False)
                self.set_status("Verarbeitung abgebrochen.")
                return

        title_v, author_v = title, author
        files = list(self.dir_files)

        def on_progress(frac):
            self.after(0, lambda f=frac: self.progress.config(value=int(f * 100)))

        def worker():
            try:
                still_info = ""
                if trim_enabled:
                    res = mt.trim_mp3_silence(src, backup_path,
                                              progress_callback=on_progress)
                    if res["status"] == "trimmed":
                        still_info = ("\nEntfernte Stille: %.1f s am Anfang, "
                                      "%.1f s am Ende (gesamt %.1f s)"
                                      % (res["removed_front"],
                                         res["removed_back"],
                                         res["removed_total"]))
                        still_info += ("\nOriginal gesichert als: %s"
                                       % res["backup"])
                        self.after(0, lambda: self.set_status(
                            "Stille entfernt – Verarbeitung läuft…"))
                    else:
                        still_info = ("\nStille-Entfernung übersprungen – nur "
                                      "%.1f s Stille gefunden (ab %.0f s wird "
                                      "geschnitten)."
                                      % (res["total"], mt.SILENCE_MIN_TOTAL))
                        self.after(0, lambda: self.set_status(
                            "Zu wenig Stille – Verarbeitung läuft…"))

                if kind == "mp3" and fmt == "mp3":
                    mt.enrich_mp3(src, title_v, author_v, cover)
                    message = ("Fertig! Metadaten und Cover wurden in der "
                               "MP3-Datei gespeichert:\n%s" % src)
                elif kind == "mp3":
                    conv_target = mt.make_output_path(src, ".m4b")
                    mt.convert_to_m4b(src, conv_target, title_v, author_v,
                                      cover, progress_callback=on_progress)
                    message = "Fertig! M4B-Datei erzeugt:\n%s" % conv_target
                elif kind == "m4a":
                    if os.path.exists(target):
                        # Überschreiben wurde ausdrücklich bestätigt
                        os.remove(target)
                    mt.rename_to_m4b(src, target)
                    mt.set_mp4_metadata(target, title_v, author_v, cover)
                    message = ("Fertig! Datei zu M4B umbenannt und mit "
                               "Metadaten gespeichert:\n%s" % target)
                elif kind == "m4b":
                    mt.set_mp4_metadata(src, title_v, author_v, cover)
                    message = ("Fertig! Metadaten und Cover wurden in der "
                               "Datei gespeichert:\n%s" % src)
                else:  # Verzeichnis
                    mt.concat_mp3_to_m4b(files, target, title_v, author_v,
                                         cover, progress_callback=on_progress)
                    message = ("Fertig! %d MP3-Dateien wurden zu einer M4B "
                               "zusammengefügt:\n%s" % (len(files), target))
                self.after(0, lambda m=message + still_info: self._done(m))
            except Exception as exc:
                self.after(0, lambda e=exc: self._fail(str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _done(self, message):
        self._set_busy(False)
        self.progress.config(value=100)
        self.set_status(message)
        messagebox.showinfo("Fertig", message)

    def _fail(self, message):
        self._set_busy(False)
        self.set_status("Fehler aufgetreten.")
        messagebox.showerror("Fehler", message)

    # ------------------------------------------------------------- Helfer
    def set_status(self, text, indeterminate=False):
        self.status_var.set(text)
        if indeterminate:
            self.progress.config(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.config(mode="determinate")

    def _set_busy(self, busy):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.file_btn.config(state=state)
        self.dir_btn.config(state=state)
        self.search_btn.config(state=state)
        self.run_btn.config(state=state)


def _run_selftest():
    """Kernprüfungen ohne GUI – dient dem Verifizieren der gepackten Exe.

    Schreibt den Bericht nach %TEMP%\\hb_selftest.log und gibt 0 (OK) / 1
    (Fehler) zurück. Läuft auch in --windowed-Builds ohne Konsole.
    """
    import tempfile
    log_path = os.path.join(tempfile.gettempdir(), "hb_selftest.log")
    lines = ["Audiobook Creator %s - Selftest" % mt.__version__]

    def check(label, cond):
        lines.append(("PASS " if cond else "FAIL ") + label)
        return bool(cond)

    try:
        ff = mt.get_ffmpeg_exe()
        check("ffmpeg-Binary verfügbar (%s)" % os.path.basename(ff),
              os.path.exists(ff))

        tmp = tempfile.mkdtemp(prefix="hb_selftest_")
        src = os.path.join(tmp, "selftest.mp3")
        dst = os.path.join(tmp, "selftest.m4b")
        import subprocess
        subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi",
                        "-i", "sine=frequency=440:sample_rate=44100:duration=3",
                        "-ac", "2", "-codec:a", "libmp3lame", "-b:a", "128k",
                        src], check=True)
        check("Test-MP3 erzeugt", os.path.getsize(src) > 500)

        used = mt.convert_to_m4b(src, dst, "Selftest", "Tester", None)
        check("M4B-Konvertierung (Encoder: %s)" % used, os.path.exists(dst))

        from mutagen.mp4 import MP4
        audio = MP4(dst)
        check("Metadaten gesetzt", audio.get("\xa9nam") == ["Selftest"]
              and audio.get("stik") == [10])

        for p in (src, dst):
            try:
                os.remove(p)
            except OSError:
                pass
        ok = all(l.startswith("PASS") for l in lines)
    except Exception as exc:
        lines.append("FAIL Exception: %r" % exc)
        ok = False

    lines.append("Selftest beendet: %s" % ("OK" if ok else "FEHLER"))
    try:
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
    except Exception:
        pass
    if sys.stdout:  # nur bei Konsolen-Builds vorhanden
        print("\n".join(lines))
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        sys.exit(_run_selftest())
    app = HoerbuchApp()
    app.mainloop()


if __name__ == "__main__":
    main()