# DSH 外部控制调研：从外部往桌面版已开着的会话发消息

调研对象：DeepSeek Harness 桌面版 0.2.2-rc.5（`/Applications/DeepSeek Harness.app`，build `3f85d888`）。调研日期 2026-11-30。

## 结论

**能做到。**

桌面版不是一个封闭的窗口，而是 Electron 外壳加一个本机 Host 进程：Host 在 `127.0.0.1:<随机端口>` 上跑 Web GUI 和 `/api`，桌面窗口自己的前端也走同一套 `/api`。外部进程只要拿到 Host 认可的鉴权 cookie，就能像 GUI 一样调用 `session/prompt` 往**任意 sessionId**（包括正开着的会话）发用户消息，再用 `session/wait` 等它跑完、拿回答复。消息写进同一个会话日志，打开该会话的 GUI 会实时显示（已用一次性测试会话实测，见「实测」）。

`dsh headless --session-id` 这条路走不通：桌面 Host 一直持有会话写锁，headless 会被拒绝；另外 GUI 建的会话预设是 `standard`，headless 一次性运行器根本不支持接这种会话。

## 架构事实

| 事实 | 证据 |
|---|---|
| 桌面 Host 是独立进程：`DeepSeek Harness --expose-internals …/dsh-desktop-host/lib/index.js …/app.asar/dsh ~/.dsh/profiles/desktop …` | `ps`，PID 5573 |
| Host 以 `--host 127.0.0.1 --port 0` 启动 Web 应用，端口由系统随机分配 | `app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/index.js` 第 341–380 行 |
| Host 把带启动 token 的 URL 通过 IPC 交给 Electron，不落盘、不打日志 | 同文件第 515–523 行 `ctx.connection.authenticatedUrl(...)` → `process.send({type:"ready",url})`；`~/Library/Logs/DeepSeek Harness/` 为空 |
| 桌面窗口的前端与浏览器版共用 Host 的 `/api` 和 `/api/remote.mux` WebSocket | `app.asar/lib/main.js` 第 20809–20816 行 `streamBaseUrl: new URL(hostUrl).origin` |
| 用户的 desktop profile 加载了 `dsh-experimental-inspector-profile`，Host 额外监听 `127.0.0.1:9230`（Node CDP 调试端口） | `~/.dsh/profiles/desktop/package.json` 的 bundles；`curl 127.0.0.1:9230/json/list` 返回 `DeepSeek Harness Host` |

### 鉴权（`@deepseek-ai/dsh-client-connection`，`lib/index.js`）

- `/api/*` 每个请求先过 Host/Origin 校验（Host 必须是回环地址，拒绝 `sec-fetch-site: cross-site`），再验 cookie，失败返回 401/403（第 742–750 行 `admit`，第 777 行 `isTrusted`）。
- 两种合法 cookie：
  1. **浏览器 cookie（v1）**：`GET /?token=<启动token>` 换取，cookie 名 `dsh-auth-<base64url(sha256("127.0.0.1:<port>"))>`，值 `v1.<base64url(JSON{version:1,authority,issuedAt,expiresAt})>.<base64url(HMAC-SHA256(secret, body))>`（第 274–370 行、第 455–480 行）。
  2. **API cookie（v2）**：`GET /connect?token=<启动token>&interactions=none|answer` 换取，对应独立的 owner Peer（第 497–536 行、第 797 行）。
- **签名密钥落在磁盘上**：`~/.dsh/.credentials.yaml` 的 `records."client-connection/browser-session".payload.secret`（32 字节 base64url，文件权限 600）。README 原文：「本地提供方把它持久化到 `$DSH_HOME/.credentials.yaml`」。
- 校验只看签名、authority、时间窗（`expiresAt - issuedAt ≤ cookieMaxAgeDays`，默认 30 天）（第 559–570 行）。所以**读得到这份密钥的本机进程可以自己签 v1 cookie**，不需要启动 token。启动 token 只在 Host 内存里，外部拿不到。

### RPC 协议（`dsh-client-connection` 第 887–925 行；`dsh-api-gateway/lib/index.js` 第 1491–1504 行）

```
POST http://127.0.0.1:<port>/api/<namespace>/<method>
content-type: application/json
cookie: <上面签的 cookie>

{"type":"client-request","rpcId":"<uuid>","method":"<namespace>/<method>",
 "payload":{"args":{"<参数名>": {...}}}}
```

响应：`{"type":"server-response","rpcId":…,"result":{"ok":true,"value":…}}`，业务错误为 `ok:false` + `error.code`。参数名要和 typert 描述符完全一致（多一个少一个都报 `gateway/arguments-invalid`）。

### 用到的接口（`dsh-api-session-controller/lib/typert.host.js`）

| 接口 | 参数 | 用途 | 行号 |
|---|---|---|---|
| `session/list` | `{"_request":{}}` | 列出全部会话：sessionId、cwd、title、running、inbox、权限等，不唤醒 Agent | 2168 |
| `session/create` | `{"request":{"cwd":"…"}}` 或 `workspaceId` | 新建会话 | 2022 |
| `session/prompt` | `{"request":{"requestId":uuid,"sessionId":…,"mode":"queue"\|"steer","content":[{"type":"text","text":…}]}}` | 发一条用户消息。`queue` = 空闲时立即开新轮次、忙时排到下一轮；`steer` = 插进当前轮次。冷会话会被自动恢复。`requestId` 重复时幂等 | 2417 |
| `session/state` | `{"request":{"sessionId":…}}` | `cursor`（最新事件 seq）、`running`、`queue`、`pendingInput` | 2547 |
| `session/wait` | `{"request":{"sessionId":…,"timeoutMs":…,"afterSeq":…}}` | 等会话空闲或需要人工输入；返回 `reason: idle\|input-required\|timeout`，并带 `afterSeq` 之后的 assistant 记录（新的在前） | 2612 |
| `session/events` | `{"request":{"address":{"kind":"session","sessionId":…},"beforeSeq"?:…,"maxMessages"?:…}}` | 从日志尾往前翻页读事件（`cursor`、`records`、`hasMore`）；用户消息是 `user/message`，`data.source.rpcId` 等于 prompt 的 `requestId`；轮次边界是 `turn/start`、`turn/end` | 314 |
| `session/cancel` | `{"request":{"sessionId":…}}` | 中断当前轮次 | — |
| `workspace/archiveSession` | `{"request":{"sessionId":…}}` | 把会话从侧栏隐藏 | `dsh-api-workspace-controller` |

另有 `session/follow`、`session/observeEvent` 等流式接口，需要走 `/api/remote.mux` WebSocket，本次没用。

### 写锁（DeepSeek Harness 的 app.asar 内 dsh/node_modules/@deepseek-ai/dsh-session-persistence-jsonl/README.zh.md 第 168 行）

每个会话目录下 `session.lock` 用 `flock(2)` 独占，一个会话同一时刻只有一个写入方。实测 Host 进程（PID 5573）对 8a17b118 的 `session.lock` 持有写句柄（`lsof` 显示 `56w`）。Host 加载过的会话会一直持锁，直到 Host 退出。

### 插件机制（「一切皆插件」）

- desktop profile 由 `~/.dsh/profiles/desktop/package.json` 的 `dsh.profile.bundles` 加 `cordis.patch.yml` 组成，插件装在该目录的 `node_modules`（`dsh plugin --profile <name> add <pkg>`；desktop profile 由 Electron 管理，CLI 不能启动它）。
- 插件是 Cordis 插件，能拿到 `ctx.sessionController`（prompt/create/…）、`ctx.webServer.register()`（注册 HTTP 路由）、`ctx.connection`、`ctx.schedule` 等服务。已装的 `dsh-feishu-plugin` 就是现成的样例：飞书消息 → `ctx.sessionController` → 会话，一个话题对应一个会话。
- 所以「写一个本地插件，开一个本机控制口」也能做到，但要重启桌面版加载插件；效果上等于把上面的 HTTP 路线包一层，没有新能力。

### 收件箱（inbox）

- `agent/inbox/spliced` 是会话自己的消息队列事件：`session/prompt` 的 `queue`/`steer` 消息就进这个 inbox（投影里分 `next-turn`、`next-step` 两条）。外部投递到 inbox 的正式入口就是 `session/prompt`。
- `send_message`、`list_agents` 是**模型可调用的工具**（`dsh-tool-subagent-control`），只能在同一棵子代理树里互发，外部进程用不了。

### CLI

- `dsh --help`：只有 `--profile`、`--patch`、`--dump-config` 等启动选项，没有 `send`/`attach` 子命令。
- `dsh headless --help`：有 `--session-id <id>`（续写已有会话）、`--json`、`--permission-mode`、`--approval-policy`、`--add-dir`。
- `dsh --profile desktop …` → `error: profile "desktop" is managed exclusively by the Electron application`。

## 实测（一次性测试会话，未碰 8a17b118）

工具：一个约 30 行的 Python 原型（读密钥 → 签 cookie → POST `/api/...`），外加 agent-chrome 里的一个后台标签页，用来观察 Web GUI。全程没有操作用户的鼠标键盘。

1. **鉴权**：自签 v1 cookie 调 `session/list` → 200，返回全部会话（包括 8a17b118，`running:false`，标题「Claude Code 新版页面样式问题排查」）。不带 cookie → 401。
2. **新建会话**：`session/create {"cwd":"/tmp/dsh-probe"}` → `session-3419b9c0-c669-4454-a2f0-3047b76622ef`。
3. **注入 → 执行 → 读回**：`session/prompt`（queue）发「用 bash 执行 `echo probe-ok > /tmp/dsh-probe/out.txt`，然后回复：注入成功」→ `{"accepted":true}`；`session/wait timeoutMs=90000` → `reason:"idle"`，记录里有 `assistant/message` 文本「注入成功」；`/tmp/dsh-probe/out.txt` 的内容是 `probe-ok`。
4. **GUI 实时可见**：在 agent-chrome 后台标签页打开 `http://127.0.0.1:58832/`（预先写入自签 cookie，直接进入，没走 token 页）。侧栏「未分组」里出现「外部注入测试执行」；打开后能看到注入的消息和回复。GUI 停在该会话时再注入第二条（`sleep 8`），3 秒内 GUI 显示新的用户消息和「正在运行命令 · 等待 8 秒…」「深度求索中」。之后新建的会话也实时出现在侧栏。
5. **运行中插话**：第三条 `queue`（`sleep 6`）运行时，再发一条 `steer`「回复时末尾加上 STEER-OK」。GUI 立刻显示插话气泡，最终回复是「第三条完成 STEER-OK」，说明 steer 进了正在运行的轮次。
6. **headless 续写**：
   - 续写 GUI 建的会话 → `dsh: session "…" runs under agent preset "standard", which the one-shot runner does not compose`。
   - headless 新建会话 `session-4b2990d7-…`（回复 H1）→ 通过 HTTP 往这个冷会话 `session/prompt` → Host 自动恢复并回复 H2（HTTP 能接管 headless 会话）→ 再用 headless `--session-id` 续写 → `is already owned by an active write handle`（Host 持锁，headless 被拒）。
7. **桌面窗口本身**：用 `screencapture -l <窗口号>` 静默截图，桌面窗口停在 8a17b118。为了不动鼠标，没有在桌面窗口里切到测试会话。桌面窗口被其他窗口挡住时，截图里的侧栏没有刷新出测试会话，可能是被遮挡时 Chromium 停止重绘、截到的是旧画面，不能据此下结论。桌面窗口和浏览器标签页跑的是同一套前端代码，连的是同一个 Host 事件流，按理同样实时，但**没有在桌面窗口里直接看到**。
8. **9230 Inspector**：CDP 连接无需鉴权，只暴露 Host 一个执行上下文（`no-document`），桌面渲染进程没有接入，所以读不到界面状态。

测试会话已归档（`workspace/archiveSession`），侧栏不再显示，会话文件保留在：

- `~/.dsh/sessions/--tmp-dsh-probe--/session-3419b9c0-c669-4454-a2f0-3047b76622ef/`（主测试会话）
- `~/.dsh/sessions/--tmp-dsh-probe--/session-2e5a57ae-76c4-4f89-8961-84e8a7189a67/`（空白会话，只有目录）
- `~/.dsh/sessions/--private-tmp-dsh-probe--/session-4b2990d7-f43b-47c5-b94e-d4c0d392ba73/`（headless 建、HTTP 接管的会话）

## 路线评估

| 路线 | 能否给已开着的桌面会话发消息并继续干活 | 用户能否实时看到 | 稳定性 | 实现量 | 风险 |
|---|---|---|---|---|---|
| **A. HTTP `/api` + 自签 cookie**（推荐） | 能（实测，包括冷会话自动恢复、运行中 queue/steer） | 能（Web GUI 实测实时；桌面窗口同源，未直接目视） | 端口每次启动都变，用 `lsof` 现找；密钥长期不变；接口名和 cookie 格式属于内部实现，0.2 预览版升级时可能变 | agent-call 加约 100–150 行 Python | 见下文「风险」 |
| B. `/connect?token=` 换 API cookie | 能 | 能 | 启动 token 只在内存里，外部拿不到；要么从 9230 Inspector 在 Host 里执行代码取出，要么装插件把它写到文件 | 要装插件或借 CDP，比 A 绕 | CDP 能在 Host 里执行任意代码 |
| C. 本地 Cordis 插件（如开 unix socket，或启动时把端口和 token 写到 ~/.dsh 下一个端点文件） | 能 | 能 | 插件 API 在 0.2 也在变；要重启桌面版 | 插件约 50 行加 profile 配置，agent-call 侧和 A 差不多 | 改用户 profile，要重启桌面版 |
| D. `dsh headless --session-id` | **不能**：Host 持锁；`standard` 预设的会话 headless 不支持 | — | — | 已有 | — |
| E. 9230 Inspector 在 Host 里执行代码调 `ctx.sessionController` | 理论上能 | 能 | 依赖实验性 inspector bundle 开着 | 中 | 等于远程执行任意代码，不推荐 |

## 落地：agent-call `dsh --session`

按路线 A 已实现：`agent-call dsh sessions`、`agent-call dsh --session <id> [--steer] [--detach] "任务"`。用法见 skill `agent-call`，实现要点见 `tools/agent-call/README.md`。

## 风险与没验证到的

- **没直接目视桌面窗口实时刷新**：只在同一 Host 的 Web GUI 标签页里验证了。桌面窗口用的是同一套前端和事件流，预计一致；第一次用时让用户看一眼桌面窗口即可确认。
- **和用户同时输入**：不会写坏日志（Host 单写入方，inbox 串行）。但消息会穿插：用户正在跑的轮次里，`queue` 消息排到下一轮，`steer` 会改变当前轮次的方向。默认用 `queue`，`steer` 只在明确要插话时用。注入的消息在 transcript 里显示成普通用户消息。
- **会话需要人工输入**：`session/wait` 返回 `input-required` 时（审批、提问），外部端目前只能报告，不能代答（有 `userQuestions` 相关接口，未调研）。8a17b118 当前权限是 `danger-full-access`，审批基本不会出现，但模型主动提问仍有可能。
- **版本升级**：`/api/session/*` 的接口名、参数名（如 `_request`）、cookie 格式、`.credentials.yaml` 结构都是内部实现，没有稳定性承诺（官方说明写着「插件 API 都会继续快速迭代」）。升级后第一次用如果报 `arguments-invalid` 或 401，就按本文的文件路径重新核对。
- **安全面**：这份密钥等于 Host 的完整 owner 权限（能读写所有会话、执行工具）。这台机器上其他同用户进程本来就能读这个文件，自签不算新增暴露；不要把签出的 cookie 写进日志。另外 9230 Inspector（用户 profile 里的 `dsh-experimental-inspector-profile`）对本机任何进程开放，可以无鉴权在 Host 里执行代码，平时用不到的话可以考虑关掉。
- **`session/wait` 细节**：返回的记录是新的在前；`timeoutMs` 上限没测。实测它要等整个队列清空才回 `idle`：A 在跑时排进 B，等 A 的 wait 会一直等到 B 也跑完，返回的最新答复是 B 的。所以取答复不能看「最新一条 assistant」，agent-call 改为用 `session/events` 按 `rpcId` 找自己那一轮。
- **会话归 Host 持锁**：被 HTTP 唤醒过的会话会一直由 Host 持锁，之后 headless 无法续写，只能继续走 HTTP。
