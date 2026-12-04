#!/usr/bin/env python3
"""Linux checks for A0 segment-fetch reachability.

Runs the embedded prewarm Python from hermes_update.ps1 against a local git
repository. The stand-in git performs a real fetch into refs/prewarm/checkpoint
on success, and a refused fetch on the forced-failure SHA. The accepted
refspec is the force form +<sha>:refs/prewarm/checkpoint. This is not a
Windows test, and it does not measure pack size or transfer time.
"""

import json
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
CHECKPOINT = "refs/prewarm/checkpoint"
MIRRORS = (
    "https://gh-proxy.com/https://github.com/NousResearch/hermes-agent.git",
    "https://ghproxy.net/https://github.com/NousResearch/hermes-agent.git",
)
DRIFT_SHA = "ab" * 20

GIT_WRAPPER = r"""#!/usr/bin/env python3
import os
import subprocess
import sys

real = os.environ["REAL_GIT"]
log_path = os.environ["GIT_LOG"]
repo = os.environ["TEST_REPO"]
pinned = os.environ["PINNED_SHA"]
branch = os.environ.get("BRANCH", "main")
side = os.environ["SIDE_REPO"]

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

def positionals(args):
    out = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-C", "-c"):
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        out.append(arg)
        i += 1
    return out

def configs(args):
    out = []
    i = 0
    while i < len(args):
        if args[i] == "-c" and i + 1 < len(args):
            out.append(args[i + 1])
            i += 2
            continue
        i += 1
    return out

def ref_value(name):
    r = subprocess.run(
        [real, "-C", repo, "rev-parse", "--verify", name],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return "MISSING"
    return r.stdout.strip()

def log_refs():
    log_line("CHECKPOINT " + ref_value("refs/prewarm/checkpoint"))
    log_line("HEAD " + ref_value("HEAD"))
    log_line("ORIGIN " + ref_value(f"refs/remotes/origin/{branch}"))
    log_line("BRANCH " + ref_value(f"refs/heads/{branch}"))

argv = sys.argv[1:]
log_line("CMD " + " ".join(argv))
cmd = command_name(argv)

if cmd == "ls-remote":
    path = os.environ["LS_COUNT"]
    n = 0
    if os.path.exists(path):
        n = int(open(path, encoding="utf-8").read() or "0")
    n += 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(n))
    sha = pinned
    if n >= 2 and os.environ.get("DRIFT") == "1":
        sha = os.environ["DRIFT_SHA"]
    sys.stdout.write(f"{sha}\trefs/heads/{branch}\n")
    raise SystemExit(0)

if cmd == "fetch":
    pos = positionals(argv)
    if len(pos) < 3 or pos[0] != "fetch":
        sys.stderr.write("fetch argv has no url and refspec\n")
        raise SystemExit(97)
    url, refspec = pos[1], pos[2]
    log_line("FETCH-URL " + url)
    log_line("REFSPEC " + refspec)
    log_line("CONFIG " + ",".join(configs(argv)))
    if (
        not refspec.startswith("+")
        or ":" not in refspec
        or not refspec.endswith(":refs/prewarm/checkpoint")
    ):
        sys.stderr.write("refspec is not +sha:refs/prewarm/checkpoint\n")
        raise SystemExit(97)
    sha = refspec[1:].split(":", 1)[0]
    fail = os.environ.get("FAIL_SHA", "")
    if fail and sha == fail:
        r = subprocess.run(
            [real, "-C", repo, "fetch", "https://127.0.0.1:1/nope.git", refspec,
             "--no-tags", "--no-write-fetch-head"],
            capture_output=True, text=True, timeout=15,
        )
        log_line("FETCH-FAIL " + sha)
        log_refs()
        raise SystemExit(r.returncode if r.returncode != 0 else 1)
    r = subprocess.run(
        [real, "-C", repo, "fetch", side, refspec, "--no-tags", "--no-write-fetch-head"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        log_line("FETCH-REAL-FAIL " + sha)
        raise SystemExit(r.returncode)
    log_line("FETCH-OK " + sha)
    log_refs()
    raise SystemExit(0)

if cmd == "update-ref":
    log_line("UPDATE-REF " + " ".join(argv))

forward = [arg for arg in argv if arg != "--no-lazy-fetch"]
os.execv(real, [real, *forward])
"""

CURL_STUB = r"""#!/usr/bin/env python3
import os
import sys
sys.stdout.write(os.environ["COMMIT_JSON"])
"""


def extract_prewarm(text):
    marker = "$pyPrewarm = @'\n"
    start = text.index(marker) + len(marker)
    end = text.index("\n'@", start)
    return text[start:end] + "\n"


def git(repo, *args):
    r = subprocess.run(
        [REAL_GIT, "-C", str(repo), *args],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise AssertionError(f"git {args} -> {r.returncode}\n{r.stderr}")
    return r


def rev_parse(repo, rev):
    return git(repo, "rev-parse", "--verify", rev).stdout.strip()


def maybe_rev(repo, rev):
    r = subprocess.run(
        [REAL_GIT, "-C", str(repo), "rev-parse", "--verify", rev],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return None
    return r.stdout.strip()


def has_object(repo, sha):
    r = subprocess.run(
        [REAL_GIT, "-C", str(repo), "cat-file", "-e", sha],
        capture_output=True,
    )
    return r.returncode == 0


def make_history(root):
    side = root / "side"
    repo = root / "repo"
    side.mkdir()
    git(side, "init", "-b", BRANCH)
    git(side, "config", "user.email", "test@example.com")
    git(side, "config", "user.name", "test")
    git(side, "config", "commit.gpgsign", "false")
    git(side, "config", "gc.auto", "0")
    shas = []
    for label in ("base", "mid", "tip"):
        (side / "file.txt").write_text(label + "\n", encoding="utf-8")
        git(side, "add", "file.txt")
        git(side, "commit", "-m", label)
        shas.append(rev_parse(side, "HEAD"))
    base, mid, tip = shas
    repo.mkdir()
    git(repo, "init", "-b", BRANCH)
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "gc.auto", "0")
    git(repo, "fetch", str(side), f"{base}:refs/seed/base")
    git(repo, "update-ref", f"refs/heads/{BRANCH}", base)
    git(repo, "reset", "--hard", BRANCH)
    git(repo, "update-ref", "-d", "refs/seed/base")
    git(repo, "update-ref", REF, base)
    stub = repo / "hermes_cli"
    stub.mkdir()
    (stub / "__init__.py").write_text("", encoding="utf-8")
    (stub / "gitlock.py").write_text(
        "def mark_unmarked_packs_promisor(repo):\n"
        "    print('[A1] harness-promisor', flush=True)\n"
        "    return 0\n",
        encoding="utf-8",
    )
    pm = repo / "pm"
    pm.mkdir()
    (pm / "__init__.py").write_text("", encoding="utf-8")
    (pm / "store.py").write_text(
        "print('[A2] harness-reached', flush=True)\n"
        "raise SystemExit(86)\n",
        encoding="utf-8",
    )
    if has_object(repo, mid) or has_object(repo, tip):
        raise AssertionError("segment commits were already in the test repo")
    return repo, side, base, mid, tip


def run_prewarm(repo, side, tip, base, mid, log_path, count_path, fail_sha="", drift=False):
    bindir = repo.parent / "bin"
    bindir.mkdir()
    wrapper = bindir / "git"
    wrapper.write_text(GIT_WRAPPER, encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    curl = bindir / "curl.exe"
    curl.write_text(CURL_STUB, encoding="utf-8")
    curl.chmod(curl.stat().st_mode | stat.S_IEXEC)
    script = repo.parent / "prewarm.py"
    script.write_text(extract_prewarm(PS1.read_text(encoding="utf-8")), encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["REAL_GIT"] = REAL_GIT
    env["GIT_LOG"] = str(log_path)
    env["TEST_REPO"] = str(repo)
    env["SIDE_REPO"] = str(side)
    env["PINNED_SHA"] = tip
    env["BRANCH"] = BRANCH
    env["LS_COUNT"] = str(count_path)
    env["FAIL_SHA"] = fail_sha
    env["DRIFT"] = "1" if drift else "0"
    env["DRIFT_SHA"] = DRIFT_SHA
    env["COMMIT_JSON"] = json.dumps([{"sha": tip}, {"sha": mid}, {"sha": base}])
    return subprocess.run(
        [sys.executable, "-I", str(script), str(repo), BRANCH, "800", "1"],
        capture_output=True, text=True, env=env, timeout=45,
    )


def lines_of(log_path):
    return log_path.read_text(encoding="utf-8").splitlines()


def values(lines, prefix):
    return [line.split(" ", 1)[1] for line in lines if line.startswith(prefix)]


def assert_fetch_shape(lines):
    urls = values(lines, "FETCH-URL ")
    specs = values(lines, "REFSPEC ")
    configs = values(lines, "CONFIG ")
    if not urls or len(urls) != len(specs):
        raise AssertionError(f"fetch log incomplete: {urls} {specs}")
    for url in urls:
        if url not in MIRRORS:
            raise AssertionError(f"fetch did not use a raw mirror URL: {url}")
    for spec in specs:
        if not spec.startswith("+"):
            raise AssertionError(f"unexpected refspec {spec}")
        sha, sep, dest = spec[1:].partition(":")
        if sep != ":" or len(sha) != 40 or dest != CHECKPOINT:
            raise AssertionError(f"unexpected refspec {spec}")
    for cfg in configs:
        parts = [part for part in cfg.split(",") if part]
        if parts != [
            "gc.auto=0",
            "maintenance.auto=false",
            "http.lowSpeedLimit=1",
            "http.lowSpeedTime=120",
        ]:
            raise AssertionError(f"fetch -c changed: {cfg}")
    fetches = [line for line in lines if line.startswith("CMD ") and " fetch " in f" {line} "]
    if len(fetches) != len(urls):
        raise AssertionError("a fetch was not logged")
    for line in fetches:
        if "--no-tags" not in line or "--no-write-fetch-head" not in line:
            raise AssertionError(line)
        if "--filter" in line or "partialclonefilter" in line:
            raise AssertionError(line)
        if ":HEAD" in line or ":refs/heads/" in line or ":refs/remotes/" in line:
            raise AssertionError(line)


def assert_refs_during_fetch(lines, base):
    for prefix in ("HEAD ", "ORIGIN ", "BRANCH "):
        got = values(lines, prefix)
        if not got or any(item != base for item in got):
            raise AssertionError(f"{prefix} changed during fetch: {got} base={base}")


def assert_final_refs(repo, base, checkpoint, origin):
    if rev_parse(repo, "HEAD") != base:
        raise AssertionError("HEAD moved")
    if rev_parse(repo, f"refs/heads/{BRANCH}") != base:
        raise AssertionError("branch ref moved")
    if rev_parse(repo, REF) != origin:
        raise AssertionError(f"origin ref is {rev_parse(repo, REF)}, expected {origin}")
    got = maybe_rev(repo, CHECKPOINT)
    if got != checkpoint:
        raise AssertionError(f"checkpoint is {got}, expected {checkpoint}")


def check_source():
    text = PS1.read_text(encoding="utf-8")
    src = extract_prewarm(text)
    compile(src, "hermes_update_prewarm.py", "exec")
    if src.count('checkpoint_ref = "refs/prewarm/checkpoint"') != 1:
        raise AssertionError("checkpoint ref is not assigned once as refs/prewarm/checkpoint")
    body = src[src.index("def fetch_sha"):src.index("\npinned = pin_via_ls_remote()")]
    if 'f"+{sha}:{checkpoint_ref}"' not in body:
        raise AssertionError("fetch_sha does not fetch into the checkpoint ref")
    if 'f"{sha}:{checkpoint_ref}"' in body:
        raise AssertionError("fetch_sha still uses the non-force checkpoint refspec")
    if '"fetch", url, sha,' in body or '"fetch", url, sha]' in src:
        raise AssertionError("fetch_sha still fetches a bare SHA")
    if "failures < 4" not in body:
        raise AssertionError("fetch_sha retry cap changed")
    if "backstop_s = 600" not in body:
        raise AssertionError("fetch_sha backstop is not 600s")
    if "http.lowSpeedLimit=1" not in body or "http.lowSpeedTime=120" not in body:
        raise AssertionError("fetch_sha low-speed pair is not 1 byte/s for 120s")
    if "timeout=120" in body:
        raise AssertionError("fetch_sha still uses a subprocess timeout of 120s")
    if "[int]$Segment = 20" not in text:
        raise AssertionError("default Segment changed")
    if src.count('"update-ref"') != 1:
        raise AssertionError("expected one update-ref call")
    upd = src.index('"update-ref"')
    if "checkpoint_ref" in src[upd:upd + 120] or "refs/prewarm/checkpoint" in src[upd:upd + 160]:
        raise AssertionError("update-ref targets the checkpoint ref")
    if "if len(after) != 0:" not in src or src.index("if len(after) != 0:") > upd:
        raise AssertionError("origin update-ref is not after missing_blobs=0")
    force_refspec = "+<sha>:refs/prewarm/checkpoint"
    stale_refspec = "<sha>:refs/prewarm/checkpoint"
    for name in ("Q&A.md", "Q&A.zh-CN.md", "README.md", "README.zh-CN.md"):
        doc = (ROOT / name).read_text(encoding="utf-8")
        if "refs/prewarm/checkpoint" not in doc or force_refspec not in doc:
            raise AssertionError(f"{name} does not document the checkpoint refspec")
        if stale_refspec in doc.replace(force_refspec, ""):
            raise AssertionError(f"{name} still documents the non-force checkpoint refspec")
    print("source: segment fetch refspec is +<sha>:refs/prewarm/checkpoint")


def check_success_moves_checkpoint_before_origin():
    with tempfile.TemporaryDirectory(prefix="a0-reach-ok-") as tmp:
        root = Path(tmp)
        repo, side, base, mid, tip = make_history(root)
        log_path = root / "git.log"
        proc = run_prewarm(repo, side, tip, base, mid, log_path, root / "ls.count")
        out = proc.stdout
        lines = lines_of(log_path)
        if proc.returncode != 86:
            raise AssertionError(f"expected A2 harness exit 86, got {proc.returncode}\n{out}\n{proc.stderr}")
        assert_fetch_shape(lines)
        assert_refs_during_fetch(lines, base)
        if values(lines, "FETCH-OK ") != [mid, tip]:
            raise AssertionError(f"successful fetches were not mid then tip: {values(lines, 'FETCH-OK ')}")
        if values(lines, "CHECKPOINT ") != [mid, tip]:
            raise AssertionError(f"checkpoint did not advance per success: {values(lines, 'CHECKPOINT ')}")
        if any(line.startswith("FETCH-FAIL ") for line in lines):
            raise AssertionError("success path recorded a failed fetch")
        update_at = next(i for i, line in enumerate(lines) if line.startswith("UPDATE-REF "))
        if update_at < lines.index("FETCH-OK " + tip):
            raise AssertionError("origin update-ref ran before the last segment fetch")
        verified = out.index("[A1] Verified (--no-lazy-fetch): missing_blobs=0")
        moved = out.index(f"[A0] {REF} -> {tip}")
        if not (out.index("[A0] tip_recheck=match") < verified < moved):
            raise AssertionError("origin ref was reported before missing_blobs=0")
        assert_final_refs(repo, base, tip, tip)
        print("success: checkpoint advances per segment; origin ref moves only after missing_blobs=0; HEAD stays")


def check_failed_fetch_keeps_last_checkpoint(fail_sha_name):
    with tempfile.TemporaryDirectory(prefix="a0-reach-fail-") as tmp:
        root = Path(tmp)
        repo, side, base, mid, tip = make_history(root)
        fail_sha = {"mid": mid, "tip": tip}[fail_sha_name]
        log_path = root / "git.log"
        proc = run_prewarm(
            repo, side, tip, base, mid, log_path, root / "ls.count", fail_sha=fail_sha,
        )
        out = proc.stdout
        lines = lines_of(log_path)
        if proc.returncode != 2:
            raise AssertionError(f"expected exit 2, got {proc.returncode}\n{out}\n{proc.stderr}")
        if "segment retries exhausted" not in out:
            raise AssertionError(out)
        if "[A2] harness-reached" in out or any(line.startswith("UPDATE-REF ") for line in lines):
            raise AssertionError("failed segment continued into update-ref or A2")
        assert_fetch_shape(lines)
        assert_refs_during_fetch(lines, base)
        fails = values(lines, "FETCH-FAIL ")
        oks = values(lines, "FETCH-OK ")
        if fail_sha_name == "mid":
            if oks or fails != [mid, mid, mid, mid]:
                raise AssertionError(f"first-segment failures were not four keeps: ok={oks} fail={fails}")
            if values(lines, "CHECKPOINT ") != ["MISSING", "MISSING", "MISSING", "MISSING"]:
                raise AssertionError(f"failed first fetch created a checkpoint: {values(lines, 'CHECKPOINT ')}")
            assert_final_refs(repo, base, None, base)
            print("first fetch fails: checkpoint stays absent; origin ref and HEAD stay")
            return
        if oks != [mid] or fails != [tip, tip, tip, tip]:
            raise AssertionError(f"second-segment failure shape: ok={oks} fail={fails}")
        if values(lines, "CHECKPOINT ") != [mid, mid, mid, mid, mid]:
            raise AssertionError(f"checkpoint moved after a failed fetch: {values(lines, 'CHECKPOINT ')}")
        assert_final_refs(repo, base, mid, base)
        print("later fetch fails: checkpoint stays at the last successful SHA; origin ref and HEAD stay")


def check_drift_leaves_checkpoint_and_origin():
    with tempfile.TemporaryDirectory(prefix="a0-reach-drift-") as tmp:
        root = Path(tmp)
        repo, side, base, mid, tip = make_history(root)
        log_path = root / "git.log"
        proc = run_prewarm(
            repo, side, tip, base, mid, log_path, root / "ls.count", drift=True,
        )
        out = proc.stdout
        lines = lines_of(log_path)
        if proc.returncode != 5:
            raise AssertionError(f"expected exit 5, got {proc.returncode}\n{out}\n{proc.stderr}")
        if "tip_recheck=drift" not in out:
            raise AssertionError(out)
        if "[A2] harness-reached" in out or f"[A0] {REF} ->" in out:
            raise AssertionError("exit 5 updated the origin ref or entered A2")
        if any(line.startswith("UPDATE-REF ") for line in lines):
            raise AssertionError("exit 5 ran update-ref")
        assert_fetch_shape(lines)
        assert_refs_during_fetch(lines, base)
        if values(lines, "FETCH-OK ") != [mid, tip]:
            raise AssertionError(values(lines, "FETCH-OK "))
        if values(lines, "CHECKPOINT ") != [mid, tip]:
            raise AssertionError(values(lines, "CHECKPOINT "))
        assert_final_refs(repo, base, tip, base)
        print("exit 5: origin ref stays; checkpoint remains at the last successful SHA; HEAD stays")


def main():
    if REAL_GIT is None:
        raise SystemExit("git is required")
    check_source()
    check_success_moves_checkpoint_before_origin()
    check_failed_fetch_keeps_last_checkpoint("tip")
    check_failed_fetch_keeps_last_checkpoint("mid")
    check_drift_leaves_checkpoint_and_origin()
    print("all A0 segment-reachability checks passed")


if __name__ == "__main__":
    main()
