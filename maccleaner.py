#!/usr/bin/env python3
"""Mac Cleaner: free up space, see what's slowing you down, tidy your folders.

Nothing is deleted or moved without showing you first and asking.
Works with the Python 3.9+ that ships with Apple's command line tools.
"""
import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

DAY = 86400
MB = 1000 ** 2
GB = 1000 ** 3

# Folders in ~/Library/Caches we never touch. Apple's look after themselves;
# the others keep things there that are not really cache (JetBrains stores
# your local edit history, Playwright and Cypress store installed browsers).
CACHE_SKIP = {
    "cloudkit", "geoservices", "familycircle", "passkit", "gamekit",
    "jetbrains", "ms-playwright", "cypress",
}
# Cache folders not named after their app's bundle id -> the app to check for.
CACHE_OWNER = {
    "firefox": "org.mozilla.firefox",
    "mozilla": "org.mozilla.firefox",
    "google/chrome": "com.google.chrome",
    "bravesoftware": "com.brave.browser",
    "microsoft edge": "com.microsoft.edgemac",
}

FILE_TYPES = {
    "Images": "jpg jpeg png gif heic heif webp tiff tif bmp svg raw cr2 nef dng",
    "Videos": "mp4 mov mkv avi m4v webm wmv",
    "Audio": "mp3 m4a wav aac flac aiff ogg",
    "PDFs": "pdf",
    "Documents": "doc docx pages txt rtf md odt epub",
    "Spreadsheets": "xls xlsx csv numbers tsv ods",
    "Presentations": "ppt pptx key odp",
    "Archives": "zip rar 7z tar gz tgz bz2 xz",
    "Installers": "dmg pkg iso",
    "Code": "py js ts jsx tsx html css json java c cpp h swift go rs rb sh sql ipynb xml yml yaml",
    "Design": "psd ai fig sketch xd indd",
    "Fonts": "ttf otf woff woff2",
}
EXT_TO_FOLDER = {ext: name for name, exts in FILE_TYPES.items() for ext in exts.split()}
STILL_DOWNLOADING = {"crdownload", "download", "part", "partial", "opdownload"}
SCREENSHOT = re.compile(r"^(Screenshot|Screen Shot|Screen Recording) ")

FULL_DISK_HELP = (
    "macOS blocked access. To allow it: System Settings > Privacy & Security >\n"
    "    Full Disk Access > turn on Terminal, then quit and reopen Terminal."
)


# ---------- small helpers ----------

def human(size):
    for unit, step in (("GB", GB), ("MB", MB), ("KB", 1000)):
        if size >= step:
            return "%.1f %s" % (size / step, unit)
    return "%d B" % size


def ask(question):
    """Yes only if the user actually types yes."""
    try:
        return input(question + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


def run(*cmd):
    """Output of a command, or '' if it is missing or fails."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                              timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def disk_size(path):
    """Space really used on disk. Never follows symlinks; hard links count once."""
    seen, total, stack = set(), 0, [str(path)]
    while stack:
        current = stack.pop()
        try:
            info = os.lstat(current)
            if (info.st_dev, info.st_ino) in seen:
                continue
            seen.add((info.st_dev, info.st_ino))
            total += info.st_blocks * 512
            if os.path.isdir(current) and not os.path.islink(current):
                with os.scandir(current) as entries:
                    stack.extend(entry.path for entry in entries)
        except OSError:
            continue
    return total


def children(folder):
    """Sorted contents of a folder; [] if missing. PermissionError is passed on."""
    try:
        return sorted(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def running_apps():
    """Lowercase bundle ids of the apps that are open right now."""
    return {b.lower() for b in re.findall(r'bundleID="([^"]+)"', run("lsappinfo", "list"))}


# ---------- finding junk ----------

class Category:
    def __init__(self, title, why, root, action="delete"):
        self.title, self.why, self.root, self.action = title, why, root, action
        self.items = []      # [(path, size)]
        self.notes = []

    @property
    def size(self):
        return sum(size for _, size in self.items)

    def add(self, path, minimum=0):
        size = disk_size(path)
        if size >= minimum:
            self.items.append((path, size))


def find_trash(home):
    cat = Category("Trash", "Already in your Trash. Emptying it is PERMANENT.", home / ".Trash")
    for path in children(cat.root):
        cat.add(path)
    return cat


def find_caches(home, apps):
    cat = Category("App caches", "Temporary files. Apps rebuild them when needed.",
                   home / "Library/Caches")
    candidates = []
    for path in children(cat.root):
        if path.name.lower() == "google":
            # Android Studio keeps edit history in here too, so only take Chrome.
            candidates.append(path / "Chrome")
        else:
            candidates.append(path)
    for path in candidates:
        name = str(path.relative_to(cat.root)).lower()
        if (path.is_symlink() or not path.is_dir() or name in CACHE_SKIP
                or name.startswith(("com.apple.", "."))):
            continue
        owner = CACHE_OWNER.get(name, name)
        if any(owner == app or owner.startswith(app + ".") for app in apps):
            cat.notes.append("Skipped %s because the app is open. Quit it to include it."
                             % path.name)
            continue
        cat.add(path, minimum=MB)
    return cat


def find_logs(home, now):
    cat = Category("Old logs", "App logs and crash reports older than 7 days.",
                   home / "Library/Logs")
    children(cat.root)  # surfaces a permission problem, which os.walk would hide
    for folder, _, files in os.walk(cat.root):
        for name in files:
            path = Path(folder, name)
            try:
                if now - path.lstat().st_mtime > 7 * DAY:
                    cat.add(path)
            except OSError:
                continue
    return cat


def find_xcode(home, apps):
    cat = Category("Xcode build files", "Build leftovers. Xcode recreates them.",
                   home / "Library/Developer/Xcode/DerivedData")
    if "com.apple.dt.xcode" in apps:
        cat.notes.append("Skipped because Xcode is open.")
        return cat
    for path in children(cat.root):
        cat.add(path)
    return cat


def find_npm(home):
    cat = Category("npm cache", "Downloaded packages. npm fetches them again if needed.",
                   home / ".npm")
    if (cat.root / "_cacache").is_dir():
        cat.add(cat.root / "_cacache")
    return cat


def find_installers(home, now):
    cat = Category("Old installers", ".dmg and .pkg files in Downloads older than 14 days. "
                   "Goes to the Trash.", home / "Downloads", action="trash")
    for folder in (cat.root, cat.root / "Installers"):
        for path in children(folder):
            if (path.suffix.lower() in (".dmg", ".pkg") and path.is_file()
                    and not path.is_symlink() and now - path.stat().st_mtime > 14 * DAY):
                cat.add(path)
    return cat


def find_junk(home):
    now, apps = time.time(), running_apps()
    found = []
    # Trash goes first, so installers trashed later in the same run stay recoverable.
    for title, finder in (
        ("Trash", lambda: find_trash(home)),
        ("App caches", lambda: find_caches(home, apps)),
        ("Old logs", lambda: find_logs(home, now)),
        ("Xcode build files", lambda: find_xcode(home, apps)),
        ("npm cache", lambda: find_npm(home)),
        ("Old installers", lambda: find_installers(home, now)),
    ):
        try:
            cat = finder()
            cat.items.sort(key=lambda item: -item[1])
        except PermissionError:
            cat = Category(title, "Could not check this one.", home)
            cat.notes.append(FULL_DISK_HELP)
        found.append(cat)
    return found


# ---------- removing junk ----------

def delete(path, root, home):
    """Permanently delete path, only if it really sits inside root, inside home."""
    parent, real_root, real_home = path.parent.resolve(), root.resolve(), home.resolve()
    if real_home not in real_root.parents:
        raise ValueError("%s is outside your home folder" % root)
    if parent != real_root and real_root not in parent.parents:
        raise ValueError("%s is outside %s" % (path, root))
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)  # leftovers are measured by the caller
    else:
        path.unlink()


def move_to_trash(path):
    """Use macOS itself, so the file can be restored from the Trash."""
    if os.path.exists("/usr/bin/trash"):  # macOS 15+
        cmd = ["/usr/bin/trash", str(path)]
    else:
        cmd = ["osascript", "-e", "on run argv", "-e",
               'tell application "Finder" to delete (POSIX file (item 1 of argv) as alias)',
               "-e", "end run", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)


def remove_items(cat, home):
    """Returns (bytes removed, [paths that could not be fully removed])."""
    removed, failed = 0, []
    for path, size in cat.items:
        try:
            if cat.action == "trash":
                move_to_trash(path)
            else:
                delete(path, cat.root, home)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        left = disk_size(path) if os.path.lexists(path) else 0
        removed += max(0, size - left)
        if os.path.lexists(path):
            failed.append(path)
    return removed, failed


# ---------- commands ----------

def show_disk(home):
    usage = shutil.disk_usage(home)
    print("\nDisk: %s free of %s" % (human(usage.free), human(usage.total)))


def show_category(cat):
    print("\n%s: %s" % (cat.title, human(cat.size)))
    print("    " + cat.why)
    for path, size in cat.items[:8]:
        print("    %10s  %s" % (human(size), path.name))
    if len(cat.items) > 8:
        print("    ...and %d more" % (len(cat.items) - 8))
    for note in cat.notes:
        print("    Note: " + note)


def cmd_scan(home):
    show_disk(home)
    print("Looking for junk (nothing gets changed)...")
    junk = find_junk(home)
    for cat in junk:
        if cat.items or cat.notes:
            show_category(cat)
    print("\nTotal you could clean: " + human(sum(c.size for c in junk)))
    return junk


def cmd_clean(home):
    show_disk(home)
    print("Looking for junk. I'll ask about each type before removing it...")
    freed = trashed = 0
    for cat in find_junk(home):
        if not cat.items:
            if cat.notes:
                show_category(cat)
            continue
        show_category(cat)
        verb = "Move these to the Trash?" if cat.action == "trash" else "Permanently delete these?"
        if not ask("  " + verb):
            print("  Left alone.")
            continue
        removed, failed = remove_items(cat, home)
        if cat.action == "trash":
            trashed += removed
        else:
            freed += removed
        print("  Done: " + human(removed))
        if failed:
            print("  Could not fully remove %d item(s), probably in use or protected."
                  % len(failed))
    print("\nFreed %s." % human(freed))
    if trashed:
        print("%s is in the Trash. That space comes back once you empty it." % human(trashed))
    show_disk(home)


def cmd_big(home, minimum=500 * MB, limit=20):
    print("\nFiles over %s in your home folder (I only list these, you decide):" % human(minimum))
    found, blocked = [], []
    for folder, dirs, files in os.walk(home, onerror=lambda e: blocked.append(e.filename)):
        # Skip Library, hidden folders, and bundles that must not be picked apart.
        dirs[:] = [d for d in dirs if not d.startswith(".")
                   and not (Path(folder) == home and d == "Library")
                   and not d.endswith((".app", ".photoslibrary", ".musiclibrary"))]
        for name in files:
            path = Path(folder, name)
            try:
                info = path.lstat()
            except OSError:
                continue
            if info.st_blocks * 512 >= minimum:
                found.append((info.st_blocks * 512, path))
    found.sort(reverse=True)
    for size, path in found[:limit]:
        print("  %10s  ~/%s" % (human(size), path.relative_to(home)))
    if not found:
        print("  None found.")
    if blocked:
        print("  Could not look inside %d folder(s). %s" % (len(blocked), FULL_DISK_HELP))
    backup = home / "Library/Application Support/MobileSync/Backup"
    try:
        if children(backup):
            print("\niPhone/iPad backups: %s. Manage them in Finder with your device plugged in."
                  % human(disk_size(backup)))
    except PermissionError:
        print("\niPhone/iPad backups: could not check. " + FULL_DISK_HELP)
    return found


def cmd_speed(home):
    """Report what is using the machine. Changes nothing."""
    tips = []
    usage = shutil.disk_usage(home)
    show_disk(home)
    if usage.free < usage.total * 0.10:
        tips.append("Your disk is over 90% full. That alone can slow a Mac down, so clean up first.")

    boot = re.search(r"sec = (\d+)", run("sysctl", "-n", "kern.boottime"))
    if boot:
        days = (time.time() - int(boot.group(1))) / DAY
        print("Last restart: %.0f day(s) ago" % days)
        if days > 14:
            tips.append("You haven't restarted in %.0f days. A restart clears a lot of gunk." % days)

    free = re.search(r"free percentage: (\d+)%", run("memory_pressure", "-Q"))
    if free:
        print("Memory available: %s%%" % free.group(1))
        if int(free.group(1)) < 20:
            tips.append("Memory is tight. Quit the biggest apps listed above that you don't need.")
    swap = re.search(r"used = ([\d.]+)M", run("sysctl", "-n", "vm.swapusage"))
    if swap:
        print("Swap used: " + human(float(swap.group(1)) * 1024 ** 2))

    memory, cpu = defaultdict(int), defaultdict(float)
    for line in run("ps", "-A", "-c", "-o", "rss=,pcpu=,comm=").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            memory[parts[2]] += int(parts[0]) * 1024
            cpu[parts[2]] += float(parts[1].replace(",", "."))
    print("\nUsing the most memory:")
    for name, used in sorted(memory.items(), key=lambda kv: -kv[1])[:8]:
        print("  %10s  %s" % (human(used), name))
    print("\nUsing the most CPU:")
    for name, used in sorted(cpu.items(), key=lambda kv: -kv[1])[:5]:
        print("  %9.1f%%  %s" % (used, name))

    background = set()
    for folder in (home / "Library/LaunchAgents", Path("/Library/LaunchAgents"),
                   Path("/Library/LaunchDaemons")):
        try:
            plists = [p for p in children(folder) if p.suffix == ".plist"]
        except PermissionError:
            continue
        for path in plists:
            try:
                with open(path, "rb") as handle:
                    label = plistlib.load(handle).get("Label", path.stem)
            except Exception:  # unreadable or malformed: the file name is good enough
                label = path.stem
            if not str(label).startswith("com.apple."):
                background.add(str(label))
    if background:
        print("\nBackground helpers installed by apps:")
        for label in sorted(background):
            print("  " + label)
        tips.append("Turn off background stuff you don't use in System Settings > General > "
                    "Login Items & Extensions.")
    if not (memory and free):
        tips.append("I couldn't read some of your Mac's stats, so this isn't the full picture.")
    print("\nWhat I'd do:")
    for tip in tips or ["Honestly? Looks healthy. Leave it alone."]:
        print("  - " + tip)


# ---------- organizing ----------

def plan_organize(folder, now):
    """[(from, to)] for loose files. Folders, apps, aliases and hidden files stay put."""
    moves, taken = [], set()
    for path in children(folder):
        ext = path.suffix.lower().lstrip(".")
        if (path.name.startswith(".") or path.name == "Icon\r" or path.is_symlink()
                or not path.is_file() or ext in STILL_DOWNLOADING
                or now - path.stat().st_mtime < 600):  # may still be being written
            continue
        name = "Screenshots" if SCREENSHOT.match(path.name) else EXT_TO_FOLDER.get(ext)
        if not name:
            continue
        target_dir = folder / name
        if os.path.lexists(target_dir) and (target_dir.is_symlink() or not target_dir.is_dir()):
            continue
        target, number = target_dir / path.name, 2
        # Lowercase compare because Mac disks normally ignore case.
        while os.path.lexists(target) or str(target).lower() in taken:
            target = target_dir / ("%s (%d)%s" % (path.stem, number, path.suffix))
            number += 1
        taken.add(str(target).lower())
        moves.append((path, target))
    return moves


def history_dir(home):
    return home / "Library/Application Support/MacCleaner"


def do_moves(moves, home):
    """Move files, logging each one first so undo works even after a crash."""
    logs = history_dir(home)
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / ("organize-%d.jsonl" % time.time_ns())
    done, failed = 0, []
    with open(log, "w", encoding="utf-8") as handle:
        for source, target in moves:
            try:
                target.parent.mkdir(exist_ok=True)
                if os.path.lexists(target):
                    raise FileExistsError(str(target))
                handle.write(json.dumps([str(source), str(target)]) + "\n")
                handle.flush()
                os.rename(source, target)
                done += 1
            except OSError:
                failed.append(source)
    return done, failed


def cmd_organize(home, folders=None):
    moves = []
    for folder in folders or [home / "Downloads", home / "Desktop"]:
        try:
            moves += plan_organize(folder, time.time())
        except PermissionError:
            print("\n%s: %s" % (folder, FULL_DISK_HELP))
    if not moves:
        print("\nNothing to organize.")
        return
    groups = defaultdict(list)
    for source, target in moves:
        groups[target.parent].append(source.name)
    print("\nHere's the plan:")
    for folder, names in sorted(groups.items()):
        print("\n  %s/  (%d)" % (folder, len(names)))
        for name in names[:5]:
            print("      " + name)
        if len(names) > 5:
            print("      ...and %d more" % (len(names) - 5))
    if not ask("\nMove these %d files?" % len(moves)):
        print("Nothing moved.")
        return
    done, failed = do_moves(moves, home)
    print("Moved %d files. Changed your mind? Choose undo." % done)
    if failed:
        print("Could not move: " + ", ".join(p.name for p in failed))


def cmd_undo(home):
    logs = sorted(history_dir(home).glob("organize-*.jsonl"))
    if not logs:
        print("\nNothing to undo.")
        return
    log = logs[-1]
    with open(log, encoding="utf-8") as handle:
        moves = [json.loads(line) for line in handle if line.endswith("\n")]
    if not ask("\nPut back the %d files from the last organize?" % len(moves)):
        return
    restored, stuck = 0, []
    for source, target in reversed(moves):
        if not os.path.lexists(target):
            continue  # moved or deleted by you since, or never moved
        try:
            if os.path.lexists(source):
                raise FileExistsError(source)
            os.rename(target, source)
            restored += 1
        except OSError:
            stuck.append([source, target])
    for folder in {os.path.dirname(target) for _, target in moves}:
        try:
            os.rmdir(folder)  # only succeeds when empty
        except OSError:
            pass
    print("Put back %d files." % restored)
    if stuck:
        with open(log, "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(move) + "\n" for move in reversed(stuck))
        print("%d stayed where they are because something is in the way:" % len(stuck))
        for source, _ in stuck:
            print("  " + source)
    else:
        log.unlink()


# ---------- entry point ----------

COMMANDS = {
    "scan": (cmd_scan, "See what's junk (changes nothing)"),
    "clean": (cmd_clean, "Free up space"),
    "big": (cmd_big, "Find your biggest files"),
    "speed": (cmd_speed, "See what's slowing your Mac down"),
    "organize": (cmd_organize, "Tidy up Downloads and Desktop"),
    "undo": (cmd_undo, "Undo the last organize"),
}


def menu(home):
    names = list(COMMANDS)
    while True:
        print("\n=== Mac Cleaner ===")
        for number, name in enumerate(names, 1):
            print("  %d. %s" % (number, COMMANDS[name][1]))
        print("  q. Quit")
        try:
            choice = input("Pick one: ").strip().lower()
        except EOFError:
            return
        if choice in ("q", "quit", "exit"):
            return
        if choice.isdigit() and 1 <= int(choice) <= len(names):
            choice = names[int(choice) - 1]
        if choice in COMMANDS:
            COMMANDS[choice][0](home)
        else:
            print("Not an option, try again.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Mac Cleaner. Run with no command for a menu.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="commands:\n" + "\n".join("  %-10s %s" % (n, c[1]) for n, c in COMMANDS.items()))
    parser.add_argument("command", nargs="?", choices=list(COMMANDS), metavar="command")
    parser.add_argument("folders", nargs="*", type=Path,
                        help="organize only: folders to tidy instead of Downloads and Desktop")
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        sys.exit("This only runs on a Mac.")
    if os.geteuid() == 0:
        sys.exit("Don't run this with sudo. It doesn't need it, and it's safer without.")
    if args.folders and args.command != "organize":
        parser.error("folders only work with organize")
    home = Path.home()
    try:
        if args.command == "organize":
            folders = [f.expanduser().resolve() for f in args.folders]
            for folder in folders:
                if home.resolve() not in folder.parents or not folder.is_dir():
                    parser.error("%s is not a folder inside your home folder" % folder)
                if (home / "Library").resolve() in [folder, *folder.parents]:
                    parser.error("not touching Library, apps depend on it")
            cmd_organize(home, folders)
        elif args.command:
            COMMANDS[args.command][0](home)
        else:
            menu(home)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
