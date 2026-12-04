#!/usr/bin/env python3
"""Process-tree timeout for the shared git runner used by ls-remote.

The Windows check starts a process that spawns a descendant and leaves an
inherited output pipe open in that descendant. After the short timeout, the
runner must return only once that descendant is gone. It does not run a
Hermes update.

On Windows, run:

    python tests/a0_pin_tree.py

On any other platform the process-tree section is not executed. Source checks
still run. They do not show that a Windows job object ends a grandchild such
as git-remote-https.
"""

import ast
import io
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"
SHA = "ab" * 20

PARENT_PY = r'''
import os
import subprocess
import sys
import time
from pathlib import Path

child, cpid, ppid, ready = sys.argv[1:5]
proc = subprocess.Popen(
    [sys.executable, child, cpid],
    stdout=sys.stdout,
    stderr=sys.stderr,
)
for _ in range(100):
    path = Path(cpid)
    if path.is_file() and path.stat().st_size > 0:
        break
    time.sleep(0.02)
Path(ppid).write_text(str(os.getpid()), encoding="ascii")
Path(ready).write_text("1", encoding="ascii")
time.sleep(120)
'''

CHILD_PY = r'''
import os
import sys
import time
from pathlib import Path

Path(sys.argv[1]).write_text(str(os.getpid()), encoding="ascii")
sys.stdout.write("held\n")
sys.stdout.flush()
time.sleep(120)
'''

GIT_OK = r'''#!/usr/bin/env python3
import os
import sys

if "ls-remote" in sys.argv:
    sys.stdout.write(os.environ["PIN_SHA"] + "\trefs/heads/main\n")
    raise SystemExit(0)
sys.stderr.write("unexpected git command\n")
raise SystemExit(99)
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


def check_shape():
    raw = PS1.read_bytes()
    if b"\r\n" in raw or raw.startswith(b"\xef\xbb\xbf"):
        raise AssertionError("ps1 line endings or BOM changed")
    raw.decode("ascii")
    src = prewarm_text()
    compile(src, "hermes_update_prewarm.py", "exec")
    runner = extract_function(src, "_run_git")
    pin = extract_function(src, "pin_via_ls_remote")
    fetch = extract_function(src, "fetch_sha")
    if "subprocess.run" in pin:
        raise AssertionError("pin_via_ls_remote still uses subprocess.run")
    if "timeout=25" not in pin or "_run_git(" not in pin:
        raise AssertionError("pin does not use the 25s shared runner")
    if 'require_job=(os.name == "nt")' not in pin:
        raise AssertionError("pin does not require a job on Windows only")
    if "ls-remote timeout via" not in pin or "not a timeout" not in pin:
        raise AssertionError("pin timeout reporting changed")
    if "sys.exit(7)" not in pin or "a0 pin tree still alive" not in pin:
        raise AssertionError("a live pin tree is not a hard stop")
    if "return None" not in pin or "a0 pin job unavailable" not in pin:
        raise AssertionError("a missing job is not an explicit pin failure")
    if "require_job=True" in fetch or "require_job=(os.name" in fetch:
        raise AssertionError("fetch inherited the pin job requirement")
    if "_run_fetch(cmd, backstop_s, fetch_env)" not in fetch or "backstop_s = 600" not in fetch:
        raise AssertionError("fetch backstop call changed")
    if "while failures < 4" not in fetch:
        raise AssertionError("fetch retry cap changed")
    if "isinstance(handle, ctypes.c_void_p)" not in runner or "handle.value" not in runner:
        raise AssertionError("_invalid c_void_p handling changed")
    early = runner.index('if require_job and not state["job"]:')
    created = runner.index("CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT")
    assigned = runner.index('AssignProcessToJobObject(state["job"], state["process"])')
    blocked = runner.index('if require_job and not state["in_job"]:')
    resumed = runner.index('ResumeThread(state["thread"])')
    if not (early < created < assigned < blocked < resumed):
        raise AssertionError("job is not required before the process is resumed")
    force = runner.index("def _force():")
    give_up = runner.index("if require_job:", force)
    taskkill = runner.index("_taskkill(", force)
    if not (force < give_up < taskkill):
        raise AssertionError("pin timeout falls through to taskkill")
    waited = runner.rindex("if not _wait_gone(15):")
    pin_tree = runner.index('raise RuntimeError("a0 pin tree still alive")', waited)
    expired = runner.index("raise subprocess.TimeoutExpired(cmd, timeout_s)", waited)
    if not (waited < pin_tree < expired):
        raise AssertionError("timeout is reported before the tree is confirmed gone")
    early_tree = runner.index('raise RuntimeError("a0 pin tree still alive")')
    if not (blocked < early_tree < resumed):
        raise AssertionError("a suspended process that will not exit can still be resumed")
    if "taskkill" not in runner or "TerminateJobObject" not in runner:
        raise AssertionError("fetch job fallback was removed")
    print("source: pin uses the 25s runner; the job is assigned before resume")


def load_pin(run_git):
    src = extract_function(prewarm_text(), "pin_via_ls_remote")
    ns = {
        "_run_git": run_git,
        "os": os,
        "sys": sys,
        "subprocess": subprocess,
        "mirrors": [
            "https://mirror-a.example/hermes-agent.git",
            "https://mirror-b.example/hermes-agent.git",
        ],
        "fetch_env": {},
        "branch": "main",
    }
    exec(compile(src, "pin_test.py", "exec"), ns)
    return ns["pin_via_ls_remote"]


def check_pin_control():
    calls = []

    def boom(cmd, timeout, env, require_job=False):
        calls.append((timeout, require_job, cmd))
        raise RuntimeError("a0 pin job unavailable")

    pin = load_pin(boom)
    buf = io.StringIO()
    with redirect_stdout(buf):
        got = pin()
    out = buf.getvalue()
    if got is not None or len(calls) != 1:
        raise AssertionError("job failure did not stop the mirror loop: %s %s" % (got, calls))
    if calls[0][0] != 25 or calls[0][1] != (os.name == "nt"):
        raise AssertionError("pin did not keep the 25s Windows job flag: %s" % (calls,))
    if "not a timeout" not in out or "ls-remote timeout via" in out:
        raise AssertionError(out)
    if "job unavailable" not in out:
        raise AssertionError(out)

    calls.clear()

    def alive(cmd, timeout, env, require_job=False):
        calls.append(1)
        raise RuntimeError("a0 pin tree still alive")

    pin = load_pin(alive)
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            pin()
    except SystemExit as exc:
        if exc.code != 7:
            raise AssertionError("tree-still-alive exit was %s" % exc.code)
    else:
        raise AssertionError("a live tree returned from pin")
    out = buf.getvalue()
    if "ls-remote timeout via" in out or "tree still alive" not in out or "not a timeout" not in out:
        raise AssertionError(out)
    if len(calls) != 1:
        raise AssertionError("live tree continued to another mirror")

    calls.clear()

    def expire(cmd, timeout, env, require_job=False):
        calls.append(cmd[2])
        raise subprocess.TimeoutExpired(cmd, timeout)

    pin = load_pin(expire)
    buf = io.StringIO()
    with redirect_stdout(buf):
        got = pin()
    out = buf.getvalue()
    if got is not None or len(calls) != 2:
        raise AssertionError("ordinary timeout did not try both mirrors: %s" % calls)
    if out.count("ls-remote timeout via") != 2 or "not a timeout" in out:
        raise AssertionError(out)

    def ok(cmd, timeout, env, require_job=False):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, (SHA + "\trefs/heads/main\n").encode("ascii"), b"")

    calls.clear()
    pin = load_pin(ok)
    buf = io.StringIO()
    with redirect_stdout(buf):
        got = pin()
    if got != SHA or "pinned=%s" % SHA not in buf.getvalue():
        raise AssertionError(buf.getvalue())
    print("pin: job failure returns no SHA; a live tree stops; a 25s timeout tries the next mirror")


def load_run_git():
    src = extract_function(prewarm_text(), "_run_git")
    ns = {}
    exec(compile(src, "_run_git_test.py", "exec"), ns)
    return ns["_run_git"]


def win_running(pid):
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dword = ctypes.c_uint32
    handle_type = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [dword, ctypes.c_int, dword]
    kernel32.OpenProcess.restype = handle_type
    kernel32.GetExitCodeProcess.argtypes = [handle_type, ctypes.POINTER(dword)]
    kernel32.GetExitCodeProcess.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [handle_type]
    kernel32.CloseHandle.restype = ctypes.c_int
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    code = dword()
    try:
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return int(code.value) == 259
    finally:
        kernel32.CloseHandle(handle)


def check_windows_pipe_descendant():
    if os.name != "nt":
        print("Windows process-tree check: NOT RUN. This interpreter is not Windows.")
        print("Run: python tests/a0_pin_tree.py")
        print("on Windows. That run starts a child whose descendant keeps an inherited pipe open.")
        print("This process did not create a job object and does not show that the descendant is killed.")
        return
    run_git = load_run_git()
    side = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with tempfile.TemporaryDirectory(prefix="a0-pin-tree-") as tmp:
            root = Path(tmp)
            child = root / "child.py"
            parent = root / "parent.py"
            child.write_text(CHILD_PY, encoding="utf-8")
            parent.write_text(PARENT_PY, encoding="utf-8")
            cpid = root / "cpid"
            ppid = root / "ppid"
            ready = root / "ready"
            box = {}

            def invoke():
                try:
                    run_git(
                        [sys.executable, str(parent), str(child), str(cpid), str(ppid), str(ready)],
                        timeout=3,
                        env=os.environ.copy(),
                        require_job=True,
                    )
                    box["timeout"] = False
                except subprocess.TimeoutExpired:
                    box["timeout"] = True
                except BaseException as exc:
                    box["exc"] = exc

            started = time.time()
            thread = threading.Thread(target=invoke, daemon=True)
            thread.start()
            thread.join(30)
            elapsed = time.time() - started
            if thread.is_alive():
                for path in (cpid, ppid):
                    if path.is_file() and path.read_text(encoding="ascii").strip().isdigit():
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", path.read_text(encoding="ascii").strip()],
                            capture_output=True,
                            timeout=20,
                        )
                raise AssertionError(
                    "runner still blocked 30s after a 3s timeout; the descendant may still hold the pipe"
                )
            if "exc" in box:
                raise AssertionError("Windows job-object runner failed: %r" % (box["exc"],))
            if not box.get("timeout"):
                raise AssertionError("stall returned instead of timing out")
            if not ready.is_file():
                raise AssertionError("descendant was not running when the timeout fired")
            child_pid = int(cpid.read_text(encoding="ascii"))
            parent_pid = int(ppid.read_text(encoding="ascii"))
            if win_running(child_pid) or win_running(parent_pid):
                raise AssertionError(
                    "process tree still alive after timeout child=%s parent=%s" % (child_pid, parent_pid)
                )
            if elapsed > 20:
                raise AssertionError("tree kill waited %.1fs" % elapsed)
            if not win_running(side.pid):
                raise AssertionError("tree kill ended an unrelated process")
        print("Windows job: timeout returned only after the pipe-holding descendant was gone")
    finally:
        if side.poll() is None:
            side.kill()
            side.wait(timeout=5)


def check_pin_reads_sha():
    if os.name == "nt":
        print("pin SHA read via a PATH script: skipped on Windows; CreateProcess resolves git.exe")
        return
    bindir_cm = tempfile.TemporaryDirectory(prefix="a0-pin-ok-")
    bindir = Path(bindir_cm.name)
    try:
        git = bindir / "git"
        git.write_text(GIT_OK, encoding="utf-8")
        git.chmod(git.stat().st_mode | stat.S_IEXEC)
        env = os.environ.copy()
        env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
        env["PIN_SHA"] = SHA
        ns = {
            "os": os,
            "sys": sys,
            "subprocess": subprocess,
            "mirrors": ["https://mirror-a.example/hermes-agent.git"],
            "fetch_env": env,
            "branch": "main",
        }
        exec(compile(extract_function(prewarm_text(), "_run_git"), "_run_git_test.py", "exec"), ns)
        exec(compile(extract_function(prewarm_text(), "pin_via_ls_remote"), "pin_test.py", "exec"), ns)
        buf = io.StringIO()
        with redirect_stdout(buf):
            got = ns["pin_via_ls_remote"]()
        if got != SHA:
            raise AssertionError("pin did not read the SHA\n%s" % buf.getvalue())
        print("pin reads a SHA from the shared runner")
    finally:
        bindir_cm.cleanup()


def main():
    check_shape()
    check_pin_control()
    check_pin_reads_sha()
    check_windows_pipe_descendant()
    print("a0 pin tree checks finished")


if __name__ == "__main__":
    main()
