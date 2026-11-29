# Questions from failed prewarms

These are failures seen before a prewarm went green. None of them checked out the worktree or stopped Hermes. A failed prewarm leaves the desktop running.

The script's exit code is the log line `STOP: prewarm not green (exit N)`. A shell wrapper can report 0 even when that line says otherwise. Trust the log.

A green prewarm is not a finished update. `missing_blobs=0` and `tip_recheck=match` only mean the prepare step passed.

## The command never starts, and the path has no separators

PowerShell says the script file does not exist. The path it received is one glued string, with every backslash removed. There is no `[A0]` line. A wrapper may exit 127.

The backslashes were eaten before PowerShell saw them, usually by a shell or by a string escape. The file is still where it was. Do not rebuild the path, and do not search the disk for the glued name.

Pass the script path with forward slashes, in quotes. Do not hand the command a backslash path.

## The script looks for the CLI in the profile directory

The log says the Hermes CLI is missing, exit 1, and the install root it chose is the profile directory. There is no `[A0]`.

A Hermes session sets `HERMES_HOME` to the profile directory. That directory is not the install root.

The script uses `HERMES_HOME` only when that directory already contains the CLI. Otherwise it looks for `%LOCALAPPDATA%\hermes`. If the install is elsewhere, pass `-InstallRoot` as the directory that contains `bin\hermes.exe`. Do not set `HERMES_HOME` to the profile directory, do not copy this script into the install root, and do not edit the script to hard-code a path. If the log's install root is still the profile directory, stop.

## A commit list that does not start at the pin is exit 7

One run pinned a tip, spent many minutes on the commit list, printed `segments=0`, then a later probe saw a different tip. No objects were fetched. `[A1]` never ran. An older build reported that as exit 5, and printed the second probe as `pinned=`.

That was not a real exit 5. The commit list did not start at the pinned SHA, so an empty segment list was treated as success and only then was a newer tip noticed. The script now exits 7 for that case. The API call has a 40 second total limit. The second probe is logged as `recheck=`. Do not rerun an exit 7 as if the tip had merely moved.

A real exit 5 is only a mismatch after a valid pin: the commit list started at the pinned SHA, and the live tip then changed. Run the same command once more. If it is 5 again, stop. Do not edit the pin to chase `main`.

## Exit 3, an extra is not defined

`[A0]` and `[A1]` passed (`tip_recheck=match`, `missing_blobs=0`). `[A3]` then failed because `uv sync` was given an extra the target tree no longer declares.

`[A4]` was absent because the script had already stopped. `[A2]` was absent on that run because every managed tool was already at the target version, and that case was not logged. It is logged now.

Recorded extras from the current install can outlive the tree. Passing a removed extra to `uv sync` fails. The official update drops recorded extras the tree no longer declares. The prewarm was stricter than the update, so it failed on a case the update would have dropped.

The script now skips extras the target tree does not declare, and writes their names in the log. Do not add the extra back into the target project to make the sync pass.

## Git temporary pack files (`tmp_*`)

Git may create temporary pack files under `.git/objects/pack/` while a fetch receives and processes objects. The wrapper does not create these `tmp_*` files itself. In this script, both the A0 `fetch_sha` path and the A1 missing-blob batch-fetch path can cause Git to write pack data. A0 mainly fetches commit/history objects; A1 mainly fetches blobs. These are descriptions of the intended fetch work, not guarantees that a pack contains only one object type.

When a fetch completes normally, Git installs the resulting pack under its normal pack name. If a fetch is interrupted, times out, fails, or its process is terminated while pack data is being received or processed, temporary files may remain. A leftover `tmp_*` file must not be treated as a verified, usable pack.

Both fetch paths set `gc.auto=0` and `maintenance.auto=false`. Those settings disable automatic maintenance for those Git commands; they do not prevent Hermes, the Gateway, another Git process, or a manually started Git command from accessing the same object database.

The filename, age, and size of a `tmp_*` file do not establish which process created it, whether that process has finished, or whether the file is still in use. The wrapper's own instance lock does not lock out unrelated Git processes.

**Confirmed handling principle:** this wrapper does not take responsibility for deciding the ownership or lifecycle of unknown temporary pack files. It must not proactively delete, move, or otherwise take over `tmp_*` files whose ownership and lifecycle it cannot establish. A failed or interrupted prewarm remains a failed prewarm; do not try to make it green by cleaning up files in the shared Git object database.

This is a scope boundary, not a claim that temporary pack files are always harmless or that Git will always clean them up. The wrapper is a weak-network prewarm tool, not a Git object-database repair or garbage-collection manager.

**Current implementation status:** the current `hermes_update.ps1` still contains an A1 loop that unconditionally deletes every `.git/objects/pack/tmp_*` entry before checking missing blobs. That code conflicts with the handling principle documented above. This Q&A entry records the confirmed decision; it does not claim that the script has already been changed. The implementation change is intentionally left for a separately reviewed step.

## Exit codes worth acting on

| Code | Meaning | What to do |
|---|---|---|
| 0 | Prepare checks passed | Not an update. Do not stop Hermes on the strength of this alone. |
| 1 | CLI not found, managed Python not found, `-InstallRoot` is not a directory that contains the CLI, both `-PrewarmOnly` and `-Apply` were passed, the desktop did not exit after a close request, or blobs were still missing after the fetch | Stop. Do not copy the script into the install root. |
| 2 | A segment or blob batch exhausted its retries | Stop. Desktop was not stopped. |
| 3 | Python dependency prewarm failed | Read the `[A3]` line. A removed extra is skipped; any other uv error is a real stop. |
| 4 | Electron zip hash missing or mismatched | Stop. The cache was not written. |
| 5 | Live tip moved after a valid pin | Run the same command once. If it is 5 again, stop. |
| 6 | Local history was not found on the target branch within 30 pages (3000 commits) | Stop. Do not fetch the tip in one shot. |
| 7 | Could not pin, or the commit list did not start at the pin | Stop. Do not fall back to one big fetch. |
| 9 | Another instance holds the lock | Stop. Do not delete the lock of a running copy. |

Anything else non-zero, including a Python traceback reported as exit 1, is a stop. That crash is not the CLI-not-found case. Do not edit the script so the run turns green, and do not start `-Apply`.
