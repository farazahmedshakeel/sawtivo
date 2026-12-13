#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sawtivo Studio
==============
The admin editor for Sawtivo. One window, four short groups:

    Start           what is installed, where everything lives, quick actions
    Words and files app name and words, the reply styles, and every source file
    Release         build a versioned setup, and send the website and its files
    Settings        the app's own settings file, and the sign in pair

This is the admin panel. It builds release packages and publishes the site.
It never installs anything on the computer it runs on.

Every save keeps a copy in .studio-backups first, and Studio refuses to write
anything outside the project folder it has open. No dependencies beyond what
Sawtivo already needs.

Owner and author: Faraz Ahmed Shakeel
Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import auth
import deploy

STUDIO_NAME = "Sawtivo Studio"
STUDIO_VERSION = "1.0.0"
REQUIRED_SOURCE = ("sawtivo.py", "installer.py")
TEXT_SUFFIXES = {".py", ".md", ".txt", ".bat", ".spec", ".json", ".cfg", ".ini", ".ps1",
                 ".html", ".css", ".js", ".svg"}
SKIP_DIRS = {".git", "__pycache__", "build", "dist", "release", ".studio-backups",
             "screenshots", ".idea", ".vscode", "node_modules"}
BACKUP_DIR_NAME = ".studio-backups"
BRAND_KEYS = ("APP_NAME", "APP_TAGLINE", "APP_VERSION", "APP_OWNER")
TONES = ("short", "balanced", "detailed")


# ============================================================================
# Plain helpers (no windows here, so they can be tested)
# ============================================================================

def find_project(start: str) -> Optional[str]:
    """The nearest folder above ``start`` that looks like the Sawtivo source."""
    folder = os.path.abspath(start or ".")
    if os.path.isfile(folder):
        folder = os.path.dirname(folder)
    for _ in range(5):
        if all(os.path.isfile(os.path.join(folder, name)) for name in REQUIRED_SOURCE):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return None


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        return handle.read()


def write_text(path: str, text: str) -> None:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def backup_file(path: str, backup_root: str) -> str:
    """Keep a timestamped copy before anything is overwritten."""
    # Microseconds keep two saves in the same second from overwriting each
    # other, which would also make "put the old version back" restore nothing.
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S%f")
    os.makedirs(backup_root, exist_ok=True)
    target = os.path.join(backup_root, f"{stamp}-{os.path.basename(path)}")
    if os.path.exists(path):
        shutil.copy2(path, target)
    return target


def save_file(path: str, text: str, backup_root: str) -> str:
    """Back the file up, then write it. Returns the backup path."""
    backup = backup_file(path, backup_root)
    write_text(path, text)
    return backup


def inside(project: str, path: str) -> bool:
    """True when ``path`` really sits inside the open project folder."""
    try:
        root = os.path.realpath(project)
        target = os.path.realpath(path)
        return os.path.commonpath([root, target]) == root
    except Exception:
        return False


def list_files(project: str) -> List[str]:
    """Every editable text file in the project, as relative paths."""
    found: List[str] = []
    for folder, dirs, names in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(names):
            if os.path.splitext(name)[1].lower() in TEXT_SUFFIXES:
                full = os.path.join(folder, name)
                found.append(os.path.relpath(full, project).replace("\\", "/"))
    return found


def read_brand(project: str) -> Dict[str, str]:
    """Current name, tagline, version and owner, read from sawtivo.py."""
    path = os.path.join(project, "sawtivo.py")
    values: Dict[str, str] = {}
    try:
        text = read_text(path)
    except OSError:
        return values
    for key in BRAND_KEYS:
        match = re.search(rf'(?m)^{key}\s*=\s*"([^"]*)"', text)
        if match:
            values[key] = match.group(1)
    return values


def apply_brand(project: str, values: Dict[str, str], backup_root: str) -> List[str]:
    """Write the wording constants into every source file that has them."""
    for key, value in values.items():
        if value is not None and '"' in str(value):
            raise ValueError(f"{key} cannot contain a double quote.")
    changed: List[str] = []
    for name in ("sawtivo.py", "installer.py"):
        path = os.path.join(project, name)
        if not os.path.isfile(path):
            continue
        text = read_text(path)
        original = text
        for key in BRAND_KEYS:
            value = values.get(key)
            if value is None:
                continue
            escaped = str(value).replace('"', '\\"')
            text = re.sub(rf'(?m)^{key}\s*=\s*"[^"]*"', f'{key} = "{escaped}"', text)
        if text != original:
            save_file(path, text, backup_root)
            changed.append(name)
    return changed


def search_files(project: str, needle: str) -> List[Tuple[str, int]]:
    """How many times a piece of text appears in each editable file.

    Studio's own code and the tests are left out on purpose: a wording change
    must never break the editor or its checks.
    """
    needle = str(needle or "")
    if not needle.strip():
        return []
    hits: List[Tuple[str, int]] = []
    for relative in list_files(project):
        if relative == "studio.py" or relative.startswith("tests/"):
            continue
        path = os.path.join(project, relative)
        try:
            count = read_text(path).count(needle)
        except OSError:
            continue
        if count:
            hits.append((relative, count))
    return hits


def replace_in_files(project: str, needle: str, replacement: str, backup_root: str,
                     dry_run: bool = False) -> List[Tuple[str, int]]:
    """Replace a piece of text in every file that has it, with backups."""
    if not str(needle or "").strip():
        return []
    changed: List[Tuple[str, int]] = []
    for relative, count in search_files(project, needle):
        if dry_run:
            changed.append((relative, count))
            continue
        path = os.path.join(project, relative)
        try:
            text = read_text(path)
        except OSError:
            continue
        updated = text.replace(needle, replacement)
        if updated != text:
            save_file(path, updated, backup_root)
            changed.append((relative, count))
    return changed


TONE_KEYS = ("short", "balanced", "detailed")


def tone_lines(project: str) -> Dict[str, str]:
    """The three reply-style sentences the app adds to its instructions."""
    path = os.path.join(project, "sawtivo.py")
    values: Dict[str, str] = {}
    try:
        text = read_text(path)
    except OSError:
        return values
    block = re.search(r"TONE_LINES[^=]*=\s*\{.*?\n\}", text, re.S)
    if not block:
        return values
    for key in TONE_KEYS:
        found = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', block.group(0))
        if found:
            values[key] = found.group(1).replace('\\"', '"')
    return values


def apply_tones(project: str, values: Dict[str, str], backup_root: str) -> bool:
    """Write the three reply-style sentences back into sawtivo.py."""
    path = os.path.join(project, "sawtivo.py")
    if not os.path.isfile(path):
        return False
    text = read_text(path)
    block_pattern = re.compile(r"TONE_LINES[^=]*=\s*\{.*?\n\}", re.S)
    block = block_pattern.search(text)
    if not block:
        return False
    updated_block = block.group(0)
    for key in TONE_KEYS:
        if key not in values:
            continue
        safe = str(values[key]).replace('\\', '\\\\').replace('"', '\\"').replace("\n", " ")
        updated_block, count = re.subn(rf'("{key}"\s*:\s*)"((?:[^"\\]|\\.)*)"',
                                       lambda m, s=safe: f'{m.group(1)}"{s}"', updated_block, count=1)
        if count != 1:
            return False
    if updated_block == block.group(0):
        return True
    updated = text[:block.start()] + updated_block + text[block.end():]
    try:
        compile(updated, path, "exec")
    except SyntaxError:
        return False
    save_file(path, updated, backup_root)
    return True


def bump_version(version: str) -> str:
    """1.0.0 becomes 1.0.1. Anything unusual gets .1 added."""
    parts = str(version or "").strip().split(".")
    if parts and all(part.isdigit() for part in parts):
        parts[-1] = str(int(parts[-1]) + 1)
        return ".".join(parts)
    return f"{version or '1.0'}.1"


def list_backups(backup_root: str, limit: int = 15) -> List[str]:
    """The newest saved copies first, ready for the undo panel."""
    if not backup_root or not os.path.isdir(backup_root):
        return []
    try:
        names = [name for name in os.listdir(backup_root) if not name.startswith(".")]
    except OSError:
        return []
    names.sort(reverse=True)
    return [os.path.join(backup_root, name) for name in names[:limit]]


def backup_original_name(backup_path: str) -> str:
    """20261207-220500123456-sawtivo.py -> sawtivo.py"""
    name = os.path.basename(backup_path)
    for pattern in (r"\d{8}-\d{12}-(.+)$", r"\d{8}-\d{6}-(.+)$"):
        match = re.match(pattern, name)
        if match:
            return match.group(1)
    return name


def restore_backup(backup_path: str, project: str, backup_root: str) -> Optional[str]:
    """Put an old copy back, keeping the current file as a fresh backup."""
    if not os.path.isfile(backup_path):
        return None
    original = backup_original_name(backup_path)
    target = os.path.join(project, original)
    if not inside(project, target):
        return None
    try:
        if os.path.isfile(target):
            backup_file(target, backup_root)
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        shutil.copy2(backup_path, target)
    except OSError:
        return None
    return target


def load_json(path: str, fallback: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else dict(fallback or {})
    except Exception:
        return dict(fallback or {})


def save_json(path: str, data: Dict[str, Any], backup_root: str) -> str:
    backup = backup_file(path, backup_root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    return backup


def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Sawtivo")


def config_path() -> str:
    return os.path.join(app_data_dir(), "config.json")


def knowledge_path() -> str:
    return os.path.join(app_data_dir(), "knowledge_base.txt")


def installed_app_dir() -> str:
    return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Sawtivo")


def find_python() -> Optional[str]:
    """A real Python interpreter, even when Studio itself is a frozen exe."""
    candidates: List[List[str]] = []
    if not getattr(sys, "frozen", False) and sys.executable:
        candidates.append([sys.executable])
    candidates += [["py", "-3"], ["python"], ["python3"]]
    for base in (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Python"),
    ):
        if os.path.isdir(base):
            for name in sorted(os.listdir(base), reverse=True):
                exe = os.path.join(base, name, "python.exe")
                if os.path.isfile(exe):
                    candidates.append([exe])
    for command in candidates:
        try:
            result = subprocess.run(command + ["-c", "import sys;print(sys.version_info[0])"],
                                    capture_output=True, text=True, timeout=20,
                                    creationflags=0x08000000 if os.name == "nt" else 0)
        except Exception:
            continue
        if result.returncode == 0 and result.stdout.strip().startswith("3"):
            return command[0] if len(command) == 1 else " ".join(command)
    return None


def build_commands(python: str, project: str) -> Dict[str, List[str]]:
    """The exact commands Studio runs for tests, the app, and the setup."""
    icon = os.path.join("assets", "sawtivo.ico")
    return {
        "tests": [python, "-m", "unittest", "discover", "-s", "tests"],
        "app": [python, "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "Sawtivo",
                "--icon", icon, "--add-data", "assets;assets", "--collect-submodules", "pynput",
                "--noconfirm", "--clean", "sawtivo.py"],
        "setup": [python, "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "SawtivoSetup",
                  "--icon", icon, "--add-data", "dist\\Sawtivo.exe;payload",
                  "--add-data", "assets;assets", "--noconfirm", "--clean", "installer.py"],
    }


BUILD_LOG_NAME = "builds.json"


def publish_setup(project: str, version: str) -> Optional[str]:
    """Copy the freshly built setup into release/ under its version number.

    Every push leaves a new file there, so an older build is never lost.
    """
    # Always take the installer that was just built, never one already sitting
    # in release/, or a second push would copy a file onto itself.
    built = os.path.join(project, "dist", "SawtivoSetup.exe")
    if not os.path.isfile(built):
        built = newest_built_setup(project) or ""
    if not built or not os.path.isfile(built):
        return None
    release_dir = os.path.join(project, "release")
    os.makedirs(release_dir, exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    name = f"SawtivoSetup-{version or 'build'}.exe"
    target = os.path.join(release_dir, name)
    if os.path.abspath(target) == os.path.abspath(built):
        return target
    if os.path.exists(target):
        target = os.path.join(release_dir, f"SawtivoSetup-{version or 'build'}-{stamp}.exe")
    shutil.copy2(built, target)
    return target


def release_log_path(project: str) -> str:
    return os.path.join(project, "release", BUILD_LOG_NAME)


def record_release(project: str, version: str, setup_path: str, note: str = "") -> None:
    """Remember each built package, newest first."""
    entries: List[Dict[str, Any]] = []
    try:
        with open(release_log_path(project), "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, list):
            entries = [item for item in loaded if isinstance(item, dict)]
    except Exception:
        entries = []
    try:
        size = os.path.getsize(setup_path)
    except OSError:
        size = 0
    entries.insert(0, {
        "version": version,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "file": os.path.basename(setup_path),
        "size": size,
        "note": note,
    })
    try:
        os.makedirs(os.path.dirname(release_log_path(project)), exist_ok=True)
        with open(release_log_path(project), "w", encoding="utf-8") as handle:
            json.dump(entries[:40], handle, indent=2)
    except OSError:
        pass


def recent_releases(project: str, limit: int = 12) -> List[Dict[str, Any]]:
    try:
        with open(release_log_path(project), "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
    except Exception:
        return []
    if not isinstance(loaded, list):
        return []
    return [item for item in loaded[:limit] if isinstance(item, dict)]


def seed_dir() -> str:
    """The copy of the app's source that travels inside Studio itself."""
    if getattr(sys, "frozen", False):
        return os.path.join(getattr(sys, "_MEIPASS", ""), "seed")
    return os.path.dirname(os.path.abspath(__file__))


def save_saved_project(project: str) -> None:
    """Remember the folder so the next launch opens the same place."""
    base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "SawtivoStudio")
    try:
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "studio.json"), "w", encoding="utf-8") as handle:
            json.dump({"project": project}, handle, indent=2)
    except OSError:
        pass


def workspace_root() -> str:
    base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "SawtivoStudio")
    return os.path.join(base, "workspace")


def create_workspace(destination: Optional[str] = None) -> Optional[str]:
    """Unpack Studio's own copy of the source into a folder it can edit."""
    source = seed_dir()
    if not os.path.isfile(os.path.join(source, "sawtivo.py")):
        return None
    target = os.path.join(destination or workspace_root(), "Sawtivo-Creator")
    # Never overwrite work in progress: an existing workspace is returned as it is.
    if os.path.isfile(os.path.join(target, "sawtivo.py")) and os.path.isfile(os.path.join(target, "installer.py")):
        return target
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(source):
        if name in SKIP_DIRS or name.startswith("."):
            continue
        from_path = os.path.join(source, name)
        to_path = os.path.join(target, name)
        try:
            if os.path.isdir(from_path):
                shutil.copytree(from_path, to_path, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(*SKIP_DIRS, "__pycache__"))
            else:
                shutil.copy2(from_path, to_path)
        except OSError:
            continue
    if not os.path.isfile(os.path.join(target, "sawtivo.py")):
        return None
    return target


def grep_files(project: str, needle: str, limit: int = 80) -> List[Tuple[str, int, str]]:
    """Every line that contains the text, for the search panel."""
    needle = str(needle or "").strip()
    if not needle:
        return []
    lowered = needle.lower()
    results: List[Tuple[str, int, str]] = []
    for relative in list_files(project):
        if relative == "studio.py" or relative.startswith("tests/"):
            continue
        path = os.path.join(project, relative)
        try:
            lines = read_text(path).splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, start=1):
            if lowered in line.lower():
                results.append((relative, number, line.strip()[:120]))
                if len(results) >= limit:
                    return results
    return results


def site_content_path(project: str) -> str:
    return os.path.join(project, "website", "content.json")


def read_site_content(project: str) -> Dict[str, Any]:
    return load_json(site_content_path(project))


def write_site_content(project: str, values: Dict[str, str], notes: str,
                       backup_root: str) -> str:
    """Write the home page words into website/content.json, keeping a copy."""
    path = site_content_path(project)
    if not os.path.isfile(path):
        raise OSError("website/content.json is not in this folder.")
    data = load_json(path)
    hero = data.get("hero")
    if not isinstance(hero, dict):
        hero = data["hero"] = {}
    release = data.get("release")
    if not isinstance(release, dict):
        release = data["release"] = {}
    if values.get("hero.title"):
        hero["title"] = values["hero.title"]
    if values.get("hero.body"):
        hero["body"] = values["hero.body"]
    if values.get("release.version"):
        release["version"] = values["release.version"]
    link = (values.get("release.downloadUrl") or "").strip()
    if link:
        release["downloadUrl"] = link
        hero["primaryUrl"] = link
    release["notes"] = [line.strip() for line in str(notes or "").splitlines() if line.strip()]
    backup = backup_file(path, backup_root)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return backup


def newest_built_setup(project: str) -> Optional[str]:
    """The most recent setup exe anywhere in the project."""
    found: List[Tuple[float, str]] = []
    for folder in ("dist", "release"):
        path = os.path.join(project, folder)
        if not os.path.isdir(path):
            continue
        for name in os.listdir(path):
            if name.lower().endswith(".exe") and "setup" in name.lower():
                full = os.path.join(path, name)
                try:
                    found.append((os.path.getmtime(full), full))
                except OSError:
                    continue
    if not found:
        return None
    found.sort(reverse=True)
    return found[0][1]


def setup_exe(project: str) -> Optional[str]:
    """The newest built setup file, wherever the build put it."""
    return newest_built_setup(project)


def launch_as_admin(exe: str, arguments: str, working_dir: str) -> Tuple[bool, str]:
    """Start a program with the Windows administrator prompt."""
    if os.name != "nt":
        return False, "Installing is a Windows only action."
    try:
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, arguments, working_dir, 1)
    except Exception as error:
        return False, f"{error}"
    return (result > 32), "" if result > 32 else f"Windows refused the request (code {result})."


# ============================================================================
# Palette
# ============================================================================

NAVY = "#101815"
NAVY_SOFT = "#1A241F"
CREAM = "#F6F8F6"
CARD = "#FFFFFF"
BORDER = "#DDE5DF"
INK = "#0F1613"
MUTED = "#5E6B64"
ACCENT = "#0E6B52"
ACCENT_SOFT = "#E6F2EC"
DANGER = "#A8202A"
MONO = ("Consolas", 10)


def human_bytes(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.1f} MB"
    if value >= 1024:
        return f"{value / 1024:.0f} KB"
    return f"{value} B"


# ============================================================================
# The window
# ============================================================================

class Studio:
    PAGE_TITLES = [
        ("overview", "Start here"),
        ("wording", "Names & words"),
        ("content", "What it says"),
        ("settings", "App settings"),
        ("files", "Edit files"),
        ("build", "Build update"),
        ("website", "Website"),
        ("signin", "Sign in & access"),
    ]

    # The sidebar keeps the pages in four short groups, so the list is easy to
    # read: what the panel starts with, the words, the release, then settings.
    PAGE_GROUPS = (
        ("Start", ("overview",)),
        ("Words and files", ("wording", "content", "files")),
        ("Release", ("build", "website")),
        ("Settings", ("settings", "signin")),
    )

    # The Website page is long, so it sits behind five tabs.
    SITE_TABS = (
        ("connect", "Connection"),
        ("words", "Words and pictures"),
        ("live", "Live admin"),
        ("publish", "Publish"),
        ("downloads", "Downloads"),
    )

    SITE_FIELDS = (
        ("github_repo", "GitHub repository, owner/name", False),
        ("github_branch", "Branch", False),
        ("site_path", "Folder in the repository", False),
        ("site_url", "Address of the live site", False),
        ("github_token", "GitHub token", True),
        ("cloudflare_zone", "Cloudflare zone id", False),
        ("cloudflare_token", "Cloudflare API token", True),
    )

    def __init__(self, root: tk.Tk, project: Optional[str] = None):
        self.root = root
        self.project = project or ""
        self.backups = os.path.join(self.project, BACKUP_DIR_NAME) if self.project else ""
        self.pages: Dict[str, tk.Frame] = {}
        self.nav_buttons: Dict[str, tk.Button] = {}
        self.current = ""
        self.editor_path: Optional[str] = None
        self.editor_dirty = False
        self._queue: "queue.Queue[Any]" = queue.Queue()
        self._running = False
        self._chain: List[Tuple[str, List[str]]] = []
        self._install_after_build = False
        self.live_session: Optional[deploy.AdminSession] = None
        self._build_ui()
        self.show("overview")
        self.root.after(120, self._poll_output)

    # -- chrome -------------------------------------------------------------
    def _build_ui(self) -> None:
        root = self.root
        root.title(f"{STUDIO_NAME} {STUDIO_VERSION}")
        root.configure(bg=CREAM)
        root.minsize(900, 620)
        width, height = 1180, 780
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        width = min(width, max(900, screen_w - 80))
        height = min(height, max(620, screen_h - 120))
        root.geometry(f"{width}x{height}+{max(0, (screen_w - width) // 2)}+{max(0, (screen_h - height) // 3)}")

        sidebar = tk.Frame(root, bg=NAVY, width=210)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="Sawtivo", bg=NAVY, fg="#FFFFFF", font=("Segoe UI Semibold", 16),
                 anchor="w").pack(fill="x", padx=18, pady=(20, 0))
        tk.Label(sidebar, text="STUDIO  ·  ADMIN", bg=NAVY, fg="#7FA094", font=("Segoe UI", 8, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(0, 18))
        titles = dict(self.PAGE_TITLES)
        for group, keys in self.PAGE_GROUPS:
            tk.Label(sidebar, text=group.upper(), bg=NAVY, fg="#6E8579",
                     font=("Segoe UI", 8, "bold"), anchor="w").pack(
                fill="x", padx=20, pady=(14, 2))
            for key in keys:
                button = tk.Button(sidebar, text=f"  {titles[key]}", anchor="w", relief="flat", bd=0,
                                   bg=NAVY, fg="#C9D6CE", activebackground=NAVY_SOFT, activeforeground="#FFFFFF",
                                   font=("Segoe UI", 10), cursor="hand2", padx=10, pady=7,
                                   command=lambda k=key: self.show(k))
                button.pack(fill="x", padx=10, pady=1)
                self.nav_buttons[key] = button
        tk.Label(sidebar, text="Every save keeps the old\nversion of the file, so a\nmistake is easy to undo.",
                 bg=NAVY, fg="#6E8579", font=("Segoe UI", 8), anchor="w", justify="left").pack(
            side="bottom", fill="x", padx=18, pady=16)

        main = tk.Frame(root, bg=CREAM)
        main.pack(side="left", fill="both", expand=True)

        top = tk.Frame(main, bg=CREAM)
        top.pack(fill="x", padx=22, pady=(18, 10))
        self.title_label = tk.Label(top, text="", bg=CREAM, fg=INK, font=("Segoe UI Semibold", 17), anchor="w")
        self.title_label.pack(side="left")
        tk.Button(top, text="Open a different folder", relief="flat", bd=0, bg=CARD, fg=MUTED,
                  activebackground=ACCENT_SOFT, font=("Segoe UI", 9), cursor="hand2",
                  command=self.pick_project).pack(side="right", padx=(8, 0))

        self.body = tk.Frame(main, bg=CREAM)
        self.body.pack(fill="both", expand=True, padx=22, pady=(0, 8))

        status = tk.Frame(main, bg=CREAM)
        status.pack(fill="x", padx=22, pady=(0, 12))
        self.status = tk.Label(status, text="", bg=CREAM, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.status.pack(side="left")

        self.pages = {
            "overview": self._page_overview(),
            "wording": self._page_wording(),
            "content": self._page_content(),
            "files": self._page_files(),
            "settings": self._page_settings(),
            "build": self._page_build(),
            "website": self._page_website(),
            "signin": self._page_signin(),
        }
        self.refresh_all()

    def say(self, message: str) -> None:
        self.status.configure(text=message)

    def show(self, key: str) -> None:
        if not self.project:
            key = "overview"
        self.current = key
        for name, page in self.pages.items():
            page.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for name, button in self.nav_buttons.items():
            active = name == key
            button.configure(bg=ACCENT if active else NAVY, fg="#FFFFFF" if active else "#C9D6CE")
        self.title_label.configure(text=dict(self.PAGE_TITLES).get(key, ""))
        self.refresh(key)

    def refresh_all(self) -> None:
        name = os.path.basename(self.project.rstrip("\\/")) if self.project else "no folder yet"
        self.root.title(f"{STUDIO_NAME} {STUDIO_VERSION}  |  {name}")
        self.refresh(self.current or "overview")

    def refresh(self, key: str) -> None:
        try:
            if key == "overview":
                self._refresh_overview()
            elif key == "files":
                self._refresh_files()
            elif key == "wording":
                self._refresh_wording()
            elif key == "settings":
                self._refresh_settings()
            elif key == "content":
                self._refresh_content()
            elif key == "build":
                self._refresh_releases()
            elif key == "website":
                self._refresh_website()
            elif key == "signin":
                self._refresh_signin()
        except Exception as error:  # never let a page break the window
            self.say(f"Could not refresh: {error}")

    def card(self, parent: tk.Widget, title: str = "") -> tk.Frame:
        frame = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        if title:
            tk.Label(frame, text=title.upper(), bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold"),
                     anchor="w").pack(fill="x", padx=16, pady=(12, 4))
        return frame

    def action(self, parent: tk.Widget, text: str, command, primary: bool = False) -> tk.Button:
        button = tk.Button(parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                           bg=ACCENT if primary else CARD, fg="#FFFFFF" if primary else INK,
                           activebackground="#0B5944" if primary else ACCENT_SOFT,
                           activeforeground="#FFFFFF" if primary else INK,
                           font=("Segoe UI", 9, "bold" if primary else "normal"), padx=14, pady=7)
        return button

    # -- overview -----------------------------------------------------------
    def _page_overview(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        row = tk.Frame(page, bg=CREAM)
        row.pack(fill="x", pady=(0, 12))
        self.stat_cards: Dict[str, tk.Label] = {}
        for key, label in (("version", "App version"), ("installed", "On this PC"),
                           ("files", "Files you can edit")):
            card = self.card(row)
            card.pack(side="left", fill="both", expand=True, padx=(0, 10))
            tk.Label(card, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                     anchor="w").pack(fill="x", padx=14, pady=(12, 2))
            value = tk.Label(card, text="...", bg=CARD, fg=INK, font=("Segoe UI Semibold", 14), anchor="w")
            value.pack(fill="x", padx=14, pady=(0, 12))
            self.stat_cards[key] = value

        tk.Label(page, text="What would you like to change?", bg=CREAM, fg=INK,
                 font=("Segoe UI Semibold", 12), anchor="w").pack(fill="x", pady=(2, 6))
        choices = self.card(page)
        choices.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(choices, bg=CARD)
        inner.pack(fill="x", padx=14, pady=10)
        for title, subtitle, command, primary in (
            ("The app's name, version or owner",
             "Changes the title bar, the installer and the shortcut.", lambda: self.show("wording"), True),
            ("My key, model or shortcut",
             "The same settings the app's own Settings window has.", lambda: self.show("settings"), False),
            ("A word or sentence inside the app",
             "Type what to find and what to put instead.", lambda: self.show("wording"), False),
            ("Build an update package",
             "Checks, builds the app, and leaves a versioned setup in release.", lambda: self.show("build"), False),
            ("Publish the website",
             "Commits the site files and clears the Cloudflare cache.", lambda: self.show("website"), False),
        ):
            line = tk.Frame(inner, bg=CARD)
            line.pack(fill="x", pady=4)
            self.action(line, title, command, primary).pack(side="left")
            tk.Label(line, text=subtitle, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=12)

        paths = self.card(page, "Your folders")
        paths.pack(fill="x", pady=(0, 12))
        self.paths_label = tk.Label(paths, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                                    anchor="w", justify="left")
        self.paths_label.pack(fill="x", padx=16, pady=(0, 12))

        copy_row = tk.Frame(paths, bg=CARD)
        copy_row.pack(fill="x", padx=16, pady=(0, 14))
        self.action(copy_row, "Work on a copy instead", self.copy_project).pack(side="left")
        tk.Label(copy_row, text="Makes a full copy of the app in a folder you choose. Your original stays as it is.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        workspace = self.card(page, "This panel carries the whole app")
        workspace.pack(fill="x", pady=(12, 0))
        tk.Label(workspace, text="Studio keeps its own copy of every source file. If you have no folder yet, make one here and edit it like any other project.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=760).pack(
            fill="x", padx=16)
        ws_row = tk.Frame(workspace, bg=CARD)
        ws_row.pack(fill="x", padx=16, pady=(8, 14))
        self.action(ws_row, "Make my workspace", self.make_workspace, primary=True).pack(side="left")
        self.action(ws_row, "Open workspace folder", self._open_workspace_folder).pack(side="left", padx=8)
        tk.Label(ws_row, text="Nothing is installed for this. It is just files you can edit and push.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        undo = self.card(page, "Undo something")
        undo.pack(fill="x", pady=(12, 0))
        tk.Label(undo, text="Every save keeps the copy it replaced. Pick one and put it back.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=16)
        undo_row = tk.Frame(undo, bg=CARD)
        undo_row.pack(fill="x", padx=16, pady=(8, 14))
        self.backup_var = tk.StringVar()
        self.backup_box = ttk.Combobox(undo_row, textvariable=self.backup_var, state="readonly", width=70)
        self.backup_box.pack(side="left")
        self.action(undo_row, "Put this version back", self.restore_selected_backup).pack(side="left", padx=8)
        self.action(undo_row, "Refresh the list", self._refresh_backups).pack(side="left")

        site_row = tk.Frame(paths, bg=CARD)
        site_row.pack(fill="x", padx=16, pady=(0, 14))
        self.action(site_row, "Open the site admin", lambda: self.open_site(admin=True)).pack(side="left")
        self.action(site_row, "Check the live site", self.check_live_site).pack(side="left", padx=8)
        tk.Label(site_row, text="The admin page on the internet, and a check that it answers.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        open_row = tk.Frame(undo, bg=CARD)
        open_row.pack(fill="x", padx=16, pady=(0, 14))
        self.action(open_row, "Open Sawtivo now", self.launch_app).pack(side="left")
        tk.Label(open_row, text="Starts the installed copy so you can see the change.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)
        return page

    def _refresh_overview(self) -> None:
        brand = read_brand(self.project) if self.project else {}
        self.stat_cards["version"].configure(text=brand.get("APP_VERSION", "..."))
        installed = os.path.isfile(os.path.join(installed_app_dir(), "Sawtivo.exe"))
        self.stat_cards["installed"].configure(text="Installed" if installed else "Not installed")
        try:
            count = len(list_files(self.project)) if self.project else 0
        except Exception:
            count = 0
        self.stat_cards["files"].configure(text=str(count))
        self.paths_label.configure(text=(
            f"Sawtivo lives in      {self.project or 'no folder chosen yet'}\n"
            f"Installed copy        {installed_app_dir() if installed else 'not installed yet'}\n"
            f"Your settings         {config_path()}\n"
            f"Old versions kept in  {self.backups or 'none yet'}"
        ))
        self._refresh_backups()
        self.say("Pick one of the four choices above. Nothing changes until you press Save.")

    def _refresh_backups(self) -> None:
        self._backup_labels: Dict[str, str] = {}
        labels = []
        for path in list_backups(self.backups) if self.backups else []:
            stamp = os.path.basename(path)[:15]
            try:
                pretty = datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%d %b, %H:%M")
            except ValueError:
                pretty = stamp
            label = f"{pretty}  |  {backup_original_name(path)}"
            self._backup_labels[label] = path
            labels.append(label)
        try:
            self.backup_box.configure(values=labels)
            if labels:
                if self.backup_var.get() not in labels:
                    self.backup_var.set(labels[0])
            else:
                self.backup_var.set("")
        except Exception:
            pass

    def restore_selected_backup(self) -> None:
        label = self.backup_var.get() if hasattr(self, "backup_var") else ""
        path = self._backup_labels.get(label) if hasattr(self, "_backup_labels") else None
        if not path:
            self.say("There is nothing to undo yet. Every save adds a copy here.")
            return
        name = backup_original_name(path)
        if not messagebox.askyesno(STUDIO_NAME, (
            f"Put the old {name} back?\n\n"
            "The file as it is now is kept as another backup first."
        )):
            return
        target = restore_backup(path, self.project, self.backups)
        if not target:
            messagebox.showerror(STUDIO_NAME, "That copy could not be put back.")
            return
        self._refresh_backups()
        self.say(f"{name} is back the way it was. Use Edit files to look at it.")

    # -- files --------------------------------------------------------------
    def _page_files(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)

        header = tk.Frame(page, bg=CREAM)
        header.pack(fill="x", pady=(0, 8))
        self.filter_var = tk.StringVar()
        entry = tk.Entry(header, textvariable=self.filter_var, font=("Segoe UI", 9), relief="flat",
                         bg=CARD, fg=INK, insertbackground=INK, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=ACCENT)
        entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.filter_var.trace_add("write", lambda *_a: self._fill_file_list())
        tk.Label(header, text="search", bg=CREAM, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=8)

        tk.Label(page, text="Click a file on the left to open it. Type in the box to search. Press Save when you are done.",
                 bg=CREAM, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(0, 6))
        popular = tk.Frame(page, bg=CREAM)
        popular.pack(fill="x", pady=(0, 8))
        tk.Label(popular, text="Open quickly:", bg=CREAM, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        for label, relative in (("The app itself", "sawtivo.py"), ("The installer", "installer.py"),
                                ("The guide", "GUIDE.md"), ("The README", "README.md")):
            self.action(popular, label, lambda r=relative: self.open_relative(r)).pack(side="left", padx=(8, 0))

        split = tk.Frame(page, bg=CREAM)
        split.pack(fill="both", expand=True)
        left = tk.Frame(split, bg=CARD, highlightthickness=1, highlightbackground=BORDER, width=290)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        list_wrap = tk.Frame(left, bg=CARD)
        list_wrap.pack(fill="both", expand=True, padx=8, pady=8)
        scroll = tk.Scrollbar(list_wrap)
        scroll.pack(side="right", fill="y")
        self.file_list = tk.Listbox(list_wrap, yscrollcommand=scroll.set, relief="flat", bd=0,
                                    bg=CARD, fg=INK, selectbackground=ACCENT_SOFT, selectforeground=INK,
                                    font=("Consolas", 9), activestyle="none", highlightthickness=0)
        self.file_list.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.file_list.yview)
        self.file_list.bind("<<ListboxSelect>>", self._open_selected)

        search_wrap = tk.Frame(left, bg=CARD)
        search_wrap.pack(fill="x", padx=8, pady=(0, 8))
        self.grep_var = tk.StringVar()
        tk.Entry(search_wrap, textvariable=self.grep_var, font=("Segoe UI", 9), relief="flat", bg="#FBFCFB",
                 fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(fill="x", ipady=4)
        self.action(search_wrap, "Search inside the files", self.run_grep).pack(fill="x", pady=(6, 4))
        self.grep_list = tk.Listbox(search_wrap, height=6, relief="flat", bd=0, bg="#FBFCFB", fg=INK,
                                    font=("Consolas", 8), activestyle="none", highlightthickness=0)
        self.grep_list.pack(fill="x")
        self.grep_list.bind("<<ListboxSelect>>", self._open_grep_selected)

        right = tk.Frame(split, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        bar = tk.Frame(right, bg=CARD)
        bar.pack(fill="x", padx=10, pady=(10, 0))
        self.editor_label = tk.Label(bar, text="No file open", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.editor_label.pack(side="left")
        self.action(bar, "Revert", self.revert_file).pack(side="right", padx=(6, 0))
        self.action(bar, "Save", self.save_editor, primary=True).pack(side="right")

        text_wrap = tk.Frame(right, bg=CARD)
        text_wrap.pack(fill="both", expand=True, padx=10, pady=10)
        y_bar = tk.Scrollbar(text_wrap)
        y_bar.pack(side="right", fill="y")
        x_bar = tk.Scrollbar(text_wrap, orient="horizontal")
        x_bar.pack(side="bottom", fill="x")
        self.editor = tk.Text(text_wrap, wrap="none", undo=True, font=MONO, bg="#FBFCFB", fg=INK,
                              insertbackground=INK, relief="flat", bd=0, highlightthickness=0,
                              padx=10, pady=8, yscrollcommand=y_bar.set, xscrollcommand=x_bar.set)
        self.editor.pack(side="left", fill="both", expand=True)
        y_bar.configure(command=self.editor.yview)
        x_bar.configure(command=self.editor.xview)
        self.editor.bind("<<Modified>>", self._on_modified)
        self.editor.bind("<Control-s>", lambda _e: (self.save_editor(), "break")[1])
        self.editor.bind("<Control-S>", lambda _e: (self.save_editor(), "break")[1])
        return page

    def _fill_file_list(self) -> None:
        if not hasattr(self, "file_list"):
            return
        needle = (self.filter_var.get() if hasattr(self, "filter_var") else "").strip().lower()
        self.file_list.delete(0, "end")
        self._shown_files = []
        for relative in list_files(self.project) if self.project else []:
            if needle and needle not in relative.lower():
                continue
            self._shown_files.append(relative)
            self.file_list.insert("end", relative)
        self.say(f"{len(self._shown_files)} files. Click one to edit it.")

    def _refresh_files(self) -> None:
        self._fill_file_list()

    def open_relative(self, relative: str, line: int = 0) -> None:
        """Open one known file by name, from anywhere in the window."""
        if not self.project or not os.path.isfile(os.path.join(self.project, relative)):
            self.say(f"{relative} is not in this folder.")
            return
        self.show("files")
        self.filter_var.set("")
        self._fill_file_list()
        if relative not in self._shown_files:
            self.say(f"{relative} is not editable.")
            return
        index = self._shown_files.index(relative)
        self.file_list.selection_clear(0, "end")
        self.file_list.selection_set(index)
        self.file_list.see(index)
        self._open_selected()
        if line:
            self.editor.see(f"{line}.0")
            self.editor.mark_set("insert", f"{line}.0")
            self.editor.focus_set()

    def run_grep(self) -> None:
        results = grep_files(self.project, self.grep_var.get()) if self.project else []
        self._grep_results = results
        self.grep_list.delete(0, "end")
        for relative, number, text in results:
            self.grep_list.insert("end", f"{relative}:{number}  {text[:38]}")
        self.say(f"{len(results)} line(s) contain that text. Click one to jump to it." if results
                 else "That text is not in any file.")

    def _open_grep_selected(self, _event: Any = None) -> None:
        selection = self.grep_list.curselection()
        if not selection or not getattr(self, "_grep_results", None):
            return
        relative, line, _text = self._grep_results[selection[0]]
        self.open_relative(relative, line)

    def _open_selected(self, _event: Any = None) -> None:
        selection = self.file_list.curselection()
        if not selection:
            return
        relative = self._shown_files[selection[0]]
        path = os.path.join(self.project, relative)
        if not inside(self.project, path):
            self.say("That file is outside the project folder, so Studio will not open it.")
            return
        try:
            text = read_text(path)
        except OSError as error:
            self.say(f"Could not open {relative}: {error}")
            return
        self.editor_path = path
        self.editor.configure(state="normal")
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self.editor.edit_modified(False)
        self.editor.edit_reset()
        self.editor_dirty = False
        self.editor_label.configure(text=f"{relative}   ·   {human_bytes(len(text.encode('utf-8')))}")
        self.say(f"Editing {relative}. Press Save or Ctrl+S to keep your changes.")

    def _on_modified(self, _event: Any = None) -> None:
        if self.editor.edit_modified():
            self.editor_dirty = True
            self.editor.edit_modified(False)

    def save_editor(self) -> None:
        if not self.editor_path:
            self.say("Open a file first.")
            return
        text = self.editor.get("1.0", "end-1c")
        name = os.path.relpath(self.editor_path, self.project).replace("\\", "/")
        if not messagebox.askyesno(STUDIO_NAME, f"Save changes to {name}?\n\nA backup copy is kept first."):
            return
        try:
            backup = save_file(self.editor_path, text, self.backups)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not save {name}:\n{error}")
            return
        self.editor_dirty = False
        self.say(f"Saved {name}. Backup: {os.path.basename(backup)}")
        self._refresh_overview()

    def revert_file(self) -> None:
        if not self.editor_path:
            return
        if not messagebox.askyesno(STUDIO_NAME, "Throw away your unsaved changes?"):
            return
        try:
            text = read_text(self.editor_path)
        except OSError as error:
            self.say(f"Could not read the file back: {error}")
            return
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self.editor.edit_reset()
        self.editor_dirty = False
        self.say("File reloaded from disk.")

    # -- wording ------------------------------------------------------------
    def _page_wording(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        card = self.card(page, "The four names people see")
        card.pack(fill="x")
        tk.Label(card, text="Type in a box, then press the green button. Nothing changes before that.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=16)
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="x", padx=16, pady=(8, 16))
        self.brand_vars: Dict[str, tk.StringVar] = {}
        rows = (
            ("APP_NAME", "App name (the title bar)", "Sawtivo"),
            ("APP_TAGLINE", "Small line under the name", "Live call assistant"),
            ("APP_VERSION", "Version (like 1.0.0)", "1.0.0"),
            ("APP_OWNER", "Owner (your name)", "Your name"),
        )
        for index, (key, label, _hint) in enumerate(rows):
            tk.Label(inner, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").grid(
                row=index, column=0, sticky="w", pady=6)
            var = tk.StringVar()
            self.brand_vars[key] = var
            tk.Entry(inner, textvariable=var, font=("Segoe UI", 10), relief="flat", bg="#FBFCFB",
                     fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ACCENT).grid(row=index, column=1, sticky="ew", padx=(14, 0), ipady=5)
        inner.grid_columnconfigure(1, weight=1)

        actions = tk.Frame(card, bg=CARD)
        actions.pack(fill="x", padx=16, pady=(0, 16))
        self.action(actions, "Save these four names", self.apply_wording, primary=True).pack(side="left")
        self.action(actions, "Next version number", self.bump_version_clicked).pack(side="left", padx=8)
        tk.Label(actions, text="The old files are kept, so this is easy to undo.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        find_card = self.card(page, "Change any other word or sentence")
        find_card.pack(fill="x", pady=(12, 0))
        tk.Label(find_card, text="Type a word as it appears now, and what you want instead. Studio shows you where it is before changing anything.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=16, pady=(0, 6))
        find_inner = tk.Frame(find_card, bg=CARD)
        find_inner.pack(fill="x", padx=16, pady=(0, 10))
        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        for index, (label, var) in enumerate((("Find this text", self.find_var),
                                              ("Replace it with", self.replace_var))):
            tk.Label(find_inner, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").grid(
                row=index, column=0, sticky="w", pady=5)
            tk.Entry(find_inner, textvariable=var, font=("Segoe UI", 10), relief="flat", bg="#FBFCFB",
                     fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ACCENT).grid(row=index, column=1, sticky="ew", padx=(14, 0), ipady=5)
        find_inner.grid_columnconfigure(1, weight=1)

        find_actions = tk.Frame(find_card, bg=CARD)
        find_actions.pack(fill="x", padx=16, pady=(0, 8))
        self.action(find_actions, "Show me where it is", self.preview_replace).pack(side="left")
        self.action(find_actions, "Replace everywhere", self.do_replace, primary=True).pack(side="left", padx=8)
        self.replace_result = tk.Label(find_card, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                                       anchor="w", justify="left", wraplength=760)
        self.replace_result.pack(fill="x", padx=16, pady=(0, 14))
        return page

    def _refresh_wording(self) -> None:
        brand = read_brand(self.project) if self.project else {}
        for key, var in self.brand_vars.items():
            var.set(brand.get(key, ""))

    def bump_version_clicked(self) -> None:
        var = self.brand_vars.get("APP_VERSION")
        if not var:
            return
        var.set(bump_version(var.get()))
        self.say("Version moved up one step. Press Save these four names to keep it.")

    # -- what it says -------------------------------------------------------
    def _page_content(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)

        kb_card = self.card(page, "What Sawtivo knows about your business")
        kb_card.pack(fill="both", expand=True)
        tk.Label(kb_card, text="Sawtivo reads this before it answers. Plain sentences work best: prices, hours, policies, names.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=780).pack(fill="x", padx=16, pady=(0, 6))
        kb_wrap = tk.Frame(kb_card, bg=CARD)
        kb_wrap.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        kb_bar = tk.Scrollbar(kb_wrap)
        kb_bar.pack(side="right", fill="y")
        self.kb_text = tk.Text(kb_wrap, height=8, wrap="word", font=("Segoe UI", 10), bg="#FBFCFB", fg=INK,
                               relief="flat", bd=0, highlightthickness=0, padx=10, pady=8,
                               yscrollcommand=kb_bar.set)
        self.kb_text.pack(side="left", fill="both", expand=True)
        kb_bar.configure(command=self.kb_text.yview)
        kb_actions = tk.Frame(kb_card, bg=CARD)
        kb_actions.pack(fill="x", padx=16, pady=(0, 14))
        self.action(kb_actions, "Save this text", self.save_knowledge, primary=True).pack(side="left")
        self.action(kb_actions, "Reload", self._refresh_content).pack(side="left", padx=8)
        tk.Label(kb_actions, text="Takes effect the next time Sawtivo answers. No rebuild needed.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        tone_card = self.card(page, "How long the answers should be")
        tone_card.pack(fill="x", pady=(12, 0))
        tk.Label(tone_card, text="Three choices the app offers. Write each one the way you would say it.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=16)
        tone_grid = tk.Frame(tone_card, bg=CARD)
        tone_grid.pack(fill="x", padx=16, pady=(8, 8))
        self.tone_widgets: Dict[str, tk.Text] = {}
        names = {"short": "Short", "balanced": "Balanced", "detailed": "Detailed"}
        for index, key in enumerate(TONE_KEYS):
            tk.Label(tone_grid, text=names[key], bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                     anchor="nw", width=10).grid(row=index, column=0, sticky="nw", pady=4)
            box = tk.Text(tone_grid, height=2, wrap="word", font=("Segoe UI", 9), bg="#FBFCFB", fg=INK,
                          relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER,
                          padx=8, pady=6)
            box.grid(row=index, column=1, sticky="ew", pady=4)
            self.tone_widgets[key] = box
        tone_grid.grid_columnconfigure(1, weight=1)
        tone_actions = tk.Frame(tone_card, bg=CARD)
        tone_actions.pack(fill="x", padx=16, pady=(0, 14))
        self.action(tone_actions, "Save these three", self.save_tones, primary=True).pack(side="left")
        tk.Label(tone_actions, text="Then build a release package to put them in the app.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)
        return page

    def _refresh_content(self) -> None:
        try:
            knowledge = read_text(knowledge_path())
        except OSError:
            knowledge = ""
        self.kb_text.delete("1.0", "end")
        self.kb_text.insert("1.0", knowledge)
        tones = tone_lines(self.project) if self.project else {}
        for key, widget in self.tone_widgets.items():
            widget.delete("1.0", "end")
            widget.insert("1.0", tones.get(key, ""))
        self.say("These are the words the app uses. Press a green button to keep a change.")

    def save_knowledge(self) -> None:
        text = self.kb_text.get("1.0", "end-1c")
        if not text.strip():
            if not messagebox.askyesno(STUDIO_NAME, "Save an empty page? Sawtivo would have no business details to read."):
                return
        elif not messagebox.askyesno(STUDIO_NAME, "Save this text for Sawtivo to read?"):
            return
        path = knowledge_path()
        backup_root = os.path.join(os.environ.get("APPDATA") or ".", "SawtivoStudio", "backups")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            save_file(path, text, backup_root)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not save the text:\n{error}")
            return
        self.say("Saved. Sawtivo reads it the next time it answers.")

    def save_tones(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        values = {key: widget.get("1.0", "end-1c").strip() for key, widget in self.tone_widgets.items()}
        if not all(values.values()):
            messagebox.showwarning(STUDIO_NAME, "Please fill in all three reply styles.")
            return
        if not messagebox.askyesno(STUDIO_NAME, (
            "Save these three reply styles?\n\n"
            "Afterwards press Update Sawtivo on this PC so the app uses them."
        )):
            return
        if not apply_tones(self.project, values, self.backups):
            messagebox.showerror(STUDIO_NAME, "The reply styles could not be found in sawtivo.py, so nothing changed.")
            return
        self.say("Saved. Build a release package to put them in the app.")

    def preview_replace(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        needle = self.find_var.get()
        if not needle.strip():
            self.replace_result.configure(text="Type the text you want to find first.")
            return
        hits = search_files(self.project, needle)
        if not hits:
            self.replace_result.configure(text=f"\"{needle}\" was not found in any file.")
            return
        total = sum(count for _name, count in hits)
        shown = ", ".join(f"{name} ({count})" for name, count in hits[:5])
        extra = "" if len(hits) <= 5 else f" and {len(hits) - 5} more files"
        self.replace_result.configure(text=f"Found {total} time(s) in {shown}{extra}.")

    def do_replace(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        needle = self.find_var.get()
        replacement = self.replace_var.get()
        if not needle.strip():
            self.replace_result.configure(text="Type the text you want to find first.")
            return
        hits = search_files(self.project, needle)
        if not hits:
            self.replace_result.configure(text=f"\"{needle}\" was not found in any file.")
            return
        total = sum(count for _name, count in hits)
        if not messagebox.askyesno(STUDIO_NAME, (
            f"Replace {total} place(s) in {len(hits)} file(s)?\n\n"
            "The old files are backed up first. If a change makes the app stop working, "
            "use Check for mistakes on the Build update page to see it."
        )):
            return
        try:
            changed = replace_in_files(self.project, needle, replacement, self.backups)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not replace the text:\n{error}")
            return
        done = sum(count for _name, count in changed)
        self.replace_result.configure(text=f"Done. {done} place(s) in {len(changed)} file(s) now say the new text.")
        self.say("Changed. Build a release package to put it in the app.")

    def apply_wording(self) -> None:
        if not self.project:
            self.say("Open a project folder first.")
            return
        values = {key: var.get().strip() for key, var in self.brand_vars.items()}
        if not values.get("APP_NAME"):
            messagebox.showwarning(STUDIO_NAME, "The app name cannot be empty.")
            return
        if not messagebox.askyesno(STUDIO_NAME, "Write this wording into sawtivo.py and installer.py?\n\nBackups are kept first."):
            return
        try:
            changed = apply_brand(self.project, values, self.backups)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not write the wording:\n{error}")
            return
        self.say(f"Wording saved in {', '.join(changed) if changed else 'nothing changed'}.")
        self.say("Build a release package for the change to reach the app.")

    # -- settings -----------------------------------------------------------
    def _page_settings(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        card = self.card(page, "Sawtivo's own settings")
        card.pack(fill="x")
        tk.Label(card, text="These are the same settings the app's Settings window changes. Type a value, then press the green button.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=16)
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="x", padx=16, pady=(0, 12))
        self.setting_vars: Dict[str, tk.StringVar] = {}
        self.setting_checks: Dict[str, tk.BooleanVar] = {}
        fields = (
            ("groq_key_plain", "Groq API key (needed to answer)", False),
            ("gladia_key_plain", "Gladia API key (only if you use it)", False),
            ("llm_model", "Answer model", False),
            ("hotkey", "Key that asks for an answer", False),
            ("pause_hotkey", "Key that pauses listening", False),
            ("language", "Language (like en)", False),
        )
        for index, (key, label, secret) in enumerate(fields):
            tk.Label(inner, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").grid(
                row=index, column=0, sticky="w", pady=5)
            var = tk.StringVar()
            self.setting_vars[key] = var
            entry = tk.Entry(inner, textvariable=var, font=("Segoe UI", 10), relief="flat", bg="#FBFCFB",
                             fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                             highlightcolor=ACCENT, show="•" if secret else "")
            entry.grid(row=index, column=1, sticky="ew", padx=(14, 0), ipady=5)
        row = len(fields)
        tk.Label(inner, text="Reply style", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").grid(
            row=row, column=0, sticky="w", pady=5)
        self.tone_var = tk.StringVar(value="balanced")
        ttk.Combobox(inner, textvariable=self.tone_var, values=TONES, state="readonly").grid(
            row=row, column=1, sticky="w", padx=(14, 0), pady=5)
        row += 1
        self.auto_read_var = tk.BooleanVar()
        tk.Checkbutton(inner, text="Read replies aloud automatically", variable=self.auto_read_var,
                       bg=CARD, fg=INK, activebackground=CARD, font=("Segoe UI", 9),
                       anchor="w").grid(row=row, column=1, sticky="w", padx=(14, 0), pady=4)
        row += 1
        self.on_top_var = tk.BooleanVar()
        tk.Checkbutton(inner, text="Keep the window above other apps", variable=self.on_top_var,
                       bg=CARD, fg=INK, activebackground=CARD, font=("Segoe UI", 9),
                       anchor="w").grid(row=row, column=1, sticky="w", padx=(14, 0), pady=4)
        inner.grid_columnconfigure(1, weight=1)

        actions = tk.Frame(card, bg=CARD)
        actions.pack(fill="x", padx=16, pady=(0, 16))
        self.action(actions, "Save these settings", self.save_settings, primary=True).pack(side="left")
        self.action(actions, "Reload from disk", self._refresh_settings).pack(side="left", padx=8)
        self.action(actions, "Edit knowledge base", self.edit_knowledge).pack(side="left")
        tk.Label(actions, text=config_path(), bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        note = self.card(page, "Keys")
        note.pack(fill="x", pady=(12, 0))
        tk.Label(note, text=(
            "Keys are stored the same way the app stores them, in your own Windows profile.\n"
            "Studio never uploads anything."
        ), bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left").pack(
            fill="x", padx=16, pady=(0, 14))
        return page

    def _refresh_settings(self) -> None:
        data = load_json(config_path())
        for key, var in self.setting_vars.items():
            var.set(str(data.get(key) or ""))
        self.tone_var.set(str(data.get("tone") or "balanced"))
        self.auto_read_var.set(bool(data.get("auto_read")))
        self.on_top_var.set(bool(data.get("always_on_top")))
        self.say("Settings loaded. Change something and press Save settings.")

    def save_settings(self) -> None:
        data = load_json(config_path())
        for key, var in self.setting_vars.items():
            data[key] = var.get().strip()
        data["tone"] = self.tone_var.get() if self.tone_var.get() in TONES else "balanced"
        data["auto_read"] = bool(self.auto_read_var.get())
        data["always_on_top"] = bool(self.on_top_var.get())
        try:
            save_json(config_path(), data, os.path.join(os.environ.get("APPDATA") or ".", "SawtivoStudio", "backups"))
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not save settings:\n{error}")
            return
        self.say("Settings saved. Restart Sawtivo to see them.")

    def edit_knowledge(self) -> None:
        path = knowledge_path()
        if not os.path.isfile(path):
            messagebox.showinfo(STUDIO_NAME, "The knowledge base appears after Sawtivo has been opened once.")
            return
        try:
            os.startfile(path)
        except Exception as error:
            self.say(f"Could not open the knowledge base: {error}")

    # -- build --------------------------------------------------------------
    def _page_build(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        big = self.card(page, "Build a release package")
        big.pack(fill="x")
        tk.Label(big, text=("Checks for mistakes, builds the app, then copies the setup into release/ under the new version number. "
                            "Nothing is installed here. The file in release/ is the package you publish."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=700).pack(fill="x", padx=16)
        row = tk.Frame(big, bg=CARD)
        row.pack(fill="x", padx=16, pady=(10, 10))
        self.build_buttons = []
        primary = self.action(row, "Build the release package", self.update_app, primary=True)
        primary.configure(padx=22, pady=11, font=("Segoe UI", 10, "bold"))
        primary.pack(side="left")
        self.build_buttons.append(primary)
        tk.Label(row, text="Takes a few minutes. No Windows permission prompt appears.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=12)

        note_row = tk.Frame(big, bg=CARD)
        note_row.pack(fill="x", padx=16, pady=(0, 14))
        tk.Label(note_row, text="What changed in this build", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left")
        self.note_var = tk.StringVar()
        tk.Entry(note_row, textvariable=self.note_var, font=("Segoe UI", 9), relief="flat", bg="#FBFCFB",
                 fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x", expand=True, padx=(10, 0), ipady=4)

        steps = self.card(page, "Or one step at a time")
        steps.pack(fill="x", pady=(12, 0))
        row2 = tk.Frame(steps, bg=CARD)
        row2.pack(fill="x", padx=16, pady=(0, 14))
        for text, command in (
            ("Check for mistakes", self.run_tests),
            ("Make the app", self.build_app),
            ("Make the installer", self.build_setup),
            ("Open the release folder", self.open_release_folder),
            ("Copy the newest file path", self.copy_installer_path),
        ):
            button = self.action(row2, text, command)
            button.pack(side="left", padx=(0, 8))
            self.build_buttons.append(button)

        releases = self.card(page, "Packages in the release folder")
        releases.pack(fill="x", pady=(12, 0))
        rel_row = tk.Frame(releases, bg=CARD)
        rel_row.pack(fill="x", padx=16, pady=(0, 12))
        self.release_list = tk.Listbox(rel_row, height=3, relief="flat", bd=0, bg="#FBFCFB", fg=INK,
                                       font=("Consolas", 9), activestyle="none", highlightthickness=0)
        self.release_list.pack(side="left", fill="x", expand=True, ipady=4)
        rel_actions = tk.Frame(rel_row, bg=CARD)
        rel_actions.pack(side="left", padx=(10, 0))
        self.action(rel_actions, "Open release folder", self.open_release_folder).pack(fill="x")
        self.action(rel_actions, "Copy the newest path", self.copy_installer_path).pack(fill="x", pady=(6, 0))

        log_card = self.card(page, "What is happening")
        log_card.pack(fill="both", expand=True, pady=(12, 0))
        self.log = tk.Text(log_card, height=8, wrap="word", font=("Consolas", 9), bg="#FBFCFB", fg=INK,
                           relief="flat", bd=0, highlightthickness=0, padx=10, pady=8)
        self.log.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.log.configure(state="disabled")
        return page

    # -- process running ----------------------------------------------------
    def _append_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _run(self, argv: List[str], title: str) -> None:
        if self._running:
            self.say("Something is already running. Wait for it to finish.")
            return
        if not self.project:
            self.say("Open a project folder first.")
            return
        python = find_python()
        if not python:
            messagebox.showerror(STUDIO_NAME, "Python was not found on this computer.\n\nInstall Python 3, then try again.")
            return
        argv = [part.replace("{python}", python) for part in argv]
        self._running = True
        for button in self.build_buttons:
            button.configure(state="disabled")
        self._append_log(f"\n$ {' '.join(argv)}\n")
        self.say(f"{title}…")
        thread = threading.Thread(target=self._worker, args=(argv, self.project), daemon=True)
        thread.start()

    def _worker(self, argv: List[str], cwd: str) -> None:
        try:
            process = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, bufsize=1, creationflags=0x08000000 if os.name == "nt" else 0)
            assert process.stdout is not None
            for line in process.stdout:
                self._queue.put(line)
            process.wait()
            self._queue.put(("__done__", process.returncode))
        except Exception as error:
            self._queue.put(f"{type(error).__name__}: {error}\n")
            self._queue.put(("__done__", 1))

    def _poll_output(self) -> None:
        try:
            while True:
                item = self._queue.get_nowait()
                if isinstance(item, tuple) and item and item[0] == "__deploy_done__":
                    self._deploy_status(bool(item[1]), str(item[2]))
                    continue
                if isinstance(item, tuple) and item and item[0] == "__builds_progress__":
                    self._builds_status(True, str(item[1]))
                    continue
                if isinstance(item, tuple) and item and item[0] == "__release_done__":
                    self._builds_status(bool(item[1]), str(item[2]))
                    continue
                if isinstance(item, tuple) and item and item[0] == "__done__":
                    code = item[1]
                    self._running = False
                    for button in self.build_buttons:
                        button.configure(state="normal")
                    self._append_log(f"\nFinished with exit code {code}\n")
                    if code != 0:
                        self._chain = []
                        self._install_after_build = False
                        self.say("Stopped. Something went wrong.")
                        messagebox.showwarning(STUDIO_NAME, (
                            f"Something went wrong (exit code {code}).\n\n"
                            "No package was made. The last lines above say what happened."
                        ))
                    elif self._chain:
                        title, argv = self._chain.pop(0)
                        self._append_log(f"\nNext: {title}\n")
                        self._run(argv, title)
                    elif self._install_after_build:
                        self._install_after_build = False
                        self._finish_push()
                    else:
                        self.say("Finished.")
                else:
                    self._append_log(str(item))
        except queue.Empty:
            pass
        try:
            if self.root.winfo_exists():
                self.root.after(150, self._poll_output)
        except Exception:
            pass  # the window was closed, so there is nothing left to poll

    def run_tests(self) -> None:
        self._run(["{python}", "-m", "unittest", "discover", "-s", "tests"], "Running the tests")

    def build_app(self) -> None:
        self._run(["{python}", "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "Sawtivo",
                   "--icon", os.path.join("assets", "sawtivo.ico"), "--add-data", "assets;assets",
                   "--collect-submodules", "pynput", "--noconfirm", "--clean", "sawtivo.py"], "Building the app")

    def build_setup(self) -> None:
        self._run(["{python}", "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "SawtivoSetup",
                   "--icon", os.path.join("assets", "sawtivo.ico"),
                   "--add-data", "dist\\Sawtivo.exe;payload", "--add-data", "assets;assets",
                   "--noconfirm", "--clean", "installer.py"], "Building the setup")

    def copy_installer_path(self) -> None:
        files = getattr(self, "_release_files", None) or []
        if not files:
            self.say("Build a package first, then its path can be copied.")
            return
        target = files[0]
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(target)
        except Exception:
            self.say("The clipboard is not available.")
            return
        self.say(f"Path copied: {os.path.basename(target)}")

    # -- building a release package -----------------------------------------
    def _finish_push(self) -> None:
        """After a good build: keep a versioned package and log it. No install."""
        if not self.project:
            return
        version = read_brand(self.project).get("APP_VERSION", "")
        setup = publish_setup(self.project, version)
        if not setup:
            self.say("The installer was not found after the build.")
            return
        note = self.note_var.get().strip() if hasattr(self, "note_var") else ""
        record_release(self.project, version, setup, note)
        self._append_log(f"\nRelease package ready: {os.path.basename(setup)}\n")
        self._refresh_releases()
        self.say(f"Version {version} is packaged. Publish the file when you are ready.")
        messagebox.showinfo(STUDIO_NAME, (
            f"Release package ready.\n\n{setup}\n\n"
            "Nothing was installed on this computer. Upload this file to your release page, "
            "or hand it to the person who installs it."
        ))

    def _refresh_releases(self) -> None:
        self._release_files: List[str] = []
        folder = os.path.join(self.project, "release") if self.project else ""
        if folder and os.path.isdir(folder):
            files = [os.path.join(folder, name) for name in os.listdir(folder)
                     if name.lower().endswith(".exe")]
            files.sort(key=lambda item: os.path.getmtime(item), reverse=True)
            self._release_files = files
        try:
            self.release_list.delete(0, "end")
            for path in self._release_files:
                when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d %b, %H:%M")
                self.release_list.insert("end", f"{os.path.basename(path)}   {human_bytes(os.path.getsize(path))}   {when}")
            if not self._release_files:
                self.release_list.insert("end", "No installer pushed yet. Press Push a new version.")
        except Exception:
            pass

    def open_release_folder(self) -> None:
        if not self.project:
            return
        self._open_folder(os.path.join(self.project, "release"))

    # -- website -----------------------------------------------------------
    def _page_website(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        tabs = tk.Frame(page, bg=CREAM)
        tabs.pack(fill="x", pady=(0, 10))
        self.site_tab_buttons: Dict[str, tk.Button] = {}
        self.site_views: Dict[str, tk.Frame] = {}
        for key, label in self.SITE_TABS:
            button = tk.Button(tabs, text=label, relief="flat", bd=0, cursor="hand2",
                               bg=CARD, fg=MUTED, activebackground=ACCENT_SOFT,
                               font=("Segoe UI", 9), padx=14, pady=7,
                               command=lambda k=key: self.show_site_tab(k))
            button.pack(side="left", padx=(0, 6))
            self.site_tab_buttons[key] = button
            self.site_views[key] = tk.Frame(page, bg=CREAM)

        where = self.card(self.site_views["connect"], "Where the site files go")
        where.pack(fill="x")
        tk.Label(where, text=("Studio commits the files in website/ to your GitHub repository. "
                              "Cloudflare Pages watches that branch and builds the site from the commit. "
                              "Both tokens are sealed with Windows and stay on this PC."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16)
        grid = tk.Frame(where, bg=CARD)
        grid.pack(fill="x", padx=16, pady=(10, 12))
        self.deploy_vars: Dict[str, tk.StringVar] = {}
        for index, (key, label, secret) in enumerate(self.SITE_FIELDS):
            tk.Label(grid, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                     width=28).grid(row=index, column=0, sticky="w", pady=4)
            var = tk.StringVar()
            self.deploy_vars[key] = var
            tk.Entry(grid, textvariable=var, font=("Segoe UI", 9), relief="flat", bg="#FBFCFB",
                     fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ACCENT, show="\u2022" if secret else "").grid(
                row=index, column=1, sticky="ew", padx=(14, 0), ipady=4)
        grid.grid_columnconfigure(1, weight=1)

        site_actions = tk.Frame(where, bg=CARD)
        site_actions.pack(fill="x", padx=16, pady=(0, 14))
        self.action(site_actions, "Save these details", self.save_deploy_settings, primary=True).pack(side="left")
        self.action(site_actions, "Copy the connection code", self.copy_connection_code).pack(side="left", padx=8)
        self.action(site_actions, "Paste a code", self.paste_connection_code).pack(side="left")
        tk.Label(site_actions, text="The browser admin page takes the same code.",
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=10)

        words = self.card(self.site_views["words"], "Words on the home page")
        words.pack(fill="x")
        tk.Label(words, text=("The same words the browser admin page edits. Saving writes website/content.json and keeps a copy."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16)
        word_grid = tk.Frame(words, bg=CARD)
        word_grid.pack(fill="x", padx=16, pady=(8, 6))
        self.word_vars: Dict[str, tk.StringVar] = {}
        for index, (key, label) in enumerate((
            ("hero.title", "Big heading"),
            ("hero.body", "Paragraph under it"),
            ("release.downloadUrl", "Download link"),
            ("release.version", "Version"),
        )):
            tk.Label(word_grid, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                     anchor="w").grid(row=index, column=0, sticky="w", pady=4)
            var = tk.StringVar()
            self.word_vars[key] = var
            tk.Entry(word_grid, textvariable=var, font=("Segoe UI", 9), relief="flat", bg="#FBFCFB",
                     fg=INK, insertbackground=INK, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ACCENT).grid(row=index, column=1, sticky="ew", padx=(14, 0), ipady=4)
        word_grid.grid_columnconfigure(1, weight=1)
        tk.Label(words, text="What changed, one line each", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9), anchor="w").pack(fill="x", padx=16)
        self.site_notes_text = tk.Text(words, height=3, wrap="word", font=("Segoe UI", 9), bg="#FBFCFB",
                                       fg=INK, relief="flat", bd=0, highlightthickness=1,
                                       highlightbackground=BORDER, padx=8, pady=6)
        self.site_notes_text.pack(fill="x", padx=16, pady=(4, 8))
        word_actions = tk.Frame(words, bg=CARD)
        word_actions.pack(fill="x", padx=16, pady=(0, 14))
        self.action(word_actions, "Save these words", self.save_site_words, primary=True).pack(side="left")
        self.action(word_actions, "Load the current words", self._refresh_site_words).pack(side="left", padx=8)
        self.action(word_actions, "Send them to the live site", self.send_words_live).pack(side="left", padx=8)

        publish = self.card(self.site_views["publish"], "Send the files and clear the cache")
        publish.pack(fill="x")
        self.site_files_label = tk.Label(publish, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                                         anchor="w", justify="left")
        self.site_files_label.pack(fill="x", padx=16, pady=(0, 8))
        publish_row = tk.Frame(publish, bg=CARD)
        publish_row.pack(fill="x", padx=16, pady=(0, 10))
        self.action(publish_row, "Publish the website now", self.publish_site, primary=True).pack(side="left")
        self.action(publish_row, "Clear the Cloudflare cache", self.purge_site_cache).pack(side="left", padx=8)
        self.action(publish_row, "Open the website", self.open_site).pack(side="left")
        self.action(publish_row, "Open the admin page", lambda: self.open_site(admin=True)).pack(side="left", padx=8)
        self.deploy_status = tk.Label(publish, text="Nothing sent yet.", bg=CARD, fg=MUTED,
                                      font=("Segoe UI", 9), anchor="w", justify="left", wraplength=700)
        self.deploy_status.pack(fill="x", padx=16, pady=(0, 14))

        builds = self.card(self.site_views["downloads"], "The build files people download")
        builds.pack(fill="x")
        tk.Label(builds, text=("The setup, the app on its own and Sawtivo Studio sit on one GitHub release. "
                              "Each one has a fixed address, so you can take it on any computer. "
                              "Studio keeps the same files, so the app can come back if this PC loses it."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16)
        self.builds_label = tk.Label(builds, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                                     anchor="w", justify="left", wraplength=700)
        self.builds_label.pack(fill="x", padx=16, pady=(6, 4))
        build_row = tk.Frame(builds, bg=CARD)
        build_row.pack(fill="x", padx=16, pady=(0, 8))
        self.action(build_row, "Send the build files", self.publish_builds, primary=True).pack(side="left")
        self.action(build_row, "Take a copy of the setup",
                    lambda: self.take_build_copy("SawtivoSetup.exe")).pack(side="left", padx=8)
        self.action(build_row, "Take a copy of Studio",
                    lambda: self.take_build_copy("SawtivoStudio.exe")).pack(side="left")
        self.action(build_row, "Take all three",
                    lambda: self.take_build_copy("Sawtivo-Everything.zip")).pack(side="left", padx=8)
        self.action(build_row, "Open the download page", self.open_release_page).pack(side="left")
        self.builds_status = tk.Label(builds, text="Nothing sent yet.", bg=CARD, fg=MUTED,
                                      font=("Segoe UI", 9), anchor="w", justify="left", wraplength=700)
        self.builds_status.pack(fill="x", padx=16, pady=(0, 14))

        live = self.card(self.site_views["live"], "The live admin page")
        live.pack(fill="x")
        tk.Label(live, text=("The same email and password open the admin page in a browser. Sign in here and "
                              "Studio can read the site words and send them without a build. "
                              "The password is used once and is not saved."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16)
        live_grid = tk.Frame(live, bg=CARD)
        live_grid.pack(fill="x", padx=16, pady=(8, 6))
        self.admin_vars: Dict[str, tk.StringVar] = {"user": tk.StringVar(value=auth.current_user()),
                                                    "password": tk.StringVar()}
        for index, (key, label) in enumerate((("user", "Email"), ("password", "Password"))):
            tk.Label(live_grid, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                     anchor="w", width=10).grid(row=index, column=0, sticky="w", pady=4)
            tk.Entry(live_grid, textvariable=self.admin_vars[key], font=("Segoe UI", 9), relief="flat",
                     bg="#FBFCFB", fg=INK, insertbackground=INK, highlightthickness=1,
                     highlightbackground=BORDER, highlightcolor=ACCENT,
                     show="\u2022" if key == "password" else "").grid(
                row=index, column=1, sticky="ew", padx=(10, 0), ipady=4)
        live_grid.grid_columnconfigure(1, weight=1)
        live_row = tk.Frame(live, bg=CARD)
        live_row.pack(fill="x", padx=16, pady=(4, 0))
        self.action(live_row, "Sign in to the live admin", self.live_admin_login, primary=True).pack(side="left")
        self.action(live_row, "Read the live words", self.pull_live_words).pack(side="left", padx=8)
        self.action(live_row, "Sign out", self.live_admin_signout).pack(side="left")
        self.live_admin_status = tk.Label(live, text="Not signed in.", bg=CARD, fg=MUTED,
                                          font=("Segoe UI", 9), anchor="w", justify="left", wraplength=700)
        self.live_admin_status.pack(fill="x", padx=16, pady=(6, 10))

        tk.Label(live, text="THE SITE ITSELF", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", padx=16)
        tk.Label(live, text=("Read the words that the site serves, or open the admin page in a browser. "
                              "Set the site address on the Connection tab first."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16, pady=(2, 0))
        site_row = tk.Frame(live, bg=CARD)
        site_row.pack(fill="x", padx=16, pady=(8, 0))
        self.action(site_row, "Check the live site", self.check_live_site).pack(side="left")
        self.action(site_row, "Open the site admin", lambda: self.open_site(admin=True)).pack(side="left", padx=8)
        self.live_status = tk.Label(live, text="Not checked yet.", bg=CARD, fg=MUTED,
                                    font=("Segoe UI", 9), anchor="w", justify="left", wraplength=700)
        self.live_status.pack(fill="x", padx=16, pady=(8, 14))

        order_card = self.card(self.site_views["connect"], "The order of events")
        order_card.pack(fill="x", pady=(12, 0))
        tk.Label(order_card, text=(
            "A commit lands on the branch you set above. Cloudflare Pages builds the folder and serves the result. "
            "The cache clear is only needed when an old copy of the page still sits in front of a visitor."
        ), bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
            wraplength=700).pack(fill="x", padx=16, pady=(0, 6))
        tk.Label(order_card, text=("Site admin: the same details, edited in a browser. It saves through the GitHub API, so no server is needed."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16, pady=(0, 14))
        self.show_site_tab("connect")
        return page

    def show_site_tab(self, key: str) -> None:
        """Show one group of the Website page at a time."""
        key = key if key in self.site_views else "connect"
        for name, view in self.site_views.items():
            view.pack_forget()
            active = name == key
            self.site_tab_buttons[name].configure(bg=ACCENT if active else CARD,
                                                  fg="#FFFFFF" if active else MUTED)
        self.site_views[key].pack(fill="both", expand=True)

    def _refresh_website(self) -> None:
        try:
            values = deploy.load_settings()
        except Exception:
            values = {}
        for key, var in self.deploy_vars.items():
            var.set(values.get(key, ""))
        self._refresh_site_files()
        self._refresh_site_words()
        self._refresh_builds()

    def _refresh_site_words(self) -> None:
        data = read_site_content(self.project) if self.project else {}
        hero = data.get("hero") if isinstance(data.get("hero"), dict) else {}
        release = data.get("release") if isinstance(data.get("release"), dict) else {}
        values = {
            "hero.title": hero.get("title", ""),
            "hero.body": hero.get("body", ""),
            "release.downloadUrl": release.get("downloadUrl", ""),
            "release.version": release.get("version", ""),
        }
        for key, var in self.word_vars.items():
            var.set(str(values.get(key, "") or ""))
        notes = release.get("notes") if isinstance(release.get("notes"), list) else []
        self.site_notes_text.delete("1.0", "end")
        self.site_notes_text.insert("1.0", "\n".join(str(line) for line in notes))

    def save_site_words(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        if not os.path.isfile(site_content_path(self.project)):
            messagebox.showinfo(STUDIO_NAME, "The website folder is missing. It should sit at website/.")
            return
        values = {key: var.get().strip() for key, var in self.word_vars.items()}
        if not values.get("hero.title"):
            messagebox.showwarning(STUDIO_NAME, "The big heading cannot be empty.")
            return
        if not messagebox.askyesno(STUDIO_NAME, (
            "Save these words into website/content.json?\n\n"
            "A copy of the current file is kept first. Publish the website to send it."
        )):
            return
        notes = self.site_notes_text.get("1.0", "end-1c")
        try:
            backup = write_site_content(self.project, values, notes, self.backups)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not save the words:\n{error}")
            return
        self.say(f"Words saved. Backup: {os.path.basename(backup)}. Publish to send them.")

    def copy_connection_code(self) -> None:
        values = {key: var.get().strip() for key, var in self.deploy_vars.items()}
        code = deploy.connection_code(values)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
        except Exception:
            self._deploy_status(False, "The clipboard is not available.")
            return
        self._deploy_status(True, "Connection code copied. Paste it on the website admin page.")

    def paste_connection_code(self) -> None:
        try:
            text = self.root.clipboard_get()
        except Exception:
            self._deploy_status(False, "The clipboard is empty.")
            return
        try:
            values = deploy.read_connection(text)
        except Exception as error:
            self._deploy_status(False, str(error))
            return
        for key, var in self.deploy_vars.items():
            var.set(values.get(key, ""))
        self._deploy_status(True, "Details pasted. Press Save these details to keep them.")

    def _refresh_site_files(self) -> None:
        folder = os.path.join(self.project, "website") if self.project else ""
        files = deploy.site_files(folder) if folder and os.path.isdir(folder) else []
        if hasattr(self, "site_files_label"):
            self.site_files_label.configure(text=(
                f"{len(files)} files ready in {folder}" if files else
                "The website folder is not here. It should sit at website/ next to sawtivo.py."
            ))

    def save_deploy_settings(self, quiet: bool = False) -> bool:
        values = {key: var.get().strip() for key, var in self.deploy_vars.items()}
        if not quiet and not messagebox.askyesno(STUDIO_NAME, (
            "Save these site details on this PC?\n\n"
            "The two tokens are sealed with Windows, so only your account can read them."
        )):
            return False
        try:
            deploy.save_settings(values)
        except Exception as error:
            self._deploy_status(False, f"Could not save: {error}")
            return False
        if not quiet:
            self._deploy_status(True, "Saved. The tokens stay in your Windows profile.")
        return True

    def _deploy_status(self, ok: bool, message: str) -> None:
        try:
            self.deploy_status.configure(text=message, fg=ACCENT if ok else DANGER)
        except Exception:
            pass
        self.say(message)

    def publish_site(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        if not self.save_deploy_settings(quiet=True):
            return
        folder = os.path.join(self.project, "website")
        if not os.path.isdir(folder):
            self._deploy_status(False, "The website folder is missing.")
            return
        self._deploy_status(True, "Sending the files to GitHub")
        settings = deploy.load_settings()
        threading.Thread(target=self._publish_worker, args=(settings, folder), daemon=True).start()

    def _publish_worker(self, settings: Dict[str, str], folder: str) -> None:
        try:
            sent = deploy.publish_website(settings, folder)
            self._queue.put(("__deploy_done__", True,
                             f"Sent {len(sent)} files. Cloudflare Pages builds the commit now."))
        except Exception as error:
            self._queue.put(("__deploy_done__", False, str(error)))

    # -- the build files ------------------------------------------------------
    def _refresh_builds(self) -> None:
        if not hasattr(self, "builds_label"):
            return
        setup = self._find_setup()
        app = os.path.join(self.project, "dist", "Sawtivo.exe") if self.project else ""
        studio = os.path.join(self.project, "release", "SawtivoStudio.exe") if self.project else ""
        lines = [
            "Setup here: " + (os.path.basename(setup) if setup else "not built yet"),
            "App here: " + ("dist/Sawtivo.exe" if app and os.path.isfile(app) else "not built yet"),
            "Studio here: " + ("release/SawtivoStudio.exe" if studio and os.path.isfile(studio) else "not built yet"),
        ]
        self.builds_label.configure(text="   |   ".join(lines))

    def _find_setup(self) -> str:
        folder = os.path.join(self.project, "release") if self.project else ""
        if not folder or not os.path.isdir(folder):
            return ""
        names = sorted(
            (name for name in os.listdir(folder)
             if name.lower().startswith("sawtivosetup-") and name.lower().endswith(".exe")),
            key=lambda name: os.path.getmtime(os.path.join(folder, name)),
        )
        return os.path.join(folder, names[-1]) if names else ""

    def _builds_status(self, ok: bool, message: str) -> None:
        try:
            self.builds_status.configure(text=message, fg=ACCENT if ok else DANGER)
        except Exception:
            pass
        self.say(message)

    def _release_settings(self) -> Optional[Dict[str, str]]:
        if not self.save_deploy_settings(quiet=True):
            return None
        settings = deploy.load_settings()
        if not settings.get("github_token"):
            self._builds_status(False, "Save the site details first. The GitHub token sends the files.")
            return None
        return settings

    def build_bundle(self) -> str:
        """One zip with the setup, the app and Studio, for a new PC."""
        target = os.path.join(self.project, "release", "Sawtivo-Everything.zip")
        parts = (
            (self._find_setup(), "SawtivoSetup.exe"),
            (os.path.join(self.project, "dist", "Sawtivo.exe"), "Sawtivo.exe"),
            (os.path.join(self.project, "release", "SawtivoStudio.exe"), "SawtivoStudio.exe"),
        )
        missing = [name for path, name in parts if not path or not os.path.isfile(path)]
        if missing:
            raise RuntimeError("Build these first: " + ", ".join(missing))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, name in parts:
                archive.write(path, name)
        return target

    def publish_builds(self) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        settings = self._release_settings()
        if settings is None:
            return
        self._builds_status(True, "Preparing the files")
        threading.Thread(target=self._publish_builds_worker, args=(settings,), daemon=True).start()

    def _publish_builds_worker(self, settings: Dict[str, str]) -> None:
        try:
            bundle = self.build_bundle()
            jobs = (
                (self._find_setup(), "SawtivoSetup.exe"),
                (os.path.join(self.project, "dist", "Sawtivo.exe"), "Sawtivo.exe"),
                (os.path.join(self.project, "release", "SawtivoStudio.exe"), "SawtivoStudio.exe"),
                (bundle, "Sawtivo-Everything.zip"),
            )
            for path, name in jobs:
                if not os.path.isfile(path):
                    self._queue.put(("__builds_progress__", f"Skipped {name}, it is not built"))
                    continue
                deploy.upload_release_file(
                    settings, path, name,
                    report=lambda line: self._queue.put(("__builds_progress__", line)),
                )
            self._queue.put(("__release_done__", True,
                             "All the files are on the website. Any computer can take them now."))
        except Exception as error:
            self._queue.put(("__release_done__", False, str(error)))

    def take_build_copy(self, name: str) -> None:
        if not self.project:
            self.say("Open a folder first.")
            return
        settings = self._release_settings()
        if settings is None:
            return
        folder = filedialog.askdirectory(title="Where should the copy go?", initialdir=self.project)
        if not folder:
            return
        self._builds_status(True, f"Taking a copy of {name}")
        threading.Thread(target=self._copy_build_worker, args=(settings, name, folder), daemon=True).start()

    def _copy_build_worker(self, settings: Dict[str, str], name: str, folder: str) -> None:
        try:
            path = deploy.download_release_file(
                settings, name, folder,
                report=lambda line: self._queue.put(("__builds_progress__", line)),
            )
            self._queue.put(("__release_done__", True, f"Saved {path}"))
        except Exception as error:
            self._queue.put(("__release_done__", False, str(error)))

    def open_release_page(self) -> None:
        settings = deploy.load_settings()
        url = ""
        try:
            url = deploy.release_download_url(settings)
        except Exception:
            url = ""
        if not url:
            messagebox.showinfo(STUDIO_NAME, "Save the site details first.")
            return
        try:
            webbrowser.open(url)
            self.say(f"Opened {url}")
        except Exception as error:
            self.say(f"Could not open the browser: {error}")

    def purge_site_cache(self) -> None:
        if not self.save_deploy_settings(quiet=True):
            return
        settings = deploy.load_settings()
        try:
            note = deploy.purge_cloudflare(settings)
        except Exception as error:
            self._deploy_status(False, str(error))
            return
        self._deploy_status(True, note)

    def _live_settings(self) -> Optional[Dict[str, str]]:
        if not hasattr(self, "deploy_vars"):
            return None
        if not self.save_deploy_settings(quiet=True):
            return None
        return deploy.load_settings()

    def check_live_site(self) -> None:
        settings = self._live_settings()
        if settings is None:
            return
        try:
            data = deploy.fetch_live_content(settings)
        except Exception as error:
            self._live_status(False, f"The site did not answer. {error}")
            return
        hero = data.get("hero") if isinstance(data.get("hero"), dict) else {}
        release = data.get("release") if isinstance(data.get("release"), dict) else {}
        title = str(hero.get("title", ""))
        version = str(release.get("version", ""))
        self._live_status(True, f"The live site answers. Version {version or 'unknown'}. Heading: {title}")

    def read_live_words(self) -> None:
        settings = self._live_settings()
        if settings is None:
            return
        try:
            data = deploy.fetch_live_content(settings)
        except Exception as error:
            self._live_status(False, f"The words could not be read. {error}")
            return
        self._fill_site_words(data)
        self._live_status(True, "The words on the live site are now in the boxes above. Edit and save them when you like.")

    def _fill_site_words(self, data: Dict[str, Any]) -> None:
        """Put the four fields and the notes from a content file into the boxes."""
        hero = data.get("hero") if isinstance(data.get("hero"), dict) else {}
        release = data.get("release") if isinstance(data.get("release"), dict) else {}
        values = {
            "hero.title": hero.get("title", ""),
            "hero.body": hero.get("body", ""),
            "release.downloadUrl": release.get("downloadUrl", ""),
            "release.version": release.get("version", ""),
        }
        for key, var in self.word_vars.items():
            var.set(str(values.get(key, "") or ""))
        notes = release.get("notes") if isinstance(release.get("notes"), list) else []
        self.site_notes_text.delete("1.0", "end")
        self.site_notes_text.insert("1.0", "\n".join(str(line) for line in notes))

    # -- the live admin page ------------------------------------------------
    def _live_admin(self, quiet: bool = False) -> Optional[deploy.AdminSession]:
        """The session for the live admin, or a fresh one that still needs a sign in."""
        if self.live_session is not None:
            return self.live_session
        settings = self._live_settings()
        if settings is None:
            return None
        try:
            self.live_session = deploy.AdminSession(settings.get("site_url", ""))
        except Exception as error:
            if not quiet:
                self._live_admin_status(False, str(error))
            return None
        return self.live_session

    def live_admin_login(self) -> None:
        user = self.admin_vars["user"].get().strip()
        password = self.admin_vars["password"].get()
        if not user or not password:
            messagebox.showinfo(STUDIO_NAME, "Type the email and the password.")
            return
        session = self._live_admin()
        if session is None:
            return
        self.say("Signing in to the live admin page...")
        try:
            who = session.login(user, password)
            data = session.status()
        except Exception as error:
            self.live_session = None
            self._live_admin_status(False, str(error))
            return
        self.admin_vars["password"].set("")
        self._live_admin_status(True, (
            f"Signed in as {who}. Repository {data.get('repo') or 'not set'} on "
            f"{data.get('branch') or 'main'}, folder {data.get('folder') or 'website'}, "
            f"version {data.get('version') or 'unknown'}."
        ))

    def live_admin_signout(self) -> None:
        if self.live_session is None:
            self._live_admin_status(False, "Not signed in.")
            return
        try:
            self.live_session.logout()
        except Exception:
            pass
        self.live_session = None
        self._live_admin_status(True, "Signed out of the live admin.")

    def pull_live_words(self) -> None:
        """Read the words through the admin page, so a cached page cannot hide them."""
        session = self._live_admin()
        if session is None:
            return
        if not session.user:
            self.show_site_tab("live")
            self._live_admin_status(False, "Sign in to the live admin first.")
            return
        try:
            data = json.loads(session.read_content())
        except Exception as error:
            self._live_admin_status(False, f"The words could not be read. {error}")
            return
        if not isinstance(data, dict):
            self._live_admin_status(False, "The live file is not the site words.")
            return
        self._fill_site_words(data)
        self.show_site_tab("words")
        self._live_admin_status(True, "The words on the live site are now in the boxes. Edit and save them.")

    def send_words_live(self) -> None:
        """Send website/content.json through the live admin page, with no build."""
        if not self.project:
            self.say("Open a folder first.")
            return
        path = site_content_path(self.project)
        if not os.path.isfile(path):
            messagebox.showinfo(STUDIO_NAME, "The file website/content.json is missing.")
            return
        session = self._live_admin()
        if session is None:
            return
        if not session.user:
            self.show_site_tab("live")
            self._live_admin_status(False, "Sign in to the live admin first, then press this again.")
            return
        if not messagebox.askyesno(STUDIO_NAME, (
            "Send the words from website/content.json to the live site?\n\n"
            "The live admin page saves them, so the site shows them at once."
        )):
            return
        try:
            note = session.save_content(read_text(path), "Update the site words from Sawtivo Studio")
        except Exception as error:
            self._live_admin_status(False, str(error))
            return
        self.show_site_tab("live")
        self._live_admin_status(True, note)

    def _live_admin_status(self, ok: bool, message: str) -> None:
        try:
            self.live_admin_status.configure(text=message, fg=ACCENT if ok else DANGER)
        except Exception:
            pass
        self.say(message)

    def _live_status(self, ok: bool, message: str) -> None:
        try:
            self.live_status.configure(text=message, fg=ACCENT if ok else DANGER)
        except Exception:
            pass
        self.say(message)

    def open_site(self, admin: bool = False) -> None:
        base = self.deploy_vars["site_url"].get().strip() if hasattr(self, "deploy_vars") else ""
        if not base:
            messagebox.showinfo(STUDIO_NAME, "Add the address of the live site first.")
            return
        url = base.rstrip("/") + ("/admin.html" if admin else "")
        try:
            webbrowser.open(url)
            self.say(f"Opened {url}")
        except Exception as error:
            self.say(f"Could not open the browser: {error}")

    # -- sign in and access --------------------------------------------------
    def _page_signin(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=CREAM)
        who = self.card(page, "Who can open this panel")
        who.pack(fill="x")
        self.signin_user_label = tk.Label(who, text="", bg=CARD, fg=INK,
                                          font=("Segoe UI Semibold", 12), anchor="w")
        self.signin_user_label.pack(fill="x", padx=16, pady=(4, 2))
        tk.Label(who, text=("Change the pair here. The old password is not asked for, because you are already signed in. "
                            "The same pair opens the website admin page."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=780).pack(fill="x", padx=16, pady=(0, 10))

        grid = tk.Frame(who, bg=CARD)
        grid.pack(fill="x", padx=16, pady=(0, 8))
        self.access_vars: Dict[str, tk.StringVar] = {key: tk.StringVar() for key in ("user", "password", "again")}
        for index, (key, label, secret) in enumerate((
            ("user", "Email", False),
            ("password", "New password", True),
            ("again", "New password again", True),
        )):
            tk.Label(grid, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                     anchor="w", width=20).grid(row=index, column=0, sticky="w", pady=4)
            tk.Entry(grid, textvariable=self.access_vars[key], font=("Segoe UI", 10), relief="flat",
                     bg="#FBFCFB", fg=INK, insertbackground=INK, highlightthickness=1,
                     highlightbackground=BORDER, highlightcolor=ACCENT,
                     show="\u2022" if secret else "").grid(row=index, column=1, sticky="ew", padx=(14, 0), ipady=5)
        grid.grid_columnconfigure(1, weight=1)

        actions = tk.Frame(who, bg=CARD)
        actions.pack(fill="x", padx=16, pady=(0, 14))
        self.action(actions, "Save the new pair", self.save_access, primary=True).pack(side="left")
        self.action(actions, "Lock the panel", self.lock_panel).pack(side="left", padx=8)
        self.access_status = tk.Label(actions, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.access_status.pack(side="left", padx=10)

        rules = self.card(page, "How the pair is kept")
        rules.pack(fill="x", pady=(12, 0))
        tk.Label(rules, text=(
            f"{auth.signin_path()}\n"
            "Only a PBKDF2 hash and a random salt are written, so the password itself is never on disk.\n"
            "The first launch uses the owner email and the setup password. Change the pair after the first sign in."
        ), bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
            wraplength=700).pack(fill="x", padx=16, pady=(0, 14))
        return page

    def _refresh_signin(self) -> None:
        user = auth.current_user()
        try:
            self.signin_user_label.configure(text=f"Signed in as {user}")
        except Exception:
            pass
        if not self.access_vars["user"].get():
            self.access_vars["user"].set(user)
        try:
            self.access_status.configure(text="", fg=MUTED)
        except Exception:
            pass
        self.say("The user name and password are kept on this PC. Nothing is uploaded.")

    def save_access(self) -> None:
        user = self.access_vars["user"].get().strip()
        password = self.access_vars["password"].get()
        again = self.access_vars["again"].get()
        if password != again:
            messagebox.showwarning(STUDIO_NAME, "The two passwords are different. Type the same one twice.")
            return
        problem = auth.check_choice(user, password)
        if problem:
            messagebox.showwarning(STUDIO_NAME, problem)
            return
        if not messagebox.askyesno(STUDIO_NAME, (
            f"Use {user} with this password from now on?\n\n"
            "The next launch of Studio asks for the new pair."
        )):
            return
        try:
            auth.save_signin(user, password)
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not save the pair:\n{error}")
            return
        self.access_vars["password"].set("")
        self.access_vars["again"].set("")
        self.signin_user_label.configure(text=f"Signed in as {user}")
        self.access_status.configure(text="Saved. The new pair works now.", fg=ACCENT)
        self.say(f"The pair is saved for {user}.")

    def close_window(self) -> None:
        """The X button after sign in. Close the panel at once."""
        try:
            self.root.destroy()
        except Exception:
            pass

    def lock_panel(self) -> None:
        """Close Studio. The next launch asks for the pair again."""
        if messagebox.askyesno(STUDIO_NAME, "Close Studio now? The next launch asks for the user name and password."):
            self.root.destroy()

    # -- the panel's own copy of the app ------------------------------------
    def make_workspace(self) -> None:
        target = create_workspace()
        if not target:
            messagebox.showerror(STUDIO_NAME, "Studio could not find its own copy of the app files.")
            return
        self.use_project(target)
        messagebox.showinfo(STUDIO_NAME, (
            f"Your workspace is ready:\n{target}\n\n"
            "It holds every source file. Edit and push from here."
        ))

    def _open_workspace_folder(self) -> None:
        folder = workspace_root()
        os.makedirs(folder, exist_ok=True)
        self._open_folder(folder)

    def update_app(self) -> None:
        """The one button: check, build the app, build the installer, install."""
        self._chain = [
            ("Checking for mistakes", ["{python}", "-m", "unittest", "discover", "-s", "tests"]),
            ("Making the app", ["{python}", "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "Sawtivo",
                                "--icon", os.path.join("assets", "sawtivo.ico"), "--add-data", "assets;assets",
                                "--collect-submodules", "pynput", "--noconfirm", "--clean", "sawtivo.py"]),
            ("Making the installer", ["{python}", "-m", "PyInstaller", "--noconsole", "--onefile", "--name", "SawtivoSetup",
                                      "--icon", os.path.join("assets", "sawtivo.ico"),
                                      "--add-data", "dist\\Sawtivo.exe;payload", "--add-data", "assets;assets",
                                      "--noconfirm", "--clean", "installer.py"]),
        ]
        self._install_after_build = True
        self._append_log("\nBuilding a release package: checks, the app, then the setup.\n")
        title, argv = self._chain.pop(0)
        self._run(argv, title)

    def launch_app(self) -> None:
        target = os.path.join(installed_app_dir(), "Sawtivo.exe")
        if not os.path.isfile(target):
            target = os.path.join(self.project or "", "dist", "Sawtivo.exe")
        if not os.path.isfile(target):
            self.say("Sawtivo is not built or installed yet.")
            return
        try:
            os.startfile(target)
            self.say("Sawtivo started.")
        except Exception as error:
            self.say(f"Could not start Sawtivo: {error}")

    def _open_folder(self, path: str) -> None:
        try:
            os.startfile(path)
        except Exception:
            self.say("That folder does not exist yet.")

    # -- project handling ---------------------------------------------------
    def pick_project(self) -> None:
        selected = filedialog.askdirectory(title="Choose the Sawtivo source folder",
                                           initialdir=self.project or os.getcwd())
        if not selected:
            return
        found = find_project(selected)
        if not found:
            messagebox.showerror(STUDIO_NAME, "That folder does not contain sawtivo.py and installer.py.")
            return
        self.use_project(found)

    def use_project(self, folder: str) -> None:
        self.project = folder
        self.backups = os.path.join(folder, BACKUP_DIR_NAME)
        self.editor_path = None
        self.editor_label.configure(text="No file open")
        self.editor.delete("1.0", "end")
        self.save_preference()
        self.refresh_all()
        self.show("overview")
        self.say(f"Project open: {folder}")

    def save_preference(self) -> None:
        save_saved_project(self.project)

    def copy_project(self) -> None:
        """Make the working copy that Studio is allowed to edit."""
        if not self.project:
            return
        destination = filedialog.askdirectory(title="Where should the editable copy live?")
        if not destination:
            return
        target = os.path.join(destination, "Sawtivo-Studio")
        if os.path.isdir(target) and os.listdir(target):
            messagebox.showerror(STUDIO_NAME, f"{target} already has files in it. Choose another place.")
            return
        try:
            os.makedirs(target, exist_ok=True)
            for name in os.listdir(self.project):
                source = os.path.join(self.project, name)
                if name in SKIP_DIRS or name.startswith(".studio"):
                    continue
                if os.path.isdir(source):
                    shutil.copytree(source, os.path.join(target, name),
                                    ignore=shutil.ignore_patterns(*SKIP_DIRS, "__pycache__"))
                else:
                    shutil.copy2(source, os.path.join(target, name))
        except Exception as error:
            messagebox.showerror(STUDIO_NAME, f"Could not copy the project:\n{error}")
            return
        self.use_project(target)
        messagebox.showinfo(STUDIO_NAME, f"The copy is ready at:\n{target}\n\nStudio is now editing that copy. Your original folder was not touched.")


class LoginGate:
    """The window that asks for the user name and password before Studio opens."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.allowed = False
        self.finished = tk.BooleanVar(value=False)
        root.title(f"{STUDIO_NAME} sign in")
        root.configure(bg=CREAM)
        root.minsize(420, 470)
        root.geometry("460x520")

        self.frame = tk.Frame(root, bg=CREAM)
        self.frame.pack(fill="both", expand=True, padx=38, pady=32)
        tk.Label(self.frame, text="Sawtivo Studio", bg=CREAM, fg=INK,
                 font=("Segoe UI Semibold", 20), anchor="w").pack(fill="x")
        tk.Label(self.frame, text="CREATOR PANEL", bg=CREAM, fg=ACCENT,
                 font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(2, 24))
        tk.Label(self.frame, text="Sign in to continue", bg=CREAM, fg=INK,
                 font=("Segoe UI Semibold", 11), anchor="w").pack(fill="x", pady=(0, 10))

        self.user_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.user_entry = None
        for label, var, secret in (("Email", self.user_var, False),
                                    ("Password", self.password_var, True)):
            tk.Label(self.frame, text=label, bg=CREAM, fg=MUTED, font=("Segoe UI", 9),
                     anchor="w").pack(fill="x", pady=(8, 3))
            entry = tk.Entry(self.frame, textvariable=var, font=("Segoe UI", 11), relief="flat",
                             bg=CARD, fg=INK, insertbackground=INK, highlightthickness=1,
                             highlightbackground=BORDER, highlightcolor=ACCENT,
                             show="\u2022" if secret else "")
            entry.pack(fill="x", ipady=7)
            if self.user_entry is None:
                self.user_entry = entry

        self.error = tk.Label(self.frame, text="", bg=CREAM, fg=DANGER, font=("Segoe UI", 9),
                              anchor="w", justify="left", wraplength=360)
        self.error.pack(fill="x", pady=(10, 0))
        tk.Button(self.frame, text="Sign in", command=self.submit, relief="flat", bd=0, cursor="hand2",
                  bg=ACCENT, fg="#FFFFFF", activebackground="#0B5944", activeforeground="#FFFFFF",
                  font=("Segoe UI", 10, "bold"), pady=9).pack(fill="x", pady=(14, 0))
        tk.Label(self.frame, text="Use the owner email and the setup password. Change the pair on the Sign in page.",
                 bg=CREAM, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=360).pack(fill="x", pady=(12, 0))

        root.bind("<Return>", self._on_return)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, lambda: self.user_entry.focus_set() if self.user_entry else None)

    def _on_return(self, _event: Any = None) -> None:
        self.submit()

    def submit(self) -> None:
        try:
            allowed = auth.verify(self.user_var.get(), self.password_var.get())
        except Exception as error:
            self.error.configure(text=f"Could not check the pair: {error}")
            return
        if not allowed:
            self.error.configure(text="That user name and password do not match. Try again.")
            self.password_var.set("")
            return
        self._finish(True)

    def close(self) -> None:
        self._finish(False)

    def _finish(self, allowed: bool) -> None:
        self.allowed = allowed
        try:
            self.root.unbind("<Return>")
        except Exception:
            pass
        try:
            self.frame.destroy()
        except Exception:
            pass
        self.finished.set(True)


def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--version" in arguments:
        print(f"{STUDIO_NAME} {STUDIO_VERSION}")
        return 0
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    start = arguments[0] if arguments else os.getcwd()
    project = find_project(start)
    if not project:
        base = os.path.join(os.environ.get("APPDATA") or "", "SawtivoStudio")
        saved = load_json(os.path.join(base, "studio.json")).get("project")
        if saved and find_project(saved):
            project = find_project(saved)
    if not project:
        # Studio carries the source, so it never depends on being next to an
        # installed copy: it unpacks its own workspace the first time.
        try:
            project = create_workspace()
        except Exception:
            project = None
        if project:
            save_saved_project(project)

    root = tk.Tk()
    gate = LoginGate(root)
    root.wait_variable(gate.finished)
    if not gate.allowed:
        root.destroy()
        return 1
    app = Studio(root, project)
    # The sign in window left its own close handler on the window. Replace it,
    # so the X button closes the panel and not the empty sign in frame.
    root.protocol("WM_DELETE_WINDOW", app.close_window)
    if not project:
        root.after(400, app.pick_project)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
