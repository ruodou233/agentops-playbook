# agent-chrome：所有 Agent 共用的后台 Chrome

本机所有 Agent（Claude Code、Codex、WorkBuddy 及其子代理）都通过这一个后台 Chrome 用用户的登录态，不碰用户正在用的 Chrome。

为什么要它：连日常 Chrome 的 9222（`chrome://inspect` 里的开关），每建立一个新连接都会弹一次「允许远程调试」，Chrome 不提供永久允许（[chrome-devtools-mcp#825](https://github.com/ChromeDevTools/chrome-devtools-mcp/issues/825)）。用非默认 profile、固定端口启动的 Chrome 不弹这个窗口（[Chrome 136 说明](https://developer.chrome.com/blog/remote-debugging-port)），不抢焦点，可以同时被多个 Agent 连接。

## 用法

```bash
agent-chrome start      # 后台无界面启动；已经在跑就直接返回。CDP 地址 http://127.0.0.1:9223
agent-chrome status     # 运行状态、内存、各站点有没有登录 Cookie
agent-chrome restart    # 重新同步日常 Chrome 的登录态（用户刚在日常 Chrome 登录了新站点时用）
agent-chrome login URL  # 打开有窗口的专用 Chrome，让用户登录 Google / LinkedIn 等，Cmd+Q 退出后保留
agent-chrome stop
```

- 连接方式：`chromium.connectOverCDP('http://127.0.0.1:9223')`；或者用 web-access 的代理 `http://localhost:3456`（`config.env` 写 `WEB_ACCESS_BROWSER=agent`，Chrome 没在跑时会自动拉起）。
- 每个子代理开自己的后台标签（`Target.createTarget` 加 `background: true`），用完关掉。页面 20 分钟没有变化，Chrome 会自动关闭（`AGENT_CHROME_IDLE_MIN` 可以改），下次用的时候再 `start`。
- `restart`、`login`、`stop` 会关掉所有 Agent 正在用的标签，别的任务还在跑时不要调用。

## 登录态从哪来

- 每次冷启动，用 sqlite 在线备份把日常 Chrome 的 `Cookies` 快照合并进 `~/.agent-chrome/profile`，由 Chrome 自己用钥匙串解密，不会弹窗。所以日常 Chrome 里登录过的站点（B 站、抖音、小红书、知乎、微博、X、GitHub、飞书……）都能直接用，用的就是用户日常那个号。
- Google、YouTube、LinkedIn 不从日常 Chrome 复制：Google 的设备绑定会话（[DBSC](https://developer.chrome.com/docs/web-platform/device-bound-session-credentials)）和 LinkedIn 的会话检测，可能把用户的日常浏览器登出。这几个站点用 `agent-chrome login` 在专用 Chrome 里单独登录一次，之后的同步不会覆盖。新榜、友望是 Agent 在专用 Chrome 里扫码登录的，同样不从日常 Chrome 覆盖；完整名单见 `agent-chrome.mjs` 的 `OWN_SITES`。
- 只复制 Cookie。把令牌存在 localStorage 的站点会显示未登录，这种情况就用 `login` 在专用 Chrome 里登录一次。
- 会话 Cookie（关浏览器就失效的那种，阿里云控制台就是）同步时改成一年后过期，否则专用 Chrome 一启动就丢、一直显示未登录。
- 同步的是冷启动那一刻日常 Chrome 的 Cookie 快照：日常 Chrome 里已经掉线的站点，这里同样未登录。遇到时先请用户在日常 Chrome 重新登录，再 `agent-chrome restart`。

## 风控严的平台

社区经验值，不是官方标准。出现验证码、「环境异常」（BOSS 的 code 37）、「安全限制」（小红书的 300011）时，这个站点停 24 小时，不要换个通道接着跑。

| 平台 | 读取 | 写操作 |
|---|---|---|
| 小红书（主号） | web-access 代理对所有 Agent 统一限速和熔断（X、BOSS、知乎、微博、抖音、快手、百度、搜狗、Bing 也一样），用法见 `~/Documents/web-access/references/site-patterns/rate-limits.md`；不经代理直接连 9223 的脚本要自己守节奏，并认 `~/.agent-chrome/cooldown/<平台>.json` | 每天最多发 1 篇笔记，评论回复 5–10 条、间隔 30–90 秒；内容用了 AI 要按社区公约标注 |
| BOSS 直聘 | 搜索间隔 30–60 秒 | 主动沟通每天 50 条以内，间隔 30–90 秒随机，只在白天发；平台上限是 150 条 |
| LinkedIn | 低频 | 站内不自动投递；岗位到公司官网投 |

依据：[boss-agent-cli 风险记录](https://github.com/can4hou6joeng4/boss-agent-cli/blob/HEAD/docs/platform-risk.md)、[xiaohongshu-mcp#777](https://github.com/xpzouying/xiaohongshu-mcp/issues/777)、[opencli#2562](https://github.com/jackwener/opencli/issues/2562)、[get_jobs](https://github.com/loks666/get_jobs)。无界面 Chrome 在 BOSS 上发消息被识别的风险高于有窗口的 Chrome，写操作出问题时先查这一点。
