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

`hermes update` itself is opt-in (`-Apply`). That path can still use the network. Do not treat a successful prewarm as a finished update. This tree's `-Apply` path has completed once on one Windows machine; see the observed scope below.

After `hermes update` returns, the wrapper removes the temporary mirror variables from its own process and restarts the default gateway. A read-only check of the replacement gateway process created by the completed run found none of the wrapper's temporary Git, Python-package, npm, Electron, or Electron Builder variables, including `electron_builder_binaries_mirror`. The environment of the transitional gateway was not captured before the restart, so this observation covers the replacement gateway only.

`-Apply` calls `hermes update --yes --branch main --keep-stash`. That follows the branch tip. The SHA pinned during prewarm does not constrain it. If the tip moves between prewarm and `-Apply`, the update can land on a different commit.

While `-Apply` runs, this process rewrites only URLs that start with `https://github.com/NousResearch/hermes-agent`. Other repository URLs are not rewritten. The rewrite is not written to git config. The wrapper removes those variables from its own process after `hermes update` returns; a transitional gateway may still hold them until the wrapper's own restart. If every configured mirror fails, `-Apply` stops. It does not fall through to the upstream host.

The run log is `hermes-weaknet-update.log` in the install root, not beside this script.

## Scope that has been run

An earlier wrapper, on one Windows machine with a `blob:none` clone, completed `hermes update` twice. Those runs are not this tree.

This tree's `-PrewarmOnly` path passed on one Windows machine. A later `-Apply` run on that machine also completed. During the completed run, prewarm found 3 missing commits in 1 segment, the tip recheck matched, and the target tree was verified with `missing_blobs=0`. `hermes update --yes --branch main --keep-stash` returned 0. The installed version changed from `v0.23.4+781.gf88d579` to `v0.23.5+420.gbc66a6e`; the resulting repository HEAD and both install stamps matched the target commit.

This is one successful machine-specific run, not a broad reliability claim. The short-gap path has been exercised on this machine. The Electron v44.10.2 zip was already cached; the run and post-update environment check do not establish whether `electron_mirror` or `electron_builder_binaries_mirror` was used during `-Apply`. It does not verify `-InstallRoot`, a cold Electron cache or missing-checksum failure, a branch-tip change between prewarm and `-Apply`, URL rewriting for unrelated repositories, or the all-mirrors-fail/no-fallback path. Those cases are not claimed as tested.

## Use

Keep this script in the repository, or in your own wrapper directory. Do not copy it into the install root, and do not edit it to hard-code an install path. A default install is found automatically.

From the directory that contains this script:

```text
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1 -PrewarmOnly
```

By default the script looks for `%LOCALAPPDATA%\hermes`. If the install is somewhere else, pass `-InstallRoot` as the directory that contains `bin\hermes.exe`. Setting `HERMES_HOME` to that same directory also works. Do not set `HERMES_HOME` to the profile directory. A Hermes session often does that; the script ignores a profile directory and still looks for the install root. If the log's install root is still the profile directory, stop.

Failures seen before a green prewarm, and what to do with them, are in [Q&A.md](Q&A.md).

License: MIT. Copyright (c) 2026 Chloe-lewes-77.
