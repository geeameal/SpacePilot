"""Archive Assistant panel: review only; explicit report export."""
from __future__ import annotations

import csv
import datetime
import os
from pathlib import Path
import shutil
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from archive import archive_scan, MIB
from core import checked_directory, format_size


def _date(timestamp):
    try:
        return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return "Unknown"


class ArchivePanel:
    def __init__(self, tab, app):
        self.app = app
        self.root_path = None
        self.destination = None
        self.result = None
        self.items = {}
        self.cancel_event = None
        ttk.Label(tab, text="Smart Archive Assistant", style="Headline.TLabel").pack(anchor="w")
        ttk.Label(tab, text="Find older, large personal files for external storage. Review only; no files are moved or deleted.",
                  wraplength=760).pack(anchor="w", pady=(2, 6))
        options = ttk.Frame(tab)
        options.pack(fill="x")
        self.folder_label = ttk.Label(options, text="No source folder selected", width=35)
        ttk.Button(options, text="Source folder / drive", command=self.choose_source).pack(side="left")
        self.folder_label.pack(side="left", padx=8)
        self.days = tk.StringVar(value="90")
        self.minimum = tk.StringVar(value="100")
        ttk.Label(options, text="Age (days)").pack(side="left", padx=(2, 2))
        ttk.Combobox(options, values=("30","60","90","180","365"), textvariable=self.days,
                     state="readonly", width=5).pack(side="left")
        ttk.Label(options, text="Min MiB").pack(side="left", padx=(8, 2))
        ttk.Combobox(options, values=("10","50","100","250","500","1024"), textvariable=self.minimum,
                     state="readonly", width=6).pack(side="left")
        controls = ttk.Frame(tab)
        controls.pack(fill="x", pady=6)
        self.scan_btn = ttk.Button(controls, text="Scan archive candidates", command=self.scan)
        self.scan_btn.pack(side="left")
        self.cancel_btn = ttk.Button(controls, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=4)
        ttk.Button(controls, text="External destination", command=self.choose_destination).pack(side="left", padx=4)
        self.export_btn = ttk.Button(controls, text="Export CSV", command=self.export, state="disabled")
        self.export_btn.pack(side="left", padx=4)
        self.destination_label = ttk.Label(tab, text="Optional: select an external drive to check available capacity.", wraplength=770)
        self.destination_label.pack(anchor="w")
        self.summary = ttk.Label(tab, text="Select a source and scan.", style="Headline.TLabel", wraplength=770)
        self.summary.pack(anchor="w", pady=6)
        table_wrap = ttk.Frame(tab)
        table_wrap.pack(fill="both", expand=True)
        columns = ("size","age","modified","accessed","recommendation","path")
        self.tree = ttk.Treeview(table_wrap, columns=columns, show="headings", selectmode="browse", height=7)
        for key, label, width in (
            ("size","Size",90),("age","Age (days)",80),("modified","Modified",100),
            ("accessed","Last access*",100),("recommendation","Recommendation",165),("path","File / project",600)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, stretch=False)
        vs = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side="right", fill="y")
        hs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.open_file_folder)
        ttk.Label(tab, text="*Recorded access may be disabled or delayed by Windows. Never move single GIS components blindly; "
                            "review the whole project, copy it to your archive, verify it opens, then decide whether to remove originals.",
                  wraplength=770).pack(anchor="w", pady=(6,0))

    def choose_source(self):
        if self.app.busy:
            return
        path = filedialog.askdirectory(title="Select a personal folder or internal drive")
        if not path:
            return
        self.root_path = Path(path)
        self.folder_label.configure(text=str(self.root_path))
        self.result = None
        self.items.clear()
        self.tree.delete(*self.tree.get_children())
        self.summary.configure(text="Ready to scan.")
        self.export_btn.configure(state="disabled")
        self.refresh_destination()

    def choose_destination(self):
        if self.app.busy:
            return
        path = filedialog.askdirectory(title="Choose a folder on your external backup drive")
        if path:
            try:
                checked_directory(Path(path))
                self.destination = Path(path)
                self.refresh_destination()
            except (OSError, ValueError) as exc:
                messagebox.showerror("Archive destination", str(exc))

    def refresh_destination(self):
        if self.destination is None:
            return
        try:
            free = shutil.disk_usage(self.destination).free
            text = f"Destination: {self.destination} — {format_size(free)} available."
            if self.root_path and self.root_path.anchor.casefold() == self.destination.anchor.casefold():
                text += " Same drive; choose a different external drive."
            elif self.result and self.result.total_bytes > free:
                text += " Not enough space for all matches; archive in batches."
            elif self.result:
                text += " Estimated match bytes fit; verify actual capacity and project dependencies."
            self.destination_label.configure(text=text)
        except OSError:
            self.destination_label.configure(text="Destination not available. Reconnect the drive.")

    def scan(self):
        if self.app.busy or not self.app.allow_new_operation():
            return
        if self.root_path is None:
            self.choose_source()
        if self.root_path is None:
            return
        source = self.root_path
        days, minimum = int(self.days.get()), int(self.minimum.get()) * MIB
        self.cancel_event = threading.Event()
        event = self.cancel_event
        self.result = None
        self.items.clear()
        self.tree.delete(*self.tree.get_children())
        self.scan_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.export_btn.configure(state="disabled")
        self.summary.configure(text="Scanning file metadata. Large drives may take time.")
        def progress(examined, matches, size, directory):
            self.app.report_progress(f"Scanned {examined:,} files  |  {matches:,} archive matches  |  {format_size(size)}")
        def work():
            return archive_scan(source, days, minimum, cancel=event, progress=progress)
        self.app.worker("Scanning archive candidates (read-only)…", work, self.show_result,
                        always=self.scan_finished)

    def cancel(self):
        if self.cancel_event:
            self.cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self.summary.configure(text="Cancelling scan…")

    def scan_finished(self):
        self.scan_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.cancel_event = None
        if not self.result:
            self.summary.configure(text="Scan did not complete. Choose a personal folder and try again.")

    def show_result(self, result):
        self.result = result
        self.items.clear()
        self.tree.delete(*self.tree.get_children())
        for n, item in enumerate(result.items):
            key = str(n)
            self.items[key] = item
            self.tree.insert("", "end", iid=key, values=(format_size(item.size), item.age_days,
                _date(item.modified), _date(item.accessed), item.recommendation, str(item.path)))
        prefix = "Partial scan (cancelled): " if result.cancelled else ""
        self.summary.configure(text=f"{prefix}{result.count:,} matches • {format_size(result.total_bytes)} logical bytes • "
                                    f"showing {len(result.items):,} largest • {result.skipped:,} excluded / unreadable items")
        self.export_btn.configure(state="normal" if result.items else "disabled")
        self.refresh_destination()

    def open_file_folder(self, _event=None):
        item = self.items.get(self.tree.focus())
        if item:
            try:
                os.startfile(str(item.path.parent))
            except OSError as exc:
                messagebox.showerror("Open folder", str(exc))

    def export(self):
        if self.app.busy or not self.result or not self.result.items:
            return
        path = filedialog.asksaveasfilename(title="Save archive candidate report", defaultextension=".csv",
                                           filetypes=[("CSV report","*.csv")], initialfile="SpacePilot_Archive_Candidates.csv")
        if not path:
            return
        try:
            # Exclusive creation prevents accidentally replacing an existing source file.
            with open(path, "x", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["path","bytes","age_days","modified","recorded_access","category","recommendation"])
                for item in self.result.items:
                    writer.writerow([str(item.path), item.size, item.age_days, _date(item.modified),
                                     _date(item.accessed), item.category, item.recommendation])
            messagebox.showinfo("Report saved", "CSV contains the displayed largest candidates only; no files were moved.")
        except FileExistsError:
            messagebox.showerror("Export", "That report already exists. Choose a new filename.")
        except OSError as exc:
            messagebox.showerror("Export", str(exc))
