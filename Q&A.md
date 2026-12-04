# Questions from failed prewarms

**Language:** [English](Q&A.md) | [简体中文](Q&A.zh-CN.md)

These are failures seen before a prewarm went green. None of them checked out the worktree or stopped Hermes. A failed prewarm leaves the desktop running.

A failed prewarm is the log line `STOP: prewarm not green (exit N)`, and `Exit-Script` uses that same code. The `hermes_update.bat` in this repository saves `RC=%ERRORLEVEL%` immediately after PowerShell returns and ends with `exit /b %RC%`. `:WaitForKey` still ends with `exit /b 0`, which would replace the PowerShell code if `RC` had not been saved first. This repository's BAT therefore returns the PowerShell exit code. A different custom wrapper may still report 0 when the log says the run failed. Read the log for the reason either way.

A green prewarm is not a finished update. `missing_blobs=0` and `tip_recheck=match` only mean the prepare step passed.

## Separate Windows Apply launcher

**Decision:** This is locked. `hermes_update.bat` and `hermes_update.ps1` keep their current flags and default. `hermes_apply.bat` is a separate launcher. It starts the existing `-Apply` path in `hermes_update.ps1` by passing `-Apply -PauseOnExit`. The update steps stay in `hermes_update.ps1`.

The wrapper supplements mirror-fetch for a Managed source checkout, then optionally runs official `hermes update`. It is not a universal updater for every Windows or macOS install method. This decision adds no macOS launcher.

Prewarm does not run official `hermes update`. With neither `-PrewarmOnly` nor `-Apply`, `hermes_update.ps1` still runs prewarm and then stops: no desktop close, and no official `hermes update`. On that path the log contains `=== prewarm only. No checkout, no Hermes stop, no hermes update. ===`. On that path, exit 0 and `Completed.` mean the prewarm finished. They do not mean official `hermes update` ran. The script reaches that no-switch stop through `if (-not $Apply)`. `-PrewarmOnly` is that same stop after prewarm. The log header records `PrewarmOnly=False Apply=False` when neither switch was passed, and `PrewarmOnly=True Apply=False` when `-PrewarmOnly` was passed. The log header records the switches. It does not select official `hermes update`. `hermes_update.bat` always passes `-PrewarmOnly`, so a run of that file is prewarm only. `hermes_update.bat` launches `hermes_update.ps1 -PrewarmOnly -PauseOnExit`. Official `hermes update` runs only on `-Apply`. `-Apply` still runs prewarm first. The desktop close and official `hermes update` run only after that prewarm succeeds. A failed prewarm leaves the desktop running and does not start official `hermes update`. `-PrewarmOnly` and `-Apply` together are refused before prewarm. The refusal line is `Refusing: -PrewarmOnly and -Apply together.`

`hermes_apply.bat` launches `hermes_update.ps1 -Apply -PauseOnExit`. It passes `-Apply -PauseOnExit` and does not pass `-PrewarmOnly`. Prewarm still runs on that path. Both batch files call `powershell` (Windows PowerShell 5.1). A key press starts `-Apply`. That key press is not the startup acknowledgement. `-PauseOnExit` leaves the console `Completed.` / `Stopped.` line to the batch file, which already waits for a key. A direct `hermes_update.ps1 -Apply` call does not pass `-PauseOnExit`, prints the status line, and exits. Neither batch file forwards extra switches. Pass `-InstallRoot` or `-Branch` to `hermes_update.ps1`.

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

**Confirmed handling principle:** this wrapper does not take responsibility for deciding the ownership or lifecycle of unknown temporary pack files. It must not proactively delete, move, or otherwise take over `tmp_*` files whose ownership and lifecycle it cannot establish. A failed or interrupted prewarm remains a failed prewarm; do not try to make it green by cleaning up files in the shared Git object database. This is the locked rule. The current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, follows it for this gap: the A1 loop that deleted `tmp_*` files is no longer in the script. Startup acknowledgement and the `tmp_*` baseline and final comparison remain locked and unimplemented, as recorded under Current implementation status.

This is a scope boundary, not a claim that temporary pack files are always harmless or that Git will always clean them up. The wrapper is a weak-network prewarm tool, not a Git object-database repair or garbage-collection manager.

### Startup acknowledgement for process PATH changes

This section is a locked rule. The current `hermes_update.ps1`, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, does not implement it. The order the script uses today is under Current implementation status.

Before making the changes listed below, the script must obtain the user's active acknowledgement for the current run. The acknowledgement applies to double-click launch, direct PowerShell invocation, the default invocation, `-PrewarmOnly`, and `-Apply`.

The script may first resolve the installation root, read `facts.json`, and determine which bundled Git and Python directories would be used. If the required bundled Python cannot be found, the script must exit before modifying PATH. The acknowledgement must then occur before the script modifies the current process PATH, acquires its execution lock, overwrites the log, or begins prewarm work.

The acknowledgement text must describe the required behavior for the Git and Python found on that run. The missing-Python order below is not what the current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, does:

- If Hermes-bundled `git.exe` is found, the script prepends the `cmd` directory containing that executable to the current process's `PATH`. If it is not found, Git commands continue to resolve using the existing process `PATH`.
- If Hermes-bundled Python is found, its directory is prepended to the current process's `PATH`. The required behavior, when it is not found, is to exit before modifying `PATH`.
- Child processes launched from this process use the resulting process `PATH`.
- This does not modify the user's or system's PATH, or global or repository `gitconfig`.
- The acknowledgement must accurately state whether the script restores its process PATH before exit. Under the current implementation it does not. If `-Apply` launches the desktop application, that application may inherit the process environment; this has not been tested.

This acknowledgement covers only the described changes to the current process's `PATH`; it does not authorize any handling or disposition of `tmp_*` files.

The acknowledgement is an active confirmation, not a requirement for a particular UI control. It must not be pre-accepted, must be obtained again on every run, and must not be bypassable through any command-line parameter or environment variable. Declining it exits without proceeding and must not overwrite an existing log.

The current `hermes_update.bat` behavior of proceeding to `-PrewarmOnly` after any key is pressed is not this acknowledgement. `hermes_apply.bat` proceeding to `-Apply` after any key is pressed is not this acknowledgement either. This acknowledgement is also separate from any later YES confirmation associated with the Apply flow.

### Recording and reporting `tmp_*` changes

After the execution lock has been acquired and before prewarm begins, the script must record a baseline of files matching `tmp_*` under `hermes-agent\.git\objects\pack\`.

This is a state snapshot only. It does not change the existing handling principle above and does not authorize the script to delete, move, back up, restore, modify, or otherwise take over any of these files.

If a baseline was recorded, every exit path on which the script's own cleanup logic can run must take a final snapshot, compare it with the baseline, and report both categories:

- **Newly observed:** files present in the final snapshot but absent from the baseline.
- **No longer observed:** files present in the baseline but absent from the final snapshot.

The report must include filenames sufficient for the user to identify the affected files. A local log may include their paths. Public Q&A examples must not expose personal machine paths.

These are observations of the difference between two snapshots, not claims about who created or removed a file, or why it changed. The comparison cannot establish that no file was created and deleted between snapshots, that the contents of files present in both snapshots remained unchanged, or that all concurrent file activity was observed. If the process is forcibly terminated before its cleanup logic can run, the final comparison and report cannot be guaranteed.

### Current implementation status

The current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, does not implement the startup acknowledgement, the prewarm `tmp_*` baseline, or the final comparison and report. The BAT's any-key continuation is not that acknowledgement. Those rules stay locked. They are not a description of what the script already does.

What the current script does, in order:

1. It can resolve the install root and read `facts.json` before any acknowledgement. There is no acknowledgement step.
2. If a bundled Python is found, its directory is prepended to the process `PATH`. If a bundled `git.exe` is found, its `cmd` directory is prepended as well. Those `PATH` assignments run before the log is replaced and before the lock is taken.
3. It then replaces `hermes-weaknet-update.log` with a new run header.
4. Only after that write does a missing bundled Python exit (`ERROR: PM Python not found`). The log has already been overwritten. If a bundled Git was found, its directory is already on `PATH`. The Python directory itself is prepended only when a Python executable was found, so this particular exit does not prepend a Python directory. The locked order is different: exit when bundled Python is missing before any `PATH` change, and obtain acknowledgement before the `PATH` change, the lock, and the log overwrite.
5. The lock file is written after that missing-Python check.

The A1 portion of the embedded prewarm Python no longer lists `tmp_*` under `.git/objects/pack` or calls `os.chmod` and `unlink` on them. That deletion loop is no longer in the script, and the locked principle is followed for this gap. The startup acknowledgement, the prewarm `tmp_*` baseline, and the final comparison and report remain unimplemented.

A Python `sys.exit` from A0, A1, or A4 returns to PowerShell. The script logs `STOP: prewarm not green` and calls `Exit-Script`. Those exits can run the script's own cleanup, so the locked comparison and report would have to include them. Forcing the process to end before `Exit-Script` is a different case.

This Q&A records the confirmed policy and the remaining gap. It does not claim that the acknowledgement or the `tmp_*` baseline and comparison have already been implemented.

## Existing integrity checks: scope, ownership, and evolution

**Decision principle:** retain or replace integrity checks based on their actual purpose, trust basis, maintenance cost, and component ownership. The fact that a check exists today does not make it a permanent requirement; a lack of uniformity does not by itself justify removing it or adding a duplicate wrapper-level check.

### Current implementation and verified behavior

1. **A4 — Electron ZIP**
   - The mirror-cache slot and the official-URL-derived cache slot are judged separately. Presence is not validity. A slot is valid only when the zip is present, a usable local expected-SHA sidecar is present, and a freshly computed SHA-256 of that zip matches the sidecar. The sidecar is `<zip-name>.expected-sha256` beside the zip: 64 lowercase hex digits and one newline. Anything else is unusable metadata, not an expected digest. Temp files and the sidecar are not cache hits.
   - The sidecar remembers the expected digest this tool accepted. That digest comes from `SHASUMS256.txt` in the same `cdn.npmmirror.com` version directory, or from the expected digest already used to validate the source file. It is not proof of official authenticity. The wrapper does not save a hash computed from an unverified file as the expected value.
   - If the zip is present and the sidecar is missing or unusable, the wrapper re-reads `SHASUMS256.txt`, hashes the zip in place, and writes the sidecar only when the hash matches. A missing sidecar alone does not force a new download. A hash mismatch or an unreadable zip uses the existing download path. If the expected digest cannot be obtained, the wrapper does not accept that cache and does not download an unverified zip. When a download would be required, it stops with exit 4.
   - The filename match in `SHASUMS256.txt` is an exact field match. A substring match is not used, because the zip name is a prefix of names such as `electron-v*-win32-x64.zip.blockmap`.
   - On the download path, the wrapper still hashes the zip while writing a temp file beside the mirror slot. A mismatch deletes that temp and exits 4. The mirror zip is atomically replaced, and its sidecar is written only after that replace. If the sidecar cannot be written, the zip is left in place, success is not reported, and the run exits 4.
   - Both slots are reused only when each is valid and the two expected SHA-256 values are the same. When the mirror slot is valid and the official slot is missing, not valid, or valid against a different expected SHA-256, the official slot is rebuilt from the mirror zip. The wrapper does not download that mirror zip again. The official write uses a unique temp in the official slot's directory. The bytes are written on a writable handle, that handle is flushed, the temp is hashed, and the formal file is replaced only when the hash matches. The previous formal file is not deleted first. There is no fallback copy onto the formal path. If the replace fails, including because the target is in use, the temp is removed, the previous formal file stays, and the run exits 4. The official sidecar is written only after the replace. A failed sidecar write leaves the zip in place and does not report success.
   - When the mirror slot is not valid, it is prepared by that download path. The wrapper does not copy the official slot back onto the mirror slot. If the official slot is already valid against the same expected SHA-256, it is not overwritten.
   - The expected hash and the ZIP still come from the same mirror when the digest is taken from that mirror's `SHASUMS256.txt`. This can catch truncation, accidental damage, and an incomplete copy. It is not an independent proof of official origin or authenticity. A mirror can replace the checksum file and the zip together.

2. **A2 — Hermes PM tools**
   - The wrapper does not calculate SHA-256 itself. It delegates downloads to Hermes PM's `store.fetch_many`.
   - In the inspected Hermes revision `bc66a6e`, `pm/store.py` and `pm/downloader.py` show that downloaded files are checked against the SHA-256 values pinned in the target commit's `pm/lock.json`.
   - The wrapper skips this fetch path when the `fetch-<sha256>` directory already exists or the installed version is already the target version. The wrapper does not re-hash cached files on those skip paths.
   - The lock-file value is a separately recorded expected value relative to the downloaded package file, but the target commit containing that lock file may itself have been fetched through a mirror. This does not independently establish the authenticity of the target commit or its source.

3. **A0 / A1 — Git objects**
   - These paths rely on Git object IDs and checks such as `have(sha)` and `missing_blobs=0` to assess object availability and completeness.
   - They do not constitute a wrapper-computed SHA-256 checksum of the downloaded pack files.

4. **A3 — uv**
   - The wrapper first runs `uv sync` with `--frozen --offline`. If that succeeds, the offline check is considered passed and no network download is attempted in this path.
   - If the first offline run fails, the wrapper retries the same sync command without `--offline`. The environment sets `UV_INDEX_URL` to the Tsinghua Tuna PyPI mirror, so this retry may download packages from that mirror. If this online retry fails, the script exits 3 immediately; only if it succeeds does the wrapper run the command again with `--offline` and use that final exit code to decide whether the prewarm passed.
   - The wrapper does not itself calculate SHA-256 for these uv artifacts. Whether uv verifies downloaded artifacts against hashes in `uv.lock`, and how that verification applies to cache hits, has not been verified for this project. Do not describe A3 as a confirmed wrapper-level SHA-256 file-checking path, and do not infer from this note that uv performs no such checks.

5. **Apply — downloads during the native update**
   - Files that may be downloaded during Apply under injected settings such as `npm_config_registry` and `electron_builder_binaries_mirror` are not covered by the wrapper's current SHA-256 check.

### Electron artifact cache copying

**Current implementation status:** Copying the zip into the official-URL-derived cache slot still happens in the current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`. Whether to keep that copy is still an open decision. This change hardens the copy that was already there. It does not remove the copy, and it does not decide that the copy is required.

During A4 prewarm—including the default invocation with no mode parameter, an explicit `-PrewarmOnly`, or the prewarm phase of `-Apply`—the wrapper does not skip because both zip files exist. Each slot is checked on its own. Both are reused only when each is valid and the stored expected SHA-256 values are the same; each zip is still hashed. If the mirror slot is valid and the official slot's expected digest differs, the official slot is rebuilt from the mirror zip. That reuse does not need the network when the sidecars are usable and the expected digests match.

If the mirror slot is valid and the official slot is missing, not valid, or valid against a different expected SHA-256, the wrapper rebuilds the official slot from the mirror zip through a same-directory temp file, a SHA-256 check of that temp, and an atomic replace. If the mirror slot is missing or not valid, the wrapper downloads `SHASUMS256.txt` and the zip from the same npmmirror directory and writes the mirror slot with the download path above. It does not fill the mirror slot from the official slot. When the official slot is already valid against that same expected SHA-256, that download does not overwrite it. Otherwise the official slot is written by the temp, hash, and atomic replace path.

A zip that is already on disk but has no usable sidecar is hashed in place against the digest from `SHASUMS256.txt`. A match is accepted and the sidecar is written. A hash mismatch or an unreadable file follows the download path. If the expected digest cannot be obtained, the wrapper does not accept that cache and does not download an unverified zip. When a download would be required, it stops with exit 4. A pre-upgrade cache without a sidecar is not discarded for that reason alone.

**Open decision:** Whether this copying behavior should be retained or changed remains undecided. The open item concerns how to handle an existing behavior, not whether to introduce a future feature. The reliability hardening does not close that decision, and it does not decide that the copy is required.

**Remaining risk:** The artifact in the official-URL-derived cache location has been checked against an expected hash obtained through the same mirror path, or against a local sidecar that remembers such a digest. A later update that uses the official URL without the mirror configuration may reuse this cached artifact without independently establishing its official origin. This risk must stay in the feedback to upstream. Local SHA-256 metadata is not official-authenticity proof.

This record does not change the component-by-component evaluation of verification mechanisms established in the integrity-check policy, or the authorization boundary established by the weak-network availability trade-off.

### Responsibility and future changes

- Do not describe all of the above mechanisms as SHA-256 checks performed by the wrapper. State which component performs each check and what it actually covers.
- Do not claim that every download, cache hit, or Apply-stage artifact is SHA-256 verified.
- Prefer the integrity mechanisms owned by the component responsible for the relevant download or object store. Do not duplicate them in the wrapper merely to make the implementation look uniform.
- An existing check is not automatically permanent: assess whether it remains useful and proportionate to its trust basis, operational cost, and maintenance burden. Equally, do not remove an existing check merely because it is not a uniform wrapper-level mechanism.
- When an applicable, stable, and better-founded upstream verification mechanism becomes available, evaluate whether to switch the relevant component to that mechanism. This is a component-by-component decision, not an automatic migration requirement; do not require every component to adopt one universal mechanism.
- The wrapper does not maintain cross-version SHA fingerprints, track content changes between releases, or independently certify upstream authenticity or software supply-chain integrity.

**Security boundary:** a hash match establishes consistency with the expected value that was used. What that match means depends on the origin and trustworthiness of the expected value. A matching hash alone is not proof that an artifact is an authentic official release.

## Private interface dependency checks

The check in this section is locked. The current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, does not implement it.

The wrapper depends on private Hermes interfaces. Before executing any steps that rely on these interfaces, it must check that every module and imported name actually required by the wrapper can be imported.

If a required module or name is unavailable, the wrapper must stop with a clear error explaining that it depends on non-public interfaces.

This is an existence check only. It does not inspect function signatures, parameter counts, internal object shapes, or runtime behavior. It does not use Hermes version numbers as a check or define a tested version range.

Documentation may record the Hermes version actually exercised during testing. This is a record of the test performed, not part of the interface check and not a definition of a tested version range.

If a required name still exists but its signature or behavior has changed, the check may still pass. Such incompatibilities may only become apparent when the relevant code is actually called. This limitation is accepted by this policy.

**Current implementation status:** There is no separate preflight. Inside the prewarm Python, `hermes_cli.gitlock` is imported after A0 and after the A1 blob-fetch loop: after the tip probe, and after any commit-list calls or git fetches those stages made. The `pm.store`, `pm.paths`, `pm.lock`, `pm._uv`, `pm.packages`, `pm.environments`, and `pm.workspace` imports come later. A missing module or name can surface as an import exception after that network work. The precheck remains unimplemented.

## Exit codes worth acting on

| Code | Meaning | What to do |
|---|---|---|
| 0 | Prewarm-only completed, or `-Apply` and `hermes update` returned 0 | A prewarm-only 0, including a no-switch run and `-PrewarmOnly`, is not an update. An Apply 0 only means the native command reported success. |
| 1 | CLI not found, managed Python not found, `-InstallRoot` is not a directory that contains the CLI, both `-PrewarmOnly` and `-Apply` were passed, the desktop did not exit after a close request, or blobs were still missing after the fetch | Stop. Do not copy the script into the install root. |
| 2 | A segment or blob batch exhausted its retries | Stop. Desktop was not stopped. |
| 3 | Python dependency prewarm failed | Read the `[A3]` line. A removed extra is skipped; any other uv error is a real stop. |
| 4 | Electron cache preparation failed | Stop. The expected SHA-256 was missing or did not match, a cache zip could not be replaced, or local expected-SHA metadata could not be written. A failed replace leaves any previous formal cache file in place. If metadata cannot be written after the verified zip is in place, that zip is left in place and the run does not report success. |
| 5 | Live tip moved after a valid pin | Run the same command once. If it is 5 again, stop. |
| 6 | Local history was not found on the target branch within 30 pages (3000 commits) | Stop. Do not fetch the tip in one shot. |
| 7 | Could not pin, or the commit list did not start at the pin | Stop. Do not fall back to one big fetch. |
| 9 | Another instance holds the lock | Stop. Do not delete the lock of a running copy. |

Anything else non-zero, including a Python traceback reported as exit 1, is a stop. That crash is not the CLI-not-found case. Do not edit the script so the run turns green, and do not start `-Apply`.

## Update target branch and channel boundary

**Decision principle:** the wrapper itself defaults to `main` for both prewarm and Apply. It does not inspect or infer the update channel currently configured by the local installation.

1. **Default target:** `$Branch` defaults to `main`. When the parameter is omitted, prewarm and Apply use the same `main` value. This default is selected by the wrapper itself; it is not derived from the installation's current update-channel configuration.

2. **No discovery or preservation of the current channel:** the wrapper does not query, infer, or preserve the update channel currently used by the installed Hermes instance. It does not change its target automatically because the installation may currently use another channel.

3. **Explicit alternative target:** users who want to target `stable` or another branch must explicitly pass `-Branch` when invoking the script. During prewarm, that name is used to look up a branch in the official `NousResearch/hermes-agent` repository. For Apply, the wrapper passes the same name to `hermes update --branch` and does not rewrite the installed repository's remote configuration. This does not mean Apply is guaranteed to fetch from the official repository: its effective remote behavior depends on the installed Hermes configuration. Explicitly supplying another branch does not constitute a compatibility guarantee for every branch.

4. **Parameter boundary:** the same `$Branch` string is used to query the Git ref during prewarm and is passed to the Hermes native update command. This documents the parameter flow only; it does not establish that every Hermes update channel is always equivalent to tracking a Git branch with the same name.

5. **Public information boundary:** public README, Q&A, and Issue examples may describe the wrapper's default `main` target and the explicit `-Branch` option. They should not disclose which update channel a particular test machine or personal installation actually uses.


### Relationship between the prewarm pin and the Apply target

The prewarm pin and the final Apply target serve different purposes.

During A0, the wrapper pins the target branch tip to a specific commit SHA. A successful segment fetch may move `refs/prewarm/checkpoint` to that segment SHA. That checkpoint is not the origin ref, and this fetch does not update `HEAD`. After the tip recheck succeeds, A1 prepares objects for that pinned SHA. The local `origin/<branch>` ref is updated to that SHA only after A1's final check reports `missing_blobs=0`. If A0 exits 2, A1 fails, or the tip recheck exits 5, that origin update is not reached. The checkpoint may remain at the last successful segment SHA. If `update-ref` fails, prewarm stops with a non-zero exit and does not continue into later stages or report success. The segment-fetch rule is recorded under A0 segment fetch reachability.

Apply does not receive or use that pinned SHA as its update target. The wrapper invokes the native updater with the same branch name:

`hermes update --yes --branch $Branch --keep-stash`

The final commit selected for Apply is determined by the native Hermes updater when it resolves that branch during Apply. The branch tip may have advanced since prewarm completed, so the selected Apply commit may differ from the prewarm pin and may require objects that were not prewarmed.

The prewarm SHA therefore identifies the target for object preparation; it does not constrain the final commit selected by Apply. The wrapper does not provide a `-PinnedSHA` option or otherwise pin Apply to the prewarm SHA.

Using the same branch name for prewarm and Apply ensures consistency of the branch selector, not identity of the selected commit.

The script does not warn when the tip `hermes update` resolves differs from the prewarm SHA. There is no `-PinnedSHA` parameter.

Prewarm pin and commit-list resolution are separate from the Apply mirror loop. `git ls-remote` and `git fetch` use only the two git mirrors. On Windows, the 25s `ls-remote` timeout ends that command's process tree. If that process tree is still alive, prewarm stops instead of treating the attempt as this timeout. That timeout is not a bound on the rest of prewarm. When `ls-remote` does not return a SHA, the pin and the recheck call `api_json`. The commit list uses `api_json` too. `api_json` walks its mirrored API bases and then `https://api.github.com/`, and it stops at the first response it can parse. That call reads commit metadata. It does not download git objects, and it is not a third Apply attempt. If every Apply mirror fails, Apply stops and does not fall through to the upstream host.

## Weak-network availability and source-authenticity trade-off

**Confirmed design choice:** “We trade integrity for availability in weak-network conditions.” Here, **integrity** means confidence that retrieved content comes from its claimed source and has not been substituted; it does not mean whether a download completed or whether required Git objects are present locally. This was a deliberate design choice made when the wrapper was designed, not a concession introduced in response to external review.

**Availability** here means keeping the update path usable under weak network conditions. For artifact and object transfers that use mirrors, the wrapper retrieves bytes through those mirrors rather than relying on direct connections to upstream services for those transfers.

The trade-off is that the wrapper does not independently establish the official origin or authenticity of bytes obtained through third-party mirrors. If a mirror is compromised, an artifact and its expected hash may be replaced together when both are obtained through the same mirror path; a local hash check may therefore still pass.

This design choice does not, by itself, establish permanent acceptance of any particular component's same-source verification mechanism. Nor does it authorize copying an artifact into an official cache location merely because a hash matched.

It also does not require an update to proceed when a mirror fails, or authorize fallback to upstream sources during Apply. Failure and fallback behavior remain governed by their respective operational rules.

The component-specific mirror paths and verification mechanisms are documented separately. This principle explains the design trade-off; it does not replace or redefine those mechanisms.

## Update ownership and failure boundary

**Responsibility principle:** The wrapper is responsible for weak-network content retrieval and prewarming. It does not provide installation backup or recovery, and it does not take responsibility for repairing failures in Hermes' own update process.

The wrapper is a mirror path around Hermes's own `hermes update`, not a replacement updater. It does not provide its own transactional rollback or recovery guarantees for an interrupted native update.

This boundary does not mean that the wrapper is read-only or that it never writes to installation-related storage. Prewarm may write Git objects to the shared object database, point `refs/prewarm/checkpoint` at a segment SHA only when that segment fetch succeeds, update the local `origin/<branch>` ref to the pinned tip only after A1 verifies `missing_blobs=0`, write to the Hermes PM store, and copy an Electron artifact into the official-URL-derived cache location after a temp-file SHA-256 check and an atomic replace. If A0 exits with code 2, A1 fails, or the tip recheck exits 5, the origin ref update is not reached. A checkpoint left by an earlier successful segment fetch may remain. If the origin ref update fails, later prewarm stages do not run and prewarm success is not reported. These operations are distinct from checking out or replacing the Hermes working-tree code, or installing and synchronizing dependencies in the installation's virtual environment; those remain part of the native `hermes update` process.

The fact that prewarm may copy an Electron artifact into the official-URL-derived cache location does not resolve the open decision recorded in PR #5 about whether that copying behavior should be retained or changed. Checking the temp file and replacing atomically does not resolve that decision either.

This clarification does not change the separately documented `tmp_*` handling policy.

**Upstream update failure boundary:** Once Apply has started `hermes update`, a failure may leave the code updated while dependency installation remains incomplete. The wrapper does not roll back or restore the installation in this situation. Recovery from failures in Hermes' own update process remains outside the wrapper's scope.

### Wrapper-owned Apply failure handling

The wrapper is responsible for cleaning up temporary process-environment variables that it injected for the current Apply operation. This cleanup is distinct from repairing or restoring the Hermes installation. The cleanup set does not include `PATH`; its handling remains governed by the separate PATH policy.

When `hermes update` returns a non-zero exit code, the wrapper must:

1. Clear the temporary environment variables it injected for Apply.
2. Restart the Gateway after that cleanup, so a transitional Gateway process that may have inherited mirror-rewrite settings is replaced with one started from the cleaned environment.
3. Return the original `hermes update` exit code, regardless of the Gateway restart result.

The Gateway restart is environment cleanup, not installation recovery, repair, or a health check. If the update has left the installation partially updated—for example, with code changed but dependency installation incomplete—the Gateway may fail to start or may start with incomplete functionality. That possibility does not change the Apply failure result and does not make the wrapper responsible for repairing the installation.

The failure path must not run `hermes --version`, relaunch the desktop application, or emit `=== apply finished ===`. A version string or command output is not evidence that the code and dependencies are consistent.

**Completion wording:** `hermes update` returning exit code 0 means only that the native Hermes update command reported success; it is not an independent verification by the wrapper that the installation is healthy or internally consistent. The wrapper may retain version output as logging on the success path, but must not describe that output as verification or use it as an independent verification gate. The marker `=== apply finished ===` is reserved for an Apply flow that reaches its success-path completion after the native update command reports success. It does not mean that the wrapper has independently verified installation health or consistency.

**Current implementation status:** In the current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, a non-zero `hermes update` exit stops the run timer, logs that the mirror attempts failed and that the run is not falling through to the upstream host, clears the injected environment variables, restarts the Gateway, and returns that original exit code through `Exit-Script` without `-Completed`. The status is `Stopped.` This path does not run `hermes --version`, relaunch the desktop, or emit `=== apply finished ===`. The Gateway restart result does not change the exit code.

When that exit code is 0, the same variable cleanup and Gateway restart run first. Only then does the script run `hermes --version` and log the output, relaunch the desktop if `Hermes.exe` exists, emit `=== apply finished ===`, and call `Exit-Script -Completed`, which uses the `Completed.` status. The version line is still a log. It is not a verification gate.

Blob `ba37bbf5e968` did run `--version`, the desktop relaunch, and `=== apply finished ===` after both mirror attempts failed. That description is historical. There is no third Apply attempt against the upstream host. The prewarm `api_json` fallback to `https://api.github.com/` is not that attempt.


## A0 segment fetch reachability

A0 `fetch_sha` asks a mirror for one segment SHA at a time. Git's fetch negotiation advertises objects that local refs can reach. An object that is only in the object database, with no ref pointing at it, is not in that have list. A later segment fetch then does not declare the previous segment's objects, and the server sends those objects again.

**Confirmed rule:** each segment fetch stores that SHA by fetching directly into `refs/prewarm/checkpoint`. The fetch uses the raw mirror URL. It does not fetch through the named `origin` remote, and so does not pick up that remote's partial-clone filter. The fetch does not update `HEAD`.

The segment fetch keeps the existing per-command `gc.auto=0` and `maintenance.auto=false` settings, `--no-tags`, and `--no-write-fetch-head`:

`git fetch <mirror-url> +<sha>:refs/prewarm/checkpoint --no-tags --no-write-fetch-head`

The `+` is a force update of the checkpoint ref, so a leftover checkpoint cannot cause a non-fast-forward rejection.

The checkpoint ref moves only when that fetch succeeds. If the fetch fails, the ref stays at the last successful SHA. If no segment fetch has succeeded, the ref is left as it was, including absent. On tip-recheck drift (exit 5), prewarm still does not update `refs/remotes/origin/<branch>`. The checkpoint may stay at the last successful SHA. This step does not add a separate cleanup of that ref.

`refs/remotes/origin/<branch>` is updated only after A1's final check reports `missing_blobs=0`. Exit 2, a failed A1 check, and exit 5 do not perform that origin update.

A later segment should receive objects that are not already reachable from the checkpoint ref and from other local refs. That is the intended negotiation effect. It is not a measured pack size, transfer volume, or elapsed time. Promisor marks are not an established cause of the repeated objects. The established mechanism is reachability: unreferenced objects do not enter the have list.

A segment skipped because the object is already local does not, by that skip, move the checkpoint ref.

## Operational behavior and known limits

### Blob batch accounting and final verification

During A1, a blob batch is removed from the pending list only when the corresponding Git fetch command returns exit code 0. A non-zero result leaves the batch pending for the retry logic.

A zero exit code is the result of that fetch command; it is not a separate, per-object proof that every requested blob is present and usable. After all batches have been processed, the wrapper performs one final missing-blob check. If blobs are still missing, the prewarm fails.

The final check is authoritative for the wrapper's A1 completeness decision. The wrapper does not repeat a full missing-blob check after every successful batch.

### Hermes desktop process detection

Before Apply, the wrapper uses `Get-Process Hermes` to identify running Hermes desktop processes. This matches by process name, not by comparing each process executable path with the executable under the selected installation root.

Consequently, the check does not establish that a matching process belongs to the installation being updated. A same-named Hermes process from another installation may also be detected and receive the close-window request. The wrapper must not describe this check as identifying only the current installation's desktop process.

**Current implementation status:** In the current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, after prewarm succeeds and only when `-Apply` is set, the wrapper sends `CloseMainWindow()` to each process from the initial `Get-Process Hermes` snapshot. A sent close request is not a successful close. After those requests, one shared 10-second cap starts. It is not 10 seconds per process. The wrapper then polls with a fresh `Get-Process Hermes`, about every 1 second, and the first poll does not sleep. If no `Hermes` process remains, the script continues to the official update without waiting out the rest of the cap. If any `Hermes` process remains when the cap is reached, the script stops with `Exit-Script 1` and status `Stopped.` before `Set-Location` and before `hermes update`. That stop means the official update was not started, and this path has not checked out the worktree. The 10-second cap is not a claim that the desktop always exits in that time. It does not solve a process that stays running with no window to close, including one left alive from the tray. A same-named process that appears during the poll did not receive a close request, and if it is still present it still blocks the official update. Matching remains by process name, so a same-named process from another installation may also be detected and receive the close-window request.

### Instance lock: known limitation

The wrapper's lock file is a best-effort coordination mechanism for ordinary sequential invocations, not a guaranteed race-free mutual-exclusion primitive. The current implementation checks for an existing lock and its recorded PID, then writes the current PID to the lock file in separate operations. The check and creation are not atomic, so two nearly simultaneous invocations may both pass the check before either writes its lock.

The script expects the first line of the lock file to contain a PID consisting only of digits. If the first line is not purely numeric, the current implementation treats the lock as stale and deletes it. This is distinct from PID reuse: a reused PID can make a stale lock appear active, whereas a non-numeric first line is treated as expired without checking whether a process is associated with it.

The PID check establishes only whether a process with that PID currently exists; it does not verify that the process is the wrapper instance that created the lock. A stale lock may remain after abnormal termination, and PID reuse can make a stale lock appear active.

The lock coordinates wrapper instances only. It does not lock out Hermes, the Gateway, unrelated Git processes, or manual operations against the shared repository and object database. Do not describe it as providing general concurrent-access safety.

### Log and diagnostic output handling

The wrapper does not redact output before writing it to its local log. The public script currently has no `-Doctor` option and does not invoke Doctor. If Doctor output is ever written through the wrapper, it is likewise not redacted. This describes output handling only and is not a privacy guarantee.

### Log lifecycle

When a run reaches log initialization, the wrapper replaces the previous log with a new run header. Messages written afterward are appended to that run's log. Logs are therefore whole-file overwritten between initialized runs, not accumulated by appending one run after another.

## Run status and console language

The wrapper provides a simple run-status display so the user can see that a run has started and how much wall-clock time has passed. This is time feedback, not a progress or health-monitoring system. It does not change the existing success, failure, or cleanup rules.

### Display

When planned prewarm work begins, the wrapper prints:

`In progress...`

During the run, it prints elapsed wall-clock time in the form:

`Elapsed: 00:02:35`

The example `00:02:35` is a format illustration only. The value is hours, minutes, and seconds since the timer started. The timer still wakes about every 15 seconds. It appends `Elapsed` as a new line only when the wrapper's existing log channel has been silent for 30 seconds. While that silence continues, it keeps appending `Elapsed` on those 15-second checks. When the log channel writes again, the silence interval restarts, and `Elapsed` is not printed until silence again reaches 30 seconds. The wrapper must not overwrite the same console line, and must not rewrite, suppress, or invent progress for native Git or Hermes output. The same elapsed lines are appended to the existing run log. The wrapper does not create a separate progress log.

This observes the wrapper's existing log channel, not whether the whole process is inactive. `Add-LogRaw` is the hook. `Log` and `Write-RunStatus` already call it. Output that is already piped into `Log` also restarts that interval: the prewarm Python, `hermes update`, the gateway restart, and `hermes --version`. Native output that never enters this log path is not observed. That boundary is kept on purpose. When the wrapper's existing log channel has been silent for the threshold, the wrapper appends a wait-time hint. The hint does not say that the whole program is inactive.

`Elapsed` reports only that time has passed. It does not represent network activity, work completed, or remaining work. A steadily increasing elapsed time is not evidence that a network request is making progress. The wrapper does not display a percentage, an estimated time of arrival, a stage percentage, remaining time, or object-level progress.

### Completion and stop wording

If the wrapper normally completes the planned flow for this run, it prints:

`Completed.`

If the flow fails, is aborted, or does not complete, and the wrapper reaches its stop-and-exit path, it prints:

`Stopped.`

`Completed` must use the same success-path determination already documented for this wrapper. It must not be printed merely because cleanup or other trailing code has finished running. It must not be interpreted as an independent verification that the installation is healthy or internally consistent. This is the same boundary already recorded under completion wording for `=== apply finished ===` and for `hermes update` exit code 0.

`Stopped` covers a failed, aborted, or incomplete flow, including the Apply failure path, but only when the wrapper reaches its stop-and-exit path. If the process is forcibly terminated before that path can run, for example by Ctrl+C or by killing the process, this line cannot be guaranteed. The failure path must not print `Completed`, and must not print `=== apply finished ===`.

The `Completed` / `Stopped` status lines are printed on every invocation path that reaches the corresponding completion or stop-and-exit path, including a direct `-Apply` call. They are not limited to the batch launcher.

If that path already has a pause-and-exit prompt, the wrapper adds `Press any key to exit...` to the same status line, so the prompt reads:

`Completed. Press any key to exit...`

or

`Stopped. Press any key to exit...`

The wrapper must not add a key-press wait solely because it now prints a status line. A key wait is used only where the invocation path already has a pause-and-exit prompt. On paths that exit immediately, including a direct `-Apply` call, only the status line is printed, and the process then exits.

### Timer

**Locked rule, not implemented:** the timer starts after the startup acknowledgement, and time spent waiting for that acknowledgement is not included. The current script, blob `ad08c3e09dd07cc29f5cb61034bea44703c7c19c`, has no acknowledgement, so the timer does not start after one.

**What the script does today:** `Start-RunTimer` runs when planned prewarm work begins. That is after install resolution, the `PATH` edits, the log replacement, and the lock, and immediately before the prewarm Python file is written and run. It prints `In progress...`. The timer wakes about every 15 seconds and appends `Elapsed:` as hours, minutes, and seconds, on the console and in the run log, only when the wrapper's existing log channel has been silent for 30 seconds. While that silence continues, those checks keep appending `Elapsed`. When the log channel writes again, the silence interval restarts, and `Elapsed` is not printed until silence again reaches 30 seconds. The check is that log channel (`Add-LogRaw`), including output already piped into `Log`. It is not a claim that the whole process is inactive, and native output that never enters the channel is not observed. Time spent resolving the install is outside that interval. If the timer cannot start, the script prints `Elapsed timer could not start. The run will continue.` and continues. An exit before `Start-RunTimer` does not print `In progress...`.

On the Apply failure path, `Stop-RunTimer` runs before the injected variables are cleared and before the Gateway is restarted. Signaling the timer does not wait out the 15 second interval and does not block that cleanup. `Exit-Script` also stops and closes the timer on paths that reach it. Killing the process before that path can still skip `Stopped.`

### Console language and encoding

Runtime interactive prompts, and log lines and error messages written by the wrapper, use English. The wrapper must not add an encoding-compatibility layer in order to support Chinese console or log text.

`README` and the Q&A documents remain available in English and Simplified Chinese. They are documentation and are not subject to this console-language rule.

Before an encoding problem is treated as resolved, the script file encoding, the PowerShell console encoding, and the way output is written must be inspected. Replacing Chinese text with English is not, by itself, sufficient to conclude that other output problems are resolved.

The inspection must also include prompts that follow the system language, especially `pause` in the batch launcher. If garbled text comes from a localized system prompt, the wrapper should use an English prompt and a key wait that does not print the system-localized message. That change is not an encoding-compatibility layer.

Native output from Git, Hermes, and Python continues to be passed through unchanged. The wrapper does not re-encode or translate that output.
