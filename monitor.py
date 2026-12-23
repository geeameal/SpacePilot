"""Opt-in scheduled storage checks and local history."""
from __future__ import annotations

import ctypes
import hashlib
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys
import time

from core import checked_directory, disk_usage, format_size, local_appdata


def data_dir():
    base = local_appdata()
    checked_directory(base)
    p = base / "SpacePilot"
    p.mkdir(exist_ok=True)
    checked_directory(p)
    return p


def history():
    logger = logging.getLogger("SpacePilot")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        handler = RotatingFileHandler(data_dir() / "history.log", maxBytes=512000,
                                      backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
        logger.addHandler(handler)
    return logger


def task_name():
    return "SpacePilot-Monitor-" + hashlib.sha256(
        str(local_appdata()).lower().encode()
    ).hexdigest()[:12]


def task_action():
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([sys.executable, "--monitor"])
    exe = Path(sys.executable)
    windowed = exe.with_name("pythonw.exe")
    if windowed.exists():
        exe = windowed
    return subprocess.list2cmdline([str(exe), str(Path(__file__).with_name("spacepilot.py").resolve()), "--monitor"])


def schedule(enable: bool):
    # Task runs as the currently signed-in user, not SYSTEM/admin.
    if enable:
        args = ["schtasks.exe", "/Create", "/TN", task_name(), "/TR", task_action(),
                "/SC", "HOURLY", "/MO", "2", "/IT", "/RL", "LIMITED", "/F"]
    else:
        args = ["schtasks.exe", "/Delete", "/TN", task_name(), "/F"]
    result = subprocess.run(args, capture_output=True, text=True, errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip())
    history().info("Scheduled monitoring %s", "enabled" if enable else "disabled")


def run_monitor():
    drives = disk_usage()
    logger = history()
    logger.info("Storage check: %s", "; ".join(f"{d} {format_size(f)} free" for d, f, t in drives))
    low = [(d, f, t) for d, f, t in drives if t and f / t < .15]
    if not low:
        return
    # Throttle interactive warnings to once every 24 hours.
    stamp = data_dir() / "last_warning"
    try:
        if time.time() - float(stamp.read_text()) < 86400:
            return
    except (OSError, ValueError):
        pass
    stamp.write_text(str(time.time()))
    message = "Low disk space detected:\n" + "\n".join(
        f"{d} {format_size(f)} free ({100*f/t:.1f}%)" for d,f,t in low
    ) + "\n\nOpen SpacePilot to scan and review cleanup options."
    ctypes.windll.user32.MessageBoxW(None, message, "SpacePilot storage warning", 0x30)
