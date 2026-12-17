# 换模型去哪里改，实际路由去哪里查

换模型或改档位时按下面清单改，免得漏掉一处。当前用的是哪个型号，以这些配置和代码常量为准，本文不抄。

## 改模型

- WorkBuddy 定时任务「每日资讯简报」：在 WorkBuddy 界面里勾选型号
- Claude 定时任务「每日升级审计」：跟桌面版默认模型
- `~/.claude/settings.json` 的 `modelSettings.<model>.autoCompactWindow`：1M 窗口的模型默认在约 40 万 token 处自动压缩，这个键把它抬到 1000000。换模型时不补这一条会悄悄退回 40 万，表现为「明明有 1M 却很早开始压缩」
- `tools/review.py`：`MODEL`、`CLAUDE`、`GPT`、`GEMINI`、`routes` 和 `EFFORT_DEFAULT`；配置见 [跨审说明](cross-review-ops.md)。
- `bin/claude-review`：`MODEL` / `REVIEW_EFFORT`
- `~/.codex/config.toml`：Codex 全局默认
- `references/cross-review-ops.md`：Codex 备用审查命令里的 `-m`

`~/.claude/settings.json` 的 `env` 由内核自己读，别用 `ps eww` 判断它有没有生效：2026-12-10 实测该文件 13 个键，内核进程环境里只看到 7 个（`PATH`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、三个 `ANTHROPIC_DEFAULT_*_MODEL`、`CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS`），`ANTHROPIC_MODEL`、`GH_CONFIG_DIR`、`OPENAI_BASE_URL`、`CLAUDE_STREAM_IDLE_TIMEOUT_MS` 都不在里面，照这个下结论会把已经生效的配置当成没生效。

## 查实际路由

本机 Claude 请求都经网关 `~/Library/Application Support/AgentOpsRuntime/claude-gateway-cap.mjs`（`127.0.0.1:15722`），它按上游选一张 `MODEL_MAPS` 表改写请求型号，各家的表差别很大。所以看到请求的型号，不等于实际发出的型号：

1. 先查当前上游：`sqlite3 -readonly ~/.cc-switch/cc-switch.db "select name, json_extract(meta,'$.upstreamHost') from providers where app_type='claude-desktop' and is_current=1"`
2. 再在网关脚本里找那个上游对应的表，看请求型号会被改成什么。

网关还会对非官方上游剥掉 `system` 首位的 `x-anthropic-billing-header` 文本块：Bedrock 系上游把它当保留关键字，整条请求 400 `ValidationException`，而官方 `api.anthropic.com` 认这个块。所以换成非官方上游后如果所有请求都 400、报错里带 ValidationException，先看这个块变了没有，别先去查模型型号。

## 服务端搜索

当前上游 your-upstream 走 Bedrock 转发，不支持服务端 `web_search` / `web_fetch`：任何版本号都返回 400 `tool type ... is not supported`。要联网搜索得走本地工具 `web search`（DeepSeek Search API），不靠上游。
网关原先会把 `web_search_20250305` 改写成 `20260209`，实测两版都 400，该改写已于 2026-12-08 删除；再加回来只会让报错里的版本号失真。
