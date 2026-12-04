# hermes-weaknet-update

**Language:** [English](README.md) | [简体中文](README.zh-CN.md)

Windows wrapper that prepares a Hermes Agent git install before `hermes update`, for an unreliable network. It is not an official updater, not a zero-risk updater, and not a fully offline switch.

The wrapper supplements mirror-fetch for a Managed source checkout, then optionally runs official `hermes update`. It is not a universal updater for every Windows or macOS install method.

It is a mirror path around Hermes's own update, not a replacement updater. It does not provide its own transactional rollback or recovery guarantees for an interrupted native update.

The wrapper calls the Hermes install already on the machine. It does not vendor Hermes, Git, Python, Electron, or mirror binaries. Mirrors only move bytes. A matching hash is not proof of origin. For artifact and object transfers that use mirrors, the wrapper retrieves bytes through those mirrors rather than relying on a direct upstream connection for those transfers. If a mirror is compromised, an artifact and its expected hash may be replaced together when both are obtained through the same mirror path; a local hash check may still pass. This was a design-time choice. It does not, by itself, permanently accept any component's same-source verification, authorize copying an artifact into an official cache location merely because a hash matched, require an update to proceed when a mirror fails, or authorize fallback to upstream during `-Apply`.

## What it does

Before any service is stopped it always, regardless of how many commits behind:

1. Pins a target SHA. If the live tip moves before the pin is finished, it stops.
2. Fetches missing commits in small retryable segments, directly into `refs/prewarm/checkpoint`. A short gap uses the same path as a long one.
3. Inventories the pinned SHA with `git --no-lazy-fetch ls-tree -r` and fetches missing blobs until `missing_blobs=0`.
4. Checks the target lockfiles against the local uv / Electron caches, and fills what is missing. An Electron zip that is present is reused only when it matches an expected SHA-256; otherwise that cache slot is prepared again.

Prewarm writes to the object store and caches. Each A0 segment fetch uses the raw mirror URL, in the form `git fetch <mirror-url> +<sha>:refs/prewarm/checkpoint --no-tags --no-write-fetch-head`, and keeps the existing per-command `gc.auto=0` and `maintenance.auto=false` settings. It does not use the named `origin` remote, and it does not update `HEAD`. The `+` is a force update of the checkpoint ref, so a leftover checkpoint cannot cause a non-fast-forward rejection. The checkpoint ref moves only when that fetch succeeds. A failed fetch leaves it at the last successful SHA. A later segment should receive objects that are not already reachable from that checkpoint ref and from other local refs. That is the intended effect of making the fetched SHA ref-reachable; it is not a measured pack size, transfer volume, or elapsed time. After the A0 tip recheck matches, A1 inventories and fills blobs for that pinned SHA. The local `origin/<branch>` ref is updated to the pinned SHA only after A1's final check reports `missing_blobs=0`. If A0 exits 2, A1 fails, or the tip recheck exits 5, that origin update is not reached. The checkpoint may remain at the last successful segment SHA. If `update-ref` fails, prewarm prints an error, exits non-zero, does not run A2, A3, or A4, and does not report prewarm success. The origin ref is not left pointing at an unprepared tip: A0 exit 2 and an A1 failure never reach a successful origin update, and a failed `update-ref` does not proceed. Prewarm does not check out the worktree and it does not stop Hermes. A failed prewarm leaves the desktop running.

Prewarm does not run official `hermes update`. With neither `-PrewarmOnly` nor `-Apply`, `hermes_update.ps1` still runs prewarm and then stops: no desktop close, and no official `hermes update`. On that path the log contains `=== prewarm only. No checkout, no Hermes stop, no hermes update. ===`. On that path, exit 0 and `Completed.` mean the prewarm finished. They do not mean official `hermes update` ran. `-PrewarmOnly` is that same stop after prewarm. The log header records `PrewarmOnly=False Apply=False` when neither switch was passed, and `PrewarmOnly=True Apply=False` when `-PrewarmOnly` was passed. `hermes_update.bat` always passes `-PrewarmOnly`, so a run of that file is prewarm only. Official `hermes update` runs only on `-Apply`. `-Apply` still runs prewarm first. The desktop close and official `hermes update` run only after that prewarm succeeds. A failed prewarm leaves the desktop running and does not start official `hermes update`. `-PrewarmOnly` and `-Apply` together are refused before prewarm. `-Apply` can still use the network. Do not treat a successful prewarm as a finished update. An earlier script revision published in this repository completed an `-Apply` run once on one Windows machine. That run used blob `ba37bbf5e968`, not the current blob `ecf566dc54c275edc0c8f2395711666c7617a57b`; see the observed scope below.

`$Branch` defaults to `main`. When the parameter is omitted, prewarm and `-Apply` use that same default. The wrapper chooses this default itself; it does not inspect, infer, or preserve the update channel configured by the local installation. To target `stable` or another branch, pass `-Branch` explicitly. During prewarm, that name is looked up as a branch in the official `NousResearch/hermes-agent` repository. For `-Apply`, the wrapper passes the same name to `hermes update --branch` and does not rewrite the installed repository's remote configuration. Explicitly supplying another branch is not a compatibility guarantee for every branch.

`-Apply` invokes `hermes update --yes --branch $Branch --keep-stash`. That follows the branch tip. The SHA pinned during prewarm identifies the object-preparation target; it does not constrain the commit selected by `-Apply`. The wrapper does not provide a `-PinnedSHA` option, and it does not otherwise pin `-Apply` to the prewarm SHA. If the tip moves between prewarm and `-Apply`, the update can land on a different commit and may need objects that were not prewarmed. Using the same branch name for both steps ensures consistency of the branch selector, not identity of the selected commit. This parameter flow does not establish that every Hermes update channel is a Git branch of the same name.

While `-Apply` runs, this process rewrites only URLs that start with `https://github.com/NousResearch/hermes-agent`. Other repository URLs are not rewritten. The rewrite is not written to git config. If the installed remote is not that official URL, the rewrite does not apply to it. `-Apply` is therefore not guaranteed to fetch from the official repository; the effective remote depends on the installed Hermes configuration. If every configured mirror fails, `-Apply` stops. It does not fall through to the upstream host, and it does not use the prewarm API fallback below as another update attempt.

Prewarm pin and commit-list resolution can still reach the official API. `git ls-remote` and `git fetch` use only the two git mirrors. On Windows, the 25s `ls-remote` timeout ends that command's process tree. If that process tree is still alive, prewarm stops instead of treating the attempt as this timeout. That timeout is not a bound on the rest of prewarm. When `ls-remote` does not return a SHA, the pin and the later recheck call `api_json`. The commit list uses `api_json` as well. `api_json` walks its mirrored API bases and then `https://api.github.com/`, and it stops at the first response it can parse. That call reads commit metadata. It does not download git objects. If the commit list is unavailable, prewarm stops and does not fall back to a single fetch. The prewarm SHA still does not constrain `-Apply`, and the script does not warn if the branch tip moves between the two steps.

After `hermes update` returns, the wrapper removes the temporary mirror variables from its own process and restarts the default gateway. That restart is environment cleanup, so a transitional gateway that may have inherited the rewrite is replaced with one started from the cleaned environment. It is not installation recovery, repair, or a health check.

When `hermes update` returns a non-zero exit code, the wrapper must still clear those injected variables, restart the gateway after that cleanup, and return the original `hermes update` exit code, regardless of the gateway restart result. If the install is left partially updated — for example, with code changed but dependency installation incomplete — the gateway may fail to start or may start with incomplete functionality. That does not change the Apply failure result. The wrapper does not roll back or restore the installation, and it does not provide installation backup or recovery. If you want a backup of your Hermes installation, arrange it yourself outside this wrapper, according to your own situation.

The failure path must not run `hermes --version`, relaunch the desktop, or emit `=== apply finished ===`. A version string or command output is not evidence that code and dependencies are consistent. `hermes update` returning 0 means only that the native update command reported success; it is not an independent verification by the wrapper that the installation is healthy or internally consistent. The wrapper may log version output on the success path, but must not describe that output as verification or use it as a verification gate. The marker `=== apply finished ===` is reserved for an Apply flow that reaches success-path completion after the native command reports success.

In the current `hermes_update.ps1`, blob `ecf566dc54c275edc0c8f2395711666c7617a57b`, a non-zero `hermes update` exit stops the run timer, clears the injected environment variables, restarts the Gateway, and returns that original exit code. `hermes --version`, desktop relaunch, `=== apply finished ===`, and `Completed.` run only when that exit code is 0, after the same variable cleanup and Gateway restart. That Apply failure path is unchanged from blob `a6a79ec1c363` (main `cf84dbc`). Blob `ba37bbf5e968`, the script exercised on 29 November 2026, ran those success steps after both mirror attempts failed. That failure-path behavior is not the current script.

During A4 prewarm, the wrapper judges the mirror-derived Electron cache and the official-URL-derived cache separately. A zip that is only present is not reused. A slot is reused only when the zip is present, a usable local expected-SHA sidecar is present, and a fresh SHA-256 of that zip matches the sidecar. Both slots are reused only when each is valid and the two expected SHA-256 values are the same. The sidecar records the expected digest this tool previously accepted. It is not official-authenticity proof. If the sidecar is missing or unusable, the wrapper reads `SHASUMS256.txt` from the same npmmirror version directory, hashes the existing zip in place, and writes the sidecar only when that hash matches. A missing sidecar alone does not force a new zip download. A hash mismatch or an unreadable zip uses the download path. If the expected digest cannot be obtained, the wrapper does not accept that cache and does not download an unverified zip. When a download would be required, it stops with exit 4.

If the mirror slot is valid and the official slot is missing, not valid, or valid against a different expected SHA-256, the wrapper rebuilds the official slot from the mirror zip. The bytes are written to a unique temp file in that slot's directory, that writable handle is flushed, the temp is hashed, and the formal file is replaced only when the hash matches. The mirror zip is not downloaded again for that rebuild. If the mirror slot is not valid, the wrapper downloads the zip and the checksum list from that npmmirror directory, hashes the zip while downloading into a temp beside the mirror slot, and atomically replaces the mirror file. It does not copy the official slot back onto the mirror slot. An official slot that is already valid against that same expected SHA-256 is left in place.

The copy into the official-URL-derived cache still happens when that slot is missing, not valid, or valid against a different expected SHA-256. The current script, blob `ecf566dc54c275edc0c8f2395711666c7617a57b`, still does this copy. Whether the copy should be kept or changed is undecided; this is about an existing behavior, not a future feature to add, and this hardening does not close that decision. The expected digest comes from the same mirror's `SHASUMS256.txt`, or from a local sidecar that stores a digest already used to accept the source file. Same-origin SHA-256 can catch truncation, accidental damage, and an incomplete copy. It cannot show that the zip came from official Electron or GitHub: the checksum file and the zip can be replaced together. A later update that uses the official URL without the mirror configuration may reuse this cached file without independently establishing its official origin.

The run log is `hermes-weaknet-update.log` in the install root, not beside this script.

## Scope that has been run

All three runs were performed on the same Windows machine and in the same runtime environment, using a `blob:none` clone. The first two used an earlier, unpublished version of the tool. The third, on 29 November 2026, used the script published in this repository that day, `hermes_update.ps1` blob `ba37bbf5e968`. The current script is blob `ecf566dc54c275edc0c8f2395711666c7617a57b`. Blob `5318487150ca` replaced blob `a6a79ec1c363` (main `cf84dbc`) in this tree. A shared machine reduces environmental differences, but it does not establish that the unpublished versions, `ba37bbf5e968`, `a6a79ec1c363`, and `5318487150ca` behave the same. The first two runs document successful historical use of an earlier, unpublished version. They are not tests of the published scripts. The 29 November run is not a test of `a6a79ec1c363` or of `5318487150ca`, including the Apply failure path, run-status timer, batch-launcher exit code, or the Electron cache checks.

| Date | Tool stage | Hermes update span | Result |
| --- | --- | --- | --- |
| 23 November 2026 | Earlier, unpublished version | `v0.23.1` → `v0.23.3+984.g0f602c5` | `hermes update` returned 0 |
| 27 November 2026 | Earlier, unpublished version | `v0.23.3+984.g0f602c5` → `v0.23.4+781.gf88d579` | `hermes update` returned 0; fast-forward of 940 commits |
| 29 November 2026 | Published script that day (`ba37bbf5e968`) | `v0.23.4+781.gf88d579` → `v0.23.5+420.gbc66a6e` | `hermes update` returned 0 |

On 29 November 2026, that script's `-PrewarmOnly` path passed on that same machine. A later `-Apply` run of the same script also completed. During the completed run, prewarm found 3 missing commits in 1 segment, the tip recheck matched, and the target tree was verified with `missing_blobs=0`. `hermes update --yes --branch main --keep-stash` returned 0. The installed version changed from `v0.23.4+781.gf88d579` to `v0.23.5+420.gbc66a6e`; the resulting repository HEAD and both install stamps matched the target commit.

A read-only check of the replacement gateway process created by the completed run found none of the wrapper's temporary Git, Python-package, npm, Electron, or Electron Builder variables, including `electron_builder_binaries_mirror`. The environment of the transitional gateway was not captured before the restart, so this observation covers the replacement gateway only.

This is one successful machine-specific run, not a broad reliability claim. The short-gap path has been exercised on this machine. The Electron v44.10.2 zip was already cached, so that run did not exercise the Electron download or the copy into the official-URL-derived cache. The run and post-update environment check do not establish whether `electron_mirror` or `electron_builder_binaries_mirror` was used during `-Apply`. It does not verify `-InstallRoot`, a cold Electron cache or missing-checksum failure, a branch-tip change between prewarm and `-Apply`, URL rewriting for unrelated repositories, the all-mirrors-fail/no-fallback path, or a non-zero `hermes update` failure path. Those cases are not claimed as tested.

## Use

Keep these scripts in the repository, or in your own wrapper directory. Do not copy them into the install root, and do not edit them to hard-code an install path. When `-InstallRoot` is omitted, the install is found automatically.

`hermes_update.ps1` holds the update steps. `hermes_update.bat` and `hermes_apply.bat` only select a mode and launch that file. Both batch files call `powershell` (Windows PowerShell 5.1). Neither batch file forwards extra switches. Pass `-InstallRoot` or `-Branch` to `hermes_update.ps1`.

Prewarm only. `hermes_update.bat` launches `hermes_update.ps1 -PrewarmOnly -PauseOnExit`. A run of `hermes_update.ps1` with no mode switch is also prewarm only, then a stop. `-PrewarmOnly` is that same stop after prewarm.

From the directory that contains these scripts:

```text
hermes_update.bat
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1 -PrewarmOnly
```

Apply. `hermes_apply.bat` launches `hermes_update.ps1 -Apply -PauseOnExit`. `-Apply` still runs prewarm first. The desktop close and official `hermes update` run only after that prewarm succeeds.

```text
hermes_apply.bat
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1 -Apply
```

Passing `-PrewarmOnly` and `-Apply` together is refused before prewarm.

When `-InstallRoot` is omitted, the script looks for `%LOCALAPPDATA%\hermes`. If the install is somewhere else, pass `-InstallRoot` as the directory that contains `bin\hermes.exe`. Setting `HERMES_HOME` to that same directory also works. Do not set `HERMES_HOME` to the profile directory. A Hermes session often does that; the script ignores a profile directory and still looks for the install root. If the log's install root is still the profile directory, stop.

Failures seen before a green prewarm, confirmed handling rules, and current implementation gaps are in [Q&A.md](Q&A.md) ([简体中文](Q&A.zh-CN.md)).

License: MIT. Copyright (c) 2026 Chloe-lewes-77.
