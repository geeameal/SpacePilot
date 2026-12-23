"""Read-only archive recommendations based on file metadata, not usage tracking."""
from __future__ import annotations

import heapq
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from core import checked_directory, safe_stat

DAY = 86400
MIB = 1024 ** 2
MAX_RESULTS = 250
FILE_TYPES = {
    "GIS / mapping": frozenset(".tif .tiff .gpkg .shp .kml .kmz .geojson .gml .dem .img .ecw .las .laz .qgz .qgs .sid .vrt .gdb .grd .asc .jp2 .geotiff .tab .map .dat .ind".split()),
    "Media": frozenset(".jpg .jpeg .png .webp .heic .dng .raw .mp4 .mov .mkv .avi .wmv .mp3 .wav .m4a .flac .mts .m2ts".split()),
    "Documents": frozenset(".pdf .doc .docx .xls .xlsx .ppt .pptx .odt .ods .odp .csv .txt .rtf .md".split()),
    "Archives / backups": frozenset(".zip .7z .rar .tar .gz .bz2 .xz .bak .tgz".split()),
}
PROTECTED_NAMES = frozenset({
    "windows", "windows.old", "program files", "program files (x86)", "programdata",
    "appdata", "application data", "system volume information", "$recycle.bin",
    "recovery", "boot", "efi", "msocache", "perflogs", "documents and settings",
    "node_modules", "__pycache__", "site-packages", "dist-packages", "venv",
    "env", "conda", "miniconda3", "anaconda3", "packages", "package cache",
    "system32", "winsxs", "softwaredistribution", "driverstore", "pip-cache",
    "cache", "caches", "temp", "tmp",
    "docker", "docker desktop", "docker-desktop", "dockerdata", "docker-data", "dockerdesktop",
})
EXCLUDED_ATTRIBUTES = 0x2 | 0x4  # Hidden and system.


@dataclass(frozen=True)
class ArchiveCandidate:
    path: Path
    size: int
    modified: float
    accessed: float
    activity: float
    age_days: int
    category: str

    @property
    def recommendation(self):
        if self.category == "GIS / mapping":
            return "Review whole GIS project"
        return "High priority" if self.age_days >= 180 else (
            "Archive candidate" if self.age_days >= 90 else "Review")


@dataclass(frozen=True)
class ArchiveResult:
    items: tuple[ArchiveCandidate, ...]
    count: int
    total_bytes: int
    files_examined: int
    skipped: int
    cancelled: bool


def is_protected_name(name: str) -> bool:
    folded = name.casefold()
    return (folded in PROTECTED_NAMES or folded.startswith(".")
            or folded.startswith("onedrive") or folded.startswith("docker-desktop")
            or folded.startswith("$"))


def category_for(path: Path):
    return next((group for group, extensions in FILE_TYPES.items()
                 if path.suffix.casefold() in extensions), None)


def _is_hidden_system(info):
    return bool(getattr(info, "st_file_attributes", 0) & EXCLUDED_ATTRIBUTES)


def _project_marker(directory):
    # Do not recommend parts of software environments or source repositories.
    return any((directory / marker).exists()
               for marker in (".git", "pyvenv.cfg", "conda-meta", "node_modules"))


def _is_other_profile(directory, home):
    # C:\Users (or equivalent drive) may be traversed, but only the current
    # profile is eligible. Explicit selections of other users are also blocked.
    if os.name != "nt":
        return False
    profile_parent = home.parent
    try:
        rel = directory.relative_to(profile_parent)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0].casefold() != home.name.casefold()


def _protected_directory(directory, home):
    for part in (*reversed(directory.parents), directory):
        if part.name and (is_protected_name(part.name) or _is_other_profile(part, home)):
            return True
        if part.name and _is_hidden_system(safe_stat(part)):
            return True
        if _project_marker(part):
            return True
    return False


def file_activity(info):
    created = getattr(info, "st_birthtime", info.st_ctime if os.name == "nt" else 0)
    return max(info.st_mtime, info.st_atime, created)


def _candidate(path, info, now, days, minimum):
    if not stat.S_ISREG(info.st_mode) or _is_hidden_system(info):
        return None
    if info.st_nlink != 1 or info.st_size < minimum or is_protected_name(path.name):
        return None
    category = category_for(path)
    if not category:
        return None
    # Creation time helps avoid flagging newly copied files with old timestamps.
    # On Windows, st_ctime represents creation time through Python 3.11;
    # newer Python exposes st_birthtime. On POSIX ctime is metadata change time.
    activity = file_activity(info)
    if activity > now - days * DAY:
        return None
    return ArchiveCandidate(path, info.st_size, info.st_mtime, info.st_atime,
                            activity, max(0, int((now - activity) / DAY)), category)


def archive_scan(root: Path, days=90, minimum_bytes=100 * MIB,
                 limit=MAX_RESULTS, now=None, cancel=None, progress=None) -> ArchiveResult:
    """Scan only metadata. No files are opened, written, moved or removed."""
    if not 1 <= days <= 3650 or minimum_bytes < 1 or not 1 <= limit <= 1000:
        raise ValueError("Invalid age, size or result limit")
    now = time.time() if now is None else now
    root = Path(root)
    home = Path.home()
    checked_directory(root)
    if _protected_directory(root, home):
        raise ValueError("Choose a personal data folder or drive, not a protected or software directory.")
    stack = [root]
    heap = []
    count = total_bytes = examined = skipped = 0
    last_report = 0.0
    def report(directory, force=False):
        nonlocal last_report
        tick = time.monotonic()
        if progress and (force or tick - last_report >= .25):
            last_report = tick
            progress(examined, count, total_bytes, str(directory))
    while stack and not (cancel and cancel.is_set()):
        directory = stack.pop()
        report(directory)
        try:
            checked_directory(directory)
            if directory != root and (_is_hidden_system(safe_stat(directory)) or
                                      is_protected_name(directory.name) or
                                      _is_other_profile(directory, home) or
                                      _project_marker(directory)):
                skipped += 1
                continue
            with os.scandir(directory) as entries:
                for item in entries:
                    if cancel and cancel.is_set():
                        break
                    path = Path(item.path)
                    try:
                        info = safe_stat(path)
                        if _is_hidden_system(info) or is_protected_name(path.name):
                            skipped += 1
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            stack.append(path)
                        elif stat.S_ISREG(info.st_mode):
                            examined += 1
                            report(directory)
                            candidate = _candidate(path, info, now, days, minimum_bytes)
                            if candidate:
                                count += 1
                                total_bytes += candidate.size
                                entry = (candidate.size, str(path), candidate)
                                if len(heap) < limit:
                                    heapq.heappush(heap, entry)
                                elif entry[:2] > heap[0][:2]:
                                    heapq.heapreplace(heap, entry)
                    except (OSError, ValueError):
                        skipped += 1
        except (OSError, ValueError):
            skipped += 1
    report(root, force=True)
    return ArchiveResult(tuple(x[2] for x in sorted(heap, reverse=True)), count,
                         total_bytes, examined, skipped, bool(cancel and cancel.is_set()))

# These are conservative software indicators, NOT an exhaustive application detector.
SOFTWARE_SUFFIXES = frozenset({".exe", ".dll", ".sys", ".ocx", ".drv", ".msi", ".vhd", ".vhdx", ".iso"})


@dataclass(frozen=True)
class ArchiveGroup:
    path: Path
    is_folder: bool
    observed_bytes: int
    matching_bytes: int
    file_count: int
    match_count: int
    latest_activity: float
    recent_files: int
    excluded: int
    software_files: int
    gis_files: int
    cancelled: bool
    days: int

    @property
    def age_days(self):
        return self.days

    @property
    def eligible_for_review(self):
        return not (self.cancelled or self.excluded or self.software_files or self.recent_files) and not (
            not self.is_folder and self.gis_files)

    @property
    def recommendation(self):
        if self.cancelled:
            return "Partial — rescan"
        if self.software_files:
            return "Software — keep"
        if self.excluded:
            return "Incomplete — inspect"
        if self.recent_files:
            return "Mixed activity — inspect"
        if self.gis_files and not self.is_folder:
            return "GIS — review project"
        return "Archive / delete review"


@dataclass(frozen=True)
class FolderArchiveResult:
    items: tuple[ArchiveGroup, ...]
    count: int
    total_bytes: int
    matching_bytes: int
    files_examined: int
    skipped: int
    cancelled: bool


@dataclass
class _GroupStats:
    path: Path
    folder: bool
    observed: int = 0
    matching: int = 0
    files: int = 0
    matches: int = 0
    latest: float = 0
    recent: int = 0
    skipped: int = 0
    software: int = 0
    gis: int = 0


def folder_archive_scan(root: Path, days=90, minimum_bytes=100*MIB, limit=MAX_RESULTS,
                        now=None, cancel=None, progress=None) -> FolderArchiveResult:
    """Aggregate nonoverlapping immediate child folders, recursively.

    Include all observed regular file sizes, including small files and sidecars.
    A folder qualifies once the sum of older recognized data reaches the threshold;
    unrelated recent, software, linked or unreadable items prevent a move recommendation.
    Direct files in the selected root stay separate; the root itself is never a candidate.
    """
    if not 1<=days<=3650 or minimum_bytes<1 or not 1<=limit<=1000:
        raise ValueError("Invalid age, size or result limit")
    now=time.time() if now is None else now
    root=Path(root)
    home=Path.home()
    checked_directory(root)
    if _protected_directory(root,home):
        raise ValueError("Choose a personal data folder, not a protected or software directory.")
    stats={}
    examined=skipped=matches=match_bytes=0
    last_report=0.0

    def cancelled():
        return bool(cancel and cancel.is_set())

    def report(directory, force=False):
        nonlocal last_report
        tick=time.monotonic()
        if progress and (force or tick-last_report>=.25):
            last_report=tick
            progress(examined,matches,match_bytes,str(directory))

    def exclude(group=None):
        nonlocal skipped
        skipped+=1
        if group is not None:
            group.skipped+=1

    def add_file(path, info, group):
        nonlocal examined,matches,match_bytes
        examined+=1
        group.files+=1
        group.observed+=info.st_size
        activity=file_activity(info)
        group.latest=max(group.latest,activity)
        group.recent+=int(activity>now-days*DAY)
        group.software+=int(path.suffix.casefold() in SOFTWARE_SUFFIXES)
        group.gis+=int(category_for(path)=="GIS / mapping")
        # Hardlinked files would double-count and may be app-managed.
        if info.st_nlink!=1:
            exclude(group)
            return
        candidate=_candidate(path,info,now,days,1)
        if candidate:
            group.matches+=1
            group.matching+=candidate.size
            matches+=1
            match_bytes+=candidate.size

    stack=[(root,None)]
    while stack and not cancelled():
        directory, group=stack.pop()
        report(directory)
        try:
            checked_directory(directory)
            if directory!=root and (_is_hidden_system(safe_stat(directory)) or
                is_protected_name(directory.name) or _is_other_profile(directory,home) or
                _project_marker(directory)):
                exclude(group)
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    if cancelled():
                        break
                    path=Path(entry.path)
                    try:
                        info=safe_stat(path)
                        if _is_hidden_system(info) or is_protected_name(path.name):
                            exclude(group)
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            if group is None:
                                child=_GroupStats(path,True)
                                stats[path]=child
                            else:
                                child=group
                            stack.append((path,child))
                        elif stat.S_ISREG(info.st_mode):
                            if group is None:
                                # Loose files never cause the entire scan root to be suggested.
                                child=_GroupStats(path,False)
                                stats[path]=child
                                add_file(path,info,child)
                                if child.matching<minimum_bytes:
                                    del stats[path]
                            else:
                                add_file(path,info,group)
                            report(directory)
                        else:
                            exclude(group)
                    except (OSError,ValueError):
                        exclude(group)
        except (OSError,ValueError):
            exclude(group)

    partial=cancelled()
    candidates=[]
    for g in stats.values():
        if g.matching<minimum_bytes:
            continue
        age=max(0,int((now-g.latest)/DAY)) if g.latest else 0
        candidates.append(ArchiveGroup(g.path,g.folder,g.observed,g.matching,g.files,g.matches,g.latest,
                                       g.recent,g.skipped,g.software,g.gis,partial,age))
    # Complete old folders first. Mixed folders still appear for drill-down.
    candidates.sort(key=lambda g:(not g.eligible_for_review,-g.observed_bytes,str(g.path).casefold()))
    report(root,force=True)
    return FolderArchiveResult(tuple(candidates[:limit]),len(candidates),
                               sum(g.observed_bytes for g in candidates),
                               sum(g.matching_bytes for g in candidates),examined,skipped,partial)
