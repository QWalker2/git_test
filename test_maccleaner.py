"""Run with: python3 -m unittest   (uses a throwaway fake home, never your real one)"""
import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import maccleaner as mc

OLD = time.time() - 30 * mc.DAY


class FakeHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.home.mkdir()
        self.apps = set()
        patcher = mock.patch.object(mc, "running_apps", lambda: self.apps)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, name, size=10, when=OLD):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        os.utime(path, (when, when))
        return path

    def call(self, func, *args, answers=()):
        out = io.StringIO()
        with mock.patch("builtins.input", side_effect=list(answers) or EOFError), \
                contextlib.redirect_stdout(out):
            func(*args)
        return out.getvalue()


class CleanTests(FakeHome):
    def test_scan_and_saying_no_change_nothing(self):
        files = [self.make(".Trash/a"), self.make("Library/Caches/com.foo/x", 2 * mc.MB),
                 self.make("Downloads/a.dmg")]
        self.call(mc.cmd_scan, self.home)
        self.call(mc.cmd_clean, self.home)
        self.assertTrue(all(f.exists() for f in files))

    def test_clean_removes_only_junk(self):
        junk = [self.make(".Trash/a"), self.make("Library/Caches/com.foo/x", 2 * mc.MB),
                self.make("Library/Logs/old.log"), self.make(".npm/_cacache/x"),
                self.make("Library/Developer/Xcode/DerivedData/App/x")]
        keep = [self.make("Library/Caches/com.apple.Safari/x", 2 * mc.MB),
                self.make("Library/Caches/JetBrains/x", 2 * mc.MB),
                self.make("Library/Caches/Google/AndroidStudio/x", 2 * mc.MB),
                self.make("Library/Logs/new.log", when=time.time()),
                self.make(".npm/other"), self.make("Documents/taxes.pdf")]
        out = self.call(mc.cmd_clean, self.home, answers=["y"] * 5)
        self.assertEqual([f for f in junk if f.exists()], [])
        self.assertEqual([f for f in keep if not f.exists()], [])
        self.assertIn("Freed 2.", out)

    def test_open_apps_keep_their_cache(self):
        self.make("Library/Caches/com.foo/x", 2 * mc.MB)
        self.make("Library/Caches/Google/Chrome/x", 2 * mc.MB)
        self.apps = {"com.foo", "com.google.chrome"}
        cat = mc.find_caches(self.home, self.apps)
        self.assertEqual((cat.items, len(cat.notes)), ([], 2))

    def test_symlinks_are_never_followed(self):
        precious = self.make("Documents/precious.txt")
        cache = self.make("Library/Caches/com.foo/x", 2 * mc.MB).parent
        (cache / "link").symlink_to(precious.parent)
        (self.home / ".Trash").mkdir()
        (self.home / ".Trash/link").symlink_to(precious.parent)
        self.call(mc.cmd_clean, self.home, answers=["y", "y"])
        self.assertTrue(precious.exists())
        self.assertFalse(cache.exists())
        self.assertFalse((self.home / ".Trash/link").is_symlink())

    def test_delete_refuses_paths_outside_its_folder(self):
        doc = self.make("Documents/a.txt")
        root = self.home / "Library/Caches"
        root.mkdir(parents=True)
        for path in (doc, root / "../../Documents/a.txt", root):
            with self.assertRaises(ValueError):
                mc.delete(path, root, self.home)
        outside = self.home.parent / "drive"
        outside.mkdir()
        (outside / "a").write_text("x")
        with self.assertRaises(ValueError):
            mc.delete(outside / "a", outside, self.home)

    def test_only_old_installers_and_they_go_to_trash(self):
        old = self.make("Downloads/old.dmg")
        sorted_old = self.make("Downloads/Installers/old.pkg")
        self.make("Downloads/new.dmg", when=time.time())
        self.make("Downloads/old.pdf")
        with mock.patch.object(mc, "move_to_trash", side_effect=os.unlink) as trash:
            out = self.call(mc.cmd_clean, self.home, answers=["y"])
        self.assertEqual({c.args[0] for c in trash.call_args_list}, {old, sorted_old})
        self.assertIn("Freed 0 B", out)

    def test_failed_removal_is_not_counted(self):
        self.make("Downloads/old.dmg")
        with mock.patch.object(mc, "move_to_trash", side_effect=OSError):
            out = self.call(mc.cmd_clean, self.home, answers=["y"])
        self.assertIn("Done: 0 B", out)
        self.assertIn("Could not fully remove 1", out)

    def test_blocked_folder_is_reported(self):
        with mock.patch.object(mc, "find_trash", side_effect=PermissionError):
            self.assertIn("Full Disk Access", self.call(mc.cmd_scan, self.home))


class OrganizeTests(FakeHome):
    def snapshot(self):
        root = self.home / "Downloads"
        return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None
                for p in root.rglob("*")}

    def test_organize_then_undo_restores_everything(self):
        self.make("Downloads/a.PDF", 1)
        self.make("Downloads/b.jpg", 2)
        self.make("Downloads/Images/b.jpg", 3)
        self.make("Downloads/Screenshot 2026-01-01.png", 4)
        self.make("Downloads/project/code.py", 5)
        self.make("Downloads/movie.mp4.crdownload", 6)
        self.make("Downloads/.hidden.pdf", 7)
        self.make("Downloads/fresh.pdf", 8, when=time.time())
        self.make("Downloads/mystery.zzz", 9)
        before = self.snapshot()
        self.call(mc.cmd_organize, self.home, answers=["n"])
        self.assertEqual(self.snapshot(), before)
        self.call(mc.cmd_organize, self.home, answers=["y"])
        after = self.snapshot()
        for name, size in (("PDFs/a.PDF", 1), ("Images/b (2).jpg", 2), ("Images/b.jpg", 3),
                           ("Screenshots/Screenshot 2026-01-01.png", 4), ("project/code.py", 5),
                           ("movie.mp4.crdownload", 6), (".hidden.pdf", 7), ("fresh.pdf", 8),
                           ("mystery.zzz", 9)):
            self.assertEqual(len(after[name]), size)
        self.call(mc.cmd_undo, self.home, answers=["y"])
        self.assertEqual(self.snapshot(), before)

    def test_undo_never_overwrites_and_can_be_retried(self):
        self.make("Downloads/a.pdf", 1)
        self.call(mc.cmd_organize, self.home, answers=["y"])
        blocker = self.make("Downloads/a.pdf", 2)
        self.call(mc.cmd_undo, self.home, answers=["y"])
        self.assertEqual(blocker.stat().st_size, 2)
        blocker.unlink()
        self.call(mc.cmd_undo, self.home, answers=["y"])
        self.assertEqual(blocker.stat().st_size, 1)


class ReportTests(FakeHome):
    def test_big_lists_big_files(self):
        self.make("Movies/big.mov", 3 * mc.MB)
        self.make("Movies/small.mov", 10)
        out = self.call(mc.cmd_big, self.home, 2 * mc.MB)
        self.assertIn("big.mov", out)
        self.assertNotIn("small.mov", out)

    def test_speed_reads_mac_output(self):
        fake = {"sysctl -n kern.boottime": "{ sec = %d, usec = 0 } x" % OLD,
                "memory_pressure -Q": "System-wide memory free percentage: 12%\n",
                "sysctl -n vm.swapusage": "total = 2048.00M  used = 1000.00M  free = 1M",
                "ps -A -c -o rss=,pcpu=,comm=": " 500000  12.5 Google Chrome\n 500000 1.0 Google Chrome\n"}
        with mock.patch.object(mc, "run", lambda *cmd: fake.get(" ".join(cmd), "")):
            out = self.call(mc.cmd_speed, self.home)
        for text in ("30 day(s)", "12%", "1.0 GB  Google Chrome", "13.5%", "Memory is tight"):
            self.assertIn(text, out)

    def test_speed_does_not_claim_healthy_without_data(self):
        with mock.patch.object(mc, "run", lambda *cmd: ""):
            self.assertNotIn("healthy", self.call(mc.cmd_speed, self.home))


if __name__ == "__main__":
    unittest.main()
