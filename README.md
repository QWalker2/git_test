# git_test
My first GitHub repo!
Hello Odin!

## Mac Cleaner

Frees up space, shows what's slowing your Mac down, and tidies Downloads and Desktop.
It always shows you what it found and asks before it deletes or moves anything.

### Run it

Double-click `Mac Cleaner.command`, or in Terminal:

```
python3 maccleaner.py
```

If macOS offers to install the "command line developer tools", say yes. That's where Python comes from.

| Command | What it does |
|---|---|
| `scan` | Shows junk and sizes. Changes nothing. Start here. |
| `clean` | Asks about each type of junk, then removes it |
| `big` | Lists files over 500 MB. Never deletes them |
| `speed` | Shows memory, CPU and background helpers. Changes nothing |
| `organize` | Sorts loose files in Downloads and Desktop into folders by type |
| `undo` | Puts files back from the last organize |

Run one directly with `python3 maccleaner.py scan`, or tidy another folder with
`python3 maccleaner.py organize ~/Documents/Stuff`.

### Good to know

- **Permanent:** emptying the Trash, app caches, old logs, Xcode build files, npm cache.
- **Recoverable:** old installers go to the Trash.
- Quit your apps before cleaning. Caches of open apps are skipped.
- Organize only moves loose files. Your folders and apps stay where they are.
- If it says macOS blocked access, turn on Terminal in System Settings > Privacy & Security >
  Full Disk Access, then reopen Terminal.

### Tests

```
python3 -m unittest
```
