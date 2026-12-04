#!/usr/bin/env python3
"""Static contract for the Windows Apply launcher and the mode default.

Does not run prewarm or official hermes update. It is not a cmd.exe
behavior test. hermes_apply.bat only selects the existing -Apply path.
hermes_update.bat is unchanged from main. hermes_update.ps1 is checked for
the mode contract; a comment edit may change its blob. The English and
Chinese docs state the no-switch default and cite that blob as current.

.gitattributes pins text files to LF on checkout, including itself.
read_text() still compares the working tree with the stored LF bytes.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "hermes_update.ps1"
UPDATE_BAT = ROOT / "hermes_update.bat"
APPLY_BAT = ROOT / "hermes_apply.bat"

UPDATE_INVOKE = (
    'powershell -NoProfile -ExecutionPolicy Bypass -File '
    '"%~dp0hermes_update.ps1" -PrewarmOnly -PauseOnExit'
)
APPLY_INVOKE = (
    'powershell -NoProfile -ExecutionPolicy Bypass -File '
    '"%~dp0hermes_update.ps1" -Apply -PauseOnExit'
)
BARE = "powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1"

EN_BOTH = (
    "The wrapper supplements mirror-fetch for a Managed source checkout, then optionally runs official `hermes update`. It is not a universal updater for every Windows or macOS install method.",
    "Prewarm does not run official `hermes update`.",
    "With neither `-PrewarmOnly` nor `-Apply`, `hermes_update.ps1` still runs prewarm and then stops: no desktop close, and no official `hermes update`.",
    "On that path the log contains `=== prewarm only. No checkout, no Hermes stop, no hermes update. ===`.",
    "On that path, exit 0 and `Completed.` mean the prewarm finished. They do not mean official `hermes update` ran.",
    "`-PrewarmOnly` is that same stop after prewarm.",
    "The log header records `PrewarmOnly=False Apply=False` when neither switch was passed, and `PrewarmOnly=True Apply=False` when `-PrewarmOnly` was passed.",
    "`hermes_update.bat` always passes `-PrewarmOnly`, so a run of that file is prewarm only.",
    "`hermes_update.bat` launches `hermes_update.ps1 -PrewarmOnly -PauseOnExit`.",
    "Official `hermes update` runs only on `-Apply`.",
    "`-Apply` still runs prewarm first.",
    "The desktop close and official `hermes update` run only after that prewarm succeeds.",
    "A failed prewarm leaves the desktop running and does not start official `hermes update`.",
    "`-PrewarmOnly` and `-Apply` together are refused before prewarm.",
    "`hermes_apply.bat` launches `hermes_update.ps1 -Apply -PauseOnExit`",
    "Both batch files call `powershell` (Windows PowerShell 5.1).",
    "Neither batch file forwards extra switches.",
)

EN_QA = (
    "if (-not $Apply)",
    "The log header records the switches. It does not select official `hermes update`.",
    "Refusing: -PrewarmOnly and -Apply together.",
    "does not pass `-PrewarmOnly`",
    "That key press is not the startup acknowledgement.",
    "`hermes_apply.bat` proceeding to `-Apply` after any key is pressed is not this acknowledgement either.",
    "A direct `hermes_update.ps1 -Apply` call does not pass `-PauseOnExit`",
    "This decision adds no macOS launcher.",
    "This is locked.",
    "The update steps stay in `hermes_update.ps1`.",
    "A prewarm-only 0, including a no-switch run and `-PrewarmOnly`, is not an update.",
)

ZH_BOTH = (
    "包装器补充 Managed source checkout 的镜像获取，然后可选地运行官方 `hermes update`。它不是适用于每一种 Windows 或 macOS 安装方式的通用更新器。",
    "预热不会运行官方 `hermes update`。",
    "在既没有 `-PrewarmOnly` 也没有 `-Apply` 时，`hermes_update.ps1` 仍会运行预热，然后停止：不关闭桌面，也不运行官方 `hermes update`。",
    "在这条路径上，日志包含 `=== prewarm only. No checkout, no Hermes stop, no hermes update. ===`。",
    "在这条路径上，退出码 0 和 `Completed.` 表示预热已结束。它们不表示官方 `hermes update` 已经运行。",
    "`-PrewarmOnly` 也是预热之后的同一次停止。",
    "两个开关都没有传入时，日志头部记录 `PrewarmOnly=False Apply=False`；传入 `-PrewarmOnly` 时，日志头部记录 `PrewarmOnly=True Apply=False`。",
    "`hermes_update.bat` 总会传入 `-PrewarmOnly`，因此运行该文件只做预热。",
    "`hermes_update.bat` 启动 `hermes_update.ps1 -PrewarmOnly -PauseOnExit`。",
    "官方 `hermes update` 只在 `-Apply` 上运行。",
    "`-Apply` 仍然先运行预热。",
    "关闭桌面和官方 `hermes update` 只在这次预热成功之后运行。",
    "预热失败时，桌面应用仍保持运行，并且不会启动官方 `hermes update`。",
    "同时传入 `-PrewarmOnly` 和 `-Apply` 会在预热之前被拒绝。",
    "`hermes_apply.bat` 启动 `hermes_update.ps1 -Apply -PauseOnExit`",
    "两个批处理文件都调用 `powershell`（Windows PowerShell 5.1）。",
    "两个批处理文件都不会转发额外开关。",
)

ZH_QA = (
    "if (-not $Apply)",
    "日志头部记录的是开关。它不选择官方 `hermes update`。",
    "Refusing: -PrewarmOnly and -Apply together.",
    "不传入 `-PrewarmOnly`",
    "这次按键不是启动确认。",
    "`hermes_apply.bat` 在按下任意键后继续执行 `-Apply`，同样不属于这里要求的确认。",
    "直接调用 `hermes_update.ps1 -Apply` 时不传入 `-PauseOnExit`",
    "本决定不增加 macOS 启动器。",
    "本决定已锁定。",
    "更新步骤留在 `hermes_update.ps1` 中。",
    "仅预热时的 0，包括未传模式开关的运行和 `-PrewarmOnly`，不是一次更新。",
)


def read_text(path, ascii_only=False):
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise AssertionError("%s has a UTF-8 BOM" % path.name)
    if b"\r\n" in raw or b"\r" in raw:
        raise AssertionError("%s has CR line endings" % path.name)
    if not raw.endswith(b"\n"):
        raise AssertionError("%s does not end with LF" % path.name)
    if ascii_only:
        try:
            raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise AssertionError("%s is not ASCII" % path.name) from exc
    return raw.decode("utf-8")


def require_phrases(name, text, phrases):
    missing = [phrase for phrase in phrases if phrase not in text]
    if missing:
        raise AssertionError("%s is missing: %s" % (name, missing[0]))


def require_commands(name, text):
    lines = [line.strip() for line in text.splitlines()]
    for line in (BARE, BARE + " -PrewarmOnly", BARE + " -Apply"):
        if line not in lines:
            raise AssertionError("%s is missing command line: %s" % (name, line))


def matches_main(path):
    base = subprocess.check_output(
        ["git", "merge-base", "HEAD", "origin/main"],
        cwd=str(ROOT),
        text=True,
    ).strip()
    current = path.read_bytes()
    committed = subprocess.check_output(
        ["git", "show", "%s:%s" % (base, path.name)], cwd=str(ROOT)
    )
    if current != committed:
        raise AssertionError("%s differs from main" % path.name)


def check_pause_comments(text):
    if "only for hermes_update.bat" in text or "The batch launcher passes" in text:
        raise AssertionError("PauseOnExit comment still names one launcher")
    header, rest = text.split("param(", 1)
    later = rest.split("$ErrorActionPreference", 1)[1].split("$script:CallerExitPrompt", 1)[0]
    for chunk in (header, later):
        if "hermes_update.bat" not in chunk or "hermes_apply.bat" not in chunk:
            raise AssertionError("PauseOnExit comment does not name both launchers")


def require_current_blob(name, text, blob):
    if blob not in text:
        raise AssertionError("%s does not cite the current hermes_update.ps1 blob" % name)
    if "448d410f40db" in text:
        raise AssertionError("%s still cites 448d410f40db as a script blob" % name)


def check_update_bat(text):
    if text.splitlines().count(UPDATE_INVOKE) != 1:
        raise AssertionError("hermes_update.bat no longer launches -PrewarmOnly once")
    if "-Apply" in text:
        raise AssertionError("hermes_update.bat gained -Apply")
    if "Prewarm only. This does not update Hermes and does not close it." not in text:
        raise AssertionError("hermes_update.bat lost its prewarm-only notice")


def check_apply_bat(text):
    lines = text.splitlines()
    if lines.count(APPLY_INVOKE) != 1:
        raise AssertionError("hermes_apply.bat must launch -Apply once")
    if "-PrewarmOnly" in text:
        raise AssertionError("hermes_apply.bat must not pass -PrewarmOnly")
    if "pwsh" in text.lower():
        raise AssertionError("hermes_apply.bat must call powershell")
    for banned in ("hermes update --yes", "$pyPrewarm", "git fetch", "CloseMainWindow"):
        if banned in text:
            raise AssertionError("hermes_apply.bat contains update logic: %s" % banned)
    invoke_at = lines.index(APPLY_INVOKE)
    if invoke_at == 0 or lines[invoke_at - 1] != "call :WaitForKey":
        raise AssertionError("hermes_apply.bat must wait for a key before -Apply")
    if lines[invoke_at + 1] != 'set "RC=%ERRORLEVEL%"':
        raise AssertionError("hermes_apply.bat must save ERRORLEVEL immediately")
    rc_at = lines.index("exit /b %RC%")
    if not any(line == "call :WaitForKey" for line in lines[invoke_at + 1:rc_at]):
        raise AssertionError("hermes_apply.bat must pause before exiting with RC")
    if any(line == "exit /b 0" for line in lines[invoke_at:rc_at]):
        raise AssertionError("WaitForKey exit 0 sits before the saved RC exit")
    if lines[-1] != "exit /b 0":
        raise AssertionError("WaitForKey must end with exit /b 0")
    for notice in (
        "Apply. Prewarm runs first, then official hermes update.",
        "The desktop close and official hermes update run only after prewarm succeeds.",
        "Press any key to run -Apply.",
    ):
        if notice not in text:
            raise AssertionError("hermes_apply.bat is missing notice: %s" % notice)
    if len(text.encode("ascii")) > 2000:
        raise AssertionError("hermes_apply.bat is no longer a thin launcher")


def check_ps1(text):
    param = text.split("param(", 1)[1].split(")", 1)[0]
    for name in ("PrewarmOnly", "Apply"):
        found = False
        for line in param.splitlines():
            if "$%s" % name not in line:
                continue
            found = True
            if "=" in line:
                raise AssertionError("%s has a default assignment" % name)
        if not found:
            raise AssertionError("missing switch %s" % name)
    refuse = text.index("if ($PrewarmOnly -and $Apply)")
    prewarm_run = text.index("& $PyExe -I $tmpPy")
    failed = text.index("STOP: prewarm not green (exit $prewarmCode). Desktop not stopped.")
    only = text.index("if (-not $Apply)")
    only_log = text.index(
        "=== prewarm only. No checkout, no Hermes stop, no hermes update. ==="
    )
    only_exit = text.index("Exit-Script 0 -Completed")
    apply_banner = text.index("--- Apply: stop Hermes desktop ---")
    close = text.index("Get-Process Hermes")
    update = text.index("& $HermesCli update --yes --branch $Branch --keep-stash")
    order = (
        refuse,
        prewarm_run,
        failed,
        only,
        only_log,
        only_exit,
        apply_banner,
        close,
        update,
    )
    if order != tuple(sorted(order)):
        raise AssertionError("prewarm / -Apply order changed")
    if text.count("if (-not $Apply)") != 1:
        raise AssertionError("no-switch stop is no longer the single -Apply gate")


LINE_ENDING_PIN = "* text=auto eol=lf"


def check_line_ending_pin():
    text = read_text(ROOT / ".gitattributes", ascii_only=True)
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if lines != [LINE_ENDING_PIN]:
        raise AssertionError(".gitattributes must pin every text file with: %s" % LINE_ENDING_PIN)


def main():
    if (ROOT / "hermes_apply.ps1").exists():
        raise AssertionError("hermes_apply.ps1 duplicates the wrapper")
    check_line_ending_pin()
    matches_main(UPDATE_BAT)
    ps1 = read_text(PS1, ascii_only=True)
    check_pause_comments(ps1)
    blob = subprocess.check_output(
        ["git", "hash-object", str(PS1)], cwd=str(ROOT), text=True
    ).strip()
    update_bat = read_text(UPDATE_BAT, ascii_only=True)
    apply_bat = read_text(APPLY_BAT, ascii_only=True)
    readme = read_text(ROOT / "README.md")
    readme_zh = read_text(ROOT / "README.zh-CN.md")
    qa = read_text(ROOT / "Q&A.md")
    qa_zh = read_text(ROOT / "Q&A.zh-CN.md")
    check_ps1(ps1)
    check_update_bat(update_bat)
    check_apply_bat(apply_bat)
    require_phrases("README.md", readme, EN_BOTH)
    require_phrases("Q&A.md", qa, EN_BOTH + EN_QA)
    require_phrases("README.zh-CN.md", readme_zh, ZH_BOTH)
    require_phrases("Q&A.zh-CN.md", qa_zh, ZH_BOTH + ZH_QA)
    for name, text in (
        ("README.md", readme),
        ("Q&A.md", qa),
        ("README.zh-CN.md", readme_zh),
        ("Q&A.zh-CN.md", qa_zh),
    ):
        require_current_blob(name, text, blob)
    require_commands("README.md", readme)
    require_commands("README.zh-CN.md", readme_zh)
    print("apply launcher contract passed")


if __name__ == "__main__":
    main()
