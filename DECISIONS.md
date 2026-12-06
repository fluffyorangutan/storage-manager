# decisions · append only

1. **7 sep 2026 · Trash, never delete.** Every removal goes through Finder to Trash so Put Back works. Reason: Nevil's rule that the record and files must be recoverable.
2. **7 sep 2026 · dry run by default.** `--go` is required to move anything. Reason: a cleaner that acts on first run is a footgun.
3. **7 sep 2026 · two risk tiers.** `safe` (caches, logs, xcode, devcache, old installers) go by default. `check` (dupes, node_modules, ios backups, big archives) need `--only`. Reason: caches rebuild themselves. Duplicates and backups need a human look.
4. **7 sep 2026 · skip iCloud only files.** Files with zero blocks on disk are left out of big files and duplicates. Reason: the first scan tried to download every cloud only file and ran past 10 minutes. They use no local space, so they are not a storage problem.
5. **7 sep 2026 · exclude all com.apple. caches.** Reason: cheap insurance. Most of the safe cache is third party apps anyway.
6. **7 sep 2026 · 1000 based GB.** Matches Finder. Reason: the number Nevil sees in the tool should match the number he sees in About This Mac.
7. **7 sep 2026 · daily check runs in launchd, not in Claude.** `install` writes a LaunchAgent. Reason: nothing recurring runs on the Claude side.
8. **7 sep 2026 · limit is 60 GB free.** Default, editable in config.json. Reason: macOS gets slow and updates fail under roughly 20 GB, so 60 GB leaves room.
9. **7 sep 2026 · the trash guard checks the real path.** A path is refused when its resolved location (after symlinks) leaves home or lands on a protected folder. Reason: the review pass found a symlinked parent could point a delete outside home.
10. **7 sep 2026 · hard links are one file.** Duplicate groups skip a second name for the same inode. Reason: trashing one would free nothing and the count lied.
11. **7 dec 2026 · open copy.** The launchd label is `local.storage-watch`, with no name in it. A `VERSION` file holds the stamp. MIT licence and CREDITS.md added. Reason: the repo goes public as a fresh first commit.
