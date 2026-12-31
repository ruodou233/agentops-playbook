---
name: agent-call
description: 在本机调用另一个 Agent（DeepSeek Harness、Claude Code、Codex）干活并拿回结果：派活、要第二意见、让别的 Agent 读写同一份项目文件。用户说「让 Claude 去做」「问问 Codex」「派给 DeepSeek」时使用。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# agent-call：本机 Agent 互调

一条命令把任务发给另一个 Agent，拿回它的最终答复。先按 [工具说明](../../tools/agent-call/README.md) 安装命令并检查目标客户端的可用性。

```bash
agent-call list                     # 谁能用
agent-call threads                  # 已有哪些持续线程
agent-call dsh   "任务"              # 派给 DeepSeek Harness（默认 workspace-write）
agent-call dsh sessions             # 列桌面版会话（id、标题、目录、是否在跑）
agent-call dsh --session "会话ID" "任务" # 发进用户在桌面版里开着的那个会话
agent-call claude --mode read-only "审阅任务"  # Claude 计划模式
agent-call codex  "任务"             # 派给 Codex
```

## 何时用后台

同步任务会占住调用方，超出等待时限还可能拿不到结果。预计耗时较长或有其他工作能并行时，用 `--detach`，保留运行编号。

```bash
agent-call dsh --detach --cwd /path/to/project --brief 任务书.md
# → 已派给 dsh，runId 20261129-073512-dsh-a1b2
agent-call status 20261129-073512-dsh-a1b2      # 在跑 / 完成 / 失败
agent-call watch  20261129-073512-dsh-a1b2      # 实时看它思考、调工具、改文件
agent-call logs   20261129-073512-dsh-a1b2      # 看日志尾巴
agent-call result 20261129-073512-dsh-a1b2      # 等它跑完，输出最终答复
```

告知用户执行方、运行编号和预期交付。安排收回结果，再做其他独立工作。Claude Code 可用 `run_in_background` 执行 `agent-call result <runId>`。拿到回复后核对交付物。

## 发进桌面版开着的会话

用户要「接着它那个对话框干」时用 `--session`：消息直接进那个会话，用户在桌面版里实时看到指令和执行过程，也能自己插话或接着聊。

```bash
agent-call dsh sessions                                   # 找 id；--all 看全部
agent-call dsh --session "会话ID" "任务"          # 等它这一轮跑完，输出它的答复
agent-call dsh --session "唯一前缀" --detach --brief 任务书.md # 长活照样 --detach + result
agent-call dsh --session "唯一前缀" --steer "改成只动 hero.ts" # 纠正它正在跑的这一批
```

- `--session` 接受完整 id、id 前缀或标题里的关键字（唯一匹配时）。会话沿用自己的模型、权限和上下文，`--mode`、`--add-dir`、`--thread` 不生效。它的工作目录可能不是项目目录，任务里写绝对路径。
- 桌面版打开的会话由 Host 一直持有 `session.lock`（直到 Host 退出），headless 那一路用 `--thread` 续聊会报「同一个句柄被占用」。往这类会话追加消息统一用 `--session` 走 queue。
- 默认 queue：会话正在跑时，消息排队，等这一轮结束再处理。`--steer` 插进当前这一轮，只用来纠正它正在做的同一批；新任务用 queue。
- 会话等待输入时，agent-call 返回待处理事项并退出（退出码 3）。主代理按已有授权和上下文自行处理，原会话无法继续时接手可完成的工作。仅本人审批或无法推断的偏好才交给用户。这一轮结束却没有文字答复时报「它没回复」（退出码 4）。`result` 等超时退出码 2 表示任务仍在运行，用 `logs` 接着看进度。
- 桌面版没开时直接报错，不会退回 headless（那是另一个新会话）。
- 走的是桌面 Host 的本机 `/api`，属于内部接口。DSH 升级后报 401 或 `gateway/arguments-invalid`，核对已安装版本的接口和工具说明。

## 常用参数

| 参数 | 作用 |
|---|---|
| `--cwd DIR` | 在哪个目录执行，默认当前目录。跨项目派活必填 |
| `--brief FILE` | 让它完整读这份任务书再动手，比在命令行里塞长文可靠 |
| `--thread NAME` | 同名线程接着聊（同一目录 + 同一名字 = 同一条会话），用于「先让它做，再让它改」 |
| `--mode` | `read-only` / `workspace-write`（默认）/ `danger-full-access` |
| `--timeout SEC` | 默认 1800 秒 |
| `--json` | 额外输出 sessionId、耗时等 |

## 选入口

- dsh 默认新开命令行会话。要接续桌面上正在讨论的任务，用 `--session`。图像输入先看当前模型是否支持。
- Claude 通过 `claude -p` 调用。此包装器把工作区写入和最高权限映射为同一模式。需要受限写入时改用能实际提供这个范围的入口。计划模式也不等于文件系统隔离。
- Codex 通过 `codex exec` 调用。续聊受已安装版本的参数和会话状态影响，具体故障按本次返回判断。

任务书和当前授权一起交接。共享偏好不代表工具权限相同。

## 回执

结果要对应原任务的交付要求。保留未完成项和可用成果。运行记录见 `~/.local/state/agent-call/runs.jsonl`，后台产物见 `~/.local/state/agent-call/runs/<runId>/`。

<!-- skill-credit -->
## 来源与更新

「[跨客户端派工](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[跨客户端派工](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
