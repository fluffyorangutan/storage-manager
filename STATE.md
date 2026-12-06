# state

**now.** v1 shipped on 7 sep 2026. `scan`, `clean`, `watch`, `install`, `config` all run. Open copy prepared on 7 dec 2026: LICENSE, CREDITS.md, VERSION, neutral launchd label.

**next.**
- Nevil sets the first number of the version and the release date.
- Nevil decides when the repo goes public.

**blocked on nevil.**
- Is 60 GB the right default limit for other Macs?

**handoff notes.**
- A review pass on 7 sep 2026 found and fixed 5 bugs: symlink escape from the trash guard, hard links counted as dupes, a vanished file could win the keep slot and trash every copy, bad config types gave a traceback, Homebrew counted twice. Two design risks stay open: `caches` trusts folder names, and `scan_roots` is not guarded.
- Scan takes about 15 s on the first Mac it ran on. If it gets slow, the iCloud skip (`is_local`) is the first thing to check.
- The launchd label changed from the first build. A Mac that ran `install` before the change keeps the old agent; `uninstall` does not reach it.
