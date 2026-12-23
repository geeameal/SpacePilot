"""SpacePilot desktop interface. Run with Python 3.11+ on Windows."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from core import VERSION, RELEASES, cleanup_rules, clean, disk_usage, format_size, largest_files, local_appdata, scan
from monitor import data_dir, history, run_monitor, schedule
from archive_ui import ArchivePanel
import updates
import release_trust


class App(tk.Tk):
    def __init__(self, automatic_updates=True):
        super().__init__()
        self.title(f"SpacePilot  |  {VERSION} Development Preview")
        self.geometry("1040x730")
        self.minsize(960, 650)
        self.configure(bg="#f3f6fa")
        self.rules = cleanup_rules(local_appdata())
        self.candidates = []
        self.busy = False
        self.update_release = None
        self.update_required = False
        self.last_auto_check = 0.0
        self.work_token = 0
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
        self.update_banner = ttk.Label(settings_tab, text="Publisher-signed updates • " + VERSION, wraplength=780)
        self.update_banner.pack(anchor="w", pady=4)
        self.install_button = ttk.Button(settings_tab, text="Install available update", command=self.install_update, state="disabled")
        self.install_button.pack(anchor="w", pady=4)
        ttk.Label(settings_tab, text="Checks at launch and daily. Installation requires your approval. A signed required update may pause new scans and cleanup. Failed checks never lock your data.", wraplength=780).pack(anchor="w", pady=4)
        self.status = ttk.Label(self.wrap, text="Ready", font=("Segoe UI", 11, "bold"))
        self.status.pack(anchor="w")
        self.operation_mode = None
        self.operation_progress = ttk.Progressbar(self.wrap, mode="indeterminate", maximum=100, length=360)
        self.operation_progress.pack(fill="x", pady=(5, 1))
        self.archive_panel = ArchivePanel(archive_tab, self)
        if automatic_updates:
            self.after(1400, self.auto_update_tick)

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

    def worker(self, label, work, done, always=None, quiet=False):
        if self.busy:
            messagebox.showinfo("SpacePilot", "An operation is already running.")
            return
        self.busy = True
        self.work_token += 1
        token = self.work_token
        self.operation_mode = "indeterminate"
        self.operation_progress.configure(mode="indeterminate", value=0)
        self.operation_progress.start(12)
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
            self.operation_progress.stop()
            self.operation_progress.configure(mode="determinate", value=0)
            self.operation_mode = None
            self.scan_btn.configure(state="normal")
            self.status.configure(text="Ready" if error is None else "Operation failed")
            try:
                if error is not None:
                    if quiet:
                        self.status.configure(text="Ready — update check unavailable")
                        if always is None:
                            self.update_banner.configure(text="Update check unavailable; retry manually.")
                    else:
                        messagebox.showerror("SpacePilot", error)
                else:
                    done(value)
            finally:
                try:
                    if self.winfo_exists():
                        if always:
                            always()
                        if not self.busy:
                            self.update_total()
                except tk.TclError:
                    pass
        threading.Thread(target=execute, daemon=True).start()

    def report_progress(self, label, completed=None, total=None):
        token = self.work_token
        def display():
            if not self.busy or token != self.work_token:
                return
            self.status.configure(text=label)
            if total and total > 0:
                if self.operation_mode != "determinate":
                    self.operation_progress.stop()
                    self.operation_progress.configure(mode="determinate", maximum=100)
                    self.operation_mode = "determinate"
                self.operation_progress.configure(value=min(100, 100 * completed / total))
            elif self.operation_mode != "indeterminate":
                self.operation_progress.configure(mode="indeterminate", value=0)
                self.operation_progress.start(12)
                self.operation_mode = "indeterminate"
        self.after(0, display)

    def allow_new_operation(self):
        if self.update_required:
            messagebox.showinfo("Update required", "A verified publisher release requires an update before new scans or cleanup. Open Monitoring & updates to install. Existing results and files remain accessible.")
            return False
        return True

    def scan_preview(self):
        if self.busy or not self.allow_new_operation():
            return
        self.candidates = []
        self.worker("Scanning approved cleanup locations…",
                    lambda: scan(self.rules, progress=lambda n,m: self.report_progress(f"Scanned {n:,} files | {m:,} cleanup candidates")),
                    self.report_scan)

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
        if not selected or self.busy or not self.allow_new_operation():
            return
        if not messagebox.askyesno("Confirm permanent deletion", f"Delete {len(selected)} previewed files ({format_size(sum(c.size for c in selected))})?\n\nChanged, inaccessible or unsafe files are skipped. Cache contents may need to be downloaded again."):
            return
        def work():
            return clean(selected, self.rules, progress=lambda n,t: self.report_progress(f"Cleaning {n:,} of {t:,} files", n,t))
        def done(result):
            count, size, skipped = result
            history().info("Cleanup: %d removed (%s logical file bytes); %d skipped", count, format_size(size), skipped)
            self.candidates = []
            self.refresh_drives()
            messagebox.showinfo("Cleanup finished", f"Removed: {count} files\nLogical file bytes: {format_size(size)}\nSkipped: {skipped}\n\nRefresh a scan before another cleanup.")
        self.worker("Cleaning selected files…", work, done)

    def find_large(self):
        if self.busy or not self.allow_new_operation():
            return
        directory = filedialog.askdirectory()
        if not directory:
            return
        self.table.delete(*self.table.get_children())
        def done(results):
            for size, path in results:
                self.table.insert("", "end", values=(format_size(size), path))
            self.status.configure(text=f"Found {len(results)} large files. Double-click to open containing folder.")
        self.worker("Scanning large files (read-only)…", lambda: largest_files(Path(directory), progress=lambda n: self.report_progress(f"Large file scan: {n:,} files examined")), done)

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

    def auto_update_tick(self):
        if not self.busy and (self.last_auto_check == 0 or time.monotonic() >= self.last_auto_check + 86400):
            self.check_updates(automatic=True)
        self.after(60000, self.auto_update_tick)

    def check_updates(self, automatic=False):
        if self.busy:
            if not automatic:
                messagebox.showinfo("SpacePilot", "Wait for the current operation to finish.")
            return
        self.last_auto_check = time.monotonic()
        if not release_trust.PUBLISHER_PUBLIC_KEY:
            self.update_banner.configure(text="Publisher signing key not configured in this build. Obtain the next official release manually.")
            if not automatic:
                messagebox.showinfo("Updates", "Publisher signing key not configured in this build. Open GitHub releases to check manually.")
            return
        self.update_required = False
        self.update_release = None
        self.install_button.configure(state="disabled")
        def work():
            try:
                return updates.check_update(VERSION), None
            except Exception as exc:
                return None, str(exc)
        def done(outcome):
            release, error = outcome
            if error:
                self.update_banner.configure(text="Update check unavailable or untrusted. No feature lock applied.")
                if not automatic:
                    messagebox.showinfo("Updates", "The release could not be verified. SpacePilot remains usable.\n" + error)
                return
            if release is None:
                self.update_banner.configure(text=f"No newer stable release found. Current: {VERSION}.")
                if not automatic:
                    messagebox.showinfo("Updates", "SpacePilot is up to date.")
                return
            self.update_release = release
            self.update_required = release.required
            self.install_button.configure(state="normal")
            text = f"Signed release {release.version} is available."
            if release.required:
                text += " Update required for new scans and cleanup."
            self.update_banner.configure(text=text)
            if release.required or not automatic:
                if messagebox.askyesno("Verified required update" if release.required else "Verified update available",
                                       text + "\n\nInstall the verified release and restart now?"):
                    self.install_update(confirmed=True)
        self.worker("Checking publisher-signed GitHub releases…", work, done, quiet=automatic)

    def install_update(self, confirmed=False):
        if self.busy or self.update_release is None:
            return
        if not updates.portable_available():
            self.update_required = False
            messagebox.showinfo("Updates", "Self-installation is available only for the regular Windows executable. Download the official release manually.")
            webbrowser.open(RELEASES)
            return
        release = self.update_release
        if not confirmed and not messagebox.askyesno("Install verified update", f"Download SpacePilot {release.version} ({format_size(release.size)}) and restart? Existing files and the older working executable are preserved."):
            return
        def progress(completed,total):
            if total:
                self.report_progress(f"Downloading signed update: {format_size(completed)} of {format_size(total)}",completed,total)
            else:
                self.report_progress("Verifying and testing new SpacePilot version…")
        def work():
            try:
                return updates.install_and_launch(release,VERSION,data_dir(),progress), None
            except Exception as exc:
                return None, str(exc)
        def done(result):
            binary,error = result
            if error:
                self.update_required = False
                self.update_banner.configure(text="Update installation failed; the current version remains usable. Retry or download manually.")
                messagebox.showerror("Update failed", error)
                return
            self.destroy()
        self.worker("Preparing verified update…",work,done)


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        try:
            expected = sys.argv[sys.argv.index("--expected-version")+1]
            assert VERSION == expected
            assert callable(updates.check_update) and callable(release_trust.verify_manifest)
            raise SystemExit(0)
        except (ValueError, IndexError, AssertionError):
            raise SystemExit(1)
    if os.name != "nt":
        raise SystemExit("SpacePilot is a Windows application.")
    if "--ui-self-test" in sys.argv:
        app=App(automatic_updates=False)
        app.withdraw()
        app.update_idletasks()
        assert app.operation_progress.winfo_exists()
        assert app.archive_panel.tree.winfo_exists()
        app.destroy()
        raise SystemExit(0)
    if "--monitor" in sys.argv:
        run_monitor()
    else:
        if "--ignore-managed" not in sys.argv:
            try:
                if updates.redirect_to_managed(VERSION,data_dir()):
                    raise SystemExit(0)
            except (OSError,ValueError,RuntimeError):
                pass
        App().mainloop()
