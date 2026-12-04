#!/usr/bin/env python3
"""Silence reminder for the wrapper Elapsed line.

Does not run prewarm or official hermes update. Source checks always run.
Timed checks run the real Start-RunTimer and Add-LogRaw under pwsh when it
is on PATH, and under powershell.exe (Windows PowerShell 5.1) otherwise.
Both hosts are started with -NoProfile -NonInteractive -File. If neither
is on PATH, the timed checks print SKIP and the process still exits 0.
CRLF line endings are accepted. A bare CR, which would overwrite the same
line, is not. These checks are not a Windows console-host test. Native Git
and Hermes output is not redirected.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"


def find_host():
    # pwsh is PowerShell 7. powershell.exe is Windows PowerShell 5.1, which
    # is the wrapper's real launcher and accepts the same three switches.
    pwsh = shutil.which("pwsh")
    if pwsh:
        return pwsh
    return shutil.which("powershell.exe")


HOST = find_host()

ELAPSED_TEXT = (
    "'Elapsed: {0:00}:{1:00}:{2:00}' -f "
    "[int][math]::Floor($elapsed.TotalHours), $elapsed.Minutes, $elapsed.Seconds"
)
GATE = "if ([decimal]::Compare($silentFor, $silenceLimit) -ge 0) {"
PARAM = "param($cancel, $startedAt, $logPath, $mutex, $channelStamp)"
ADD_ARGUMENT = (
    ".AddArgument($script:TimerCancel).AddArgument($script:RunStartedAt)"
    ".AddArgument($Log).AddArgument($script:LogMutex)"
    ".AddArgument($script:LogChannelStamp)"
)
PIPES = (
    '2>&1 | ForEach-Object { Log ("  prewarm| " + $_) }',
    '2>&1 | ForEach-Object { Log ("  | " + $_) }',
    '2>&1 | ForEach-Object { Log ("  gw| " + $_) }',
    '2>&1 | ForEach-Object { Log ("  version| " + $_) }',
)
PLANNED = (
    "# Planned work starts here. Time spent resolving the install is not included.\n"
    "Start-RunTimer\n"
)

HARNESS = r"""
$ErrorActionPreference = 'Continue'
[System.Threading.Thread]::CurrentThread.CurrentCulture = [Globalization.CultureInfo]::InvariantCulture
$script:CallerExitPrompt = $false
$script:LockHeld = $false
$script:LogReady = $true
$script:TimerCancel = $null
$script:TimerPs = $null
$script:TimerRunspace = $null
$script:TimerHandle = $null
$script:TimerClosed = $false
$script:LogMutex = New-Object System.Threading.Mutex -ArgumentList @($false)
$script:LogChannelStamp = $null
$Log = $env:ELAPSED_LOG
if (-not $Log) { throw 'ELAPSED_LOG is required' }

__FUNCTIONS__

$mode = $env:ELAPSED_MODE
Start-RunTimer
if ($mode -eq 'active') {
    $deadline = [Diagnostics.Stopwatch]::StartNew()
    while ($deadline.Elapsed.TotalSeconds -lt 68) {
        Log 'channel-active'
        Start-Sleep -Milliseconds 500
    }
} elseif ($mode -eq 'silence') {
    Start-Sleep -Seconds 100
    Log 'channel-resumed'
    $marker = (Get-Date) - $script:RunStartedAt
    $inv = [Globalization.CultureInfo]::InvariantCulture
    [IO.File]::WriteAllText($env:ELAPSED_MARKER, $marker.TotalSeconds.ToString('0.000', $inv))
    Start-Sleep -Seconds 60
} else {
    throw "unknown ELAPSED_MODE $mode"
}
Stop-RunTimer
Close-RunTimer
exit 0
"""


def extract_braces(text, open_at):
    if text[open_at] != "{":
        raise AssertionError("expected '{' at %s" % open_at)
    i = open_at
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            i += 1
            while i < n:
                if text[i] == "'":
                    if i + 1 < n and text[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if c == '"':
            i += 1
            while i < n:
                if text[i] == "`" and i + 1 < n:
                    i += 2
                    continue
                if text[i] == '"':
                    if i + 1 < n and text[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[open_at:i + 1]
        i += 1
    raise AssertionError("unclosed brace")


def extract_function(text, signature):
    start = text.index(signature)
    open_at = text.index("{", start)
    return text[start:start + len(extract_braces(text, open_at)) + (open_at - start)]


def strip_comments(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            out.append(c)
            i += 1
            while i < n:
                out.append(text[i])
                if text[i] == "'":
                    if i + 1 < n and text[i + 1] == "'":
                        out.append(text[i + 1])
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def scriptblock(timer_fn):
    marker = "$null = $ps.AddScript("
    at = timer_fn.index(marker)
    open_at = timer_fn.index("{", at)
    return extract_braces(timer_fn, open_at)


def check_source(text):
    if "ConcurrentDictionary" in text:
        raise AssertionError("silence stamp uses ConcurrentDictionary")
    if "UtcNow" in text:
        raise AssertionError("silence interval uses UtcNow")
    if text.count("[Diagnostics.Stopwatch]::GetTimestamp()") != 3:
        raise AssertionError("GetTimestamp count is not init, record, and read")
    if text.count("[hashtable]::Synchronized") != 1:
        raise AssertionError("silence stamp is not one synchronized hashtable")
    if text.count("WaitOne(15000)") != 1:
        raise AssertionError("timer wake is no longer one 15-second WaitOne")
    if text.count("$script:LogChannelStamp['Stamp'] =") != 1:
        raise AssertionError("log-channel stamp is not updated in exactly one place")
    if text.count("2>&1 | ForEach-Object { Log") != 4:
        raise AssertionError("native output pipes into Log changed")
    for pipe in PIPES:
        if pipe not in text:
            raise AssertionError("missing existing log pipe: %s" % pipe)
    if PLANNED not in text:
        raise AssertionError("Start-RunTimer moved away from planned prewarm work")
    if "`r" in text[text.index("function Start-RunTimer"):text.index("function Exit-Script")]:
        raise AssertionError("timer uses a carriage return")

    raw_fn = extract_function(text, "function Add-LogRaw([string]$Text) {")
    if raw_fn.find("if (-not $script:LogReady) { return }") > raw_fn.find("Add-Content"):
        raise AssertionError("Add-LogRaw records before the LogReady check")
    recorded = raw_fn.find("Add-Content -LiteralPath $Log -Value $Text -Encoding UTF8")
    stamp = raw_fn.find("$script:LogChannelStamp['Stamp'] =")
    caught = raw_fn.find("} catch {")
    if not (0 <= recorded < stamp < caught):
        raise AssertionError("stamp updates before a line is recorded")

    timer = extract_function(text, "function Start-RunTimer {")
    if timer.find("[hashtable]::Synchronized") > timer.find("Write-RunStatus 'In progress...'"):
        raise AssertionError("In progress... is logged before the stamp exists")
    block = scriptblock(timer)
    if PARAM not in block:
        raise AssertionError("timer runspace does not receive the stamp argument")
    if ADD_ARGUMENT not in timer:
        raise AssertionError("stamp is not passed with AddArgument")
    code = strip_comments(block)
    if "Add-LogRaw" in code:
        raise AssertionError("Elapsed goes through Add-LogRaw and would reset silence")
    if "['Stamp'] =" in code or ".Stamp =" in code:
        raise AssertionError("Elapsed loop writes the silence stamp")
    if code.count("$channelStamp['Stamp']") != 1:
        raise AssertionError("timer does not read the shared stamp once")
    if "[Diagnostics.Stopwatch]::Frequency" not in code:
        raise AssertionError("silence interval does not use Stopwatch frequency")
    if "[Diagnostics.Stopwatch]::GetTimestamp()" not in code:
        raise AssertionError("silence interval does not use the monotonic counter")
    if code.count(GATE) != 1:
        raise AssertionError("Elapsed is no longer gated on 30 seconds of silence")
    gate_at = code.index(GATE)
    gate = extract_braces(code, code.index("{", gate_at))
    if code.count("Write-Host $text") != 1 or "Write-Host $text" not in gate:
        raise AssertionError("Elapsed is printed on a wake that is not silent")
    if "Add-Content -LiteralPath $logPath -Value $text -Encoding UTF8" not in gate:
        raise AssertionError("Elapsed is not appended to the existing run log")
    if "$elapsed = (Get-Date) - $startedAt" not in gate:
        raise AssertionError("Elapsed display no longer uses the timer start")
    if "if ($elapsed.Ticks -lt 0) { $elapsed = [TimeSpan]::Zero }" not in gate:
        raise AssertionError("negative elapsed guard was removed")
    if ELAPSED_TEXT not in gate:
        raise AssertionError("Elapsed display format changed")
    if "ETA" in timer or "percent" in timer.lower():
        raise AssertionError("timer grew a percentage or ETA")
    print("source: silence gate, shared stamp, Elapsed does not reset it")


def elapsed_value(line):
    parts = line.split(":", 1)[1].strip().split(":")
    if len(parts) != 3:
        raise AssertionError("bad Elapsed line: %s" % line)
    hours, minutes, seconds = (int(part) for part in parts)
    return hours * 3600 + minutes * 60 + seconds


def elapsed_lines(text):
    found = []
    for line in text.splitlines():
        if line.count("Elapsed:") > 1:
            raise AssertionError("more than one Elapsed on a line: %s" % line)
        if line.startswith("Elapsed:"):
            found.append(line.strip())
    if text.count("Elapsed:") != len(found):
        raise AssertionError("Elapsed text is not one appended line each")
    return found


def console_elapsed(text):
    found = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Elapsed:"):
            found.append(stripped)
    if text.count("Elapsed:") != len(found):
        raise AssertionError("console Elapsed text is not one line each")
    return found


def lossy_text(raw):
    if not raw:
        return ""
    return raw.replace(b"\r\n", b"\n").decode("utf-8", errors="replace")


def screen_output(raw, stdout):
    # CRLF is a newline. A CR that remains after that fold is a same-line
    # overwrite, which is what the check is there to catch.
    norm = raw.replace(b"\r\n", b"\n")
    if b"\r" in norm:
        raise AssertionError("run log contains a bare CR (line overwrite?)")
    if "\r" in stdout.replace("\r\n", "\n"):
        raise AssertionError("console output contains a bare CR (line overwrite?)")
    log_text = norm.decode("utf-8-sig")
    return log_text, stdout.replace("\r\n", "\n")


def check_newlines():
    # Windows PowerShell 5.1 Add-Content -Encoding UTF8: UTF-8 BOM and CRLF.
    windows = (
        b"\xef\xbb\xbf"
        b"In progress...\r\n"
        b"Elapsed: 00:00:15\r\n"
        b"Elapsed: 00:00:30\r\n"
    )
    lf = b"In progress...\nElapsed: 00:00:15\nElapsed: 00:00:30\n"
    overwrite = b"Elapsed: 00:00:15\rElapsed: 00:00:30\r\n"
    lines = ["Elapsed: 00:00:15", "Elapsed: 00:00:30"]
    folded = windows.replace(b"\r\n", b"")
    # The real 5.1 log is BOM + CRLF and has no bare LF. That file still
    # contains CR, so a check of the raw bytes would always fail.
    if (not windows.startswith(b"\xef\xbb\xbf") or b"\r\n" not in windows
            or b"\n" in folded or b"\r" in folded):
        raise AssertionError("Windows fixture is not UTF-8 BOM + CRLF with no bare LF")
    for raw, console in (
        (windows, "In progress...\r\nElapsed: 00:00:15\r\nElapsed: 00:00:30\r\n"),
        (lf, "In progress...\nElapsed: 00:00:15\nElapsed: 00:00:30\n"),
    ):
        log_text, shown = screen_output(raw, console)
        if elapsed_lines(log_text) != lines or console_elapsed(shown) != lines:
            raise AssertionError("Elapsed lines were not separate appends")
    try:
        screen_output(overwrite, "Elapsed: 00:00:15\nElapsed: 00:00:30\n")
    except AssertionError as exc:
        if str(exc) != "run log contains a bare CR (line overwrite?)":
            raise
    else:
        raise AssertionError("bare CR overwrite was accepted")
    try:
        screen_output(lf, "Elapsed: 00:00:15\rElapsed: 00:00:30\r\n")
    except AssertionError as exc:
        if str(exc) != "console output contains a bare CR (line overwrite?)":
            raise
    else:
        raise AssertionError("console bare CR overwrite was accepted")
    print("newlines: CRLF+BOM and LF pass; a bare CR overwrite does not")


def fail(message, stdout, stderr, log_text):
    raise AssertionError(
        message
        + "\n--- stdout ---\n%s\n--- stderr ---\n%s\n--- log ---\n%s"
        % (stdout, stderr, log_text)
    )


def run_mode(script_text, mode):
    tmp = tempfile.mkdtemp(prefix="elapsed-%s-" % mode)
    log_path = Path(tmp) / "run.log"
    marker_path = Path(tmp) / "marker.txt"
    log_path.write_bytes(b"")
    script = Path(tmp) / "elapsed.ps1"
    script.write_text(script_text, encoding="utf-8", newline="\n")
    env = os.environ.copy()
    env["ELAPSED_MODE"] = mode
    env["ELAPSED_LOG"] = str(log_path)
    env["ELAPSED_MARKER"] = str(marker_path)
    proc = subprocess.Popen(
        [HOST, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        env=env,
        cwd=tmp,
    )
    return proc, log_path, marker_path


def finish(proc, log_path, timeout):
    try:
        stdout_b, stderr_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout_b, stderr_b = proc.communicate()
        raise AssertionError(
            "timed check exceeded %ss\n%s\n%s"
            % (timeout, lossy_text(stdout_b), lossy_text(stderr_b))
        )
    stdout = (stdout_b or b"").decode("utf-8", errors="replace")
    stderr = lossy_text(stderr_b)
    raw = log_path.read_bytes()
    norm = raw.replace(b"\r\n", b"\n")
    if b"\r" in norm:
        raise AssertionError("run log contains a bare CR (line overwrite?)")
    if "\r" in stdout.replace("\r\n", "\n"):
        raise AssertionError("console output contains a bare CR (line overwrite?)")
    log_text = norm.decode("utf-8-sig")
    stdout = stdout.replace("\r\n", "\n")
    return stdout, stderr, log_text


def channel_times(log_text):
    times = []
    for line in log_text.splitlines():
        if not line.endswith("  channel-active"):
            continue
        stamp = line.split("  ", 1)[0]
        hhmmss = stamp.split(" ")[1]
        hours, minutes, seconds = (int(part) for part in hhmmss.split(":"))
        times.append(hours * 3600 + minutes * 60 + seconds)
    return times


def check_active(stdout, stderr, log_text, code):
    if code != 0:
        fail("active run failed", stdout, stderr, log_text)
    if "In progress..." not in log_text or "In progress..." not in stdout:
        fail("active run did not record In progress...", stdout, stderr, log_text)
    times = channel_times(log_text)
    if len(times) < 40:
        fail("active run did not keep logging", stdout, stderr, log_text)
    span = times[-1] - times[0]
    if span < 60:
        fail("active logging spanned %ss, not 60" % span, stdout, stderr, log_text)
    gaps = [b - a for a, b in zip(times, times[1:])]
    if any(gap > 5 or gap < 0 for gap in gaps):
        fail("active log channel was not continuous: %s" % gaps, stdout, stderr, log_text)
    if elapsed_lines(log_text) or console_elapsed(stdout):
        fail("Elapsed printed during continuous log output", stdout, stderr, log_text)
    print("active: %ss of log output, 0 Elapsed lines" % span)


def check_silence(stdout, stderr, log_text, code, marker_path):
    if code != 0:
        fail("silence run failed", stdout, stderr, log_text)
    marker = float(marker_path.read_text(encoding="ascii").strip())
    logged = elapsed_lines(log_text)
    shown = console_elapsed(stdout)
    if logged != shown:
        fail("console Elapsed lines differ from the run log", stdout, stderr, log_text)
    if "In progress..." not in log_text:
        fail("silence run did not use the existing log", stdout, stderr, log_text)
    if sum(line.endswith("  channel-resumed") for line in log_text.splitlines()) != 1:
        fail("silence run did not resume the log channel once", stdout, stderr, log_text)
    values = [elapsed_value(line) for line in logged]
    pre = [value for value in values if value < marker - 3]
    if len(pre) < 3:
        fail("silence did not keep appending Elapsed: %s" % values, stdout, stderr, log_text)
    if not 28 <= pre[0] <= 42:
        fail("first Elapsed at %ss, not around 30" % pre[0], stdout, stderr, log_text)
    gaps = [b - a for a, b in zip(pre, pre[1:])]
    if any(gap < 12 or gap > 22 for gap in gaps):
        fail("silence Elapsed interval was not the 15s check: %s" % gaps, stdout, stderr, log_text)
    if pre[-1] < marker - 25:
        fail("Elapsed stopped while silence continued: %s" % values, stdout, stderr, log_text)
    early = [value for value in values if marker + 3 < value < marker + 27]
    if early:
        fail("Elapsed printed before silence reached 30s again: %s" % values, stdout, stderr, log_text)
    restarted = [value for value in values if marker + 27 <= value <= marker + 65]
    if not restarted:
        fail("no Elapsed after silence resumed: %s marker=%s" % (values, marker), stdout, stderr, log_text)
    print(
        "silence: Elapsed at %s; resumed at %.1fs; next at %s"
        % (",".join(str(value) for value in pre), marker, ",".join(str(value) for value in restarted))
    )


def load_harness(text):
    names = (
        "function Add-LogRaw([string]$Text) {",
        "function Write-RunStatus([string]$Text, [switch]$AlwaysShow) {",
        "function Log([string]$m) {",
        "function Stop-RunTimer {",
        "function Close-RunTimer {",
        "function Start-RunTimer {",
    )
    functions = "".join(extract_function(text, name) + "\n" for name in names)
    return HARNESS.replace("__FUNCTIONS__", functions)


def main():
    text = PS1.read_text(encoding="utf-8")
    check_source(text)
    check_newlines()
    if HOST is None:
        print(
            "SKIP: timed host/runspace checks were not run; "
            "pwsh and powershell.exe are not on PATH"
        )
        return
    script_text = load_harness(text)
    print("timed checks using %s" % HOST, flush=True)
    active, active_log, _active_marker = run_mode(script_text, "active")
    silence, silence_log, silence_marker = run_mode(script_text, "silence")
    try:
        active_out = finish(active, active_log, 120)
        check_active(active_out[0], active_out[1], active_out[2], active.returncode)
        silence_out = finish(silence, silence_log, 240)
        check_silence(
            silence_out[0], silence_out[1], silence_out[2], silence.returncode, silence_marker
        )
    finally:
        for proc in (active, silence):
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=15)
    print("elapsed silence reminder checks passed")


if __name__ == "__main__":
    main()
