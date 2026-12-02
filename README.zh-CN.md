# hermes-weaknet-update

**语言：** [English](README.md) | [简体中文](README.zh-CN.md)

这是一个 Windows 包装器，在不可靠网络下，为本机已经安装的、基于 Git 的 Hermes Agent 做更新前准备。它不是官方更新器，不是零风险更新器，也不是完全离线开关。

它是套在 Hermes 自身更新外面的一条镜像路径，不是替代更新器。它不会自行提供事务性回滚，也不保证 native 更新过程被中断后的恢复。

包装器调用本机已有的 Hermes 安装。它不附带分发 Hermes、Git、Python、Electron 或镜像二进制文件。镜像只负责传输字节。哈希匹配不能证明来源真实性。对于使用镜像传输的产物和对象，包装器通过这些镜像获取字节，而不是在这些传输中依赖直接连接上游服务。如果镜像遭到入侵，当产物和预期哈希都通过同一镜像路径获取时，两者可能一起被替换；因此，本地哈希检查仍可能通过。这是设计时作出的选择。这项选择本身，并不意味着永久接受任何特定组件的同源验证机制，也不授权仅仅因为哈希匹配，就把产物复制到官方缓存位置，不要求在镜像失败时继续更新，更不授权在 `-Apply` 期间回退到上游来源。

## 它做什么

在停止任何服务之前，无论落后多少个提交，它始终会：

1. 固定一个目标 SHA。如果在 pin 完成前实时 tip 发生变化，它会停止。
2. 以可重试的小分段获取缺失的提交。短差距与长差距走同一条路径。
3. 使用 `git --no-lazy-fetch` 清点目标树，并获取缺失的 blob，直到 `missing_blobs=0`。
4. 对照本地 uv / Electron 缓存检查目标 lockfiles，并且只补齐缺失的部分。

预热会写入对象存储和缓存。A0 tip 复核成功后，它会在 A1 开始之前，将本地 `origin/<branch>` ref 更新到已固定的 SHA；若 A0 以退出码 2 退出，则不会执行该更新。预热不会检出工作树，也不会停止 Hermes。预热失败时，桌面应用仍保持运行。

`hermes update` 本身需要显式选择（`-Apply`）。这条路径仍可能使用网络。不要把一次成功的预热当作更新已完成。本仓库此前发布的一版脚本曾在一台 Windows 机器上完成过一次 `-Apply`。该次运行使用的是 blob `ba37bbf5e968`，不是当前的 `a6a79ec1c363`；详见下方实际运行范围。

`$Branch` 默认值为 `main`。省略该参数时，预热和 `-Apply` 使用同一默认值。这个默认值由包装器自身选择；它不会检查、推断或保留本地安装所配置的更新 channel。若要以 `stable` 或其他分支为目标，请显式传入 `-Branch`。预热期间，该名称会作为分支在官方 `NousResearch/hermes-agent` 仓库中查找。对于 `-Apply`，包装器将同一名称传给 `hermes update --branch`，且不会重写已安装仓库的 remote 配置。显式指定其他分支，并不构成对所有分支兼容性的保证。

`-Apply` 会调用 `hermes update --yes --branch $Branch --keep-stash`。它跟随分支 tip。预热期间固定的 SHA 标识的是对象准备所针对的目标；它不会限制 `-Apply` 最终选择的 commit。包装器不提供 `-PinnedSHA` 选项，也不会通过其他方式将 `-Apply` 固定到预热 SHA。如果 tip 在预热和 `-Apply` 之间发生变化，更新可能落在不同的 commit 上，也可能需要预热阶段没有准备的对象。两个步骤使用相同的分支名称，只能保证分支选择器一致，不能保证选中的 commit 相同。这种参数传递方式，并不表明每个 Hermes 更新 channel 都是同名的 Git 分支。

在 `-Apply` 运行期间，本进程只会重写以 `https://github.com/NousResearch/hermes-agent` 开头的 URL。其他仓库 URL 不会被重写。该重写不会写入 git config。如果已安装的 remote 不是该官方 URL，则重写不会作用于它。因此，`-Apply` 并不保证会从官方仓库获取；实际 remote 取决于已安装 Hermes 的配置。如果所有已配置的镜像都失败，`-Apply` 会停止。它不会回退到上游主机，也不会把下面的预热 API 回退当作另一次更新尝试。

预热阶段的 pin 和提交列表解析仍可能访问官方 API。`git ls-remote` 和 `git fetch` 只使用两个 Git 镜像。当 `ls-remote` 没有返回 SHA 时，pin 和之后的 recheck 会调用 `api_json`。提交列表同样使用 `api_json`。`api_json` 会依次尝试镜像 API 基址，然后再尝试 `https://api.github.com/`，并在第一次能够解析的响应处停止。这次调用读取的是提交元数据，不会下载 Git 对象。如果提交列表不可用，预热会停止，并且不会退回到一次性的大型 fetch。预热 SHA 仍然不会约束 `-Apply`；如果分支 tip 在两个步骤之间发生变化，脚本不会为此发出警告。

`hermes update` 返回后，包装器会从自身进程中移除临时镜像变量，并重启默认 Gateway。这次重启属于环境清理，因此可能继承了重写设置的过渡 Gateway 会被一个从已清理环境启动的实例替换。它不是安装恢复、修复或健康检查。

当 `hermes update` 返回非零退出码时，包装器仍必须清除这些注入的变量，在清理之后重启 Gateway，并返回原来的 `hermes update` 退出码，无论 Gateway 重启结果如何。如果安装处于部分更新状态——例如代码已更改，但依赖安装尚未完成——Gateway 可能无法启动，也可能以功能不完整的状态启动。这不会改变 Apply 的失败结果。包装器不会回滚或恢复安装，也不提供安装备份或恢复。如果你想备份自己的 Hermes 安装，请在本包装器之外，根据自身情况自行安排。

失败路径不得运行 `hermes --version`、重新启动桌面应用，或输出 `=== apply finished ===`。版本字符串或命令输出不能证明代码和依赖彼此一致。`hermes update` 返回 0，只表示 native 更新命令报告成功；它不代表包装器独立验证了安装是否健康或内部是否一致。包装器可以在成功路径上记录版本输出，但不得将其描述为验证，也不得将其用作验证门槛。`=== apply finished ===` 标记仅用于 native 更新命令报告成功后，Apply 流程到达成功路径完成点的情况。

在 `hermes_update.ps1` blob `a6a79ec1c363`（main `cf84dbc`）中，`hermes update` 返回非零退出码时，会停止运行计时、清除注入的环境变量、重启 Gateway，并返回原来的退出码。只有该退出码为 0 时，才会在同样的变量清理和 Gateway 重启之后运行 `hermes --version`、重新启动桌面应用、输出 `=== apply finished ===` 和 `Completed.`。2026 年 11 月 29 日实际运行过的 blob `ba37bbf5e968`，会在两次镜像尝试都失败后执行这些成功步骤。那不是当前脚本的失败路径。

在 A4 预热期间，如果镜像派生缓存位置或官方 URL 派生缓存位置中任一处缺少 Electron ZIP，包装器会从同一个 npmmirror 目录下载 ZIP 和校验和列表。哈希匹配后，它会把文件复制到官方 URL 派生缓存位置。blob `a6a79ec1c363` 仍会执行这次复制。是否应保留或改变这种复制行为仍未决定；这里讨论的是一项现有行为，而不是要新增的未来功能。被复制的文件只根据通过同一镜像路径取得的哈希进行了检查。之后如果某次更新在没有镜像配置的情况下使用官方 URL，可能会复用这个缓存文件，而没有独立确认其官方来源。

运行日志是安装根目录中的 `hermes-weaknet-update.log`，不在本脚本旁边。

## 已实际运行的范围

三次运行都在同一台 Windows 机器、同一个运行环境中完成，使用的是 `blob:none` 克隆。前两次使用该工具更早的未公开版本。第三次是 2026 年 11 月 29 日，使用的是当天发布在本仓库中的脚本，即 `hermes_update.ps1` blob `ba37bbf5e968`。当前脚本是 blob `a6a79ec1c363`（main `cf84dbc`）。同一台机器可以减少环境差异，但不能证明未公开版本、`ba37bbf5e968` 和 `a6a79ec1c363` 行为相同。前两次记录的是早期未公开版本的实际成功使用，不是对已发布脚本的测试。11 月 29 日这次运行也不是对 `a6a79ec1c363` 的测试，包括它的 Apply 失败路径、运行状态计时，以及批处理启动器的退出码。

| 日期 | 工具阶段 | Hermes 更新跨度 | 结果 |
| --- | --- | --- | --- |
| 2026 年 11 月 23 日 | 更早的未公开版本 | `v0.23.1` → `v0.23.3+984.g0f602c5` | `hermes update` 返回了 0 |
| 2026 年 11 月 27 日 | 更早的未公开版本 | `v0.23.3+984.g0f602c5` → `v0.23.4+781.gf88d579` | `hermes update` 返回了 0；快进 940 个提交 |
| 2026 年 11 月 29 日 | 当天已发布的脚本（`ba37bbf5e968`） | `v0.23.4+781.gf88d579` → `v0.23.5+420.gbc66a6e` | `hermes update` 返回了 0 |

在 2026 年 11 月 29 日这次运行中，该脚本的 `-PrewarmOnly` 路径已在同一台机器上通过。随后一次针对同一脚本的 `-Apply` 运行也已完成。在那次已完成的运行中，预热发现 3 个缺失提交，分 1 个分段处理，tip 复核匹配，并且目标树已验证为 `missing_blobs=0`。`hermes update --yes --branch main --keep-stash` 返回了 0。已安装版本从 `v0.23.4+781.gf88d579` 变为 `v0.23.5+420.gbc66a6e`；得到的仓库 HEAD 以及两处安装戳记都与目标 commit 一致。

对那次完成后创建的替换 Gateway 进程做了只读检查，未发现包装器的临时 Git、Python 包、npm、Electron 或 Electron Builder 变量，包括 `electron_builder_binaries_mirror`。重启前未捕获过渡 Gateway 的环境，因此这项观察只覆盖替换后的 Gateway。

这只是一次特定机器上的成功运行，不是广泛的可靠性声明。短差距路径已在这台机器上实际走过。Electron v44.10.2 的 zip 当时已经在缓存中，因此那次运行没有实际执行 Electron 下载，也没有执行向官方 URL 派生缓存的复制。该次运行和更新后的环境检查，不能证明 `-Apply` 期间是否使用了 `electron_mirror` 或 `electron_builder_binaries_mirror`。它没有验证 `-InstallRoot`、空的 Electron 缓存或缺失校验和的失败、预热与 `-Apply` 之间分支 tip 发生变化、对无关仓库的 URL 重写、全部镜像失败且不回退的路径，或 `hermes update` 返回非零的失败路径。这些情况不被声称已经测试过。

## 使用方法

请将此脚本保留在本仓库中，或放在你自己的包装器目录里。不要把它复制到安装根目录，也不要修改脚本来硬编码安装路径。默认安装位置会被自动查找。

在包含此脚本的目录中：

```text
powershell -NoProfile -ExecutionPolicy Bypass -File ./hermes_update.ps1 -PrewarmOnly
```

默认情况下，脚本会查找 `%LOCALAPPDATA%\hermes`。如果安装在其他位置，请将 `-InstallRoot` 指向包含 `bin\hermes.exe` 的目录。把 `HERMES_HOME` 设为同一目录也可以。不要把 `HERMES_HOME` 设置为用户配置目录。Hermes 会话经常会那样做；脚本会忽略用户配置目录，并继续查找安装根目录。如果日志中的安装根目录仍然是用户配置目录，请停止。

预热成功前见过的失败、已确认的处理规则，以及当前实现差距，见 [Q&A.md](Q&A.md)（[简体中文](Q&A.zh-CN.md)）。

License: MIT. Copyright (c) 2026 Chloe-lewes-77.
