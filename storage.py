#!/usr/bin/env python3
"""storage.py · a small storage manager for a MacBook.

Standard library only. Python 3.9 safe.

This tool never erases anything. It only moves items to the Trash.
Deleting in place is forbidden here on purpose. You empty the Trash yourself.

Sizes use 1000 based GB so the numbers match Finder.
"""

import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from datetime import datetime

HOME = os.path.expanduser("~")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
LOG_PATH = os.path.join(HOME, "Library", "Logs", "storage_manager.log")
AGENT_LABEL = "local.storage-watch"
VERSION_PATH = os.path.join(SCRIPT_DIR, "VERSION")
PLIST_PATH = os.path.join(HOME, "Library", "LaunchAgents", AGENT_LABEL + ".plist")

KB = 1000
MB = 1000 * 1000
GB = 1000 * 1000 * 1000

DEFAULT_CONFIG = {
    "min_free_gb": 60,
    "installer_age_days": 30,
    "node_modules_age_days": 60,
    "dupe_min_mb": 1,
    "big_file_min_mb": 200,
    "scan_roots": ["~/Downloads", "~/Desktop", "~/Documents", "~/Movies", "~/Pictures"],
}

# folders we never walk into when we look for big files, dupes or node_modules
SKIP_NAMES = {".git", "node_modules", "Library"}
SKIP_SUFFIXES = (".app", ".photoslibrary", ".fcpbundle", ".imovielibrary")

INSTALLER_EXTS = (".dmg", ".pkg", ".iso", ".xip")
ARCHIVE_EXTS = (".zip", ".rar", ".7z", ".tar", ".gz")

CATEGORY_ORDER = [
    "caches", "logs", "xcode", "devcache", "installers",
    "dupes", "node_modules", "ios_backups", "big_archives",
]

CATEGORY_INFO = {
    "caches": ("safe", "app cache folders · apps rebuild them"),
    "logs": ("safe", "old log files"),
    "xcode": ("safe", "xcode build and simulator caches"),
    "devcache": ("safe", "npm, yarn, pip and other build caches"),
    "installers": ("safe", "old .dmg and .pkg files in Downloads"),
    "dupes": ("check", "the same file kept more than once"),
    "node_modules": ("check", "node_modules in projects you left alone"),
    "ios_backups": ("check", "old iphone or ipad backups"),
    "big_archives": ("check", "large .zip and .tar files in Downloads"),
}

SAFE_CATEGORIES = [c for c in CATEGORY_ORDER if CATEGORY_INFO[c][0] == "safe"]

PROTECTED_PATHS = set(
    os.path.join(HOME, name) for name in
    ("Library", "Documents", "Desktop", "Downloads", "Movies", "Pictures", "Music", "Public", "Applications")
)
PROTECTED_PATHS.add(HOME)

# the same places after every symlink is followed, so a linked parent cannot hide them
REAL_HOME = os.path.realpath(HOME)
REAL_PROTECTED = set(os.path.realpath(p) for p in PROTECTED_PATHS)


# ------------------------------------------------------------------ version

def read_version():
    """The release stamp. The VERSION file is the one source."""
    try:
        with open(VERSION_PATH, "r", encoding="utf-8") as fh:
            return fh.readline().strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- formatting

def fmt_size(n):
    """Return a human size. One decimal for GB, none below that."""
    n = float(n)
    if n >= GB:
        return "%.1f GB" % (n / GB)
    if n >= MB:
        return "%.0f MB" % (n / MB)
    if n >= KB:
        return "%.0f KB" % (n / KB)
    return "%.0f B" % n


def fmt_gb(n_bytes):
    return "%.1f GB" % (n_bytes / float(GB))


def age_days(mtime):
    return int((time.time() - mtime) / 86400.0)


def shorten(path):
    if path == HOME:
        return "~"
    if path.startswith(HOME + os.sep):
        return "~" + path[len(HOME):]
    return path


def bar(used, total, width=40):
    if total <= 0:
        return "░" * width
    filled = int(round(width * (used / float(total))))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def table(headers, rows, aligns=None):
    """Return aligned plain text lines. aligns is a list of 'l' or 'r'."""
    if aligns is None:
        aligns = ["l"] * len(headers)
    cols = len(headers)
    widths = [len(str(h)) for h in headers]
    for row in rows:
        for i in range(cols):
            widths[i] = max(widths[i], len(str(row[i])))
    out = []

    def line(cells):
        parts = []
        for i in range(cols):
            text = str(cells[i])
            if aligns[i] == "r":
                parts.append(text.rjust(widths[i]))
            else:
                parts.append(text.ljust(widths[i]))
        return "  ".join(parts).rstrip()

    out.append(line(headers))
    # long paths can run very wide, so the rule under the header stops at 60
    out.append("  ".join("-" * min(widths[i], 60) for i in range(cols)))
    for row in rows:
        out.append(line(row))
    return out


# ------------------------------------------------------------------- config

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as fh:
                user = json.load(fh)
            if isinstance(user, dict):
                cfg.update(user)
            else:
                print("config.json must hold a JSON object like { }. Using defaults.")
        except (ValueError, OSError) as err:
            print("config.json could not be read (%s). Using defaults." % err)
    else:
        try:
            with open(CONFIG_PATH, "w") as fh:
                json.dump(DEFAULT_CONFIG, fh, indent=2)
                fh.write("\n")
        except OSError:
            pass

    # a wrong value type must say so, not crash later inside a category
    for key in ("min_free_gb", "installer_age_days", "node_modules_age_days",
                "dupe_min_mb", "big_file_min_mb"):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            print("config.json · %s must be a number, 0 or more. Using %s." % (key, DEFAULT_CONFIG[key]))
            cfg[key] = DEFAULT_CONFIG[key]
    roots = cfg.get("scan_roots")
    if not isinstance(roots, list) or not all(isinstance(r, str) for r in roots):
        print("config.json · scan_roots must be a list of folder paths. Using the default list.")
        cfg["scan_roots"] = list(DEFAULT_CONFIG["scan_roots"])
    return cfg


def scan_roots(cfg):
    roots = []
    for raw in cfg.get("scan_roots", []):
        path = os.path.expanduser(raw)
        if os.path.isdir(path) and not os.path.islink(path):
            roots.append(os.path.abspath(path))
    return roots


# -------------------------------------------------------------- file walking

def should_skip_dir(name):
    if name in SKIP_NAMES:
        return True
    low = name.lower()
    for suffix in SKIP_SUFFIXES:
        if low.endswith(suffix):
            return True
    return False


def is_local(st):
    """True when the file really takes up space on this disk.

    A file kept only in iCloud still reports its full size, but it holds no
    blocks here. Reading such a file would pull the whole thing down over the
    network. So we leave those files out of the big list and the duplicate hunt.
    """
    return st.st_size == 0 or st.st_blocks > 0


def walk_files(roots):
    """Yield (path, stat) for every real file under roots. Symlinks are skipped."""
    seen = set()
    for root in roots:
        stack = [root]
        while stack:
            current = stack.pop()
            real = os.path.realpath(current)
            if real in seen:
                continue
            seen.add(real)
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if not should_skip_dir(entry.name):
                            stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        yield entry.path, entry.stat(follow_symlinks=False)
                except OSError:
                    continue


def dir_size(path):
    """Total bytes under a directory. Symlinks count as zero."""
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                else:
                    total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total


def path_size(path):
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if os.path.islink(path):
        return 0
    if os.path.isdir(path):
        return dir_size(path)
    return st.st_size


# ------------------------------------------------------------------ the disk

def disk_facts():
    target = "/System/Volumes/Data"
    if not os.path.exists(target):
        target = "/"
    usage = shutil.disk_usage(target)
    return target, usage.total, usage.used, usage.free


# ------------------------------------------------------------- the categories

def children(path, dirs_only=False):
    out = []
    if not os.path.isdir(path) or os.path.islink(path):
        return out
    try:
        entries = list(os.scandir(path))
    except OSError:
        return out
    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            if dirs_only and not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        out.append(entry.path)
    return out


def cat_caches():
    base = os.path.join(HOME, "Library", "Caches")
    items = []
    for path in children(base, dirs_only=True):
        name = os.path.basename(path)
        # Homebrew is listed under devcache. Skip it here or it is counted twice.
        if name == "CloudKit" or name == "pip" or name == "Homebrew" or name.startswith("com.apple."):
            continue
        items.append(path)
    return items


def cat_logs():
    return children(os.path.join(HOME, "Library", "Logs"))


def cat_xcode():
    candidates = [
        os.path.join(HOME, "Library", "Developer", "Xcode", "DerivedData"),
        os.path.join(HOME, "Library", "Developer", "Xcode", "iOS DeviceSupport"),
        os.path.join(HOME, "Library", "Developer", "CoreSimulator", "Caches"),
    ]
    return [p for p in candidates if os.path.isdir(p) and not os.path.islink(p)]


def cat_devcache():
    candidates = [
        os.path.join(HOME, ".npm", "_cacache"),
        os.path.join(HOME, ".yarn", "cache"),
        os.path.join(HOME, "Library", "pnpm", "store"),
        os.path.join(HOME, "Library", "Caches", "pip"),
        os.path.join(HOME, ".cache"),
        os.path.join(HOME, "Library", "Caches", "Homebrew"),
    ]
    return [p for p in candidates if os.path.isdir(p) and not os.path.islink(p)]


def downloads_top_level():
    base = os.path.join(HOME, "Downloads")
    out = []
    if not os.path.isdir(base):
        return out
    try:
        entries = list(os.scandir(base))
    except OSError:
        return out
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
            out.append((entry.path, entry.stat(follow_symlinks=False)))
        except OSError:
            continue
    return out


def cat_installers(cfg):
    cutoff = time.time() - cfg["installer_age_days"] * 86400.0
    items = []
    for path, st in downloads_top_level():
        if path.lower().endswith(INSTALLER_EXTS) and st.st_mtime < cutoff:
            items.append(path)
    return items


def cat_big_archives():
    items = []
    for path, st in downloads_top_level():
        if path.lower().endswith(ARCHIVE_EXTS) and st.st_size >= 500 * MB:
            items.append(path)
    return items


def cat_ios_backups():
    base = os.path.join(HOME, "Library", "Application Support", "MobileSync", "Backup")
    return children(base)


def newest_mtime(path, skip_name="node_modules"):
    newest = 0.0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name == skip_name:
                        continue
                    stack.append(entry.path)
                else:
                    mt = entry.stat(follow_symlinks=False).st_mtime
                    if mt > newest:
                        newest = mt
            except OSError:
                continue
    return newest


def cat_node_modules(cfg, roots):
    """node_modules folders up to depth 6 whose project looks abandoned."""
    cutoff = time.time() - cfg["node_modules_age_days"] * 86400.0
    found = []
    for root in roots:
        stack = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            if depth > 6:
                continue
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                if entry.name == "node_modules":
                    parent = os.path.dirname(entry.path)
                    if newest_mtime(parent) < cutoff:
                        found.append(entry.path)
                    continue
                if should_skip_dir(entry.name):
                    continue
                stack.append((entry.path, depth + 1))
    return found


# ------------------------------------------------------------ biggest files

def biggest_files(cfg, files, limit=15):
    floor = cfg["big_file_min_mb"] * MB
    found = []
    for path, st in files:
        if st.st_size >= floor and is_local(st):
            found.append((st.st_size, st.st_mtime, path))
    found.sort(key=lambda row: row[0], reverse=True)
    return found[:limit]


# -------------------------------------------------------------- duplicates

def hash_head(path, nbytes=64 * 1024):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            digest.update(fh.read(nbytes))
    except OSError:
        return None
    return digest.hexdigest()


def hash_full(path, block=1024 * 1024):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(block)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def find_dupes(cfg, files):
    """Return a list of (size, [paths]) groups, biggest reclaim first."""
    floor = cfg["dupe_min_mb"] * MB
    by_size = {}
    seen_inodes = set()
    for path, st in files:
        if st.st_size >= floor and is_local(st):
            # two hard links are one file on the disk, not a duplicate pair
            inode = (st.st_dev, st.st_ino)
            if inode in seen_inodes:
                continue
            seen_inodes.add(inode)
            by_size.setdefault(st.st_size, []).append(path)

    by_head = {}
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        for path in paths:
            head = hash_head(path)
            if head is None:
                continue
            by_head.setdefault((size, head), []).append(path)

    groups = []
    for key, paths in by_head.items():
        size = key[0]
        if len(paths) < 2:
            continue
        by_full = {}
        for path in paths:
            full = hash_full(path)
            if full is None:
                continue
            by_full.setdefault(full, []).append(path)
        for _, same in by_full.items():
            if len(same) > 1:
                groups.append((size, sorted(same)))

    groups.sort(key=lambda g: g[0] * (len(g[1]) - 1), reverse=True)
    return groups


def dupe_reclaim(groups):
    return sum(size * (len(paths) - 1) for size, paths in groups)


def dupe_extras(groups):
    """Pick the copies to trash. Keep one: prefer a copy outside Downloads."""
    downloads = os.path.join(HOME, "Downloads")
    extras = []
    for _, paths in groups:
        # a copy can vanish between the scan and now. Only weigh the ones still here,
        # or the missing one wins the keep slot and every real copy goes to Trash.
        here = [p for p in paths if os.path.lexists(p)]
        if len(here) < 2:
            continue
        outside = [p for p in here if not p.startswith(downloads + os.sep)]
        pool = outside if outside else here
        keep = min(pool, key=lambda p: os.lstat(p).st_mtime if os.path.lexists(p) else float("inf"))
        for path in here:
            if path != keep:
                extras.append(path)
    return extras


# ------------------------------------------------------------- the collector

class Report(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self.roots = scan_roots(cfg)
        self._dupes = None
        self._files = None

    def files(self):
        """Walk the scan roots once and keep the result."""
        if self._files is None:
            self._files = list(walk_files(self.roots))
        return self._files

    def cloud_only(self):
        return sum(1 for _, st in self.files() if not is_local(st))

    def dupes(self):
        if self._dupes is None:
            self._dupes = find_dupes(self.cfg, self.files())
        return self._dupes

    def items_for(self, category):
        if category == "caches":
            return cat_caches()
        if category == "logs":
            return cat_logs()
        if category == "xcode":
            return cat_xcode()
        if category == "devcache":
            return cat_devcache()
        if category == "installers":
            return cat_installers(self.cfg)
        if category == "ios_backups":
            return cat_ios_backups()
        if category == "big_archives":
            return cat_big_archives()
        if category == "node_modules":
            return cat_node_modules(self.cfg, self.roots)
        if category == "dupes":
            return dupe_extras(self.dupes())
        return []

    def sized_items(self, category):
        return [(p, path_size(p)) for p in self.items_for(category)]


# ------------------------------------------------------------------- trash

def check_target(path):
    """Return an error string if this path must not be touched, else None."""
    full = os.path.abspath(path)
    if not (full == HOME or full.startswith(HOME + os.sep)):
        return "outside your home folder"
    if full in PROTECTED_PATHS:
        return "protected folder"
    if os.path.islink(full):
        return "symlink"
    if not os.path.lexists(full):
        return "gone"
    # abspath only tidies the text. A symlinked parent folder can still send this
    # path out of your home, so we check where it really lands.
    real = os.path.realpath(full)
    if not (real == REAL_HOME or real.startswith(REAL_HOME + os.sep)):
        return "leads outside your home folder"
    if real in REAL_PROTECTED:
        return "protected folder"
    return None


def applescript_quote(path):
    return path.replace("\\", "\\\\").replace('"', '\\"')


def trash_with_finder(paths):
    items = ", ".join('POSIX file "%s"' % applescript_quote(p) for p in paths)
    script = 'tell application "Finder" to delete {%s}' % items
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def trash_by_move(path):
    """Fallback. Move into ~/.Trash with a unique name if needed."""
    trash = os.path.join(HOME, ".Trash")
    try:
        os.makedirs(trash, exist_ok=True)
    except OSError:
        return False
    name = os.path.basename(path.rstrip(os.sep))
    target = os.path.join(trash, name)
    if os.path.lexists(target):
        stem, ext = os.path.splitext(name)
        target = os.path.join(trash, "%s %s%s" % (stem, time.strftime("%Y-%m-%d %H%M%S"), ext))
        counter = 2
        while os.path.lexists(target):
            target = os.path.join(trash, "%s %s-%d%s" % (stem, time.strftime("%Y-%m-%d %H%M%S"), counter, ext))
            counter += 1
    try:
        shutil.move(path, target)
        return True
    except (OSError, shutil.Error):
        return False


def move_to_trash(paths):
    """Move every path to Trash. Returns the list that moved."""
    moved = []
    batch_size = 100
    for start in range(0, len(paths), batch_size):
        batch = paths[start:start + batch_size]
        if trash_with_finder(batch):
            moved.extend(batch)
            continue
        print("Finder refused a batch of %d. Falling back to a plain move." % len(batch))
        for path in batch:
            if trash_by_move(path):
                moved.append(path)
            else:
                print("could not move · %s" % shorten(path))
    return moved


# ----------------------------------------------------------------- commands

def cmd_scan(cfg, args):
    report = Report(cfg)
    min_free = cfg["min_free_gb"]

    target, total, used, free = disk_facts()
    status = "ok" if free >= min_free * GB else "LOW"
    print("disk · %s" % target)
    print("%s  total %s · used %s · free %s · %s" % (
        bar(used, total), fmt_gb(total), fmt_gb(used), fmt_gb(free), status))
    if status == "LOW":
        print("free space is under your limit of %d GB." % min_free)
    print("")

    print("cleanable")
    rows = []
    safe_total = 0
    check_total = 0
    for category in CATEGORY_ORDER:
        risk, what = CATEGORY_INFO[category]
        if category == "dupes":
            size = dupe_reclaim(report.dupes())
        else:
            size = sum(s for _, s in report.sized_items(category))
        if risk == "safe":
            safe_total += size
        else:
            check_total += size
        rows.append([category, fmt_size(size), risk, what])
    for line in table(["category", "size", "risk", "what it is"], rows, ["l", "r", "l", "l"]):
        print(line)
    print("")
    print("safe total   %s" % fmt_size(safe_total))
    print("check total  %s" % fmt_size(check_total))
    print("")

    print("biggest files · %d MB and up" % cfg["big_file_min_mb"])
    big = biggest_files(cfg, report.files())
    if not big:
        print("none found.")
    else:
        rows = [[fmt_size(size), "%d d" % age_days(mtime), shorten(path)] for size, mtime, path in big]
        for line in table(["size", "age", "path"], rows, ["r", "r", "l"]):
            print(line)
    cloud = report.cloud_only()
    if cloud:
        print("")
        print("%d files here live only in iCloud. They use no space on this disk." % cloud)
        print("They are left out of this list and out of the duplicate hunt.")
    print("")

    groups = report.dupes()
    print("duplicates · %d MB and up · %d groups" % (cfg["dupe_min_mb"], len(groups)))
    if not groups:
        print("none found.")
    else:
        for size, paths in groups[:20]:
            print("%s  x%d  saves %s" % (fmt_size(size), len(paths), fmt_size(size * (len(paths) - 1))))
            for path in paths:
                print("    %s" % shorten(path))
        if len(groups) > 20:
            print("... and %d more groups." % (len(groups) - 20))
        print("")
        print("reclaimable from duplicates  %s" % fmt_size(dupe_reclaim(groups)))
    print("")

    trash_size = dir_size(os.path.join(HOME, ".Trash"))
    print("trash · %s" % fmt_size(trash_size))
    if trash_size > 0:
        print("Empty Trash in Finder to get this space back.")
    stamp = read_version()
    if stamp:
        print("")
        print(stamp)
    return 0


def cmd_clean(cfg, args):
    report = Report(cfg)
    if args.only:
        wanted = [c.strip() for c in args.only.split(",") if c.strip()]
        bad = [c for c in wanted if c not in CATEGORY_ORDER]
        if bad:
            print("unknown category: %s" % ", ".join(bad))
            print("pick from: %s" % ", ".join(CATEGORY_ORDER))
            return 1
    else:
        wanted = list(SAFE_CATEGORIES)

    plan = []
    for category in wanted:
        for path, size in report.sized_items(category):
            problem = check_target(path)
            if problem:
                print("skipped · %s · %s" % (shorten(path), problem))
                continue
            plan.append((category, path, size))

    if not plan:
        print("Nothing to clean.")
        return 0

    total = sum(size for _, _, size in plan)
    for category in wanted:
        rows = [[fmt_size(size), shorten(path)] for cat, path, size in plan if cat == category]
        if not rows:
            continue
        subtotal = sum(size for cat, _, size in plan if cat == category)
        print("%s · %d items · %s" % (category, len(rows), fmt_size(subtotal)))
        for line in table(["size", "path"], rows, ["r", "l"]):
            print("  " + line)
        print("")
    print("total · %d items · %s" % (len(plan), fmt_size(total)))

    if not args.go:
        print("")
        print("Dry run. Add --go to move these to Trash.")
        return 0

    if not args.yes:
        print("")
        try:
            answer = input("Move %d items (%s) to Trash? [y/N] " % (len(plan), fmt_gb(total)))
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Stopped. Nothing moved.")
            return 0

    paths = [path for _, path, _ in plan]
    sizes = dict((path, size) for _, path, size in plan)
    moved = move_to_trash(paths)
    moved_size = sum(sizes.get(p, 0) for p in moved)
    print("")
    print("items moved · %d" % len(moved))
    print("size moved  · %s" % fmt_size(moved_size))
    print("Empty Trash in Finder to free the space.")
    return 0


def cmd_watch(cfg, args):
    min_free = cfg["min_free_gb"]
    _, _, _, free = disk_facts()
    free_gb = free / float(GB)
    low = free < min_free * GB
    status = "LOW" if low else "ok"

    if low:
        message = "free %d GB · limit %d GB · run storage.py scan" % (int(free_gb), min_free)
        script = 'display notification "%s" with title "Storage low"' % applescript_quote(message)
        try:
            subprocess.run(["osascript", "-e", script],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a") as fh:
            fh.write("%s · free %.1f GB · %s\n" % (datetime.now().isoformat(timespec="seconds"), free_gb, status))
    except OSError:
        pass

    print("%s · free %.1f GB · limit %d GB" % (status, free_gb, min_free))
    return 1 if low else 0


def launchctl_uid():
    return str(os.getuid())


def cmd_install(cfg, args):
    script_path = os.path.abspath(__file__)
    logs_dir = os.path.join(HOME, "Library", "Logs")
    os.makedirs(logs_dir, exist_ok=True)
    os.makedirs(os.path.dirname(PLIST_PATH), exist_ok=True)
    plist = {
        "Label": AGENT_LABEL,
        "ProgramArguments": ["/usr/bin/python3", script_path, "watch"],
        "StartCalendarInterval": {"Hour": 10, "Minute": 0},
        "StandardOutPath": os.path.join(logs_dir, "storage_manager.out.log"),
        "StandardErrorPath": os.path.join(logs_dir, "storage_manager.err.log"),
        "RunAtLoad": False,
    }
    with open(PLIST_PATH, "wb") as fh:
        plistlib.dump(plist, fh)
    print("wrote · %s" % shorten(PLIST_PATH))

    target = "gui/%s" % launchctl_uid()
    result = subprocess.run(["launchctl", "bootstrap", target, PLIST_PATH],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode == 0:
        print("loaded · launchctl bootstrap %s" % target)
    else:
        fallback = subprocess.run(["launchctl", "load", PLIST_PATH],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if fallback.returncode == 0:
            print("loaded · launchctl load")
        else:
            print("could not load the agent.")
            print(result.stderr.decode("utf-8", "replace").strip())
            return 1
    print("The check runs every day at 10:00.")
    return 0


def cmd_uninstall(cfg, args):
    target = "gui/%s/%s" % (launchctl_uid(), AGENT_LABEL)
    result = subprocess.run(["launchctl", "bootout", target],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode == 0:
        print("unloaded · %s" % target)
    else:
        subprocess.run(["launchctl", "unload", PLIST_PATH],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        print("unloaded (or it was not running).")
    if os.path.exists(PLIST_PATH):
        trashed = move_to_trash([PLIST_PATH])
        if trashed:
            print("plist moved to Trash · %s" % shorten(PLIST_PATH))
        else:
            print("could not move the plist. Do it in Finder · %s" % shorten(PLIST_PATH))
    else:
        print("no plist found.")
    return 0


def cmd_config(cfg, args):
    print("config · %s" % shorten(CONFIG_PATH))
    print("")
    rows = [[key, json.dumps(cfg[key])] for key in sorted(cfg.keys())]
    for line in table(["key", "value"], rows):
        print(line)
    return 0


# --------------------------------------------------------------------- main

def build_parser():
    parser = argparse.ArgumentParser(
        prog="storage.py",
        description="Storage manager for a MacBook. It only moves things to Trash.",
        epilog=(
            "commands:\n"
            "  scan       show disk, cleanable items, biggest files and duplicates\n"
            "  clean      list what would go to Trash. --go does the move\n"
            "  watch      warn when free space is under the limit\n"
            "  install    run the daily 10:00 check\n"
            "  uninstall  stop the daily check\n"
            "  config     show settings and where they live\n"
            "\n"
            "categories: " + ", ".join(CATEGORY_ORDER) + "\n"
            "no command means scan."
            + ("\n\n" + read_version() if read_version() else "")
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subs = parser.add_subparsers(dest="command")
    subs.add_parser("scan", help="show the storage picture")

    clean = subs.add_parser("clean", help="list or trash cleanable items")
    clean.add_argument("--go", action="store_true", help="really move items to Trash")
    clean.add_argument("--only", metavar="a,b,c", help="pick categories by name")
    clean.add_argument("--yes", action="store_true", help="skip the question")

    subs.add_parser("watch", help="check free space and notify when low")
    subs.add_parser("install", help="install the daily 10:00 check")
    subs.add_parser("uninstall", help="remove the daily check")
    subs.add_parser("config", help="show the settings")
    return parser


def main(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "scan"
    cfg = load_config()
    handlers = {
        "scan": cmd_scan,
        "clean": cmd_clean,
        "watch": cmd_watch,
        "install": cmd_install,
        "uninstall": cmd_uninstall,
        "config": cmd_config,
    }
    return handlers[command](cfg, args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print("")
        print("Stopped.")
        sys.exit(130)
