#!/usr/bin/env python3
"""Linux check: the A1 prewarm prefix does not chmod or unlink tmp_* packs.

Runs the embedded prewarm Python from hermes_update.ps1 far enough to pass
the former cleanup site (through the first A1 inventory). It is not a Windows
test, and it does not test file lifecycle or concurrent Git writers.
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
PINNED = "0123456789abcdef0123456789abcdef01234567"
PAYLOAD = b"planted-tmp-pack-bytes-v1\n"
MODE = 0o640

GIT_WRAPPER = r"""#!/usr/bin/env python3
import os
import sys

pinned = os.environ["PINNED_SHA"]
branch = os.environ.get("BRANCH", "main")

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

argv = sys.argv[1:]
cmd = command_name(argv)

if cmd == "ls-remote":
    sys.stdout.write(f"{pinned}\trefs/heads/{branch}\n")
    raise SystemExit(0)

if cmd == "cat-file" and "-e" in argv:
    raise SystemExit(0)

if cmd == "ls-tree":
    raise SystemExit(0)

if cmd == "cat-file" and any(arg.startswith("--batch-check") for arg in argv):
    sys.stdin.read()
    raise SystemExit(0)

sys.stderr.write("unexpected git command: " + " ".join(argv) + "\n")
raise SystemExit(99)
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


def run_prewarm(repo):
    bindir = repo.parent / "bin"
    bindir.mkdir()
    wrapper = bindir / "git"
    wrapper.write_text(GIT_WRAPPER, encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    script = repo.parent / "prewarm.py"
    script.write_text(extract_prewarm(PS1.read_text(encoding="utf-8")), encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["PINNED_SHA"] = PINNED
    env["BRANCH"] = BRANCH
    return subprocess.run(
        [sys.executable, "-I", str(script), str(repo), BRANCH, "800", "20"],
        capture_output=True, text=True, env=env, timeout=30,
    )


def check_tmp_pack_left_alone():
    with tempfile.TemporaryDirectory(prefix="tmp-pack-") as tmp:
        root = Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        git(repo, "init", "-b", BRANCH)
        pack = repo / ".git" / "objects" / "pack"
        pack.mkdir(exist_ok=True)
        if not pack.is_dir():
            raise AssertionError("prewarm pack directory was not created")
        planted = pack / "tmp_planted.pack"
        planted.write_bytes(PAYLOAD)
        os.chmod(planted, MODE)
        before_content = planted.read_bytes()
        before_mode = stat.S_IMODE(planted.stat().st_mode)
        if before_content != PAYLOAD:
            raise AssertionError("planted content was not the known bytes")
        if before_mode != MODE:
            raise AssertionError(f"planted mode was {oct(before_mode)}, not {oct(MODE)}")

        proc = run_prewarm(repo)
        out = proc.stdout
        if "[A1] Target tree:" not in out:
            raise AssertionError(
                "prewarm did not reach the A1 inventory after the former tmp_* site\n"
                f"rc={proc.returncode}\n{out}\n{proc.stderr}"
            )
        if "[A0] tip_recheck=match" not in out or out.index("[A0] tip_recheck=match") > out.index("[A1] Target tree:"):
            raise AssertionError("A1 inventory did not follow a matching tip recheck")
        if not planted.is_file():
            raise AssertionError("tmp_* pack file no longer exists")
        after_content = planted.read_bytes()
        after_mode = stat.S_IMODE(planted.stat().st_mode)
        if after_content != before_content:
            raise AssertionError("tmp_* pack content changed")
        if after_mode != before_mode:
            raise AssertionError(
                f"tmp_* pack permissions changed from {oct(before_mode)} to {oct(after_mode)}"
            )
        if "Removed leftover temp pack" in out:
            raise AssertionError("prewarm reported removing a temp pack")
        print(
            "tmp pack: still exists after the A1 prefix; "
            f"content and mode {oct(before_mode)} unchanged"
        )


def main():
    if REAL_GIT is None:
        raise SystemExit("git is required")
    check_tmp_pack_left_alone()


if __name__ == "__main__":
    main()
