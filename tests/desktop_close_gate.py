#!/usr/bin/env python3
"""Linux checks for the Apply desktop-close gate.

Runs the gate from hermes_update.ps1 under pwsh. Get-Process and
CloseMainWindow are stubs, so this exercises the decision loop, the shared
wait, the early continue, and the final stop. It is not a test of Windows
Get-Process or CloseMainWindow.
"""

import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"
PWSH = shutil.which("pwsh")

SENT_PREFIX = "Close request sent. Hermes.exe count="
CONTINUING = (
    "Hermes processes exited after close request. Continuing to official update."
)
STILL_RUNNING = (
    "Hermes process still running after close request. "
    "Official update was not started. Not force-killing a wider set."
)
OLD_STOP = "Hermes.exe still running. Stop."

HARNESS = r"""
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
[System.Threading.Thread]::CurrentThread.CurrentCulture = [Globalization.CultureInfo]::InvariantCulture

$global:CloseRequests = 0
$global:QueryCount = 0
$global:SleptSeconds = 0.0
$global:SetLocationCalls = 0
$global:LongSleep = $false
$global:Overrun = $false
$global:QueryAt = New-Object System.Collections.Generic.List[double]
$global:CloseAt = New-Object System.Collections.Generic.List[double]
$script:CallerExitPrompt = $false
$script:LockHeld = $false
$script:LogReady = $false
$script:TimerCancel = $null
$script:TimerPs = $null
$script:TimerRunspace = $null
$script:TimerHandle = $null
$script:TimerClosed = $false
$script:LogMutex = $null
$Lock = 'unused-lock'

function Write-GateResult {
    $inv = [Globalization.CultureInfo]::InvariantCulture
    Write-Host ("ELAPSED_SECONDS=" + $script:GateWatch.Elapsed.TotalSeconds.ToString($inv))
    Write-Host ("SLEPT_SECONDS=" + $global:SleptSeconds.ToString($inv))
    Write-Host ("CLOSE_REQUESTS=" + $global:CloseRequests)
    Write-Host ("QUERY_COUNT=" + $global:QueryCount)
    Write-Host ("SET_LOCATION=" + $global:SetLocationCalls)
    if ($global:LongSleep) { Write-Host "LONG_SLEEP=1" } else { Write-Host "LONG_SLEEP=0" }
    if ($global:Overrun) { Write-Host "OVERRUN=1" } else { Write-Host "OVERRUN=0" }
    $queryParts = foreach ($n in $global:QueryAt) { $n.ToString($inv) }
    $closeParts = foreach ($n in $global:CloseAt) { $n.ToString($inv) }
    Write-Host ("QUERY_AT=" + ($queryParts -join ","))
    Write-Host ("CLOSE_AT=" + ($closeParts -join ","))
}

__FUNCTIONS__

function New-FakeHermes([int]$Id) {
    $obj = New-Object psobject
    $obj | Add-Member -NotePropertyName Id -NotePropertyValue $Id
    $obj | Add-Member -MemberType ScriptMethod -Name CloseMainWindow -Value {
        $global:CloseRequests++
        $global:CloseAt.Add($script:GateWatch.Elapsed.TotalSeconds)
        return $true
    }
    return $obj
}

function Get-HermesAlive {
    $mode = $env:GATE_MODE
    $t = $script:GateWatch.Elapsed.TotalSeconds
    if ($mode -eq 'none') { return 0 }
    if ($mode -eq 'never') { return 2 }
    if ($mode -eq 'fast') {
        if ($global:QueryCount -le 1) { return 2 }
        return 0
    }
    if ($mode -eq 'gradual') {
        $alive = 3
        if ($t -ge 1.2) { $alive = 2 }
        if ($t -ge 2.4) { $alive = 1 }
        if ($t -ge 3.6) { $alive = 0 }
        return $alive
    }
    throw "unknown GATE_MODE $mode"
}

function Get-Process {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)]
        [string]$Name
    )
    if ($Name -ne 'Hermes') { return }
    $global:QueryCount++
    $global:QueryAt.Add($script:GateWatch.Elapsed.TotalSeconds)
    $alive = Get-HermesAlive
    for ($i = 0; $i -lt $alive; $i++) {
        New-FakeHermes ($global:QueryCount * 100 + $i)
    }
}

function Start-Sleep {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)]
        [double]$Seconds = 0
    )
    $elapsed = $script:GateWatch.Elapsed.TotalSeconds
    if ($Seconds -gt 1.05) { $global:LongSleep = $true }
    # GateWatch starts just before the gate. The script's own 10s deadline
    # starts only after the close requests. A sleep that would end more than
    # a quarter-second past that shared cap overruns it.
    if (($elapsed + $Seconds) -gt 10.25) { $global:Overrun = $true }
    $global:SleptSeconds += $Seconds
    if ($Seconds -gt 0) {
        Microsoft.PowerShell.Utility\Start-Sleep -Seconds $Seconds
    }
}

function Set-Location {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)]
        [Alias('PSPath')]
        [string]$LiteralPath
    )
    $global:SetLocationCalls++
    Add-Content -LiteralPath $env:GATE_SIDE -Value ("SET_LOCATION:" + $LiteralPath) -Encoding ascii
    Microsoft.PowerShell.Management\Set-Location -LiteralPath $LiteralPath
}

$Root = $env:GATE_ROOT
$Branch = 'main'
$GitMirrors = @('https://example.invalid/git/')
$PypiMirror = 'https://example.invalid/pypi/'
$NpmMirror = 'https://example.invalid/npm/'
$ElectronMirror = 'https://example.invalid/electron/'
$ElectronBuilderMirror = 'https://example.invalid/eb/'
$HermesCli = $env:GATE_HERMES
$script:GateWatch = [Diagnostics.Stopwatch]::StartNew()

__GATE__

Write-GateResult
exit 0
"""

HERMES_STUB = """#!/usr/bin/env python3
import os
import sys
from pathlib import Path

side = Path(os.environ["GATE_SIDE"])
with side.open("a", encoding="ascii") as fh:
    fh.write("HERMES_UPDATE\\n")
    fh.write("HERMES_CWD:" + os.getcwd() + "\\n")
    fh.write("HERMES_ARGV:" + " ".join(sys.argv[1:]) + "\\n")
raise SystemExit(0)
"""


def extract_function(text, signature):
    start = text.index(signature)
    i = text.index("{", start)
    depth = 0
    j = i
    n = len(text)
    while j < n:
        c = text[j]
        if c == "'":
            j += 1
            while j < n:
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            continue
        if c == '"':
            j += 1
            while j < n:
                if text[j] == "`" and j + 1 < n:
                    j += 2
                    continue
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            continue
        if c == "#":
            while j < n and text[j] != "\n":
                j += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:j + 1] + "\n"
        j += 1
    raise AssertionError("unclosed function: " + signature)


def extract_gate(text):
    start_at = text.index('Log "--- Apply: stop Hermes desktop ---"\n')
    end_at = text.index("\nif ($null -eq $code", start_at)
    gate = text[start_at:end_at]
    if gate.count('Log "--- Apply: stop Hermes desktop ---"') != 1:
        raise AssertionError("desktop-close gate was not a single block")
    if "Start-Sleep -Seconds 3" in gate or "Start-Sleep -Seconds 3" in text:
        raise AssertionError("fixed 3-second sleep is still in the script")
    if OLD_STOP in text:
        raise AssertionError("duplicate short stop log is still in the script")
    if SENT_PREFIX not in gate or CONTINUING not in gate or STILL_RUNNING not in gate:
        raise AssertionError("gate logs do not keep request and exit separate")
    stop = gate.index("Exit-Script 1")
    located = gate.index("Set-Location -LiteralPath $Root")
    update = gate.index("& $HermesCli update --yes --branch $Branch --keep-stash")
    if not (stop < located < update):
        raise AssertionError("stop is not before Set-Location and hermes update")
    if gate.count("Exit-Script") != 1:
        raise AssertionError("gate has more than one stop path")
    return gate


def load_functions(text):
    names = (
        "function Add-LogRaw([string]$Text) {",
        "function Write-RunStatus([string]$Text, [switch]$AlwaysShow) {",
        "function Log([string]$m) {",
        "function Stop-RunTimer {",
        "function Close-RunTimer {",
        "function Exit-Script {",
    )
    parts = [extract_function(text, name) for name in names]
    exit_fn = parts[-1]
    needle = "    exit $exitCode\n"
    if exit_fn.count(needle) != 1:
        raise AssertionError("Exit-Script no longer exits with $exitCode")
    if "Write-RunStatus 'Stopped.'" not in exit_fn:
        raise AssertionError("Exit-Script no longer reports Stopped")
    parts[-1] = exit_fn.replace(needle, "    Write-GateResult\n" + needle, 1)
    return "".join(parts)


def build_script(text):
    functions = load_functions(text)
    gate = extract_gate(text)
    return HARNESS.replace("__FUNCTIONS__", functions).replace("__GATE__", gate)


def field(out, key):
    prefix = key + "="
    found = [line for line in out.splitlines() if line.startswith(prefix)]
    if len(found) != 1:
        raise AssertionError(f"expected one {key} line, got {found}\n{out}")
    return found[0][len(prefix):]


def floats_of(value):
    if value == "":
        return []
    return [float(part) for part in value.split(",")]


def fail(message, proc):
    raise AssertionError(
        message
        + f"\nexit={proc.returncode}\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
    )


def run_mode(script_text, mode):
    with tempfile.TemporaryDirectory(prefix=f"close-gate-{mode}-") as tmp:
        root = Path(tmp)
        install = root / "install"
        install.mkdir()
        side = root / "side.txt"
        side.write_text("", encoding="ascii")
        hermes = root / "hermes-stub"
        hermes.write_text(HERMES_STUB, encoding="utf-8")
        hermes.chmod(hermes.stat().st_mode | stat.S_IEXEC)
        script = root / "gate.ps1"
        script.write_text(script_text, encoding="utf-8", newline="\n")
        env = os.environ.copy()
        env["GATE_MODE"] = mode
        env["GATE_ROOT"] = str(install)
        env["GATE_SIDE"] = str(side)
        env["GATE_HERMES"] = str(hermes)
        proc = subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(script)],
            capture_output=True,
            text=True,
            env=env,
            cwd=tmp,
            timeout=45,
        )
        proc.side = side.read_text(encoding="ascii")
        proc.install = install.resolve()
        return proc


def assert_requests_before_recheck(proc):
    queries = floats_of(field(proc.stdout, "QUERY_AT"))
    closes = floats_of(field(proc.stdout, "CLOSE_AT"))
    if len(queries) < 2 or not closes:
        fail("expected an initial snapshot and a later recheck", proc)
    if max(closes) > queries[1] + 0.05:
        fail("a close request was sent after the first recheck", proc)
    if queries[1] - queries[0] > 0.75:
        fail("the first recheck waited before querying", proc)
    return queries, closes


def assert_continued(proc, count):
    out = proc.stdout
    if proc.returncode != 0:
        fail("gate stopped instead of continuing", proc)
    sent = SENT_PREFIX + str(count)
    if sent not in out:
        fail("missing close-request log", proc)
    if CONTINUING not in out:
        fail("missing exited-and-continue log", proc)
    if out.index(sent) > out.index(CONTINUING):
        fail("continue log was written before the close request", proc)
    if STILL_RUNNING in out or OLD_STOP in out:
        fail("continue path also logged a stop", proc)
    if "Stopped." in out or "Completed." in out:
        fail("continue path printed a terminal status", proc)
    if "attempt 1 via " not in out:
        fail("official update attempt did not start", proc)
    if int(field(out, "CLOSE_REQUESTS")) != count:
        fail("close requests did not match the initial snapshot", proc)
    if int(field(out, "SET_LOCATION")) != 1:
        fail("Set-Location did not run on the continue path", proc)
    if field(out, "LONG_SLEEP") != "0" or field(out, "OVERRUN") != "0":
        fail("a sleep exceeded 1s or the shared cap", proc)
    side = proc.side
    if "SET_LOCATION:" not in side or "HERMES_UPDATE" not in side:
        fail("continue path did not reach Set-Location and hermes update", proc)
    if side.index("SET_LOCATION:") > side.index("HERMES_UPDATE"):
        fail("hermes update ran before Set-Location", proc)


def assert_update_target(proc, install):
    side = proc.side
    located = next(line for line in side.splitlines() if line.startswith("SET_LOCATION:"))
    cwd_line = next(line for line in side.splitlines() if line.startswith("HERMES_CWD:"))
    argv_line = next(line for line in side.splitlines() if line.startswith("HERMES_ARGV:"))
    if Path(located.split(":", 1)[1]).resolve() != install.resolve():
        fail(f"Set-Location target was not the install root: {located}", proc)
    if Path(cwd_line.split(":", 1)[1]).resolve() != install.resolve():
        fail(f"hermes update did not run from the install root: {cwd_line}", proc)
    argv = argv_line.split(":", 1)[1]
    for token in ("update", "--yes", "--branch", "main", "--keep-stash"):
        if token not in argv.split():
            fail(f"hermes update argv missing {token}: {argv}", proc)


def assert_stopped_before_update(proc):
    out = proc.stdout
    if proc.returncode != 1:
        fail("expected exit code 1", proc)
    if SENT_PREFIX + "2" not in out:
        fail("missing close-request log", proc)
    if STILL_RUNNING not in out:
        fail("missing final stop log", proc)
    if out.index(SENT_PREFIX) > out.index(STILL_RUNNING):
        fail("stop log was written before the close request", proc)
    if CONTINUING in out or OLD_STOP in out:
        fail("stop path used a second stop wording or a continue log", proc)
    if "Stopped." not in out:
        fail("Exit-Script did not report Stopped", proc)
    if "Completed." in out or "=== apply finished ===" in out:
        fail("stop path reported completion", proc)
    if "attempt 1 via " in out:
        fail("official update attempt started after the stop", proc)
    if int(field(out, "SET_LOCATION")) != 0:
        fail("Set-Location ran after the stop", proc)
    if int(field(out, "CLOSE_REQUESTS")) != 2:
        fail("stop path sent a second round of close requests", proc)
    if "HERMES_UPDATE" in proc.side or "SET_LOCATION:" in proc.side:
        fail("stop path reached Set-Location or hermes update", proc)
    if field(out, "LONG_SLEEP") != "0" or field(out, "OVERRUN") != "0":
        fail("the shared cap was overrun", proc)


def check_source(text):
    extract_gate(text)
    if "CloseMainWindow()" not in text:
        raise AssertionError("CloseMainWindow request was removed")
    print("source: one stop path, after the close requests and before Set-Location")


def check_fast(script_text):
    proc = run_mode(script_text, "fast")
    assert_continued(proc, 2)
    assert_update_target(proc, proc.install)
    queries, _closes = assert_requests_before_recheck(proc)
    slept = float(field(proc.stdout, "SLEPT_SECONDS"))
    elapsed = float(field(proc.stdout, "ELAPSED_SECONDS"))
    if slept > 0.05:
        fail("processes were already gone, but the gate slept", proc)
    if elapsed >= 8:
        fail("early continue still waited most of the 10s cap", proc)
    if int(field(proc.stdout, "QUERY_COUNT")) != 2:
        fail("early continue did not stop at the first recheck", proc)
    if queries[1] >= 1.0:
        fail("the first recheck was not immediate", proc)
    print(
        f"within cap: processes gone on the first recheck; "
        f"continued in {elapsed:.3f}s (slept {slept:.3f}s)"
    )


def check_gradual(script_text):
    proc = run_mode(script_text, "gradual")
    assert_continued(proc, 3)
    assert_update_target(proc, proc.install)
    assert_requests_before_recheck(proc)
    slept = float(field(proc.stdout, "SLEPT_SECONDS"))
    elapsed = float(field(proc.stdout, "ELAPSED_SECONDS"))
    queries = floats_of(field(proc.stdout, "QUERY_AT"))
    # Last stub process exits at 3.6s. The next poll is at most about one
    # second later. A fixed 10s sleep would still be running.
    if elapsed < 3.5 or elapsed > 8.5:
        fail(f"gradual exit did not continue on the next poll (elapsed={elapsed})", proc)
    if slept < 3.0 or slept > 7.5:
        fail(f"gradual wait was not the 1s poll (slept={slept})", proc)
    if int(field(proc.stdout, "QUERY_COUNT")) < 4:
        fail("gradual exit did not poll while processes remained", proc)
    if queries[1] - queries[0] > 0.75:
        fail("gradual path waited before the first recheck", proc)
    print(
        f"gradual: continued at {elapsed:.3f}s (slept {slept:.3f}s), "
        "not after a fixed 10s sleep"
    )


def check_never(script_text):
    proc = run_mode(script_text, "never")
    assert_stopped_before_update(proc)
    assert_requests_before_recheck(proc)
    slept = float(field(proc.stdout, "SLEPT_SECONDS"))
    elapsed = float(field(proc.stdout, "ELAPSED_SECONDS"))
    queries = int(field(proc.stdout, "QUERY_COUNT"))
    if elapsed < 9.0 or elapsed > 16.0:
        fail(f"never-exit wall clock was not the shared 10s cap (elapsed={elapsed})", proc)
    if slept < 8.0 or slept > 12.0:
        fail(f"never-exit sleep budget was not about 10s (slept={slept})", proc)
    if queries < 7:
        fail(f"never-exit did not poll during the cap (queries={queries})", proc)
    print(
        f"never exit: exit 1 after {elapsed:.3f}s (slept {slept:.3f}s, "
        f"{queries} queries) before Set-Location and hermes update"
    )


def check_none(script_text):
    proc = run_mode(script_text, "none")
    if proc.returncode != 0:
        fail("no Hermes process should still continue", proc)
    out = proc.stdout
    if SENT_PREFIX in out or CONTINUING in out or STILL_RUNNING in out or OLD_STOP in out:
        fail("no-process path logged a close request or a wait result", proc)
    if "attempt 1 via " not in out:
        fail("no-process path did not reach the official update", proc)
    if float(field(out, "SLEPT_SECONDS")) > 0.05:
        fail("no-process path slept", proc)
    if int(field(out, "CLOSE_REQUESTS")) != 0 or int(field(out, "QUERY_COUNT")) != 1:
        fail("no-process path queried more than the initial snapshot", proc)
    if int(field(out, "SET_LOCATION")) != 1:
        fail("no-process path skipped Set-Location", proc)
    assert_update_target(proc, proc.install)
    print("no process: no close request, no wait, official update still starts")


def main():
    if PWSH is None:
        raise SystemExit("pwsh is required")
    text = PS1.read_text(encoding="utf-8")
    check_source(text)
    script_text = build_script(text)
    check_fast(script_text)
    check_none(script_text)
    check_gradual(script_text)
    check_never(script_text)
    print("all desktop-close gate checks passed")


if __name__ == "__main__":
    main()
