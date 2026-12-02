#!/usr/bin/env python3
"""Linux checks for the A0 remote-tracking ref timing.

These run the embedded prewarm Python from hermes_update.ps1 against a local
git repository and a stand-in git. They are not a Windows test.
"""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"
REAL_GIT = shutil.which("git")
BRANCH = "main"
REF = f"refs/remotes/origin/{BRANCH}"

GIT_WRAPPER = r"""#!/usr/bin/env python3
import os
import subprocess
import sys

real = os.environ["REAL_GIT"]
log_path = os.environ["GIT_LOG"]
repo = os.environ["TEST_REPO"]
pinned = os.environ["PINNED_SHA"]
branch = os.environ.get("BRANCH", "main")

def log_line(text):
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(text + "\n")

def command_name(args):
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-C", "-c"):
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        return arg
    return ""

def arg_after(args, flag):
    if flag not in args:
        return ""
    i = args.index(flag)
    if i + 1 >= len(args):
        return ""
    return args[i + 1]

argv = sys.argv[1:]
log_line("CMD " + " ".join(argv))
cmd = command_name(argv)

if cmd == "ls-remote":
    sys.stdout.write(f"{pinned}\trefs/heads/{branch}\n")
    raise SystemExit(0)

if cmd == "ls-tree":
    ref = f"refs/remotes/origin/{branch}"
    snap = subprocess.run(
        [real, "-C", repo, "rev-parse", ref],
        capture_output=True, text=True,
    )
    log_line("SNAPSHOT " + snap.stdout.strip())
    log_line("TREEISH " + arg_after(argv, "-r"))

if cmd == "update-ref":
    log_line("UPDATE-REF " + " ".join(argv))
    if os.environ.get("FAIL_UPDATE_REF") == "1":
        sys.stderr.write("forced update-ref failure\n")
        raise SystemExit(1)

if cmd == "fetch" and os.environ.get("FETCH_OK_EMPTY") == "1":
    sys.stdin.read()
    log_line("FETCH-EMPTY")
    raise SystemExit(0)

# This environment's git does not accept --no-lazy-fetch. The log above is the
# argv the prewarm script actually passed. Drop only that flag when forwarding.
forward = [arg for arg in argv if arg != "--no-lazy-fetch"]
os.execv(real, [real, *forward])
"""


def extract_prewarm(text):
    marker = "$pyPrewarm = @'\n"
    start = text.index(marker) + len(marker)
    end = text.index("\n'@", start)
    return text[start:end] + "\n"


def git(repo, *args):
    subprocess.run(
        [REAL_GIT, "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    )


def rev_parse(repo, rev):
    out = subprocess.run(
        [REAL_GIT, "-C", str(repo), "rev-parse", rev],
        check=True, capture_output=True, text=True,
    )
    return out.stdout.strip()


def make_repo(path, drop_new_blob):
    path.mkdir(parents=True)
    git(path, "init", "-b", BRANCH)
    git(path, "config", "user.email", "test@example.com")
    git(path, "config", "user.name", "test")
    git(path, "config", "gc.auto", "0")
    git(path, "config", "commit.gpgsign", "false")
    (path / "file.txt").write_text("old\n", encoding="utf-8")
    git(path, "add", "file.txt")
    git(path, "commit", "-m", "old")
    old = rev_parse(path, "HEAD")
    git(path, "update-ref", REF, old)
    (path / "file.txt").write_text("new\n", encoding="utf-8")
    git(path, "add", "file.txt")
    git(path, "commit", "-m", "new")
    pinned = rev_parse(path, "HEAD")
    blob = rev_parse(path, "HEAD:file.txt")
    if drop_new_blob:
        loose = path / ".git" / "objects" / blob[:2] / blob[2:]
        if not loose.is_file():
            raise SystemExit(f"expected a loose blob at {loose}")
        loose.unlink()
    stub = path / "hermes_cli"
    stub.mkdir()
    (stub / "__init__.py").write_text("", encoding="utf-8")
    (stub / "gitlock.py").write_text(
        "def mark_unmarked_packs_promisor(repo):\n"
        "    print('[A1] harness-promisor', flush=True)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    pm = path / "pm"
    pm.mkdir()
    (pm / "__init__.py").write_text("", encoding="utf-8")
    (pm / "store.py").write_text(
        "print('[A2] harness-reached', flush=True)\n"
        "raise SystemExit(86)\n",
        encoding="utf-8",
    )
    return old, pinned


def run_prewarm(repo, pinned, log_path, fail_update_ref=False, fetch_ok_empty=False):
    bindir = repo.parent / "bin"
    bindir.mkdir()
    wrapper = bindir / "git"
    wrapper.write_text(GIT_WRAPPER, encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    script = repo.parent / "prewarm.py"
    script.write_text(extract_prewarm(PS1.read_text(encoding="utf-8")), encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["REAL_GIT"] = REAL_GIT
    env["GIT_LOG"] = str(log_path)
    env["TEST_REPO"] = str(repo)
    env["PINNED_SHA"] = pinned
    env["BRANCH"] = BRANCH
    env["FAIL_UPDATE_REF"] = "1" if fail_update_ref else "0"
    env["FETCH_OK_EMPTY"] = "1" if fetch_ok_empty else "0"
    return subprocess.run(
        [sys.executable, "-I", str(script), str(repo), BRANCH, "800", "20"],
        capture_output=True, text=True, env=env, timeout=30,
    )


def log_lines(log_path):
    return log_path.read_text(encoding="utf-8").splitlines()


def assert_inventory_before_ref_move(lines, pinned, old):
    trees = [line for line in lines if line.startswith("TREEISH ")]
    snaps = [line for line in lines if line.startswith("SNAPSHOT ")]
    listed = [line for line in lines if line.startswith("CMD ") and " ls-tree " in f" {line} "]
    if not trees or not listed:
        raise AssertionError("ls-tree was not called")
    if any("--no-lazy-fetch" not in line or not line.endswith(" " + pinned) for line in listed):
        raise AssertionError(f"ls-tree was not --no-lazy-fetch against the pinned SHA: {listed}")
    if any(line.split(" ", 1)[1] != pinned for line in trees):
        raise AssertionError(f"ls-tree did not use the pinned SHA: {trees}")
    if any("refs/remotes/" in line for line in trees):
        raise AssertionError(f"ls-tree used a remote-tracking ref: {trees}")
    if not snaps or any(line.split(" ", 1)[1] != old for line in snaps):
        raise AssertionError(f"remote-tracking ref moved before ls-tree: {snaps} old={old}")
    first_tree = next(i for i, line in enumerate(lines) if line.startswith("TREEISH "))
    updates = [i for i, line in enumerate(lines) if line.startswith("UPDATE-REF ")]
    if updates and updates[0] < first_tree:
        raise AssertionError("update-ref ran before A1 inventory")


def check_source():
    text = PS1.read_text(encoding="utf-8")
    src = extract_prewarm(text)
    compile(src, "hermes_update_prewarm.py", "exec")
    if src.count('"update-ref"') != 1:
        raise AssertionError("expected one update-ref call")
    match = src.index('print("[A0] tip_recheck=match"')
    defn = src.index("def get_missing_blobs")
    if "update-ref" in src[match:defn]:
        raise AssertionError("update-ref still runs at tip_recheck")
    check = src.index("if len(after) != 0:")
    upd = src.index('"update-ref"')
    if not (check < upd):
        raise AssertionError("update-ref is not after the missing_blobs check")
    if '["git", "-C", str(repo), "--no-lazy-fetch", "ls-tree", "-r", pinned]' not in src:
        raise AssertionError("ls-tree does not target the pinned SHA")
    if 'ls-tree", "-r", target_ref' in src:
        raise AssertionError("ls-tree still targets the remote-tracking ref")
    fail_block = src[src.index("if ref_upd.returncode != 0"):src.index('print(f"[A0] {target_ref} -> {pinned}"')]
    if "sys.exit(1)" not in fail_block:
        raise AssertionError("update-ref failure does not reuse exit 1")
    gate = text.index("if ($prewarmCode -ne 0)")
    stop = text.index('Log "STOP: prewarm not green (exit $prewarmCode). Desktop not stopped."')
    ok = text.index(
        'Log "prewarm checks passed (missing_blobs=0). This is not a finished update and not an offline switch."'
    )
    if not (gate < stop < ok):
        raise AssertionError("prewarm success is not gated on a zero prewarm exit")
    print("source order: ls-tree uses pinned SHA; update-ref follows missing_blobs=0; success log stays behind a non-zero exit")


def check_ready_updates_only_after_zero():
    with tempfile.TemporaryDirectory(prefix="a0-ready-") as tmp:
        root = Path(tmp)
        repo = root / "repo"
        old, pinned = make_repo(repo, drop_new_blob=False)
        log_path = root / "git.log"
        proc = run_prewarm(repo, pinned, log_path)
        out = proc.stdout
        lines = log_lines(log_path)
        if proc.returncode != 86:
            raise AssertionError(f"expected A2 harness exit 86, got {proc.returncode}\n{out}\n{proc.stderr}")
        verified = out.index("[A1] Verified (--no-lazy-fetch): missing_blobs=0")
        moved = out.index(f"[A0] {REF} -> {pinned}")
        reached = out.index("[A2] harness-reached")
        recheck = out.index("[A0] tip_recheck=match")
        inventory = out.index("[A1] Target tree:")
        promisor = out.index("[A1] harness-promisor")
        if not (recheck < inventory < promisor < verified < moved < reached):
            raise AssertionError("stdout order is not tip recheck, inventory, promisor, missing_blobs=0, update-ref, A2")
        assert_inventory_before_ref_move(lines, pinned, old)
        if rev_parse(repo, REF) != pinned:
            raise AssertionError("successful update-ref did not point origin at the pinned SHA")
        if "prewarm checks passed" in out:
            raise AssertionError("embedded Python reported prewarm success")
        print("ready: ref still old at ls-tree; update-ref after missing_blobs=0; A2 starts only then")


def check_a1_failure_keeps_ref():
    with tempfile.TemporaryDirectory(prefix="a0-missing-") as tmp:
        root = Path(tmp)
        repo = root / "repo"
        old, pinned = make_repo(repo, drop_new_blob=True)
        log_path = root / "git.log"
        proc = run_prewarm(repo, pinned, log_path, fetch_ok_empty=True)
        out = proc.stdout
        lines = log_lines(log_path)
        if proc.returncode != 1:
            raise AssertionError(f"expected exit 1, got {proc.returncode}\n{out}\n{proc.stderr}")
        if "[A1] Verified (--no-lazy-fetch): missing_blobs=0" in out:
            raise AssertionError("final check reported missing_blobs=0")
        if "missing_blobs=0" in out.split("[A1] Verified", 1)[-1]:
            raise AssertionError(out)
        verified = out.index("[A1] Verified (--no-lazy-fetch): missing_blobs=")
        if "missing_blobs=0" in out[verified:verified + 80]:
            raise AssertionError(out[verified:verified + 80])
        if any(line.startswith("UPDATE-REF ") for line in lines):
            raise AssertionError("update-ref ran after an A1 failure")
        if f"[A0] {REF} ->" in out or "[A2] harness-reached" in out:
            raise AssertionError("A1 failure continued into the ref update or A2")
        if "prewarm checks passed" in out:
            raise AssertionError("A1 failure reported prewarm success")
        assert_inventory_before_ref_move(lines, pinned, old)
        if rev_parse(repo, REF) != old:
            raise AssertionError("A1 failure changed origin/<branch>")
        print("A1 failure: final missing_blobs check stopped before update-ref; previous ref kept")


def check_update_ref_failure_stops():
    with tempfile.TemporaryDirectory(prefix="a0-ref-fail-") as tmp:
        root = Path(tmp)
        repo = root / "repo"
        old, pinned = make_repo(repo, drop_new_blob=False)
        log_path = root / "git.log"
        proc = run_prewarm(repo, pinned, log_path, fail_update_ref=True)
        out = proc.stdout
        lines = log_lines(log_path)
        if proc.returncode != 1:
            raise AssertionError(f"expected exit 1, got {proc.returncode}\n{out}\n{proc.stderr}")
        verified = out.index("[A1] Verified (--no-lazy-fetch): missing_blobs=0")
        error = out.index("[A0] ERROR: update-ref failed")
        if not (verified < error):
            raise AssertionError("update-ref failure was reported before missing_blobs=0")
        if "Not continuing." not in out:
            raise AssertionError("update-ref failure did not say it was stopping")
        if f"[A0] {REF} -> {pinned}" in out or "[A2] harness-reached" in out:
            raise AssertionError("failed update-ref continued into A2 or printed the success ref line")
        if "prewarm checks passed" in out or "Traceback" in out or "Traceback" in proc.stderr:
            raise AssertionError("failed update-ref traceback or success report")
        if not any(line.startswith("UPDATE-REF ") for line in lines):
            raise AssertionError("update-ref was not attempted")
        assert_inventory_before_ref_move(lines, pinned, old)
        if rev_parse(repo, REF) != old:
            raise AssertionError("failed update-ref changed origin/<branch>")
        print("update-ref failure: exit 1 after missing_blobs=0; A2 not entered; previous ref kept")


def main():
    if REAL_GIT is None:
        raise SystemExit("git is required")
    check_source()
    check_ready_updates_only_after_zero()
    check_a1_failure_keeps_ref()
    check_update_ref_failure_stops()
    print("all A0 ref-timing checks passed")


if __name__ == "__main__":
    main()
