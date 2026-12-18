# agent-call：本机 Agent 互调

一条命令把任务发给另一个 Agent，拿回它的最终答复。先安装并登录需要调用的命令行客户端。在仓库根目录执行下面两行，让当前终端找到仓库里的命令。

```bash
export PATH="$PWD/tools/agent-call:$PATH"
agent-call list
```

下面的命令按需选一条。实际派工会使用目标客户端的账号和额度。

```bash
agent-call threads                  # 已有哪些持续线程
agent-call dsh   "任务"              # 派给 DeepSeek Harness（默认 workspace-write）
agent-call dsh sessions             # 列桌面版会话（id、标题、目录、是否在跑）
agent-call dsh --session "会话ID" "任务" # 发进用户在桌面版里开着的那个会话
agent-call claude "任务"             # 派给 Claude Code
agent-call codex  "任务"             # 派给 Codex
```

## 派活前先想清楚要不要等

同步调用会一直占着当前的 Bash 调用，而调用方自己的 Bash 通常 2–10 分钟就超时。**超过两三分钟的活一律用 `--detach`**：

```bash
agent-call dsh --detach --cwd /path/to/project --brief 任务书.md
# → 已派给 dsh，runId example-run-id
agent-call status example-run-id      # 在跑 / 完成 / 失败
agent-call watch  example-run-id      # 实时看它思考、调工具、改文件
agent-call logs   example-run-id      # 看日志尾巴
agent-call result example-run-id      # 等它跑完，输出最终答复
```

派完就把 runId 告诉用户，接着做自己的事。完成要有人知道：Claude Code 里用 `run_in_background` 跑 `agent-call result <runId>`，它跑完会通知你；收到后先核对交付物，再告诉用户。

用户想「看着它干」时加 `--open`：派出去后自动弹一个终端窗口，实时显示它想什么、调什么工具、改了什么文件；跑完窗口留着。前台调用默认也会在 stderr 打同样的进度，`--quiet` 可关。

## 用户要看着它干

普通命令行任务用 `watch` 查看进度。如果需要在 DeepSeek Harness 桌面版已有会话里继续，先核实目标和权限，再用 `--session`。

## 常用参数

| 参数 | 作用 |
|---|---|
| `--cwd DIR` | 在哪个目录执行，默认当前目录。跨项目派活必填 |
| `--brief FILE` | 让它完整读这份任务书再动手，比在命令行里塞长文可靠 |
| `--thread NAME` | 同名线程接着聊（同一目录 + 同一名字 = 同一条会话），用于「先让它做，再让它改」 |
| `--mode` | `read-only` / `workspace-write`（默认）/ `danger-full-access` |
| `--timeout SEC` | 默认 1800 秒 |
| `--json` | 额外输出 sessionId、耗时等 |

续聊时保持目标、工作目录和线程名不变。能否恢复取决于目标客户端是否返回了可复用的会话 ID。

## 运行边界

- 本例只演示日常命令行派工。普通模式会新建会话，用已有桌面会话前先核对会话名称和工作目录。
- 只读复核优先选择只读模式。需要写文件时给出允许修改的目录和验收方式。
- 结果由主 Agent 核实。互调最多两层，避免循环派工。
- 实现与排障见 [agent-call 工具目录](../tools/agent-call/README.md)。
