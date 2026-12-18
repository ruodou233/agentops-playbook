# agent-call：本机 Agent 互调

一条命令把任务发给另一个 Agent，拿回它的最终答复。先安装并登录需要调用的命令行客户端。在仓库根目录执行下面两行，让当前终端找到仓库里的命令。

```bash
export PATH="$PWD/tools/agent-call:$PATH"
agent-call list
```

## 选择会话

默认新开命令行会话，使用目标客户端的账号和额度。只读复核先指定 `--mode read-only`。要继续 DeepSeek 桌面版里的对话，先核对会话和权限，原会话会沿用自己的配置。

```bash
agent-call codex --mode read-only "检查 README 的相对链接，只报告失效项"
agent-call claude "任务"
agent-call dsh "任务"
agent-call threads
agent-call dsh sessions
agent-call dsh --session "会话ID" "任务"
```

## 后台任务

先在项目目录保存[任务书](../../references/agent-orchestration.md#子代理边界要清楚)。长任务用 `--detach`，避免调用方等待超时。将示例编号替换为命令实际返回的 runId。

```bash
agent-call dsh --detach --cwd "$PWD" --brief "$PWD/任务书.md"
agent-call status example-run-id
agent-call watch example-run-id
agent-call logs example-run-id
agent-call result example-run-id
```

`status` 看状态，`watch` 看实时进度，`logs` 看日志尾部，`result` 等待并取得答复。用户希望看到独立终端时可在派工时加 `--open`。前台模式用 `--quiet` 关闭进度输出。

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

## `--session` 怎么发进桌面版会话

桌面版是 Electron 外壳加一个本机 Host 进程（`dsh-desktop-host/lib/index.js`），Host 在 `127.0.0.1:<随机端口>/api` 提供和桌面前端同一套接口，所以外部进程能像桌面窗口一样往任意会话发消息。

- **找端口**：`pgrep -f dsh-desktop-host/lib/index.js` → `lsof -nP -a -p <pid> -iTCP -sTCP:LISTEN`，逐个试 `session/list`，返回 200 的就是（9230 是 Inspector 调试口，放最后）。
- **签 cookie**：密钥是 `~/.dsh/.credentials.yaml` 里 `client-connection/browser-session` 的 `secret`。cookie 名 `dsh-auth-<b64url(sha256("127.0.0.1:<port>"))>`，值 `v1.<b64url(body)>.<b64url(HMAC-SHA256(secret, b64url(body)))>`，body 是 `{"version":1,"authority","issuedAt","expiresAt"}`（有效 1 小时）。签名密钥等于 Host 的完整 owner 权限，cookie 和密钥只放内存，不写 runs.jsonl、job.json、stream.txt，也不进报错信息。
- **接口**（`POST /api/<ns>/<method>`，body `{"type":"client-request","rpcId","method","payload":{"args":{…}}}`）：
  - `session/list`：列会话、探端口；子代理会话有 `parentSessionId`，`sessions` 不列。
  - `session/state`：发之前取 `cursor` 和是否在跑。
  - `session/prompt`：`mode` 为 `queue` 或 `steer`；`requestId` 会记成这条用户消息的 `source.rpcId`。
  - `session/wait`：等会话空闲或要人输入（`input-required`）。它要等整个队列清空才回 `idle`，所以每 30 秒回来一次。
  - `session/events`：从 `cursor` 之后的事件里按 `rpcId` 找到自己那条 `user/message`，等那一轮的 `turn/end`，取这一轮最后一条带文字的 `assistant/message`。后面还有别人排队时也不会拿错答复。
- **`--detach`**：后台进程只读 `job.json`，所以 `prepare()` 把解析好的 `session` 和 `steer` 写进去；漏了会悄悄走 headless 新开会话。
- **失效**：都是 0.2 预览版的内部接口。升级后报 401 或 `gateway/arguments-invalid`，按 `references/dsh-外部控制调研.md` 里的源码路径和行号重新核对，不做兼容层。

## 排障

- **调用方先超时**。长任务可能超过终端工具的等待时限。按[后台任务](#后台任务)先取得运行编号，确认原任务状态再决定是否重跑。
- **看不到进度**。命令行任务的事件流保存在运行目录的 `stream.txt`，可用 `watch` 查看。`--open` 生成 `watch.command`，由 Terminal 打开，运行结束后窗口会保留。

- **凭据**：headless profile 默认走 `deepseek-official` 路由，要 `DEEPSEEK_API_KEY`，而桌面版用的是账号登录。所以 `dsh-headless.yml` 把 provider 切到 `deepseek-account`，复用 `~/.dsh/.credentials.yaml` 里的登录票据（走 `--patch` 传，不改 profile 本身）。
- **参数顺序**：`--patch` 必须紧跟 `headless`，放到 `--json` 后面会被当成 app 参数报 `unknown option`。
- **git 提交**：workspace-write 沙箱默认看不到 `.git`，要 `--add-dir <repo>/.git`；脚本在 cwd 有 `.git` 时会自动加。
- **会话可见性**：headless 会话和桌面版共用 `~/.dsh/sessions/`，但不登记进 `~/.dsh/storages/workspace.json`（那里只有 default-workspace），桌面版列表里看不到；要看过程用 `--open`/`watch`。
- **`-p` 的输出**：`dsh headless --json` 是 NDJSON，最终答复在 `final.text`，会话 id 在 `session`/`final` 事件里；`claude -p --output-format json` 是一次性 JSON，答复在 `result`、会话在 `session_id`。
- **codex**：`codex exec` 本身可用，但本机自定义网关账号额度不足时会 403（`Not enough quota`），这是账号问题，不是命令问题。
- **递归**：`AGENT_CALL_DEPTH` 限制两层，防止 A→B→A 套娃；`--force` 可破。

## 文件

- `agent-call` 本体，软链到 `~/.local/bin/agent-call`
- `dsh-headless.yml` 账号路由补丁
- 运行记录：`~/.local/state/agent-call/runs.jsonl`
- 后台产物：`~/.local/state/agent-call/runs/<runId>/`（`job.json`、`console.log`、`result.json`、`done`）
- 线程表：`~/.local/state/agent-call/threads.json`

`dsh` 另软链到 `~/.local/bin/dsh`，所以任何 shell 里直接 `dsh headless "..."` 也能用。
