# Hermes weak-net prewarm / optional update wrapper.
# Default and -PrewarmOnly only prepare objects and caches. They do not stop Hermes.
# -Apply is the opt-in update. Do not pass it unless that step has been authorized.
# -PauseOnExit is for hermes_update.bat and hermes_apply.bat. Each launcher
# already waits for a key before the window closes, and it prints the
# Completed/Stopped line itself.
# Log: <install>\hermes-weaknet-update.log
# Install root is the directory that contains bin\hermes.exe.
# A Hermes session sets HERMES_HOME to the profile directory; that is not the install root.

param(
    [switch]$PrewarmOnly,
    [switch]$Apply,
    [string]$InstallRoot = '',
    [string]$Branch = 'main',
    [int]$BatchSize = 800,
    [int]$Segment = 20,
    [switch]$PauseOnExit
)

$ErrorActionPreference = 'Continue'

# Direct runs print Completed or Stopped and exit. hermes_update.bat and
# hermes_apply.bat pass -PauseOnExit. Each prints that word on the same line
# as its existing exit prompt.
$script:CallerExitPrompt = [bool]$PauseOnExit
$script:LockHeld = $false
$script:LogReady = $false
$script:TimerCancel = $null
$script:TimerPs = $null
$script:TimerRunspace = $null
$script:TimerHandle = $null
$script:TimerClosed = $false
$script:LogMutex = New-Object System.Threading.Mutex -ArgumentList @($false)
# Last Add-LogRaw monotonic stamp. Null until Start-RunTimer.
# The timer runspace reads it. Not a measure of process activity.
$script:LogChannelStamp = $null
$global:HermesWeaknetTimerCancel = $null
# Wake the timer if the process is leaving without Exit-Script, including Ctrl+C.
# Signaling only. This does not print Completed or Stopped.
try {
    Register-EngineEvent -SourceIdentifier PowerShell.Exiting -Action {
        try {
            $c = $global:HermesWeaknetTimerCancel
            if ($null -ne $c) { [void]$c.Set() }
        } catch {}
    } | Out-Null
} catch {}

function Add-LogRaw([string]$Text) {
    if (-not $script:LogReady) { return }
    $acquired = $false
    try {
        if ($script:LogMutex) {
            try {
                $acquired = $script:LogMutex.WaitOne(2000)
            } catch [System.Threading.AbandonedMutexException] {
                $acquired = $true
            }
        }
        Add-Content -LiteralPath $Log -Value $Text -Encoding UTF8
        # The line was recorded on the wrapper log channel. Restart the
        # silence interval. This does not describe the rest of the process.
        # Elapsed does not call this function.
        if ($null -ne $script:LogChannelStamp) {
            $script:LogChannelStamp['Stamp'] = [int64][Diagnostics.Stopwatch]::GetTimestamp()
        }
    } catch {
    } finally {
        if ($acquired) {
            try { [void]$script:LogMutex.ReleaseMutex() } catch {}
        }
    }
}

function Write-RunStatus([string]$Text, [switch]$AlwaysShow) {
    if ($AlwaysShow -or -not $script:CallerExitPrompt) {
        Write-Host $Text
    }
    Add-LogRaw $Text
}

function Log([string]$m) {
    $line = "{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m
    Write-Host $line
    Add-LogRaw $line
}

function Stop-RunTimer {
    if ($script:TimerCancel) {
        try { [void]$script:TimerCancel.Set() } catch {}
    }
}

function Close-RunTimer {
    Stop-RunTimer
    if ($script:TimerClosed) { return }
    $script:TimerClosed = $true
    $handle = $script:TimerHandle
    $ps = $script:TimerPs
    $rs = $script:TimerRunspace
    $script:TimerHandle = $null
    $script:TimerPs = $null
    $script:TimerRunspace = $null
    if ($ps -and $handle) {
        try { $null = $ps.EndInvoke($handle) } catch {}
    }
    if ($ps) {
        try { $ps.Dispose() } catch {}
    }
    if ($rs) {
        try { $rs.Close() } catch {}
        try { $rs.Dispose() } catch {}
    }
}

function Start-RunTimer {
    if ($script:TimerPs) { return }
    $script:RunStartedAt = Get-Date
    # Shared with the timer runspace. Add-LogRaw replaces Stamp after it
    # records a line. The silence interval uses this counter, not wall-clock
    # ticks, because a clock step can jump. Printed Elapsed still uses
    # $script:RunStartedAt.
    $script:LogChannelStamp = [hashtable]::Synchronized(@{
        Stamp = [int64][Diagnostics.Stopwatch]::GetTimestamp()
    })
    # Wall-clock feedback only. Not a measure of network or work progress.
    Write-RunStatus 'In progress...' -AlwaysShow
    $rs = $null
    $ps = $null
    try {
        $script:TimerCancel = New-Object System.Threading.ManualResetEvent -ArgumentList @($false)
        $global:HermesWeaknetTimerCancel = $script:TimerCancel
        # Share this host so elapsed lines use Write-Host, like other wrapper lines.
        # A runspace without this host does not deliver Write-Host to the console.
        $rs = [runspacefactory]::CreateRunspace($Host)
        $rs.Open()
        $ps = [powershell]::Create()
        $ps.Runspace = $rs
        $null = $ps.AddScript({
            param($cancel, $startedAt, $logPath, $mutex, $channelStamp)
            # Wake about every 15 seconds. Append Elapsed only when the
            # wrapper log channel has had no new line for 30 seconds.
            # While that continues, later wakes keep appending Elapsed.
            # A new line on that channel starts the 30 seconds again.
            # When that channel has been silent for the threshold, this
            # appends a wait-time hint. It does not say the whole program
            # is inactive. Native output that never enters the channel is
            # not observed. Do not store a new stamp in this loop.
            # Elapsed is not a log-channel line, and storing one would
            # make continued silence print every 30 seconds.
            $frequency = [decimal][Diagnostics.Stopwatch]::Frequency
            $silenceLimit = [decimal]::Multiply([decimal]30, $frequency)
            try {
                while ($true) {
                    $signaled = $false
                    try { $signaled = $cancel.WaitOne(15000) } catch { break }
                    if ($signaled) { break }
                    try { if ($cancel.WaitOne(0)) { break } } catch { break }
                    # Monotonic counter, not [DateTime] ticks. Decimal
                    # subtraction keeps the low bits of a large counter.
                    $last = [int64]$channelStamp['Stamp']
                    $now = [Diagnostics.Stopwatch]::GetTimestamp()
                    $silentFor = [decimal]::Subtract([decimal]$now, [decimal]$last)
                    if ([decimal]::Compare($silentFor, $silenceLimit) -ge 0) {
                        $elapsed = (Get-Date) - $startedAt
                        if ($elapsed.Ticks -lt 0) { $elapsed = [TimeSpan]::Zero }
                        $text = 'Elapsed: {0:00}:{1:00}:{2:00}' -f [int][math]::Floor($elapsed.TotalHours), $elapsed.Minutes, $elapsed.Seconds
                        try { Write-Host $text } catch {}
                        $acquired = $false
                        try {
                            if ($mutex) {
                                try {
                                    $acquired = $mutex.WaitOne(2000)
                                } catch [System.Threading.AbandonedMutexException] {
                                    $acquired = $true
                                }
                            }
                            Add-Content -LiteralPath $logPath -Value $text -Encoding UTF8
                        } catch {
                        } finally {
                            if ($acquired) {
                                try { [void]$mutex.ReleaseMutex() } catch {}
                            }
                        }
                    }
                }
            } catch {}
        }).AddArgument($script:TimerCancel).AddArgument($script:RunStartedAt).AddArgument($Log).AddArgument($script:LogMutex).AddArgument($script:LogChannelStamp)
        $script:TimerRunspace = $rs
        $script:TimerPs = $ps
        $script:TimerHandle = $ps.BeginInvoke()
    } catch {
        Write-Host 'Elapsed timer could not start. The run will continue.'
        Add-LogRaw 'Elapsed timer could not start. The run will continue.'
        if ($ps) { try { $ps.Dispose() } catch {} }
        if ($rs) {
            try { $rs.Close() } catch {}
            try { $rs.Dispose() } catch {}
        }
        $script:TimerPs = $null
        $script:TimerRunspace = $null
        $script:TimerHandle = $null
        $script:TimerClosed = $true
    }
}

function Exit-Script {
    param(
        [Parameter(Position = 0)]
        $Code = 1,
        [switch]$Completed
    )
    $exitCode = 1
    if ($null -ne $Code -and ("$Code" -match '^-?\d+$')) {
        $exitCode = [int]$Code
    }
    if ($Completed -and $exitCode -ne 0) {
        $Completed = $false
    }
    Stop-RunTimer
    Close-RunTimer
    if ($script:LockHeld) {
        Remove-Item -LiteralPath $Lock -ErrorAction SilentlyContinue
        $script:LockHeld = $false
    }
    if ($Completed) {
        Write-RunStatus 'Completed.'
    } else {
        Write-RunStatus 'Stopped.'
    }
    exit $exitCode
}

if ($PrewarmOnly -and $Apply) {
    Write-Host 'Refusing: -PrewarmOnly and -Apply together.'
    Exit-Script 1
}

function Test-HermesInstall([string]$dir) {
    if (-not $dir) { return $false }
    return (Test-Path -LiteralPath (Join-Path $dir 'bin\hermes.exe'))
}

$HermesHome = $null
$ProfileHome = $env:HERMES_HOME
if ($InstallRoot) {
    if (-not (Test-HermesInstall $InstallRoot)) {
        Write-Host 'ERROR: -InstallRoot must be the directory that contains bin\hermes.exe. Do not pass the profile directory, and do not edit this script.'
        Exit-Script 1
    }
    $HermesHome = $InstallRoot
} elseif (Test-HermesInstall $ProfileHome) {
    $HermesHome = $ProfileHome
} elseif ($ProfileHome -match '\\profiles\\[^\\]+$') {
    $up = Split-Path -Parent (Split-Path -Parent $ProfileHome)
    if (Test-HermesInstall $up) { $HermesHome = $up }
}
if (-not $HermesHome) {
    $fallback = Join-Path $env:LOCALAPPDATA 'hermes'
    if (Test-HermesInstall $fallback) { $HermesHome = $fallback }
}
if (-not $HermesHome) {
    Write-Host 'ERROR: bin\hermes.exe not found under %LOCALAPPDATA%\hermes. Pass -InstallRoot as the directory that contains the CLI. Do not set HERMES_HOME to the profile directory, and do not copy this script into the install root.'
    Exit-Script 1
}
$Root      = Join-Path $HermesHome 'hermes-agent'
$ToolsDir  = Join-Path $HermesHome 'tools'
$HermesCli = Join-Path $HermesHome 'bin\hermes.exe'
$Exe       = Join-Path $Root 'apps\desktop\release\win-unpacked\Hermes.exe'
$Log       = Join-Path $HermesHome 'hermes-weaknet-update.log'
$Lock      = Join-Path $HermesHome 'hermes-weaknet-update.lock'

$FactsPath = Join-Path $ToolsDir 'facts.json'
$PyExe = $null
$GitExe = $null
if (Test-Path -LiteralPath $FactsPath) {
    try {
        $factsObj = Get-Content -LiteralPath $FactsPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $pyEntry = $factsObj.packages.python.entry
        if ($pyEntry) {
            $candPy = Join-Path (Join-Path $ToolsDir $pyEntry) 'python.exe'
            if (Test-Path -LiteralPath $candPy) { $PyExe = $candPy }
        }
        $gitEntry = $factsObj.packages.git.entry
        if ($gitEntry) {
            $candGit = Join-Path (Join-Path $ToolsDir $gitEntry) 'cmd\git.exe'
            if (Test-Path -LiteralPath $candGit) { $GitExe = $candGit }
        }
    } catch {}
}
if (-not $PyExe) {
    $foundPy = Get-ChildItem -Path (Join-Path $ToolsDir 'python-*\python.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if ($foundPy) { $PyExe = $foundPy.FullName }
}
if (-not $GitExe) {
    $foundGit = Get-ChildItem -Path (Join-Path $ToolsDir 'git-*\cmd\git.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if ($foundGit) { $GitExe = $foundGit.FullName } else { $GitExe = 'git' }
}
if ($PyExe) { $Env:PATH = (Split-Path -Parent $PyExe) + ';' + $Env:PATH }
if ($GitExe -and ($GitExe -ne 'git')) { $Env:PATH = (Split-Path -Parent $GitExe) + ';' + $Env:PATH }

$GitMirrors = @(
    'https://gh-proxy.com/https://github.com/',
    'https://ghproxy.net/https://github.com/'
)
$PypiMirror = 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple/'
$NpmMirror  = 'https://registry.npmmirror.com/'
$ElectronMirror = 'https://cdn.npmmirror.com/binaries/electron/'
$ElectronBuilderMirror = 'https://cdn.npmmirror.com/binaries/'

Set-Content -LiteralPath $Log -Value ("==== hermes-weaknet-update " + (Get-Date) + " (PrewarmOnly=$PrewarmOnly Apply=$Apply) ====") -Encoding UTF8
$script:LogReady = $true
Log "=== start (Root=$Root) ==="
if ($ProfileHome -and ($ProfileHome -ne $HermesHome)) {
    Log "HERMES_HOME is a profile directory, not the install root. Using $HermesHome"
}
Log "toolchain: Python=$PyExe | Git=$GitExe"

if (-not (Test-Path -LiteralPath $HermesCli)) {
    Log "ERROR: missing $HermesCli"
    Exit-Script 1
}
if (-not $PyExe -or -not (Test-Path -LiteralPath $PyExe)) {
    Log "ERROR: PM Python not found under $ToolsDir"
    Exit-Script 1
}

$script:LockHeld = $false
if (Test-Path -LiteralPath $Lock) {
    $oldPid = (Get-Content -LiteralPath $Lock -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($oldPid -match '^\d+$') {
        $alive = Get-Process -Id ([int]$oldPid) -ErrorAction SilentlyContinue
        if ($alive) {
            Log "ERROR: another instance is running (pid $oldPid). Stop."
            Exit-Script 9
        }
    }
    Log "stale lock removed"
    Remove-Item -LiteralPath $Lock -Force -ErrorAction SilentlyContinue
}
Set-Content -LiteralPath $Lock -Value "$PID" -Encoding ASCII
$script:LockHeld = $true

$pyPrewarm = @'
import os, sys, time, json, hashlib, tempfile, subprocess, urllib.request
from pathlib import Path

repo = Path(sys.argv[1])
branch = sys.argv[2]
batch_size = int(sys.argv[3])
segment = int(sys.argv[4])
sys.path.insert(0, str(repo))

target_ref = f"refs/remotes/origin/{branch}"
checkpoint_ref = "refs/prewarm/checkpoint"
mirrors = [
    "https://gh-proxy.com/https://github.com/NousResearch/hermes-agent.git",
    "https://ghproxy.net/https://github.com/NousResearch/hermes-agent.git",
]
api_bases = [
    "https://gh-proxy.com/https://api.github.com/",
    "https://ghproxy.net/https://api.github.com/",
    "https://api.github.com/",
]
fetch_env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never")

def have(sha):
    r = subprocess.run(
        ["git", "-C", str(repo), "--no-lazy-fetch", "cat-file", "-e", sha],
        capture_output=True,
    )
    return r.returncode == 0

def _run_git(cmd, timeout, env, require_job=False):
    # Shared by the short ls-remote pin and the fetch backstop.
    # require_job is only the pin path. Fetch leaves it false and keeps
    # its own fallback. The pin path does not resume a process the job
    # does not own, and it does not report a timeout while that tree
    # may still be alive.
    timeout_s = timeout
    import os
    import subprocess
    import time

    tree_alive = "a0 fetch tree still alive"

    def _run_posix():
        import signal

        def _stat_fields(pid):
            try:
                with open("/proc/%s/stat" % pid, "r", encoding="utf-8") as fh:
                    stat = fh.read()
            except OSError:
                return None
            cut = stat.rfind(")")
            if cut < 0:
                return None
            fields = stat[cut + 2:].split()
            if len(fields) < 20:
                return None
            return fields

        def _pid_start(pid):
            fields = _stat_fields(pid)
            if not fields:
                return None
            return fields[19]

        def _descendants(pid):
            try:
                names = os.listdir("/proc")
            except OSError:
                return []
            children = {}
            for name in names:
                if not name.isdigit():
                    continue
                child = int(name)
                fields = _stat_fields(child)
                if not fields:
                    continue
                try:
                    ppid = int(fields[1])
                except ValueError:
                    continue
                children.setdefault(ppid, []).append(child)
            out = []
            stack = list(children.get(pid, []))
            seen = set()
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                out.append(cur)
                stack.extend(children.get(cur, []))
            return out

        def _pids_with_pgrp(pgid):
            found = []
            try:
                names = os.listdir("/proc")
            except OSError:
                return found
            for name in names:
                if not name.isdigit():
                    continue
                pid = int(name)
                fields = _stat_fields(pid)
                if not fields:
                    continue
                try:
                    if int(fields[2]) == pgid:
                        found.append(pid)
                except ValueError:
                    continue
            return found

        def _alive(pid, ident):
            return ident is not None and _pid_start(pid) == ident

        def _kill_tree(proc):
            # Snapshot before the signal. A child that has left the process
            # group is still a descendant here, and killpg will not see it.
            idents = {}
            leader = _pid_start(proc.pid)
            if leader is not None:
                idents[proc.pid] = leader
            for pid in _descendants(proc.pid):
                ident = _pid_start(pid)
                if ident is not None:
                    idents[pid] = ident
            my_pid = os.getpid()
            try:
                my_pgid = os.getpgrp()
            except OSError:
                my_pgid = None
            pgid = None
            if _alive(proc.pid, idents.get(proc.pid)):
                try:
                    pgid = os.getpgid(proc.pid)
                except ProcessLookupError:
                    pgid = None
            if pgid and pgid > 1 and pgid != my_pgid:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            for pid, ident in list(idents.items()):
                if pid in (0, 1, my_pid) or not _alive(pid, ident):
                    continue
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if pgid and pgid > 1 and pgid != my_pgid:
                for pid in _pids_with_pgrp(pgid):
                    if pid in idents or pid in (0, 1, my_pid):
                        continue
                    ident = _pid_start(pid)
                    if ident is None:
                        continue
                    idents[pid] = ident
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            except Exception:
                proc.poll()

            def _wait_gone(seconds):
                deadline = time.time() + seconds
                while time.time() < deadline:
                    proc.poll()
                    if not any(_alive(pid, ident) for pid, ident in idents.items()):
                        return True
                    time.sleep(0.05)
                return False

            if not _wait_gone(30):
                for pid, ident in list(idents.items()):
                    if pid in (0, 1, my_pid) or not _alive(pid, ident):
                        continue
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if not _wait_gone(15) and any(
                    _alive(pid, ident) for pid, ident in idents.items()
                ):
                    raise RuntimeError(tree_alive)

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        try:
            try:
                stdout, stderr = proc.communicate(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                if proc.poll() is not None:
                    stdout, stderr = proc.communicate()
                    return subprocess.CompletedProcess(
                        cmd, proc.returncode, stdout or b"", stderr or b"",
                    )
                _kill_tree(proc)
                raise subprocess.TimeoutExpired(cmd, timeout_s) from None
            return subprocess.CompletedProcess(
                cmd, proc.returncode, stdout or b"", stderr or b"",
            )
        finally:
            if proc.poll() is None:
                try:
                    _kill_tree(proc)
                except Exception:
                    try:
                        os.kill(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    proc.poll()

    def _run_windows():
        import ctypes

        DWORD = ctypes.c_uint32
        WORD = ctypes.c_uint16
        BOOL = ctypes.c_int
        HANDLE = ctypes.c_void_p
        ULONG_PTR = ctypes.c_size_t
        SIZE_T = ctypes.c_size_t
        LPWSTR = ctypes.c_wchar_p
        BYTE = ctypes.c_ubyte
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        WAIT_OBJECT_0 = 0
        WAIT_TIMEOUT = 0x102
        STILL_ACTIVE = 259
        CREATE_SUSPENDED = 0x4
        CREATE_UNICODE_ENVIRONMENT = 0x400
        STARTF_USESTDHANDLES = 0x100
        HANDLE_FLAG_INHERIT = 0x1
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_TERMINATE = 0x1
        GENERIC_READ = 0x80000000
        OPEN_EXISTING = 3
        TH32CS_SNAPPROCESS = 0x2

        class FILETIME(ctypes.Structure):
            _fields_ = [
                ("dwLowDateTime", DWORD),
                ("dwHighDateTime", DWORD),
            ]

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("nLength", DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", BOOL),
            ]

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", DWORD),
                ("lpReserved", LPWSTR),
                ("lpDesktop", LPWSTR),
                ("lpTitle", LPWSTR),
                ("dwX", DWORD),
                ("dwY", DWORD),
                ("dwXSize", DWORD),
                ("dwYSize", DWORD),
                ("dwXCountChars", DWORD),
                ("dwYCountChars", DWORD),
                ("dwFillAttribute", DWORD),
                ("dwFlags", DWORD),
                ("wShowWindow", WORD),
                ("cbReserved2", WORD),
                ("lpReserved2", ctypes.POINTER(BYTE)),
                ("hStdInput", HANDLE),
                ("hStdOutput", HANDLE),
                ("hStdError", HANDLE),
            ]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", HANDLE),
                ("hThread", HANDLE),
                ("dwProcessId", DWORD),
                ("dwThreadId", DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", DWORD),
                ("MinimumWorkingSetSize", SIZE_T),
                ("MaximumWorkingSetSize", SIZE_T),
                ("ActiveProcessLimit", DWORD),
                ("Affinity", ULONG_PTR),
                ("PriorityClass", DWORD),
                ("SchedulingClass", DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", SIZE_T),
                ("JobMemoryLimit", SIZE_T),
                ("PeakProcessMemoryUsed", SIZE_T),
                ("PeakJobMemoryUsed", SIZE_T),
            ]

        class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("TotalUserTime", ctypes.c_int64),
                ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64),
                ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", DWORD),
                ("TotalProcesses", DWORD),
                ("ActiveProcesses", DWORD),
                ("TotalTerminatedProcesses", DWORD),
            ]

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", DWORD),
                ("cntUsage", DWORD),
                ("th32ProcessID", DWORD),
                ("th32DefaultHeapID", ULONG_PTR),
                ("th32ModuleID", DWORD),
                ("cntThreads", DWORD),
                ("th32ParentProcessID", DWORD),
                ("pcPriClassBase", ctypes.c_int32),
                ("dwFlags", DWORD),
                ("szExeFile", ctypes.c_uint16 * 260),
            ]

        def _set(fn, args, restype):
            fn.argtypes = args
            fn.restype = restype

        _set(kernel32.CloseHandle, [HANDLE], BOOL)
        _set(kernel32.WaitForSingleObject, [HANDLE, DWORD], DWORD)
        _set(kernel32.CreateJobObjectW, [ctypes.c_void_p, LPWSTR], HANDLE)
        _set(kernel32.SetInformationJobObject, [HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD], BOOL)
        _set(kernel32.AssignProcessToJobObject, [HANDLE, HANDLE], BOOL)
        _set(kernel32.TerminateJobObject, [HANDLE, ctypes.c_uint], BOOL)
        _set(
            kernel32.QueryInformationJobObject,
            [HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD, ctypes.c_void_p],
            BOOL,
        )
        _set(kernel32.CreatePipe, [ctypes.POINTER(HANDLE), ctypes.POINTER(HANDLE), ctypes.c_void_p, DWORD], BOOL)
        _set(kernel32.SetHandleInformation, [HANDLE, DWORD, DWORD], BOOL)
        _set(kernel32.CreateFileW, [LPWSTR, DWORD, DWORD, ctypes.c_void_p, DWORD, DWORD, HANDLE], HANDLE)
        _set(
            kernel32.CreateProcessW,
            [
                LPWSTR, LPWSTR, ctypes.c_void_p, ctypes.c_void_p, BOOL, DWORD,
                ctypes.c_void_p, LPWSTR, ctypes.POINTER(STARTUPINFOW),
                ctypes.POINTER(PROCESS_INFORMATION),
            ],
            BOOL,
        )
        _set(kernel32.ResumeThread, [HANDLE], DWORD)
        _set(kernel32.TerminateProcess, [HANDLE, DWORD], BOOL)
        _set(kernel32.GetExitCodeProcess, [HANDLE, ctypes.POINTER(DWORD)], BOOL)
        _set(kernel32.OpenProcess, [DWORD, BOOL, DWORD], HANDLE)
        _set(
            kernel32.GetProcessTimes,
            [
                HANDLE, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
                ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
            ],
            BOOL,
        )
        _set(kernel32.PeekNamedPipe, [
            HANDLE, ctypes.c_void_p, DWORD, ctypes.POINTER(DWORD),
            ctypes.POINTER(DWORD), ctypes.POINTER(DWORD),
        ], BOOL)
        _set(kernel32.ReadFile, [HANDLE, ctypes.c_void_p, DWORD, ctypes.POINTER(DWORD), ctypes.c_void_p], BOOL)
        _set(kernel32.CreateToolhelp32Snapshot, [DWORD, DWORD], HANDLE)
        _set(kernel32.Process32FirstW, [HANDLE, ctypes.POINTER(PROCESSENTRY32W)], BOOL)
        _set(kernel32.Process32NextW, [HANDLE, ctypes.POINTER(PROCESSENTRY32W)], BOOL)

        def _invalid(handle):
            if not handle:
                return True
            if isinstance(handle, ctypes.c_void_p):
                value = handle.value
                if value is None:
                    return True
            elif isinstance(handle, (bytes, bytearray)):
                value = int.from_bytes(bytes(handle)[:8], "little")
            else:
                value = int(handle)
            return value in (-1, ctypes.c_void_p(-1).value)

        def _close(handle):
            if handle and not _invalid(handle):
                try:
                    kernel32.CloseHandle(handle)
                except Exception:
                    pass

        def _creation(handle):
            created = FILETIME()
            other = FILETIME()
            ok = kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(other),
                ctypes.byref(other), ctypes.byref(other),
            )
            if not ok:
                return None
            return (int(created.dwHighDateTime), int(created.dwLowDateTime))

        def _open_match(pid, ident, access):
            handle = kernel32.OpenProcess(access, False, pid)
            if _invalid(handle):
                return None
            if _creation(handle) != ident:
                _close(handle)
                return None
            return handle

        def _running(pid, ident):
            handle = _open_match(
                pid, ident, PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE,
            )
            if not handle:
                return False
            code = DWORD()
            try:
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return int(code.value) == STILL_ACTIVE
            finally:
                _close(handle)

        def _terminate_match(pid, ident):
            handle = _open_match(
                pid, ident, PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE,
            )
            if not handle:
                return
            try:
                code = DWORD()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and int(code.value) == STILL_ACTIVE:
                    kernel32.TerminateProcess(handle, 1)
            finally:
                _close(handle)

        def _job_active(job):
            if not job:
                return None
            info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
            ok = kernel32.QueryInformationJobObject(
                job, 1, ctypes.byref(info), ctypes.sizeof(info), None,
            )
            if not ok:
                return None
            return int(info.ActiveProcesses)

        def _root_done(process):
            return kernel32.WaitForSingleObject(process, 0) == WAIT_OBJECT_0

        def _confirmed_gone(job, process, root_pid, root_ident):
            # A job's active-process count is the whole tree, including
            # children spawned after the first pid snapshot. Without that
            # count, a fresh toolhelp walk is required; a failed walk is
            # not treated as an empty tree.
            if not process or not _root_done(process):
                return False
            if job:
                active = _job_active(job)
                if active == 0:
                    return True
                if active is not None:
                    return False
            idents, listed = _snapshot(root_pid, root_ident)
            if not listed:
                return False
            return not any(_running(pid, ident) for pid, ident in idents.items())

        def _snapshot(root_pid, root_ident):
            idents = {}
            if root_ident is not None:
                idents[int(root_pid)] = root_ident
            snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if _invalid(snap):
                return idents, False
            entries = []
            try:
                ent = PROCESSENTRY32W()
                ent.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                ok = kernel32.Process32FirstW(snap, ctypes.byref(ent))
                if not ok:
                    return idents, False
                while ok:
                    entries.append((int(ent.th32ProcessID), int(ent.th32ParentProcessID)))
                    ok = kernel32.Process32NextW(snap, ctypes.byref(ent))
            finally:
                _close(snap)
            children = {}
            for pid, ppid in entries:
                children.setdefault(ppid, []).append(pid)
            stack = list(children.get(int(root_pid), []))
            seen = set()
            while stack:
                pid = stack.pop()
                if pid in seen:
                    continue
                seen.add(pid)
                handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if not _invalid(handle):
                    ident = _creation(handle)
                    _close(handle)
                    if ident is not None:
                        idents[pid] = ident
                stack.extend(children.get(pid, []))
            return idents, True

        def _drain(handle, parts):
            if _invalid(handle):
                return
            held = sum(len(part) for part in parts)
            cap = 1024 * 1024
            for _ in range(64):
                avail = DWORD()
                ok = kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None)
                if not ok or int(avail.value) == 0:
                    return
                buf = ctypes.create_string_buffer(int(avail.value))
                got = DWORD()
                ok = kernel32.ReadFile(handle, buf, int(avail.value), ctypes.byref(got), None)
                if not ok or int(got.value) == 0:
                    return
                chunk = buf.raw[:int(got.value)]
                if held < cap:
                    parts.append(chunk)
                    held += len(chunk)

        def _taskkill(pid):
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True, timeout=20,
                )
            except Exception:
                pass

        state = {
            "job": None,
            "in_job": False,
            "process": None,
            "thread": None,
            "out_r": None,
            "err_r": None,
            "out_w": None,
            "err_w": None,
            "nul": None,
            "resumed": False,
        }

        def _cleanup():
            process = state.get("process")
            try:
                if process and kernel32.WaitForSingleObject(process, 0) != WAIT_OBJECT_0:
                    if state.get("in_job") and state.get("job"):
                        kernel32.TerminateJobObject(state["job"], 1)
                    else:
                        kernel32.TerminateProcess(process, 1)
            except Exception:
                pass
            for key in ("thread", "process", "job", "out_r", "err_r", "out_w", "err_w", "nul"):
                _close(state.get(key))
                state[key] = None

        try:
            sa = SECURITY_ATTRIBUTES()
            sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
            sa.bInheritHandle = True

            def _pipe():
                read_h = HANDLE()
                write_h = HANDLE()
                if not kernel32.CreatePipe(ctypes.byref(read_h), ctypes.byref(write_h), ctypes.byref(sa), 0):
                    raise OSError(ctypes.get_last_error(), "CreatePipe failed")
                if not kernel32.SetHandleInformation(read_h, HANDLE_FLAG_INHERIT, 0):
                    raise OSError(ctypes.get_last_error(), "SetHandleInformation failed")
                return read_h, write_h

            state["out_r"], state["out_w"] = _pipe()
            state["err_r"], state["err_w"] = _pipe()
            state["nul"] = kernel32.CreateFileW(
                "NUL", GENERIC_READ, 3, ctypes.byref(sa), OPEN_EXISTING, 0, None,
            )
            if _invalid(state["nul"]):
                raise OSError(ctypes.get_last_error(), "CreateFileW NUL failed")

            state["job"] = kernel32.CreateJobObjectW(None, None)
            if not _invalid(state["job"]):
                limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                kernel32.SetInformationJobObject(
                    state["job"], 9, ctypes.byref(limits), ctypes.sizeof(limits),
                )
            else:
                state["job"] = None
            if require_job and not state["job"]:
                raise RuntimeError("a0 pin job unavailable")

            items = []
            for key, value in env.items():
                text_key = str(key)
                text_val = str(value)
                if not text_key or "\0" in text_key or "\0" in text_val:
                    continue
                items.append((text_key, text_val))
            items.sort(key=lambda kv: kv[0].upper())
            env_buf = ctypes.create_unicode_buffer(
                "\0".join("%s=%s" % (key, value) for key, value in items) + "\0\0"
            )
            cmd_buf = ctypes.create_unicode_buffer(subprocess.list2cmdline(list(cmd)))
            si = STARTUPINFOW()
            si.cb = ctypes.sizeof(STARTUPINFOW)
            si.dwFlags = STARTF_USESTDHANDLES
            si.hStdInput = state["nul"]
            si.hStdOutput = state["out_w"]
            si.hStdError = state["err_w"]
            pi = PROCESS_INFORMATION()
            # Suspended until the job assignment sticks, so git cannot spawn
            # index-pack or git-remote-https outside the job.
            created = kernel32.CreateProcessW(
                None,
                cmd_buf,
                None,
                None,
                True,
                CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
                ctypes.addressof(env_buf),
                None,
                ctypes.byref(si),
                ctypes.byref(pi),
            )
            if not created:
                raise OSError(ctypes.get_last_error(), "CreateProcessW failed", cmd[0])
            state["process"] = pi.hProcess
            state["thread"] = pi.hThread
            state["pid"] = int(pi.dwProcessId)
            if state["job"] and kernel32.AssignProcessToJobObject(state["job"], state["process"]):
                state["in_job"] = True
            if require_job and not state["in_job"]:
                # Still suspended, so it has no descendants. Do not resume.
                kernel32.TerminateProcess(state["process"], 1)
                kernel32.WaitForSingleObject(state["process"], 5000)
                if kernel32.WaitForSingleObject(state["process"], 0) != WAIT_OBJECT_0:
                    raise RuntimeError("a0 pin tree still alive")
                raise RuntimeError("a0 pin job unavailable")
            resumed = kernel32.ResumeThread(state["thread"])
            if int(resumed) == 0xFFFFFFFF:
                raise OSError(ctypes.get_last_error(), "ResumeThread failed")
            state["resumed"] = True
            _close(state["thread"])
            state["thread"] = None
            _close(state["out_w"])
            state["out_w"] = None
            _close(state["err_w"])
            state["err_w"] = None
            _close(state["nul"])
            state["nul"] = None

            out_parts = []
            err_parts = []
            deadline = time.time() + timeout_s
            timed_out = False
            while True:
                _drain(state["out_r"], out_parts)
                _drain(state["err_r"], err_parts)
                now = time.time()
                if now >= deadline:
                    timed_out = True
                    break
                slice_ms = max(1, int(min(0.2, deadline - now) * 1000))
                waited = kernel32.WaitForSingleObject(state["process"], slice_ms)
                if int(waited) == WAIT_OBJECT_0:
                    break
                if int(waited) != WAIT_TIMEOUT:
                    raise OSError(ctypes.get_last_error(), "WaitForSingleObject failed")
            for _ in range(8):
                before = sum(len(part) for part in out_parts) + sum(len(part) for part in err_parts)
                _drain(state["out_r"], out_parts)
                _drain(state["err_r"], err_parts)
                after = sum(len(part) for part in out_parts) + sum(len(part) for part in err_parts)
                if after == before:
                    break
            if not timed_out:
                code = DWORD()
                if not kernel32.GetExitCodeProcess(state["process"], ctypes.byref(code)):
                    raise OSError(ctypes.get_last_error(), "GetExitCodeProcess failed")
                rc = int(code.value)
                if rc == STILL_ACTIVE:
                    raise OSError("git still active after wait")
                return subprocess.CompletedProcess(cmd, rc, b"".join(out_parts), b"".join(err_parts))

            root_ident = _creation(state["process"])
            idents, _listed = _snapshot(state["pid"], root_ident)
            job = state["job"] if state["in_job"] else None

            def _force():
                if job:
                    kernel32.TerminateJobObject(job, 1)
                if require_job:
                    return
                if _confirmed_gone(job, state["process"], state["pid"], root_ident):
                    return
                _taskkill(state["pid"])
                for pid, ident in list(idents.items()):
                    _terminate_match(pid, ident)
                if job:
                    kernel32.TerminateJobObject(job, 1)

            def _wait_gone(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    if _confirmed_gone(job, state["process"], state["pid"], root_ident):
                        return True
                    time.sleep(0.05)
                return False

            _force()
            if not _wait_gone(30):
                _force()
                if not _wait_gone(15):
                    if require_job:
                        raise RuntimeError("a0 pin tree still alive")
                    raise RuntimeError(tree_alive)
            raise subprocess.TimeoutExpired(cmd, timeout_s) from None
        finally:
            _cleanup()

    if os.name == "nt":
        return _run_windows()
    return _run_posix()

def pin_via_ls_remote(label='pinned'):
    for url in mirrors:
        host = url.split("/")[2]
        cmd = ["git", "ls-remote", url, f"refs/heads/{branch}"]
        try:
            r = _run_git(cmd, timeout=25, env=fetch_env, require_job=(os.name == "nt"))
        except subprocess.TimeoutExpired:
            print(f"[A0] ls-remote timeout via {host}", flush=True)
            continue
        except RuntimeError as exc:
            if str(exc) == "a0 pin job unavailable":
                print(f"[A0] ls-remote job unavailable via {host}; not a timeout", flush=True)
                return None
            if str(exc) == "a0 pin tree still alive":
                print(f"[A0] ls-remote tree still alive via {host}; not a timeout", flush=True)
                sys.exit(7)
            raise
        raw = r.stdout or b""
        if isinstance(raw, str):
            text_out = raw
        else:
            text_out = raw.decode("utf-8", "replace")
        line = text_out.strip().splitlines()
        if r.returncode == 0 and line:
            sha = line[0].split()[0].strip()
            if len(sha) == 40:
                print(f"[A0] {label}={sha} via {host}", flush=True)
                return sha
    return None

def api_json(path):
    for base in api_bases:
        url = base + path
        host = base.split("/")[2]
        try:
            r = subprocess.run(
                ["curl.exe", "-fsS", "--max-time", "40",
                 "-H", "User-Agent: hermes-weaknet-update",
                 "-H", "Accept: application/vnd.github+json", url],
                capture_output=True, timeout=50,
            )
        except Exception as exc:
            print(f"[A0] api fail {host}: {type(exc).__name__}", flush=True)
            continue
        if r.returncode != 0 or not r.stdout:
            err = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            print(f"[A0] api fail {host} rc={r.returncode} {err}", flush=True)
            continue
        try:
            return json.loads(r.stdout.decode("utf-8")), host
        except Exception as exc:
            print(f"[A0] api bad json {host}: {type(exc).__name__}", flush=True)
    return None, None

def list_missing(tip):
    missing = []
    page = 1
    found = False
    while page <= 30:
        data, host = api_json(
            f"repos/NousResearch/hermes-agent/commits?sha={tip}&per_page=100&page={page}"
        )
        if not isinstance(data, list):
            print("[A0] ERROR: commit list unavailable. Will not fall back to a single fetch.", flush=True)
            sys.exit(7)
        if not data:
            break
        print(f"[A0] commit page {page} via {host} ({len(data)})", flush=True)
        if page == 1 and (data[0].get("sha") or "") != tip:
            got = (data[0].get("sha") or "")[:12]
            print(f"[A0] ERROR: commit list did not start at pinned {tip[:12]} (got {got}). Stop.", flush=True)
            sys.exit(7)
        print(f"[A0] checking {len(data)} commits on page {page} without lazy fetch", flush=True)
        for n, item in enumerate(data, 1):
            sha = item.get("sha") or ""
            if have(sha):
                found = True
                print(f"[A0] page {page} local object at item {n}", flush=True)
                break
            missing.append(sha)
            if n == 1 or n % 25 == 0:
                print(f"[A0] page {page} checked {n}, missing_so_far={len(missing)}", flush=True)
        if found or len(data) < 100:
            break
        page += 1
    if not found and not have(tip):
        print("[A0] ERROR: local history not found on main within 3000 commits. Stop.", flush=True)
        sys.exit(6)
    missing.reverse()
    if not missing:
        if not have(tip):
            print("[A0] ERROR: no segments and tip object is still missing. Stop.", flush=True)
            sys.exit(7)
        return []
    step = max(1, segment)
    print(f"[A0] missing_commits={len(missing)} step={step}", flush=True)
    checkpoints = missing[step - 1::step]
    if not checkpoints or checkpoints[-1] != missing[-1]:
        checkpoints.append(missing[-1])
    return checkpoints

def fetch_sha(sha):
    # Stall detection is git's, on this fetch only: 1 byte/s for 120s, so any
    # real progress keeps the transfer alive. 600s is only a backstop for a
    # transfer that never ends. It is not the stall detector.
    failures = 0
    idx = 0
    # Count Python backstop timeouts only. The second consecutive one switches
    # mirrors and leaves the streak in place, so later consecutive backstop
    # timeouts also switch. Success, and any switch that is not that timeout
    # streak, clears it. rc != 0 (including git's own low-speed abort) is not
    # a backstop timeout.
    consecutive_timeouts = 0
    backstop_s = 600

    def _run_fetch(cmd, timeout_s, env):
        return _run_git(cmd, timeout_s, env)

    while failures < 4:
        url = mirrors[idx % len(mirrors)]
        host = url.split("/")[2]
        t0 = time.time()
        cmd = [
            "git", "-C", str(repo),
            "-c", "gc.auto=0",
            "-c", "maintenance.auto=false",
            "-c", "http.lowSpeedLimit=1",
            "-c", "http.lowSpeedTime=120",
            "fetch", url, f"+{sha}:{checkpoint_ref}", "--no-tags", "--no-write-fetch-head",
        ]
        try:
            r = _run_fetch(cmd, backstop_s, fetch_env)
        except RuntimeError as exc:
            if str(exc) != "a0 fetch tree still alive":
                raise
            print(
                "[A0] segment timeout %s via %s; child processes still alive, not retrying" % (sha[:12], host),
                flush=True,
            )
            return False
        except subprocess.TimeoutExpired:
            failures += 1
            consecutive_timeouts += 1
            if consecutive_timeouts >= 2:
                print(
                    "[A0] segment timeout %s via %s; switching mirror" % (sha[:12], host),
                    flush=True,
                )
                idx += 1
            else:
                print(
                    "[A0] segment timeout %s via %s; retrying same mirror" % (sha[:12], host),
                    flush=True,
                )
            time.sleep(2)
            continue
        if r.returncode == 0 and have(sha):
            consecutive_timeouts = 0
            print(
                "[A0] segment %s in %.1fs via %s" % (sha[:12], time.time() - t0, host),
                flush=True,
            )
            return True
        failures += 1
        consecutive_timeouts = 0
        err = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        print(
            "[A0] segment fail %s rc=%s %s" % (sha[:12], r.returncode, err),
            flush=True,
        )
        idx += 1
        time.sleep(2)
    return False

pinned = pin_via_ls_remote()
if not pinned:
    data, host = api_json(f"repos/NousResearch/hermes-agent/commits/{branch}")
    if isinstance(data, dict) and data.get("sha"):
        pinned = data["sha"]
        print(f"[A0] pinned={pinned} via api {host}", flush=True)
if not pinned or len(pinned) != 40:
    print("[A0] ERROR: could not pin tip. Stop.", flush=True)
    sys.exit(7)

if have(pinned):
    print("[A0] segments=0 (tip object already local)", flush=True)
else:
    checkpoints = list_missing(pinned)
    print(f"[A0] segments={len(checkpoints)} step={segment}", flush=True)
    for sha in checkpoints:
        if have(sha):
            print(f"[A0] segment {sha[:12]} already local", flush=True)
            continue
        if not fetch_sha(sha):
            print("[A0] ERROR: segment retries exhausted. Stop. Desktop not touched.", flush=True)
            sys.exit(2)

recheck = pin_via_ls_remote("recheck")
if not recheck:
    data, host = api_json(f"repos/NousResearch/hermes-agent/commits/{branch}")
    if isinstance(data, dict) and data.get("sha"):
        recheck = data["sha"]
        print(f"[A0] recheck via api {host}", flush=True)
if not recheck:
    print("[A0] ERROR: could not recheck tip. Stop. Not treating a failed probe as drift.", flush=True)
    sys.exit(7)
if recheck != pinned:
    print(f"[A0] tip_recheck=drift pinned={pinned} live={recheck}. Stop and re-run. Not chasing main.", flush=True)
    sys.exit(5)
print("[A0] tip_recheck=match", flush=True)

def get_missing_blobs():
    out = subprocess.check_output(
        ["git", "-C", str(repo), "--no-lazy-fetch", "ls-tree", "-r", pinned],
        text=True, encoding="utf-8", errors="replace",
    )
    blobs = list(dict.fromkeys(
        line.split()[2].strip() for line in out.splitlines()
        if len(line.split()) >= 3 and line.split()[1] == "blob"
    ))
    p = subprocess.Popen(
        ["git", "-C", str(repo), "--no-lazy-fetch", "cat-file", "--batch-check=%(objectname) %(objecttype)"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    stdout, _ = p.communicate(("\n".join(blobs) + "\n").encode("ascii"))
    missing = [
        line.split()[0].strip() for line in stdout.decode("ascii", "replace").splitlines()
        if "missing" in line
    ]
    return len(blobs), missing

total, missing = get_missing_blobs()
print(f"[A1] Target tree: unique_blobs={total}, missing_blobs={len(missing)}", flush=True)

idx = 0
m_idx = 0
failures = 0
while missing:
    batch = missing[:batch_size]
    url = mirrors[m_idx % len(mirrors)]
    t0 = time.time()
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "-c", "gc.auto=0", "-c", "maintenance.auto=false",
             "fetch", url, "--no-tags", "--no-write-fetch-head", "--refetch",
             "--negotiation-tip=HEAD", "--stdin"],
            input=("\n".join(batch) + "\n").encode("ascii"), capture_output=True, timeout=90,
            env=fetch_env,
        )
        dt = time.time() - t0
        if r.returncode == 0:
            missing = missing[len(batch):]
            idx += 1
            print(f"[A1] Batch {idx}: +{len(batch)} blobs in {dt:.1f}s via {url.split('/')[2]} | remaining={len(missing)}", flush=True)
        else:
            failures += 1
            err = r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
            print(f"[A1] Batch failed via {url.split('/')[2]} (rc={r.returncode}, {err}); switching mirror...", flush=True)
            m_idx += 1
            batch_size = max(200, batch_size // 2)
            time.sleep(2)
    except subprocess.TimeoutExpired:
        failures += 1
        print(f"[A1] Batch timeout via {url.split('/')[2]}; switching mirror...", flush=True)
        m_idx += 1
        batch_size = max(200, batch_size // 2)
        time.sleep(2)
    if failures >= 12:
        print("ERROR: Too many blob prewarm failures.", flush=True)
        sys.exit(2)

from hermes_cli.gitlock import mark_unmarked_packs_promisor
marked = mark_unmarked_packs_promisor(repo)
if marked:
    print(f"[A1] Marked {marked} unmarked pack(s) as .promisor", flush=True)

_, after = get_missing_blobs()
print(f"[A1] Verified (--no-lazy-fetch): missing_blobs={len(after)}", flush=True)
if len(after) != 0:
    sys.exit(1)

try:
    ref_upd = subprocess.run(
        ["git", "-C", str(repo), "update-ref", target_ref, pinned],
        capture_output=True,
    )
except OSError as exc:
    print(
        f"[A0] ERROR: update-ref failed for {target_ref} ({type(exc).__name__}). Stop. Not continuing.",
        flush=True,
    )
    sys.exit(1)
if ref_upd.returncode != 0:
    err_lines = (ref_upd.stderr or b"").decode("utf-8", "replace").strip().splitlines()
    err = err_lines[-1] if err_lines else ""
    detail = f" {err}" if err else ""
    print(
        f"[A0] ERROR: update-ref failed for {target_ref} rc={ref_upd.returncode}{detail}. Stop. Not continuing.",
        flush=True,
    )
    sys.exit(1)
print(f"[A0] {target_ref} -> {pinned}", flush=True)

from pm.store import Store, current_target
from pm.paths import store_root, facts_path
from pm.lock import Facts

target = current_target()
store = Store(store_root())
facts = Facts(facts_path())
new_pm_lock = json.loads(subprocess.check_output(
    ["git", "-C", str(repo), "show", f"{target_ref}:pm/lock.json"], text=True
))["packages"]
for pkg_name in ("python", "uv", "node", "pnpm", "ripgrep", "ffmpeg", "git", "npm", "cua-driver", "chromium"):
    if pkg_name not in new_pm_lock:
        continue
    pkg_info = new_pm_lock[pkg_name]
    ver = pkg_info.get("version")
    arts = pkg_info.get("artifacts", {})
    art = arts.get(target) or arts.get("any")
    if not art:
        continue
    art_list = [art] if isinstance(art, dict) else list(art)
    inst = facts.get(pkg_name)
    if inst and inst.get("version") == ver:
        print(f"[A2] PM tool {pkg_name}@{ver} already at target version", flush=True)
        continue
    need_fetch = [a for a in art_list if not (store_root() / f"fetch-{a['sha256']}").is_dir()]
    if need_fetch:
        t0 = time.time()
        with store.scratch() as scratch:
            store.fetch_many(art_list, scratch)
        print(f"[A2] Prewarmed PM tool {pkg_name}@{ver} in {time.time()-t0:.1f}s", flush=True)
    else:
        print(f"[A2] PM tool {pkg_name}@{ver} already cached", flush=True)

from pm._uv import _toolchain
from pm.packages import uv_cache_dir
from pm.environments import runtime_facts_path
from pm.workspace import _without_release_age

uv_bin, py_bin = _toolchain(explicit=False, realize=False)
cache_dir = uv_cache_dir()
rf_data = json.loads(runtime_facts_path(repo).read_text(encoding="utf-8"))
extras = rf_data.get("packages", {}).get("venv", {}).get("extras", ["all"])

with tempfile.TemporaryDirectory(prefix="hermes-uv-prewarm-", ignore_cleanup_errors=True) as tmp:
    tmp_p = Path(tmp)
    pyproj = subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{target_ref}:pyproject.toml"], text=True, encoding="utf-8"
    )
    (tmp_p / "pyproject.toml").write_text(_without_release_age(pyproj), encoding="utf-8")
    (tmp_p / "uv.lock").write_bytes(subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{target_ref}:uv.lock"]
    ))
    import re, tomllib
    def extra_key(name):
        return re.sub(r"[-_.]+", "-", name).lower()
    declared = tomllib.loads(pyproj).get("project", {}).get("optional-dependencies", {})
    declared_by_key = {extra_key(k): k for k in declared}
    kept, dropped = [], []
    for e in extras:
        key = extra_key(e)
        if key in declared_by_key:
            kept.append(declared_by_key[key])
        else:
            dropped.append(e)
    if dropped:
        print(f"[A3] skipping extras the target tree no longer declares: {dropped}", flush=True)
    if not kept and "all" in declared_by_key:
        kept = ["all"]
        print("[A3] no carried extras remain; using extra all", flush=True)
    u_env = dict(os.environ, UV_PYTHON=str(py_bin), UV_PROJECT_ENVIRONMENT=str(tmp_p / "venv"),
                 UV_CACHE_DIR=str(cache_dir), UV_PYTHON_DOWNLOADS="never",
                 UV_INDEX_URL="https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple/")
    subprocess.run(
        [str(uv_bin), "venv", "--relocatable", "--no-project", "--no-config", "--python", str(py_bin), str(tmp_p / "venv")],
        env=u_env, check=True, capture_output=True,
    )
    cmd = [str(uv_bin), "sync", "--frozen", "--all-packages", "--python", str(py_bin),
           "--no-install-project", "--no-install-package", "hermes-agent"]
    for e in sorted(set(kept)):
        cmd += ["--extra", e]
    r_off = subprocess.run([*cmd, "--offline"], cwd=str(tmp_p), env=u_env, capture_output=True, text=True)
    if r_off.returncode == 0:
        print("[A3] Python uv cache verified (--offline sync rc=0)", flush=True)
    else:
        t0 = time.time()
        r_on = subprocess.run(cmd, cwd=str(tmp_p), env=u_env, capture_output=True, text=True, timeout=300)
        if r_on.returncode != 0:
            print(f"[A3] ERROR: uv sync prewarm failed: {r_on.stderr[-400:]}", flush=True)
            sys.exit(3)
        r_off2 = subprocess.run([*cmd, "--offline"], cwd=str(tmp_p), env=u_env, capture_output=True, text=True)
        print(f"[A3] Prewarmed Python uv cache in {time.time()-t0:.1f}s (offline verify rc={r_off2.returncode})", flush=True)
        if r_off2.returncode != 0:
            sys.exit(3)

desk_pkg = json.loads(subprocess.check_output(
    ["git", "-C", str(repo), "show", f"{target_ref}:apps/desktop/package.json"], text=True
))
def _a4_fail(msg):
    print(f"[A4] ERROR: {msg}", flush=True)
    sys.exit(4)

def _a4_sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()

def _a4_meta_path(dest):
    # Sidecar beside the zip. Not a cache hit. Stores the expected digest
    # this tool accepted. Not proof the zip came from official Electron or GitHub.
    return dest.with_name(dest.name + ".expected-sha256")

def _a4_read_expected(path):
    # A partial or altered sidecar is unusable metadata, not an expected digest.
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) != 65 or data[-1:] != b"\n":
        return None
    body = data[:-1]
    if any(b not in b"0123456789abcdef" for b in body):
        return None
    return body.decode("ascii")

def _a4_write_expected(path, digest):
    # digest is the expected value from SHASUMS or from the check that
    # already accepted the source file. Never a hash of an unverified file.
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise OSError("refusing to store an expected digest that is not 64 lowercase hex characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".part", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(digest.encode("ascii") + b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

def _a4_expected_from_shasums(text, name):
    # Match the filename as its own field. A substring test would also hit
    # electron-v*-win32-x64.zip.blockmap, which shares the zip name as a prefix.
    found = None
    for raw in text.splitlines():
        parts = raw.split()
        if len(parts) != 2:
            continue
        digest, field = parts
        if field.startswith("*"):
            field = field[1:]
        if field != name:
            continue
        lowered = digest.lower()
        if len(lowered) != 64 or any(c not in "0123456789abcdef" for c in lowered):
            continue
        if found is not None and found != lowered:
            return None
        found = lowered
    return found

def _a4_classify(dest, meta):
    info = {"state": "absent", "expected": None, "digest": None}
    if not dest.is_file():
        return info
    try:
        info["digest"] = _a4_sha256_file(dest)
    except OSError:
        info["state"] = "unusable"
        return info
    expected = _a4_read_expected(meta)
    if expected is None:
        info["state"] = "missing_meta"
        return info
    info["expected"] = expected
    info["state"] = "valid" if info["digest"] == expected else "mismatch"
    return info

def _a4_publish_official(src, g_dest, exp_sha):
    # Write into a unique temp in the official-cache directory on a writable
    # handle, flush and fsync that handle, then hash, then replace.
    # Do not copy2 onto the formal file. Do not delete it first.
    tmp = None
    try:
        g_dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=g_dest.name + ".", suffix=".part", dir=g_dest.parent)
        tmp = Path(tmp_name)
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            while chunk := inp.read(1024 * 1024):
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if _a4_sha256_file(tmp) != exp_sha:
            raise RuntimeError("official-cache temp SHA256 mismatch")
        os.replace(tmp, g_dest)
        tmp = None
    except Exception as exc:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        _a4_fail(f"could not replace official-cache zip ({exc}). Previous formal file left in place.")
    try:
        _a4_write_expected(_a4_meta_path(g_dest), exp_sha)
    except OSError as exc:
        _a4_fail(
            "official-cache zip is in place but expected-SHA metadata was not written "
            f"({exc}). Not reporting success."
        )

def _a4_download_mirror(m_dir, fname, m_dest, exp_sha):
    # Existing mirror download: temp beside the mirror zip, hash while
    # downloading, atomic replace. Metadata is written only after replace.
    tmp_z = m_dest.with_suffix(".tmp")
    try:
        m_dest.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        req = urllib.request.Request(
            f"{m_dir}/{fname}", headers={"User-Agent": "hermes-weaknet-update"}
        )
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_z, "wb") as out:
            while chunk := resp.read(1024 * 1024):
                out.write(chunk)
                h.update(chunk)
            out.flush()
            os.fsync(out.fileno())
        if h.hexdigest() != exp_sha:
            tmp_z.unlink(missing_ok=True)
            _a4_fail("Electron SHA256 mismatch")
        try:
            tmp_z.replace(m_dest)
        except OSError as exc:
            tmp_z.unlink(missing_ok=True)
            _a4_fail(f"could not replace mirror-cache zip ({exc}). Previous formal file left in place.")
    except SystemExit:
        raise
    except Exception as exc:
        tmp_z.unlink(missing_ok=True)
        _a4_fail(
            "Electron zip download failed "
            f"({type(exc).__name__}: {exc}). Stop. Cache not written."
        )
    try:
        _a4_write_expected(_a4_meta_path(m_dest), exp_sha)
    except OSError as exc:
        _a4_fail(
            "mirror-cache zip is in place but expected-SHA metadata was not written "
            f"({exc}). Not reporting success."
        )

def _a4_prepare(e_ver, fname, m_dir, m_dest, g_dest):
    # Same-origin SHA-256 can catch truncation, damage, and an incomplete copy.
    # It cannot show that the checksum file and the zip were not replaced together.
    m_meta = _a4_meta_path(m_dest)
    g_meta = _a4_meta_path(g_dest)
    shasums_text = None

    def read_shasums():
        nonlocal shasums_text
        if shasums_text is None:
            req = urllib.request.Request(
                f"{m_dir}/SHASUMS256.txt",
                headers={"User-Agent": "hermes-weaknet-update"},
            )
            shasums_text = urllib.request.urlopen(req, timeout=20).read().decode("utf-8")
        return shasums_text

    def require_expected():
        try:
            text = read_shasums()
        except Exception as exc:
            _a4_fail(
                "could not obtain SHASUMS256.txt "
                f"({type(exc).__name__}: {exc}). Stop. Cache not written."
            )
        exp = _a4_expected_from_shasums(text, fname)
        if not exp:
            _a4_fail("SHASUMS256.txt has no entry for the zip. Stop. Cache not written.")
        return exp

    m = _a4_classify(m_dest, m_meta)
    g = _a4_classify(g_dest, g_meta)
    if m["state"] == "missing_meta" or g["state"] == "missing_meta":
        exp = None
        try:
            exp = _a4_expected_from_shasums(read_shasums(), fname)
        except Exception as exc:
            print(
                "[A4] expected SHA-256 unavailable "
                f"({type(exc).__name__}: {exc}). "
                "Zip without usable metadata is not accepted.",
                flush=True,
            )
        def accept(slot, meta):
            if slot["state"] != "missing_meta":
                return
            if exp and slot["digest"] == exp:
                try:
                    _a4_write_expected(meta, exp)
                except OSError as exc:
                    _a4_fail(
                        "verified zip is in place but expected-SHA metadata was not written "
                        f"({exc}). Not reporting success."
                    )
                slot["state"] = "valid"
                slot["expected"] = exp
            else:
                slot["state"] = "rejected"
        accept(m, m_meta)
        accept(g, g_meta)

    if m["state"] == "valid" and g["state"] == "valid" and m["expected"] == g["expected"]:
        print(
            f"[A4] Electron v{e_ver} zip reused; both cache files matched the same expected SHA-256 "
            "(not official-authenticity or mirror-injection proof)",
            flush=True,
        )
        return
    if m["state"] == "valid":
        t0 = time.time()
        _a4_publish_official(m_dest, g_dest, m["expected"])
        print(
            f"[A4] Rebuilt official-URL cache for Electron v{e_ver} from the mirror zip "
            f"after the temp file matched the expected SHA-256 in {time.time()-t0:.1f}s",
            flush=True,
        )
        return

    t0 = time.time()
    exp = require_expected()
    _a4_download_mirror(m_dir, fname, m_dest, exp)
    if g["state"] == "valid" and g["expected"] == exp:
        print(
            "[A4] Official-URL cache already matched this expected SHA-256; not overwritten.",
            flush=True,
        )
    else:
        _a4_publish_official(m_dest, g_dest, exp)
    print(f"[A4] Prewarmed Electron v{e_ver} zip in {time.time()-t0:.1f}s", flush=True)

e_ver = desk_pkg.get("devDependencies", {}).get("electron")
if e_ver:
    fname = f"electron-v{e_ver}-win32-x64.zip"
    m_dir = f"https://cdn.npmmirror.com/binaries/electron/v{e_ver}"
    g_dir = f"https://github.com/electron/electron/releases/download/v{e_ver}"
    e_cache = Path(os.environ["LOCALAPPDATA"]) / "electron" / "Cache"
    m_dest = e_cache / hashlib.sha256(m_dir.encode()).hexdigest() / fname
    g_dest = e_cache / hashlib.sha256(g_dir.encode()).hexdigest() / fname
    _a4_prepare(e_ver, fname, m_dir, m_dest, g_dest)
'@

# Planned work starts here. Time spent resolving the install is not included.
Start-RunTimer
$tmpPy = Join-Path $HermesHome "hermes-weaknet-prewarm-$PID.py"
Set-Content -LiteralPath $tmpPy -Value $pyPrewarm -Encoding UTF8
& $PyExe -I $tmpPy $Root $Branch $BatchSize $Segment 2>&1 | ForEach-Object { Log ("  prewarm| " + $_) }
$prewarmCode = $LASTEXITCODE
Remove-Item -LiteralPath $tmpPy -ErrorAction SilentlyContinue

if ($null -eq $prewarmCode -or ("$prewarmCode" -notmatch '^-?\d+$')) {
    $prewarmCode = 1
} else {
    $prewarmCode = [int]$prewarmCode
}
if ($prewarmCode -ne 0) {
    Log "STOP: prewarm not green (exit $prewarmCode). Desktop not stopped."
    Exit-Script $prewarmCode
}
Log "prewarm checks passed (missing_blobs=0). This is not a finished update and not an offline switch."

if (-not $Apply) {
    Log "=== prewarm only. No checkout, no Hermes stop, no hermes update. ==="
    Exit-Script 0 -Completed
}

Log "--- Apply: stop Hermes desktop ---"
$holders = @(Get-Process Hermes -ErrorAction SilentlyContinue)
if ($holders.Count -gt 0) {
    foreach ($p in $holders) {
        try { [void]$p.CloseMainWindow() } catch {}
    }
    Log ("Close request sent. Hermes.exe count=" + $holders.Count)
    # Shared cap, started only after the requests above. A request is not an exit.
    $closeDeadline = (Get-Date).AddSeconds(10)
    while ($true) {
        $holders = @(Get-Process Hermes -ErrorAction SilentlyContinue)
        if ($holders.Count -eq 0) {
            Log "Hermes processes exited after close request. Continuing to official update."
            break
        }
        $remainingSeconds = ($closeDeadline - (Get-Date)).TotalSeconds
        if ($remainingSeconds -le 0) {
            Log "Hermes process still running after close request. Official update was not started. Not force-killing a wider set."
            Exit-Script 1
        }
        Start-Sleep -Seconds ([math]::Min(1.0, [double]$remainingSeconds))
    }
}

Set-Location -LiteralPath $Root
$envKeysToClean = @(
    'GIT_CONFIG_COUNT', 'GIT_CONFIG_KEY_0', 'GIT_CONFIG_VALUE_0',
    'UV_INDEX_URL', 'UV_HTTP_TIMEOUT', 'npm_config_registry',
    'electron_mirror', 'electron_builder_binaries_mirror'
)
$Env:UV_INDEX_URL = $PypiMirror
$Env:UV_HTTP_TIMEOUT = '120'
$Env:npm_config_registry = $NpmMirror
$Env:electron_mirror = $ElectronMirror
$Env:electron_builder_binaries_mirror = $ElectronBuilderMirror

$code = 1
$RepoPrefix = 'https://github.com/NousResearch/hermes-agent'
for ($attempt = 1; $attempt -le $GitMirrors.Count; $attempt++) {
    $m = $GitMirrors[$attempt - 1]
    $Env:GIT_CONFIG_COUNT = '1'
    $Env:GIT_CONFIG_KEY_0 = "url.${m}NousResearch/hermes-agent.insteadOf"
    $Env:GIT_CONFIG_VALUE_0 = $RepoPrefix
    Log ("attempt $attempt via $m ; insteadOf limited to $RepoPrefix")
    & $HermesCli update --yes --branch $Branch --keep-stash 2>&1 | ForEach-Object { Log ("  | " + $_) }
    $code = $LASTEXITCODE
    if ($code -eq 0) { break }
    if ($attempt -lt $GitMirrors.Count) { Start-Sleep -Seconds 15 }
}
if ($null -eq $code -or ("$code" -notmatch '^-?\d+$')) {
    $code = 1
} else {
    $code = [int]$code
}
if ($code -ne 0) {
    # Failure-path cleanup starts here. Stop the timer first. Signaling it
    # does not wait for the 15 second interval and does not block the
    # environment cleanup or Gateway restart below.
    Stop-RunTimer
    Log "STOP: mirror attempts failed. Not falling through to the upstream host."
}
foreach ($k in $envKeysToClean) {
    Remove-Item -Path ("Env:" + $k) -ErrorAction SilentlyContinue
}
Log ("update exit = " + $code)
Log "--- restart gateway with a clean environment ---"
& $HermesCli -p default gateway restart --yes 2>&1 | ForEach-Object { Log ("  gw| " + $_) }
if ($code -eq 0) {
    & $HermesCli --version 2>&1 | ForEach-Object { Log ("  version| " + $_) }
    if (Test-Path -LiteralPath $Exe) {
        Start-Process -FilePath $Exe
        Log "relaunched desktop"
    }
    Log "=== apply finished ==="
    Exit-Script $code -Completed
}
Exit-Script $code
