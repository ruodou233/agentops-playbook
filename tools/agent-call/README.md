# agent-call

本机 Agent 互调入口。三个 Agent 都能在命令行跑同一条命令，所以任意两个方向都能互派活：

```bash
agent-call dsh    "任务"     # DeepSeek Harness（dsh headless，用桌面版账号登录）
agent-call dsh --session <id> "任务"   # 发进桌面版里开着的会话
agent-call claude "任务"     # Claude Code（claude -p）
agent-call codex  "任务"     # Codex（codex exec）
```

完整用法见 skill [`agent-call`](../../skills/agent-call/SKILL.md)，本文件只记实现上的坑。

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

## 坑

- **凭据**：headless profile 默认走 `deepseek-official` 路由，要 `DEEPSEEK_API_KEY`，而桌面版用的是账号登录。所以 `dsh-headless.yml` 把 provider 切到 `deepseek-account`，复用 `~/.dsh/.credentials.yaml` 里的登录票据（走 `--patch` 传，不改 profile 本身）。
- **参数顺序**：`--patch` 必须紧跟 `headless`，放到 `--json` 后面会被当成 app 参数报 `unknown option`。
- **git 提交**：workspace-write 沙箱默认看不到 `.git`，要 `--add-dir <repo>/.git`；脚本在 cwd 有 `.git` 时会自动加。
- **长任务**：`dsh headless` 一次可能跑十几分钟，调用方的 Bash 会超时，所以有 `--detach` + `result`。
- **看得见**：`--json` 的事件流里有 `thinking`/`tool_call`/`tool_result`/`text`，`watch` 把它们渲染成人看的进度（前台默认打到 stderr，后台写进 `stream.txt`）。`--open` 会生成 `watch.command` 并用 Terminal 打开，跑完 `exec bash -l` 让窗口留着。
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
