# 换模型去哪里改，实际路由去哪里查

换模型或改档位时按下面清单改，免得漏掉一处。当前用的是哪个型号，以这些配置和代码常量为准，本文不抄。

## 改模型

- WorkBuddy 定时任务「每日资讯简报」：在 WorkBuddy 界面里勾选型号
- 每日升级审计、涨粉榜观察：Codex 本机「定时任务」项目的对应自动化。
- `~/.claude/settings.json` 的 `modelSettings.<model>.autoCompactWindow`：1M 窗口的模型默认在约 40 万 token 处自动压缩，这个键把它抬到 1000000。换模型时不补这一条会悄悄退回 40 万，表现为「明明有 1M 却很早开始压缩」
- 本机 `tools/review_runtime.py`：`CLAUDE`、`GPT`、`GEMINI` 和 `routes`；默认推理档见 `tools/review.py` 的 `EFFORT_DEFAULT`
- `bin/claude-review`：`MODEL` / `REVIEW_EFFORT`
- `~/.codex/config.toml`：Codex 全局默认
- `references/cross-review-ops.md`：Codex 备用审查命令里的 `-m`

`~/.claude/settings.json` 的 `env` 由内核自己读，别用 `ps eww` 判断它有没有生效：2026-12-10 实测该文件 13 个键，内核进程环境里只看到 7 个（`PATH`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、三个 `ANTHROPIC_DEFAULT_*_MODEL`、`CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS`），`ANTHROPIC_MODEL`、`GH_CONFIG_DIR`、`OPENAI_BASE_URL`、`CLAUDE_STREAM_IDLE_TIMEOUT_MS` 都不在里面，照这个下结论会把已经生效的配置当成没生效。

## 查实际路由

先区分命令行和桌面入口。用不含私人内容的短任务分别验证，命令行成功不代表桌面定时任务已恢复。`bin/claude-review` 依赖用户另配的本地网关（`127.0.0.1:15722`），它按上游选一张 `MODEL_MAPS` 表改写请求型号，各家的表差别很大。所以看到请求的型号，不等于实际发出的型号：

1. 先查当前上游：`sqlite3 -readonly ~/.cc-switch/cc-switch.db "select name, json_extract(meta,'$.upstreamHost') from providers where app_type='claude-desktop' and is_current=1"`
2. 再在网关脚本里找那个上游对应的表，看请求型号会被改成什么。

网关还会对非官方上游剥掉 `system` 首位的 `x-anthropic-billing-header` 文本块：Bedrock 系上游把它当保留关键字，整条请求 400 `ValidationException`，而官方 `api.anthropic.com` 认这个块。所以换成非官方上游后如果所有请求都 400、报错里带 ValidationException，先看这个块变了没有，别先去查模型型号。

## 服务端搜索

本机 tokenshengsheng 的 Bedrock 转发路径上，服务端 `web_search` / `web_fetch` 曾报 400 `tool type ... is not supported`。已测版本见下，其他版本按实测判断。需要联网时可用本地 `web search`（DeepSeek Search API）。
网关原先会把 `web_search_20250305` 改写成 `20260209`，实测两版都 400，该改写已于 2026-12-08 删除；再加回来只会让报错里的版本号失真。
