# storage manager

## what it does
It reads your disk and tells you what takes up room.
It finds caches, old installers, big files and duplicates.
It never erases anything. It only moves items to the Trash.
You empty the Trash yourself, in Finder.

## what it needs
macOS. It uses Finder for the Trash, `osascript` for notices and `launchd` for the daily check.
Python 3.9 or newer. No packages to install.

## run it
```
git clone https://github.com/fluffyorangutan/storage-manager
cd storage-manager
python3 storage.py
```
No command means `scan`.

## the commands
| command | what happens |
| --- | --- |
| `scan` | disk bar, cleanable table, top 15 big files, duplicates, trash size |
| `clean` | lists what would go to Trash. Nothing moves |
| `clean --go` | asks once, then moves the items to Trash |
| `watch` | warns you when free space drops under the limit |

Add `--only caches,dupes` to pick categories. Add `--yes` to skip the question.
`python3 storage.py config` shows the settings and their file.
The first run makes `config.json` next to the script. Edit it to change the limit or the folders it scans. Git ignores it.

## safety
Items go to the Trash through Finder, so Put Back works.
The tool refuses any path outside your home folder.
It refuses your home, Library, Documents, Desktop and Downloads as whole folders.
It never follows symlinks. Files that live only in iCloud are left alone.
Groups marked `check` move only when you name them with `--only`.

## the daily check
`python3 storage.py install` runs `watch` every day at 10:00.
A macOS notice appears when free space is low.
Each check writes one line to `~/Library/Logs/storage_manager.log`.
`python3 storage.py uninstall` stops it.

## version
The `VERSION` file holds the release stamp.
`scan` prints it as its last line. `--help` prints it at the end.

## licence
MIT, for all of it. See [LICENSE](LICENSE).
Credits are in [CREDITS.md](CREDITS.md).
