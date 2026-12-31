# 柴猫猫工作台 CLI

在工作台根目录打开 PowerShell。首次使用先运行以下命令，确认工作台已打开，再把示例短 ID 换成自己的任务 ID。

```powershell
.\shiba.cmd doctor --text
.\shiba.cmd list --text
.\shiba.cmd attach 6ab47e91 --messages
```

也可以在工作台的「任务文件 → 终端接入」复制对话命令或诊断命令，直接粘贴到 PowerShell。命令绑定这一本的完整任务 ID。

## 在终端跟进一项任务

`attach` 始终绑定同一个完整 ID。工作台切换到别的任务后，输入也不会转投。待机时直接输入答复，运行中直接输入补充指令。按回车发送，文字默认可见、可编辑。若需隐藏输入，用 `attach 6ab47e91 --private`。默认只显示进度。加上 `--messages`，会在本机交互终端显示当前节点最近的公开模型消息、问题和用量。发送后自动跟进，按 Ctrl+C 返回输入。公开消息可能涉及作品内容，投屏或录制终端时请留意。不读取漫画、工具载荷、用户输入记录或隐藏推理。

| 输入 | 作用 |
|---|---|
| 空行或 `/status` | 刷新进度和当前可做的操作 |
| `/watch` | 每两秒观察一次，有变化时显示。遇到待机或暂停自动返回输入，Ctrl+C 也可返回 |
| `/continue --confirm` | 明确继续已经暂停的任务，可能消耗额度 |
| `//开头` | 发出以 `/开头` 起始的文字 |
| `/last` | 回看当前节点最近八条公开消息，仅限 `--messages` 模式。工作台删掉的记录不会再显示 |
| `/verify` | 查看本任务由谁核对，旧版任务可查结构 |
| `/help` 或 `/quit` | 查看帮助或离开终端。任务仍由工作台管理 |

如果输入期间任务换了轮次、稿次或阶段，旧票据会失效。程序不会自动重发。先核对工作台上的新状态，再决定是否重新输入。

在工作台「最近任务」中点任务右侧的「…」选择「删除对话记录」，也可以在节点回看窗口只删该节点。终端下次读取时会清掉相应缓存。此前打印到终端的文字仍在终端滚动记录中。

## 创建完整制作任务

在工作台的新建页选择原稿、完整制作和需要的翻译选项。`live` 返回 `action=start` 时，可以提交该选择。

```powershell
$desk = .\shiba.cmd live | ConvertFrom-Json
if ($desk.action -eq 'start') {
    .\shiba.cmd start --ticket $desk.ticket --confirm
}
.\shiba.cmd live --text
```

也可以在终端指定已有的本机原稿文件夹、图片、ZIP、CBZ 或 PDF。使用 `--source-stdin` 可避免路径出现在命令历史里，按提示输入绝对路径即可。下面两行是两种独立用法。每次提交都可能消耗当前模型的账户额度。

```powershell
.\shiba.cmd start --source-stdin --confirm
.\shiba.cmd start --source 'E:\示例\本机书稿.cbz' --translate-cover --no-translate-sfx --confirm
```

按路径启动默认保留封面、翻译拟声词。用 `--translate-cover` 翻译封面，用 `--no-translate-sfx` 保留拟声词。凭界面票据启动时沿用表单勾选。拒绝网址、网络共享、设备路径、脚本和末级链接。父目录联接必须指向本机固定盘。`accepted=true` 仅表示工作台已受理。用 `live` 或 `list` 查看实际创建的任务。人工定稿、校样、停止和回退仍在工作台操作。

## 只读诊断

从「交给 Codex App」登记的任务在 `status` 和 `live` 中标为 `app_base=true`，进行中的阶段用 `state=app` 表示由 App 管理，不推测模型当前是否在生成。终端不签发启动、续做或答复票据。请在原 App 对话中继续。

```powershell
.\shiba.cmd list --limit 10
.\shiba.cmd status --job 6ab47e91
.\shiba.cmd watch 6ab47e91 --text --interval 2 --until-action
.\shiba.cmd watch 6ab47e91 --count 5 --changes-only
.\shiba.cmd verify 6ab47e91
.\shiba.cmd status 6ab47e91 --offline
```

- `list` 默认列出最近 30 项，短 ID 至少 8 位，冲突时自动加长。输入可用 4 至 32 位唯一十六进制前缀。
- `status` 返回阶段、稿次、模型上报的进度和用量。新任务在 `SPLIT` 分段，`LOCALIZE` 显示 `active_part`，最后由 `MERGE` 合稿。旧任务仍可显示成图与回执数量。
- `tokens.total` 为任务历次会话的累计上报，缓存包含在输入中，推理用量包含在输出中。`complete=false` 表示统计仍有缺报。没有可靠数据时总量为 `null`。
- `tools.workspace` 统计已记录的工作区调用，`dispatch` 单列派工，`review` 统计审校事件，`errors` 按工具提示、重试、权限拒绝、暂停等固定类别计数。它们不等同于失败任务数。`last_event` 只保留固定事件名。旧任务未接入计数时 `tools=null`。
- `watch` 默认每 3 秒输出一条 JSONL。`--count` 限制轮询次数，`--changes-only` 只显示变化。`--until-action` 遇到待机、人工关卡、暂停或完成后退出。Ctrl+C 只结束观察。
- 新任务执行 `verify` 时，`scope` 为 `model_report`，`acceptance` 为 `by_model`。`ok` 只表示命令成功。交付由模型核对。旧任务的 `structure_only` 沿用文件结构和校对记录检查。
- `doctor --text` 检查安装与连接，显示工作台当前选用的 CLI 来源、版本和自定义 API 状态。不会登录、启动模型或访问账户配置。JSON 见 `doctor` 的 `live.cli` 或 `live` 的 `cli`。旧工作台或 `--offline` 可能没有该字段。要核对旧任务当时用的版本，查看该任务的启动记录或用量报告。

### 判断重启前的状态

用 `status <短ID> --text` 查看上次状态和模型上报的页数或步骤。在 JSON 中，`last_run` 只在阶段、版次和回退记录匹配时出现。它只包含状态、时间和进度数字。运行中的状态看 `state`，交付情况看收尾岗的回复和文件链接。

`last_run.interrupted=true` 表示上次执行或待机时断开，当前工作台已连接且该任务未在运行。离线时该值为 `null`。单独查询不会启动模型。重新开始会使用已保存的文件并新开岗位会话，无法恢复原会话的上下文或保证缓存命中。

## 给 Codex 或脚本调用

除了交互式 `attach`，默认返回 UTF-8 JSON。`schema=1`，`ok` 表示本次命令是否成功。`watch` 每行一条。全局选项可放在子命令前或后。开发目录可用 `python -I -B -X utf8 desk_cli.py --root 'E:\示例\工作台' list`。安装到 `.agents/desk/bin` 后可自动推断根目录。

`status` 的 `live` 对象和 `live` 命令的顶层对象包含 `action`、`ticket`、`phase`、`version`。只有操作与当前显示一致时才提交。票据限本次工作台进程、任务和当前操作，最长有效 10 分钟。`reply` 恢复同一待机会话，`steer` 只发给正在执行的已授权岗位轮次，`continue` 只用于可继续的暂停任务。没有相应操作时请留在 GUI 处理。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$s = .\shiba.cmd status 6ab47e91 | ConvertFrom-Json
if ($s.ok -and $s.live.action -eq 'reply') {
    '请按刚才确认的方案继续。' | .\shiba.cmd reply $s.id --phase $s.phase --version $s.version --ticket $s.live.ticket
}
```

当 `action=steer` 时改用 `steer`。两者均从 UTF-8 标准输入接收文字，最长 16000 个 UTF-16 代码单元。直接在终端运行可单行输入，`--private` 隐藏输入。`continue` 用相同的任务、阶段、稿次、票据参数，另需 `--confirm`，不接收文字。

| 退出码 | 处理 |
|---|---|
| 0 | 命令成功，写操作仍需查看实际进展 |
| 2 | 检查参数、输入、确认开关或终端类型 |
| 3 | 核对根目录，或换用更长的 ID |
| 4 | 查看 `code`，核对元数据、路径、阶段、票据或人工关卡 |
| 5 | 确认同一用户、同一根目录下的新版工作台已开启 |
| 6 | 查看 `issues` 或 `missing`，处理结构缺项 |
| 7 | 操作结果未确认。先查 `live`、`list` 和工作台，勿直接重发 |
| 130 | 已结束观察或输入 |

默认诊断只输出白名单字段，省略任务名、原稿路径、岗位聊天、账号、工具参数和原始错误文本。只有用户主动给 `attach` 加上 `--messages` 才会读取公开工作动态，不支持重定向或 JSON 输出。工作台本机接口限当前 Windows 用户和会话，CLI 不启动外部模型、命令解释器或额外对话。开发回归测试用 `python -I -B -X utf8 test_desk_cli.py -v`，仅使用临时模拟任务和本机测试管道。

