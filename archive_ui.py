"""Folder-first archive review and explicit decisions; no file operations."""
from __future__ import annotations
import csv
import datetime
import os
from pathlib import Path
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from archive import archive_scan, folder_archive_scan, ArchiveGroup, FolderArchiveResult, MIB
from core import checked_directory, format_size, safe_stat


def _date(timestamp):
    try:
        return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return "Unknown"


class ArchivePanel:
    def __init__(self, tab, app):
        self.app, self.root_path, self.destination = app, None, None
        self.result, self.cancel_event = None, None
        self.items, self.decisions = {}, {}
        ttk.Label(tab, text="Smart Archive Assistant", style="Headline.TLabel").pack(anchor="w")
        ttk.Label(tab, text="Review whole folders, including small files and related GIS data. Nothing is automatically moved or deleted.",
                  wraplength=850).pack(anchor="w", pady=(2,5))
        options = ttk.Frame(tab)
        options.pack(fill="x")
        ttk.Button(options, text="Source folder / drive", command=self.choose_source).pack(side="left")
        self.folder_label = ttk.Label(options, text="No source selected", width=34)
        self.folder_label.pack(side="left", padx=8)
        self.days = tk.StringVar(value="90")
        self.minimum = tk.StringVar(value="100")
        ttk.Label(options, text="Age (days)").pack(side="left", padx=2)
        ttk.Combobox(options, values=("30","60","90","180","365"), textvariable=self.days,
                     state="readonly", width=5).pack(side="left")
        ttk.Label(options, text="Min MiB").pack(side="left", padx=(8,2))
        ttk.Combobox(options, values=("10","50","100","250","500","1024"), textvariable=self.minimum,
                     state="readonly", width=6).pack(side="left")
        controls = ttk.Frame(tab)
        controls.pack(fill="x", pady=5)
        self.group_mode = tk.BooleanVar(value=True)
        ttk.Checkbutton(controls,text="Group whole folders",variable=self.group_mode).pack(side="left",padx=(0,5))
        self.scan_btn = ttk.Button(controls,text="Scan",command=self.scan)
        self.scan_btn.pack(side="left")
        self.cancel_btn = ttk.Button(controls,text="Cancel",command=self.cancel,state="disabled")
        self.cancel_btn.pack(side="left",padx=4)
        ttk.Button(controls,text="External destination",command=self.choose_destination).pack(side="left",padx=4)
        self.export_btn = ttk.Button(controls,text="Export CSV",command=self.export,state="disabled")
        self.export_btn.pack(side="left",padx=4)
        self.destination_label = ttk.Label(tab,text="Optional: choose an external drive to check available capacity.",wraplength=820)
        self.destination_label.pack(anchor="w")
        self.summary = ttk.Label(tab,text="Select a source and scan.",style="Headline.TLabel",wraplength=840)
        self.summary.pack(anchor="w",pady=5)
        tree_box=ttk.Frame(tab)
        tree_box.pack(fill="both",expand=True)
        columns=("path","size","old_size","age","recent","recommendation","decision")
        self.tree=ttk.Treeview(tree_box,columns=columns,show="headings",selectmode="browse",height=5)
        for key,label,width in (
                ("path","Folder / file",320),("size","Observed size",115),("old_size","Old data",95),
                ("age","Newest age",95),("recent","Recent",70),("recommendation","Recommendation",205),("decision","Your decision",145)):
            self.tree.heading(key,text=label)
            self.tree.column(key,width=width,stretch=False)
        vs=ttk.Scrollbar(tree_box,orient="vertical",command=self.tree.yview)
        hs=ttk.Scrollbar(tree_box,orient="horizontal",command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        vs.pack(side="right",fill="y")
        hs.pack(side="bottom",fill="x")
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.selection_changed)
        self.tree.bind("<Double-1>",self.reveal_selected)
        actions=ttk.Frame(tab)
        actions.pack(fill="x",pady=3)
        self.reveal_btn=ttk.Button(actions,text="Reveal in Explorer",command=self.reveal_selected,state="disabled")
        self.reveal_btn.pack(side="left")
        self.inside_btn=ttk.Button(actions,text="Scan inside",command=self.scan_inside,state="disabled")
        self.inside_btn.pack(side="left",padx=4)
        ttk.Button(actions,text="Up one folder",command=self.go_up).pack(side="left",padx=4)
        self.decision_var=tk.StringVar(value="Review")
        self.decision_box=ttk.Combobox(actions,textvariable=self.decision_var,state="disabled",
                                       values=("Review","Keep","Archive","Review for deletion"),width=18)
        self.decision_box.pack(side="left",padx=4)
        self.decision_box.bind("<<ComboboxSelected>>",self.set_decision)
        self.details=ttk.Label(tab,text="Select a result for the full path and folder details.",wraplength=840)
        self.details.pack(anchor="w")
        ttk.Label(tab,text="Old timestamps do not prove a file is unused. Mixed or incomplete folders need inspection. "
                           "Copy and verify the whole folder before removing its source; review deletions in Explorer.",
                  wraplength=840).pack(anchor="w",pady=(3,0))

    def set_source(self,path):
        self.root_path=Path(path)
        self.folder_label.configure(text=str(self.root_path))
        self.result=None
        self.items.clear()
        self.decisions.clear()
        self.tree.delete(*self.tree.get_children())
        self.summary.configure(text="Ready to scan.")
        self.export_btn.configure(state="disabled")
        self.selection_changed()
        self.refresh_destination()

    def choose_source(self):
        if self.app.busy:
            return
        path=filedialog.askdirectory(title="Select a personal folder or internal drive")
        if path:
            self.set_source(path)

    def choose_destination(self):
        if self.app.busy:
            return
        path=filedialog.askdirectory(title="Choose a folder on your external archive drive")
        if path:
            try:
                checked_directory(Path(path))
                self.destination=Path(path)
                self.refresh_destination()
            except (OSError,ValueError) as exc:
                messagebox.showerror("Archive destination",str(exc))

    def refresh_destination(self):
        if self.destination is None:
            return
        try:
            free=shutil.disk_usage(self.destination).free
            text=f"Destination: {self.destination} — {format_size(free)} available."
            item=self.current()
            size=item.observed_bytes if isinstance(item,ArchiveGroup) else getattr(item,"size",0)
            if self.root_path and self.root_path.anchor.casefold()==self.destination.anchor.casefold():
                text+=" Same drive; use a separate external device."
            elif size:
                text+=" Selected observed size fits." if size<=free else " Selected item exceeds free space."
                text+=" Verify actual size and dependencies."
            self.destination_label.configure(text=text)
        except OSError:
            self.destination_label.configure(text="Destination unavailable. Reconnect the drive.")

    def scan(self):
        if self.app.busy or not self.app.allow_new_operation():
            return
        if self.root_path is None:
            self.choose_source()
        if self.root_path is None:
            return
        source=self.root_path
        days,minimum=int(self.days.get()),int(self.minimum.get())*MIB
        grouped=self.group_mode.get()
        self.cancel_event=threading.Event()
        event=self.cancel_event
        self.result=None
        self.items.clear()
        self.decisions.clear()
        self.tree.delete(*self.tree.get_children())
        self.selection_changed()
        self.scan_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.export_btn.configure(state="disabled")
        self.summary.configure(text="Scanning file metadata; please wait.")
        def progress(examined,matches,size,directory):
            self.app.report_progress(f"Scanned {examined:,} files | {matches:,} old data matches | {format_size(size)}")
        def work():
            scanner=folder_archive_scan if grouped else archive_scan
            return scanner(source,days,minimum,cancel=event,progress=progress)
        self.app.worker("Scanning folder groups (read-only)…" if grouped else "Scanning archive files (read-only)…",
                        work,self.show_result,always=self.scan_finished)

    def cancel(self):
        if self.cancel_event:
            self.cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self.summary.configure(text="Cancelling scan…")

    def scan_finished(self):
        self.scan_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.cancel_event=None
        if self.result is None:
            self.summary.configure(text="Scan did not complete. Choose a personal folder and try again.")

    def show_result(self,result):
        self.result=result
        self.items.clear()
        self.decisions.clear()
        self.tree.delete(*self.tree.get_children())
        for n,item in enumerate(result.items):
            key=str(n)
            self.items[key]=item
            self.decisions[key]="Review"
            if isinstance(item,ArchiveGroup):
                label=("Folder: " if item.is_folder else "File: ")+str(item.path)
                values=(label,format_size(item.observed_bytes),format_size(item.matching_bytes),f"{item.age_days}d",
                        item.recent_files,item.recommendation,"Review")
            else:
                label="File: "+str(item.path)
                values=(label,format_size(item.size),format_size(item.size),f"{item.age_days}d",0,
                        item.recommendation,"Review")
            self.tree.insert("","end",iid=key,values=values)
        prefix="Partial scan: " if result.cancelled else ""
        if isinstance(result,FolderArchiveResult):
            label=f"{result.count:,} groups • {format_size(result.total_bytes)} observed • {format_size(result.matching_bytes)} older data"
        else:
            label=f"{result.count:,} files • {format_size(result.total_bytes)} matching"
        self.summary.configure(text=f"{prefix}{label} • {result.skipped:,} excluded / unreadable")
        self.export_btn.configure(state="normal" if result.items else "disabled")
        self.selection_changed()

    def current(self):
        return self.items.get(self.tree.focus())

    def selection_changed(self,_event=None):
        item=self.current()
        if item is None:
            self.reveal_btn.configure(state="disabled")
            self.inside_btn.configure(state="disabled")
            self.decision_box.configure(state="disabled")
            self.details.configure(text="Select a result for full path and details.")
        else:
            self.reveal_btn.configure(state="normal")
            self.inside_btn.configure(state="normal" if isinstance(item,ArchiveGroup) and item.is_folder else "disabled")
            can_decide=(not self.result.cancelled and (item.eligible_for_review if isinstance(item,ArchiveGroup) else item.category!="GIS / mapping"))
            self.decision_box.configure(state="readonly",values=("Review","Keep","Archive","Review for deletion") if can_decide else ("Review","Keep"))
            self.decision_var.set(self.decisions.get(self.tree.focus(),"Review"))
            if isinstance(item,ArchiveGroup):
                detail=f"{item.path} | {item.file_count:,} files, {item.match_count:,} old data matches; newest recorded activity {_date(item.latest_activity)}."
                if item.excluded or item.software_files:
                    detail+=f" {item.excluded} excluded, {item.software_files} software-like files. Do not move the whole folder."
                elif item.recent_files:
                    detail+=f" {item.recent_files} recently active; scan inside before deciding."
            else:
                detail=f"{item.path} | Modified {_date(item.modified)} | Recorded access {_date(item.accessed)}."
            self.details.configure(text=detail)
        self.refresh_destination()

    def set_decision(self,_event=None):
        item=self.current()
        if item is None:
            return
        decision=self.decision_var.get()
        if decision in ("Archive","Review for deletion"):
            allowed=not self.result.cancelled and (item.eligible_for_review if isinstance(item,ArchiveGroup) else item.category!="GIS / mapping")
            if not allowed:
                self.decision_var.set("Review")
                return
        self.decisions[self.tree.focus()]=decision
        self.tree.set(self.tree.focus(),"decision",decision)

    def reveal_selected(self,_event=None):
        item=self.current()
        if item is None:
            return
        try:
            safe_stat(item.path)
            # Select the entire folder in its parent, not one of its contents.
            if not isinstance(item,ArchiveGroup) and item.category=="GIS / mapping":
                os.startfile(str(item.path.parent))
            elif isinstance(item,ArchiveGroup) and not item.is_folder and item.gis_files:
                os.startfile(str(item.path.parent))
            else:
                explorer=Path(os.environ["SystemRoot"])/"explorer.exe"
                subprocess.Popen([str(explorer),f"/select,{item.path}"],shell=False)
        except (OSError,ValueError,KeyError) as exc:
            messagebox.showerror("Reveal in Explorer",str(exc))

    def scan_inside(self):
        item=self.current()
        if self.app.busy or not isinstance(item,ArchiveGroup) or not item.is_folder:
            return
        self.group_mode.set(True)
        self.set_source(item.path)
        self.scan()

    def go_up(self):
        if self.app.busy or self.root_path is None or self.root_path.parent==self.root_path:
            return
        self.set_source(self.root_path.parent)
        self.scan()

    def export(self):
        if self.app.busy or not self.result or not self.result.items:
            return
        path=filedialog.asksaveasfilename(title="Save archive review report",defaultextension=".csv",
                                         filetypes=[("CSV report","*.csv")],initialfile="SpacePilot_Archive_Review.csv")
        if not path:
            return
        try:
            with open(path,"x",encoding="utf-8-sig",newline="") as handle:
                writer=csv.writer(handle)
                grouped=isinstance(self.result,FolderArchiveResult)
                if grouped:
                    writer.writerow(["path","type","observed_bytes","old_matching_bytes","files","old_matches","newest_recorded_activity",
                                     "newest_age_days","recent_files","excluded_items","software_indicators","recommendation","decision"])
                else:
                    writer.writerow(["path","bytes","age_days","modified","recorded_access","category","recommendation","decision"])
                for key,item in self.items.items():
                    decision=self.decisions[key]
                    if isinstance(item,ArchiveGroup):
                        writer.writerow([str(item.path),"folder" if item.is_folder else "file",item.observed_bytes,
                                         item.matching_bytes,item.file_count,item.match_count,_date(item.latest_activity),item.age_days,
                                         item.recent_files,item.excluded,item.software_files,item.recommendation,decision])
                    else:
                        writer.writerow([str(item.path),item.size,item.age_days,_date(item.modified),_date(item.accessed),
                                         item.category,item.recommendation,decision])
            messagebox.showinfo("Report saved","Exported displayed results and your decisions; no files were moved or deleted.")
        except FileExistsError:
            messagebox.showerror("Export","That report already exists. Choose a new filename.")
        except OSError as exc:
            messagebox.showerror("Export",str(exc))
