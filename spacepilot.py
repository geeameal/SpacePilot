"""SpacePilot desktop interface. Run with Python 3.11+ on Windows."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib.request import Request, urlopen
import webbrowser

from core import VERSION, RELEASES, cleanup_rules, clean, disk_usage, format_size, largest_files, local_appdata, scan
from monitor import data_dir, history, run_monitor, schedule
from archive_ui import ArchivePanel


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"SpacePilot  |  {VERSION} Development Preview")
        self.geometry("1040x730")
        self.minsize(960, 650)
        self.configure(bg="#f3f6fa")
        self.rules = cleanup_rules(local_appdata())
        self.candidates = []
        self.busy = False
        self.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f6fa")
        style.configure("TLabel", background="#f3f6fa", foreground="#142742", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 26, "bold"))
        style.configure("Headline.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("TButton", font=("Segoe UI", 10), padding=8)
        style.configure("Treeview", rowheight=30, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        self.wrap = ttk.Frame(self, padding=20)
        self.wrap.pack(fill="both", expand=True)
        ttk.Label(self.wrap, text="SpacePilot", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.wrap, text="Storage monitoring  •  Review-first cleanup  •  Local only").pack(anchor="w", pady=(0, 16))
        self.drives = ttk.Frame(self.wrap)
        self.drives.pack(fill="x")
        self.refresh_drives()
        tabs = ttk.Notebook(self.wrap)
        tabs.pack(fill="both", expand=True, pady=16)
        cleanup_tab = ttk.Frame(tabs, padding=10)
        files_tab = ttk.Frame(tabs, padding=10)
        archive_tab = ttk.Frame(tabs, padding=10)
        settings_tab = ttk.Frame(tabs, padding=10)
        tabs.add(cleanup_tab, text="Cleanup")
        tabs.add(files_tab, text="Large files")
        tabs.add(archive_tab, text="Smart archive")
        tabs.add(settings_tab, text="Monitoring & updates")
        ttk.Label(cleanup_tab, text="Eligible files are listed by category. Uncheck a category to keep it.").pack(anchor="w")
        self.flags = {r: tk.BooleanVar(value=True) for r in self.rules}
        self.rule_labels = {}
        for rule, flag in self.flags.items():
            label = ttk.Checkbutton(cleanup_tab, text=rule.label, variable=flag, command=self.update_total)
            label.pack(anchor="w", pady=2)
            self.rule_labels[rule] = label
        self.total = ttk.Label(cleanup_tab, text="Run a scan to estimate recoverable space.", style="Headline.TLabel")
        self.total.pack(anchor="w", pady=10)
        controls = ttk.Frame(cleanup_tab)
        controls.pack(anchor="w")
        self.scan_btn = ttk.Button(controls, text="Scan temporary files", command=self.scan_preview)
        self.scan_btn.pack(side="left", padx=(0, 8))
        ttk.Button(controls, text="View file list", command=self.preview_file_list).pack(side="left", padx=(0, 8))
        self.clean_btn = ttk.Button(controls, text="Clean selected", command=self.clean_selected, state="disabled")
        self.clean_btn.pack(side="left")
        ttk.Button(controls, text="Windows storage settings", command=lambda: os.startfile("ms-settings:storagesense")).pack(side="left", padx=8)
        ttk.Label(cleanup_tab, text="Only aged top-level temporary files and pip caches are eligible. Deletion is permanent.", wraplength=660).pack(anchor="w", pady=10)
        ttk.Label(files_tab, text="Pick any local folder to find up to 50 large files (100 MiB+). Nothing is deleted here.").pack(anchor="w")
        ttk.Button(files_tab, text="Choose folder and scan", command=self.find_large).pack(anchor="w", pady=8)
        table_wrap = ttk.Frame(files_tab)
        table_wrap.pack(fill="both", expand=True)
        self.table = ttk.Treeview(table_wrap, columns=("size", "path"), show="headings")
        self.table.heading("size", text="Size")
        self.table.heading("path", text="File")
        self.table.column("size", width=105, stretch=False)
        self.table.column("path", width=650)
        scroll = ttk.Scrollbar(table_wrap, orient="vertical", command=self.table.yview)
        xscroll = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
        scroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", self.open_parent)
        ttk.Label(settings_tab, text="Automatic monitoring", style="Headline.TLabel").pack(anchor="w")
        ttk.Label(settings_tab, text="Checks fixed drives every two hours while signed in and warns below 15% free. No scheduled deletions.", wraplength=660).pack(anchor="w", pady=6)
        for title, action in [("Enable monitoring", lambda: self.set_schedule(True)),
                              ("Disable monitoring", lambda: self.set_schedule(False)),
                              ("View cleanup and monitor history", self.show_history),
                              ("Check for updates", self.check_updates),
                              ("Open GitHub releases", lambda: webbrowser.open(RELEASES))]:
            ttk.Button(settings_tab, text=title, command=action).pack(anchor="w", pady=3)
        self.status = ttk.Label(self.wrap, text="Ready")
        self.status.pack(anchor="w")
        self.archive_panel = ArchivePanel(archive_tab, self)

    def close(self):
        if self.busy:
            messagebox.showinfo("SpacePilot", "Please wait for the current operation to finish.")
        else:
            self.destroy()

    def refresh_drives(self):
        for child in self.drives.winfo_children():
            child.destroy()
        for d, free, total in disk_usage():
            row = ttk.Frame(self.drives)
            row.pack(fill="x", pady=4)
            pct = 100 * free / total if total else 0
            ttk.Label(row, text=f"{d}   {format_size(free)} free of {format_size(total)}",
                      foreground="#a52a2a" if pct < 15 else "#142742", width=40).pack(side="left")
            ttk.Progressbar(row, maximum=100, value=100-pct).pack(side="left", fill="x", expand=True)
            ttk.Label(row, text=f"{pct:.1f}% free", width=12).pack(side="left", padx=8)

    def worker(self, label, work, done, always=None):
        if self.busy:
            messagebox.showinfo("SpacePilot", "An operation is already running.")
            return
        self.busy = True
        self.scan_btn.configure(state="disabled")
        self.clean_btn.configure(state="disabled")
        self.status.configure(text=label)
        def execute():
            try:
                value = work()
                self.after(0, lambda: finish(value, None))
            except Exception as exc:
                self.after(0, lambda err=str(exc): finish(None, err))
        def finish(value, error):
            self.busy = False
            self.scan_btn.configure(state="normal")
            self.status.configure(text="Ready" if error is None else "Operation failed")
            try:
                if error is not None:
                    messagebox.showerror("SpacePilot", error)
                else:
                    done(value)
            finally:
                if always:
                    always()
                self.update_total()
        threading.Thread(target=execute, daemon=True).start()

    def scan_preview(self):
        self.candidates = []
        self.worker("Scanning approved cleanup locations…", lambda: scan(self.rules), self.report_scan)

    def report_scan(self, candidates):
        self.candidates = candidates
        self.refresh_drives()
        history().info("Cleanup preview: %d files, %s", len(candidates), format_size(sum(c.size for c in candidates)))
        self.update_total()

    def update_total(self):
        selected = self.selected()
        for rule, label in self.rule_labels.items():
            matching = [c for c in self.candidates if c.rule == rule]
            label.configure(text=f"{rule.label}  —  {len(matching)} files, {format_size(sum(c.size for c in matching))}")
        self.total.configure(text=f"Selected: {len(selected)} files  •  {format_size(sum(c.size for c in selected))} estimated")
        self.clean_btn.configure(state="normal" if selected and not self.busy else "disabled")

    def preview_file_list(self):
        selected = self.selected()
        if not selected:
            messagebox.showinfo("Preview", "Scan and select a nonempty category first.")
            return
        window = tk.Toplevel(self)
        window.title("Exact cleanup preview")
        window.geometry("850x430")
        ttk.Label(window, text=f"{len(selected)} selected files. Review before returning to cleanup.").pack(anchor="w", padx=10, pady=10)
        wrapper = ttk.Frame(window)
        wrapper.pack(fill="both", expand=True, padx=10, pady=10)
        view = tk.Text(wrapper, wrap="none", font=("Consolas", 10))
        vertical = ttk.Scrollbar(wrapper, command=view.yview)
        horizontal = ttk.Scrollbar(window, orient="horizontal", command=view.xview)
        view.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        view.pack(fill="both", expand=True)
        view.insert("1.0", "\n".join(f"{format_size(c.size):>12}   {c.path}" for c in selected))
        view.configure(state="disabled")

    def selected(self):
        return [c for c in self.candidates if self.flags[c.rule].get()]

    def clean_selected(self):
        selected = self.selected()
        if not selected or self.busy:
            return
        if not messagebox.askyesno("Confirm permanent deletion", f"Delete {len(selected)} previewed files ({format_size(sum(c.size for c in selected))})?\n\nChanged, inaccessible or unsafe files are skipped. Cache contents may need to be downloaded again."):
            return
        def work():
            return clean(selected, self.rules)
        def done(result):
            count, size, skipped = result
            history().info("Cleanup: %d removed (%s logical file bytes); %d skipped", count, format_size(size), skipped)
            self.candidates = []
            self.refresh_drives()
            messagebox.showinfo("Cleanup finished", f"Removed: {count} files\nLogical file bytes: {format_size(size)}\nSkipped: {skipped}\n\nRefresh a scan before another cleanup.")
        self.worker("Cleaning selected files…", work, done)

    def find_large(self):
        if self.busy:
            return
        directory = filedialog.askdirectory()
        if not directory:
            return
        self.table.delete(*self.table.get_children())
        def done(results):
            for size, path in results:
                self.table.insert("", "end", values=(format_size(size), path))
            self.status.configure(text=f"Found {len(results)} large files. Double-click to open containing folder.")
        self.worker("Scanning large files (read-only)…", lambda: largest_files(Path(directory)), done)

    def open_parent(self, event=None):
        item = self.table.focus()
        if item:
            path = self.table.item(item, "values")[1]
            os.startfile(str(Path(path).parent))

    def set_schedule(self, enable):
        if enable and not messagebox.askyesno("Enable monitoring", "Create a Windows task to check storage every two hours? Keep SpacePilot at its current path."):
            return
        self.worker("Updating Windows Task Scheduler…", lambda: schedule(enable),
                    lambda _: messagebox.showinfo("SpacePilot", "Monitoring enabled." if enable else "Monitoring disabled."))

    def show_history(self):
        path = data_dir() / "history.log"
        if path.exists():
            os.startfile(str(path))
        else:
            messagebox.showinfo("History", "No history recorded yet.")

    def check_updates(self):
        def work():
            req = Request("https://api.github.com/repos/geeameal/SpacePilot/releases/latest", headers={"User-Agent": f"SpacePilot/{VERSION}", "Accept": "application/vnd.github+json"})
            with urlopen(req, timeout=10) as response:
                release = json.loads(response.read(1000000))
            tag = release.get("tag_name", "")
            if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
                raise ValueError("Unrecognized release version.")
            return tuple(map(int, tag.lstrip("v").split("."))) > tuple(map(int, VERSION.split("."))), tag
        def done(result):
            newer, tag = result
            if newer:
                if messagebox.askyesno("Update available", f"Release {tag} is available. Open the official releases page?"):
                    webbrowser.open(RELEASES)
            else:
                messagebox.showinfo("Updates", f"No newer stable release found ({tag}).")
        self.worker("Checking official GitHub releases…", work, done)


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("SpacePilot is a Windows application.")
    if "--monitor" in sys.argv:
        run_monitor()
    else:
        App().mainloop()
