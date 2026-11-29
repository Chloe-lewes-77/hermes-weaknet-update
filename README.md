# hermes-weaknet-update

Windows wrapper that prepares a Hermes Agent git install before `hermes update`, for an unreliable network. It is not an official updater, not a zero-risk updater, and not a fully offline switch.

The wrapper calls the Hermes install already on the machine. It does not vendor Hermes, Git, Python, Electron, or mirror binaries. Mirrors only move bytes. A matching hash is not proof of origin.

## What it does

Before any service is stopped it always, regardless of how many commits behind:

1. Pins a target SHA. If the live tip moves before the pin is finished, it stops. It does not chase `main`.
2. Fetches missing commits in small retryable segments. A short gap uses the same path as a long one.
3. Inventories the target tree with `git --no-lazy-fetch` and fetches missing blobs until `missing_blobs=0`.
4. Checks the target lockfiles against the local uv / Electron caches, and fills only what is missing.

Prewarm writes remote-tracking refs, the object store, and caches. It does not check out the worktree and it does not stop Hermes. A failed prewarm leaves the desktop running.

`hermes update` itself is opt-in (`-Apply`). That path can still use the network. Do not treat a successful prewarm as a finished update. This tree has not run `-Apply`.

The intended finish is a design, not an observed cleanup. `-Apply` injects mirror variables into its own process and then calls `hermes update`. That official command may start a gateway of its own, and that transitional gateway can inherit the variables. Removing them from the wrapper when `hermes update` returns does not clear a gateway that has already started. The wrapper is then supposed to restart the gateway, so the replacement is not the one that inherited them. Until that replacement has been checked, do not read this as a completed effect.

`-Apply` calls `hermes update --yes --branch main --keep-stash`. That follows the branch tip. The SHA pinned during prewarm does not constrain it. If the tip moves between prewarm and `-Apply`, the update can land on a different commit.

While `-Apply` runs, this process rewrites only URLs that start with `https://github.com/NousResearch/hermes-agent`. Other repository URLs are not rewritten. The rewrite is not written to git config. The wrapper removes those variables from its own process after `hermes update` returns; a transitional gateway may still hold them until the wrapper's own restart. If every configured mirror fails, `-Apply` stops. It does not fall through to the upstream host.

The run log is `hermes-weaknet-update.log` in the install root, not beside this script.

## Scope that has been run

An earlier wrapper, on one Windows machine with a `blob:none` clone, completed `hermes update` twice. Those runs are not this tree.

This tree's `-PrewarmOnly` has been run once on one Windows machine. It pinned a tip, the recheck matched, missing blobs were fetched down to zero, an extra the target tree no longer declares was skipped, and the uv offline check returned 0. The worktree was not checked out, and Hermes was not stopped. That run is not a finished update.

That prewarm did not exercise segmented commit fetch: the tip object was already local. It did not exercise a cold cache, another machine, or an Electron version change, so a cache hit is not proof that the Electron mirror setting was used. `-Apply`, and running `hermes update` without injecting mirror variables, are not claimed. `-InstallRoot` has not been run. The missing-checksum stop, the narrowed URL rewrite, and the rule that mirror failure does not fall through have not themselves been run.

## Use

Keep this script in the repository, or in your own wrapper directory. Do not copy it into the install root, and do not edit it to hard-code an install path. A default install is found automatically.

From the directory that contains this script:

```text
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1 -PrewarmOnly
```

By default the script looks for `%LOCALAPPDATA%\hermes`. If the install is somewhere else, pass `-InstallRoot` as the directory that contains `bin\hermes.exe`. Setting `HERMES_HOME` to that same directory also works. Do not set `HERMES_HOME` to the profile directory. A Hermes session often does that; the script ignores a profile directory and still looks for the install root. If the log's install root is still the profile directory, stop.

Failures seen before a green prewarm, and what to do with them, are in [Q&A.md](Q&A.md).

License: MIT. Copyright (c) 2026 Chloe-lewes-77.
