# storage manager · anchor

**what.** One Python script that keeps a Mac under a safe storage limit. It finds junk, moves it to Trash, and warns when free space drops under the limit.

**files.**
- `storage.py` · the tool. Python 3.9, stdlib only. Run with `/usr/bin/python3`.
- `config.json` · the limits. Not in the repo; the first run makes it from DEFAULT_CONFIG. `min_free_gb` is the safe limit.
- `README.md` · how to run it, in plain English.
- `STATE.md` · now · next · blocked on nevil.
- `DECISIONS.md` · append only, numbered.
- `VERSION` · the release stamp, one line. `scan` and `--help` print it.
- `LICENSE` · MIT. `CREDITS.md` · who and what.

**commands.** `scan` · `clean [--go] [--only a,b]` · `watch` · `install` / `uninstall` · `config`.

**rules that hold.**
- Nothing is ever hard deleted. The tool moves to Trash through Finder so Put Back works. No `os.remove`, no `rmtree`, no `rm`.
- Dry run is the default. `--go` is the only way to move files.
- `safe` categories go by default. `check` categories need `--only <name>`.
- Files that live only in iCloud (zero blocks on disk) are skipped. They cost no disk space.
- Sizes print in 1000 based GB, same as Finder.
- Nevil runs `install` by hand. Claude never installs the daily check.
- No em dashes in code, output or docs. Middle dot as separator.

**read first.** STATE.md, then DECISIONS.md.
