#!/usr/bin/env python3
"""Linux checks for the A0 fetch_sha backstop, mirror policy, and tree kill.

These run the embedded prewarm Python from hermes_update.ps1.

Not covered: the Windows job-object path. These checks compile the shared
runner and check that the process is created suspended, assigned to the job,
and only then resumed, and that a fetch timeout calls TerminateJobObject with
taskkill /T as the fetch fallback. They do not create a job, do not run
taskkill, and do not show that a descendant such as git rev-list is killed.
That failure mode is Windows-only and is not executed here.
"""

import ast
import io
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"
REAL_GIT = shutil.which("git")
SHA = "a" * 40
MARKER = "A0FETCHSTALL"

GIT_WRAPPER = r'''#!/usr/bin/env python3
import os
import pathlib
import signal
import subprocess
import sys
import time

log_path = os.environ["GIT_LOG"]
action_path = os.environ["ACTION_FILE"]
have_path = os.environ["HAVE_FILE"]
stall_dir = pathlib.Path(os.environ["STALL_DIR"])
child_py = os.environ["CHILD_PY"]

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

argv = sys.argv[1:]
cmd = command_name(argv)
log_line("CMD " + " ".join(argv))
log_line("PROMPT " + os.environ.get("GIT_TERMINAL_PROMPT", ""))

if cmd == "cat-file":
    raise SystemExit(0 if pathlib.Path(have_path).is_file() else 1)

if cmd != "fetch":
    sys.stderr.write("unexpected git command\n")
    raise SystemExit(99)

lines = pathlib.Path(action_path).read_text(encoding="utf-8").splitlines()
if not lines:
    sys.stderr.write("no scripted fetch action left\n")
    raise SystemExit(98)
action = lines[0]
pathlib.Path(action_path).write_text(
    ("\n".join(lines[1:]) + "\n") if len(lines) > 1 else "",
    encoding="utf-8",
)
log_line("ACTION " + action)
if action.startswith("rc:"):
    sys.stderr.buffer.write(action[3:].encode("ascii") + b"\n")
    sys.stderr.buffer.flush()
    raise SystemExit(1)
if action == "empty":
    raise SystemExit(0)
if action == "ok":
    pathlib.Path(have_path).write_text("1", encoding="ascii")
    raise SystemExit(0)
if action != "stall":
    sys.stderr.write("bad action\n")
    raise SystemExit(97)

signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
n = len(list(stall_dir.glob("ready-*"))) + 1
child_pid = stall_dir / ("child-%s" % n)
parent_pid = stall_dir / ("parent-%s" % n)
ready = stall_dir / ("ready-%s" % n)
proc = subprocess.Popen([sys.executable, child_py, str(child_pid)])
for _ in range(100):
    if child_pid.is_file() and child_pid.stat().st_size > 0:
        break
    time.sleep(0.02)
parent_pid.write_text(str(os.getpid()), encoding="ascii")
ready.write_text("1", encoding="ascii")
time.sleep(60)
'''

CHILD_PY = r'''#!/usr/bin/env python3
import os
import signal
import sys
import time
import pathlib

signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
os.setsid()
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()), encoding="ascii")
# A0FETCHSTALL
time.sleep(60)
'''


def extract_prewarm(text):
    marker = "$pyPrewarm = @'\n"
    start = text.index(marker) + len(marker)
    end = text.index("\n'@", start)
    return text[start:end] + "\n"


def extract_function(src, name):
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("missing " + name)


def prewarm_text():
    return extract_prewarm(PS1.read_text(encoding="utf-8"))


def pid_alive(pid):
    # A zombie is still present. The backstop must wait until the pid is gone.
    try:
        Path("/proc/%s/stat" % pid).read_text(encoding="utf-8")
    except OSError:
        return False
    return True


def stall_pids(stall_dir):
    found = []
    missing = False
    for path in sorted(stall_dir.glob("*-*")):
        if path.name.startswith("ready-"):
            continue
        text = path.read_text(encoding="ascii").strip()
        if not text.isdigit():
            missing = True
            continue
        found.append(int(text))
    return found, missing


def check_source():
    raw = PS1.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise AssertionError("ps1 has a UTF-8 BOM")
    if b"\r\n" in raw:
        raise AssertionError("ps1 has CRLF line endings")
    raw.decode("ascii")
    src = prewarm_text()
    compile(src, "hermes_update_prewarm.py", "exec")
    fetch = extract_function(src, "fetch_sha")
    if "http.lowSpeedLimit=1" not in fetch or "http.lowSpeedTime=120" not in fetch:
        raise AssertionError("fetch_sha does not set the 1 byte/s and 120s low-speed pair")
    if 'f"+{sha}:{checkpoint_ref}"' not in fetch:
        raise AssertionError("fetch_sha does not fetch into refs/prewarm/checkpoint")
    if 'f"{sha}:{checkpoint_ref}"' in fetch:
        raise AssertionError("fetch_sha still uses the non-force checkpoint refspec")
    if "http.lowSpeedTime=60" in fetch or "backstop_s = 1800" in fetch:
        raise AssertionError("stale 60s stall window or 1800s backstop is still in fetch_sha")
    if src.count("http.lowSpeedLimit") != 1 or src.count("http.lowSpeedTime") != 1:
        raise AssertionError("low-speed config is not limited to one fetch_sha site")
    if "backstop_s = 600" not in fetch:
        raise AssertionError("fetch_sha backstop is not 600s")
    if "timeout=120" in src or "timeout=1800" in fetch or "timeout=600" in fetch:
        raise AssertionError("fetch_sha still uses a subprocess timeout cap")
    if "_run_fetch(cmd, backstop_s, fetch_env)" not in fetch:
        raise AssertionError("backstop is not applied through the tree-aware wait")
    if "while failures < 4" not in fetch or src.count("while failures < 4") != 1:
        raise AssertionError("shared four-failure cap changed")
    runner = extract_function(src, "_run_git")
    if "start_new_session=True" not in runner or "os.killpg" not in runner:
        raise AssertionError("POSIX process-group kill is missing")
    created = runner.index("CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT")
    assigned = runner.index('AssignProcessToJobObject(state["job"], state["process"])')
    resumed = runner.index('ResumeThread(state["thread"])')
    if not (created < assigned < resumed):
        raise AssertionError("job is not assigned before the suspended process is resumed")
    for needle in (
        "CREATE_SUSPENDED",
        "AssignProcessToJobObject",
        "TerminateJobObject",
        "taskkill",
        "a0 fetch tree still alive",
    ):
        if needle not in runner:
            raise AssertionError("missing %s" % needle)
    if runner.count("a0 fetch tree still alive") != 1 or fetch.count("a0 fetch tree still alive") != 1:
        raise AssertionError("tree-alive signal is not shared by the raise and the handler")
    outside_fetch = src.replace(fetch, "", 1)
    for needle in ("lowSpeed", "backstop_s"):
        if needle in outside_fetch:
            raise AssertionError("%s leaked outside fetch_sha" % needle)
    outside_runner = outside_fetch.replace(runner, "", 1)
    for needle in ("killpg", "TerminateJobObject", "taskkill"):
        if needle in outside_runner:
            raise AssertionError("%s leaked outside the shared runner" % needle)
    if "timeout=25" not in src or "timeout=90" not in src:
        raise AssertionError("pin or A1 timeout changed")
    if '["git", "-C", str(repo), "update-ref", target_ref, pinned]' not in src:
        raise AssertionError("update-ref invocation changed")
    if "tmp_" in fetch or "objects/pack" in fetch:
        raise AssertionError("fetch_sha gained pack cleanup")
    print("source: 1 byte/s for 120s and the 600s backstop stay inside fetch_sha")
    print("Windows job-object path: source order only; not executed")


class Clock:
    def __init__(self, stall_dir, notes):
        self.stall_dir = stall_dir
        self.notes = notes

    def time(self):
        return time.time()

    def sleep(self, seconds):
        if seconds >= 1.5:
            pids, missing = stall_pids(self.stall_dir)
            alive = [pid for pid in pids if pid_alive(pid)]
            self.notes.append({"missing": missing, "alive": alive, "pids": pids})
            return
        time.sleep(seconds)


def run_fetch_sha(actions, backstop_s):
    src = prewarm_text()
    fetch = extract_function(src, "fetch_sha")
    replaced = fetch.replace("backstop_s = 600", "backstop_s = %s" % backstop_s, 1)
    if "backstop_s = 600" in replaced:
        raise AssertionError("test rewrite missed the backstop assignment")
    with tempfile.TemporaryDirectory(prefix="a0-fetch-") as tmp:
        root = Path(tmp)
        bindir = root / "bin"
        bindir.mkdir()
        git = bindir / "git"
        git.write_text(GIT_WRAPPER, encoding="utf-8")
        git.chmod(git.stat().st_mode | stat.S_IEXEC)
        child = root / "child.py"
        child.write_text(CHILD_PY, encoding="utf-8")
        stall_dir = root / "stall"
        stall_dir.mkdir()
        action_path = root / "actions.txt"
        action_path.write_text("".join(action + "\n" for action in actions), encoding="ascii")
        log_path = root / "git.log"
        have_path = root / "have.flag"
        env = os.environ.copy()
        env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_LOG"] = str(log_path)
        env["ACTION_FILE"] = str(action_path)
        env["HAVE_FILE"] = str(have_path)
        env["STALL_DIR"] = str(stall_dir)
        env["CHILD_PY"] = str(child)
        notes = []
        ns = {
            "mirrors": [
                "https://mirror-a.example/hermes-agent.git",
                "https://mirror-b.example/hermes-agent.git",
            ],
            "repo": root / "repo",
            "fetch_env": env,
            "have": lambda sha: have_path.is_file(),
            "time": Clock(stall_dir, notes),
            "subprocess": subprocess,
            "checkpoint_ref": "refs/prewarm/checkpoint",
        }
        runner = extract_function(prewarm_text(), "_run_git")
        exec(compile(runner, "_run_git_test.py", "exec"), ns)
        exec(compile(replaced, "fetch_sha_test.py", "exec"), ns)
        buf = io.StringIO()
        t0 = time.time()
        try:
            with redirect_stdout(buf):
                result = ns["fetch_sha"](SHA)
        finally:
            for pid in leftover_pids(root):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        return {
            "result": result,
            "out": buf.getvalue(),
            "log": log_path.read_text(encoding="utf-8") if log_path.is_file() else "",
            "notes": notes,
            "elapsed": time.time() - t0,
            "stall": stall_dir,
        }


def fetch_urls(log_text):
    urls = []
    for line in log_text.splitlines():
        if not line.startswith("CMD ") or " fetch " not in line:
            continue
        parts = line.split()
        idx = parts.index("fetch")
        urls.append(parts[idx + 1])
    return urls


def leftover_pids(root):
    token = str(root).encode("utf-8")
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes()
        except OSError:
            continue
        if token in cmd or MARKER.encode("ascii") in cmd:
            found.append(int(name))
    return found


def assert_retry_sleeps_saw_dead_tree(notes):
    if not notes:
        raise AssertionError("backstop timeout did not reach the 2s sleep")
    for note in notes:
        if note["missing"] or not note["pids"]:
            raise AssertionError("stall pid files were missing at retry sleep: %s" % note)
        if note["alive"]:
            raise AssertionError("process tree still alive at the 2s sleep: %s" % note)


def check_hard_failures_switch_immediately():
    ran = run_fetch_sha(
        [
            "rc:error: RPC failed; curl 28 Operation too slow",
            "rc:fatal: early EOF",
            "rc:error: invalid index-pack output",
            "rc:error: SSL handshake failed",
            "ok",
        ],
        2,
    )
    urls = fetch_urls(ran["log"])
    if ran["result"] is not False:
        raise AssertionError("four hard failures should exhaust fetch_sha: %s" % ran["out"])
    if urls != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
    ]:
        raise AssertionError("rc != 0 did not switch on every attempt: %s" % urls)
    if ran["log"].count("ACTION ") != 4:
        raise AssertionError("expected 4 fetches, log was:\n%s" % ran["log"])
    if "http.lowSpeedLimit=1" not in ran["log"] or "http.lowSpeedTime=120" not in ran["log"]:
        raise AssertionError("low-speed -c flags were not on the fetch argv:\n%s" % ran["log"])
    force_spec = "+%s:refs/prewarm/checkpoint" % SHA
    if force_spec not in ran["log"]:
        raise AssertionError("fetch did not use the checkpoint refspec:\n%s" % ran["log"])
    if ("%s:refs/prewarm/checkpoint" % SHA) in ran["log"].replace(force_spec, ""):
        raise AssertionError("fetch used the non-force checkpoint refspec:\n%s" % ran["log"])
    if "PROMPT 0" not in ran["log"]:
        raise AssertionError("fetch env was not passed through")
    if "retrying same mirror" in ran["out"] or "switching mirror" in ran["out"]:
        raise AssertionError("a hard failure was treated as a backstop timeout:\n%s" % ran["out"])
    if "Operation too slow" not in ran["out"] or "early EOF" not in ran["out"]:
        raise AssertionError("hard-failure stderr was not reported:\n%s" % ran["out"])
    if ran["elapsed"] > 5:
        raise AssertionError("hard failures waited on the backstop (%.1fs)" % ran["elapsed"])
    print("rc != 0 switches immediately, including a git low-speed abort, and stops at 4")


def check_timeout_retries_same_mirror_then_can_succeed():
    ran = run_fetch_sha(["stall", "ok"], 2)
    urls = fetch_urls(ran["log"])
    if ran["result"] is not True:
        raise AssertionError("same-mirror retry did not succeed:\n%s" % ran["out"])
    if urls != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-a.example/hermes-agent.git",
    ]:
        raise AssertionError("first backstop timeout did not retry the same mirror: %s" % urls)
    if "retrying same mirror" not in ran["out"] or "switching mirror" in ran["out"]:
        raise AssertionError(ran["out"])
    assert_retry_sleeps_saw_dead_tree(ran["notes"])
    print("one backstop timeout retries the same mirror after the tree is gone")


def check_timeout_streak_switches_and_keeps_going():
    ran = run_fetch_sha(["stall", "stall", "stall", "stall", "ok"], 2)
    urls = fetch_urls(ran["log"])
    if ran["result"] is not False:
        raise AssertionError(ran["out"])
    if urls != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
        "https://mirror-a.example/hermes-agent.git",
    ]:
        raise AssertionError("timeout streak did not switch from the second timeout on: %s" % urls)
    if ran["out"].count("retrying same mirror") != 1 or ran["out"].count("switching mirror") != 3:
        raise AssertionError(ran["out"])
    if ran["log"].count("ACTION ") != 4:
        raise AssertionError("streak exceeded four failures:\n%s" % ran["log"])
    assert_retry_sleeps_saw_dead_tree(ran["notes"])
    print("second consecutive backstop timeout switches, and the streak keeps switching")


def check_hard_failure_resets_timeout_streak():
    ran = run_fetch_sha(["stall", "rc:fatal: early EOF", "stall", "ok"], 2)
    urls = fetch_urls(ran["log"])
    if ran["result"] is not True:
        raise AssertionError(ran["out"])
    if urls != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
    ]:
        raise AssertionError("hard failure did not clear the timeout streak: %s" % urls)
    if ran["out"].count("retrying same mirror") != 2 or ran["out"].count("switching mirror") != 0:
        raise AssertionError(ran["out"])
    assert_retry_sleeps_saw_dead_tree(ran["notes"])
    print("rc != 0 switches immediately and the next mirror gets its own same-mirror retry")


def check_missing_object_is_not_success():
    ran = run_fetch_sha(["empty", "ok"], 2)
    urls = fetch_urls(ran["log"])
    if ran["result"] is not True:
        raise AssertionError(ran["out"])
    if urls != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
    ]:
        raise AssertionError("exit 0 without the object did not switch: %s" % urls)
    print("rc 0 without the object switches mirrors and is not a backstop timeout")


def check_each_call_starts_at_the_first_mirror():
    first = run_fetch_sha(["ok"], 2)
    second = run_fetch_sha(["rc:fatal: early EOF", "ok"], 2)
    if fetch_urls(first["log"]) != ["https://mirror-a.example/hermes-agent.git"]:
        raise AssertionError(first["log"])
    if fetch_urls(second["log"]) != [
        "https://mirror-a.example/hermes-agent.git",
        "https://mirror-b.example/hermes-agent.git",
    ]:
        raise AssertionError("a new fetch_sha did not start at idx 0: %s" % second["log"])
    if first["result"] is not True or second["result"] is not True:
        raise AssertionError("success path failed")
    print("each fetch_sha starts at the first mirror")


def load_run_fetch():
    src = extract_function(prewarm_text(), "_run_git")
    ns = {}
    exec(compile(src, "_run_git_test.py", "exec"), ns)
    return ns["_run_git"]


def check_posix_tree_kill_leaves_unrelated_process():
    run_fetch = load_run_fetch()
    side = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        env = os.environ.copy()
        fast = run_fetch(
            [sys.executable, "-c", "import sys; sys.stderr.buffer.write(b'early EOF\\n'); sys.exit(3)"],
            5,
            env,
        )
        if fast.returncode != 3 or b"early EOF" not in fast.stderr:
            raise AssertionError("bounded wait did not return a normal failure: %s" % fast)
        if side.poll() is not None:
            raise AssertionError("a normal fetch kill touched an unrelated process")
        with tempfile.TemporaryDirectory(prefix="a0-tree-") as tmp:
            root = Path(tmp)
            child = root / "child.py"
            parent = root / "parent.py"
            child.write_text(CHILD_PY, encoding="utf-8")
            parent.write_text(
                "import os, signal, subprocess, sys, time, pathlib\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
                "child, cpid, ppid, ready = sys.argv[1:5]\n"
                "proc = subprocess.Popen([sys.executable, child, cpid])\n"
                "for _ in range(100):\n"
                "    path = pathlib.Path(cpid)\n"
                "    if path.is_file() and path.stat().st_size > 0:\n"
                "        break\n"
                "    time.sleep(0.02)\n"
                "pathlib.Path(ppid).write_text(str(os.getpid()), encoding='ascii')\n"
                "pathlib.Path(ready).write_text('1', encoding='ascii')\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            t0 = time.time()
            try:
                run_fetch(
                    [sys.executable, str(parent), str(child), str(root / "cpid"), str(root / "ppid"), str(root / "ready")],
                    2,
                    env,
                )
                raise AssertionError("stalling command was not stopped by the backstop")
            except subprocess.TimeoutExpired:
                pass
            elapsed = time.time() - t0
            if not (root / "ready").is_file():
                raise AssertionError("child was not running when the backstop fired")
            cpid = int((root / "cpid").read_text(encoding="ascii"))
            ppid = int((root / "ppid").read_text(encoding="ascii"))
            if pid_alive(cpid) or pid_alive(ppid):
                raise AssertionError("process tree still alive after backstop kill child=%s parent=%s" % (cpid, ppid))
            if elapsed > 10:
                raise AssertionError("tree kill waited %.1fs" % elapsed)
            if side.poll() is not None:
                raise AssertionError("tree kill signaled an unrelated process")
        print("POSIX backstop kills the process group and a setsid child, then returns")
    finally:
        if side.poll() is None:
            side.kill()
            side.wait(timeout=5)


def main():
    if REAL_GIT is None:
        raise SystemExit("git is required")
    check_source()
    check_hard_failures_switch_immediately()
    check_each_call_starts_at_the_first_mirror()
    check_missing_object_is_not_success()
    check_timeout_retries_same_mirror_then_can_succeed()
    check_hard_failure_resets_timeout_streak()
    check_timeout_streak_switches_and_keeps_going()
    check_posix_tree_kill_leaves_unrelated_process()
    print("all A0 fetch_sha checks passed")


if __name__ == "__main__":
    main()
