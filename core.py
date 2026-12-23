"""Conservative, user-scoped Windows cleanup and read-only disk reporting."""
from __future__ import annotations

import ctypes
import heapq
import os
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.3.0"
RELEASES = "https://github.com/geeameal/SpacePilot/releases"
REPARSE = 0x400


@dataclass(frozen=True)
class Rule:
    label: str
    root: Path
    days: int
    suffixes: tuple[str, ...] = ()
    recursive: bool = True


@dataclass(frozen=True)
class Candidate:
    rule: Rule
    path: Path
    size: int
    mtime_ns: int
    device: int
    inode: int


def local_appdata() -> Path:
    if os.name != "nt":
        raise RuntimeError("SpacePilot is intended for Windows 10/11.")
    buf = ctypes.create_unicode_buffer(32768)
    result = ctypes.windll.shell32.SHGetFolderPathW(None, 0x001C, None, 0, buf)
    if result or not buf.value:
        raise OSError("Cannot locate Local AppData.")
    return Path(buf.value)


def cleanup_rules(base: Path) -> tuple[Rule, ...]:
    # No arbitrary directories, user documents, GIS outputs, or system paths.
    return (
        Rule("Old temporary files (.tmp/.temp)", base / "Temp", 14, (".tmp", ".temp"), False),
        Rule("pip HTTP cache", base / "pip" / "Cache" / "http-v2", 7),
        Rule("pip legacy HTTP cache", base / "pip" / "Cache" / "http", 7),
        Rule("pip wheel cache", base / "pip" / "Cache" / "wheels", 30),
    )


def safe_stat(path: Path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & REPARSE:
        raise ValueError("Reparse point or symlink")
    return info


def checked_directory(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe path")
    for part in (*reversed(path.parents), path):
        if not stat.S_ISDIR(safe_stat(part).st_mode):
            raise ValueError("Not a normal directory")


def eligible(rule: Rule, path: Path, now: float) -> Candidate | None:
    try:
        relative = path.relative_to(rule.root)
        if ".." in relative.parts or not relative.parts:
            return None
        if not rule.recursive and len(relative.parts) != 1:
            return None
        if rule.suffixes and path.suffix.lower() not in rule.suffixes:
            return None
        checked_directory(path.parent)
        s = safe_stat(path)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            return None
        if max(s.st_mtime, s.st_atime) > now - rule.days * 86400:
            return None
        return Candidate(rule, path, s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino)
    except (OSError, ValueError):
        return None


def iter_files(root: Path, recursive=True):
    """Iterative traversal; never follow links or Windows reparse points."""
    try:
        checked_directory(root)
    except (OSError, ValueError):
        return
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            checked_directory(directory)
            with os.scandir(directory) as entries:
                for entry in entries:
                    p = Path(entry.path)
                    try:
                        s = safe_stat(p)
                        if stat.S_ISDIR(s.st_mode) and recursive:
                            stack.append(p)
                        elif stat.S_ISREG(s.st_mode):
                            yield p, s
                    except (OSError, ValueError):
                        continue
        except (OSError, ValueError):
            continue


def scan(rules: tuple[Rule, ...], now=None, progress=None) -> list[Candidate]:
    now = time.time() if now is None else now
    result = []
    examined = 0
    last_report = 0.0
    for rule in rules:
        for p, _ in iter_files(rule.root, rule.recursive):
            examined += 1
            c = eligible(rule, p, now)
            if c is not None:
                result.append(c)
            tick = time.monotonic()
            if progress and tick - last_report >= .25:
                progress(examined, len(result))
                last_report = tick
    if progress:
        progress(examined, len(result))
    return result


def clean(candidates: list[Candidate], approved_rules: tuple[Rule, ...], now=None, progress=None):
    """Revalidate the exact preview immediately before deleting each file."""
    now = time.time() if now is None else now
    removed = 0
    bytes_removed = 0
    skipped = 0
    seen = set()
    for index, c in enumerate(candidates, 1):
        if progress and (index == 1 or index % 20 == 0 or index == len(candidates)):
            progress(index - 1, len(candidates))
        if c.path in seen or c.rule not in approved_rules:
            skipped += 1
            continue
        seen.add(c.path)
        fresh = eligible(c.rule, c.path, now)
        if fresh != c:
            skipped += 1
            continue
        try:
            c.path.unlink()
            removed += 1
            bytes_removed += c.size
        except OSError:
            skipped += 1
    if progress:
        progress(len(candidates), len(candidates))
    return removed, bytes_removed, skipped


def disk_usage():
    if os.name != "nt":
        return []
    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    result = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        root = chr(65 + i) + ":\\"
        # DRIVE_FIXED only; do not wake removable/network drives.
        if kernel.GetDriveTypeW(ctypes.c_wchar_p(root)) != 3:
            continue
        try:
            usage = shutil.disk_usage(root)
            result.append((root, usage.free, usage.total))
        except OSError:
            continue
    return result


def largest_files(root: Path, limit=50, minimum_bytes=100 * 1024**2, progress=None):
    heap = []
    examined = 0
    last_report = 0.0
    for p, s in iter_files(root):
        examined += 1
        tick = time.monotonic()
        if progress and tick - last_report >= .25:
            progress(examined)
            last_report = tick
        if s.st_size >= minimum_bytes:
            item = (s.st_size, str(p))
            if len(heap) < limit:
                heapq.heappush(heap, item)
            elif item > heap[0]:
                heapq.heapreplace(heap, item)
    if progress:
        progress(examined)
    return sorted(heap, reverse=True)


def format_size(size):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(size) < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
