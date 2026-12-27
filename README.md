# AgentOps Playbook · 个人 Agent 工作台

让多个 AI 助手共用工作偏好、彼此派工、独立审查方案，并从日常任务里找出值得改进的地方。这里维护工作台的通用实现，独立技能通过 Git 子模块锁定版本。个人账号、聊天记录、联系人、定时任务和机器配置留在本机。

## 在 Mac 上试用

需要 Git、Python 3.10 或更高版本。下面的检查仅运行本地测试。已有同名目录时请另选空目录，不要覆盖原有工作台。

```bash
git clone --recurse-submodules https://github.com/ruodou233/agentops-playbook.git ~/Documents/AgentOps
cd ~/Documents/AgentOps
python3 -B -m unittest discover -s tools/tests
python3 -B -m unittest discover -s automations/tests
```

想先试一条规则，可以从[接入指南](references/getting-started.md)开始。把[共用偏好示例](agent-memory.example.md)中适合自己的内容写到本地 `agent-memory.md`，再按需运行 `bash setup-symlinks.sh`。脚本会接入已安装客户端，遇到已有的其他文件或链接会保留并报告。示例里的权限只描述作者的环境。

[技能入口](skills/README.md) · [本机配置和依赖](references/local-setup.md) · [日审流程](automations/audit-pipeline.md) · [会审配置](references/cross-review-ops.md)

## 里面有什么

### `upgrade-audit.md` — 记忆与规则的升级审计方法论

Agent 的记忆文件（偏好、约定）和 skill 会越写越臃肿，还会互相矛盾。这份是定期体检的判断标准：什么该写进长期记忆、什么只留在当次任务、怎样判断保留或替换、谁能改什么。配套的自动化在 `automations/`。

### `automations/` — 定时流水线

| 内容 | 说明 |
|---|---|
| `audit-pipeline.md` | 日审规则。配套 audit_runner.py 管理进度，audit_material.py 准备材料，check_delivery.py 检查交付记录 |
| `distill-scan.py` | 把 Codex / Claude Code 的会话记录按时间窗口导出成可读文本，供审计和复盘用；带测试 |
| `polymarket-watch/` | 每日资讯简报的完整采集套件：Polymarket 盘口、App Store 六榜、HN / Reddit / GitHub / HF / V2EX 社区热度、MOD 平台热门，全部免 key，带 fixture 测试与两阶段提交 |

定时任务的落法：写一个受控脚本，主体参数白名单写死，再用 launchd plist 定时调用。脚本改了先跑它自己的测试，再 `launchctl kickstart` 重载。

### `tools/` — 命令行小工具

| 工具 | 用途 |
|---|---|
| `agent-chrome/` | 起一个 Agent 专用 Chrome（独立 profile，`127.0.0.1:9223`），复用日常 Chrome 的登录态，按站点维护自己的登录；解决「远程调试每次都要用户点允许」的老问题 |
| [`agent-call/`](tools/agent-call/README.md) | 在不同命令行客户端之间派活、续聊、后台收结果 |
| [`docs-backup/`](tools/docs-backup/README.md) | 把 `~/Documents` 里的文字与代码每天推到私有 git 仓，媒体和第三方代码按规则排除；Swift 单文件，launchd 常驻 |
| `mail-mcp/` | 只依赖标准库的邮件 MCP（IMAP/SMTP），给 Agent 收发信、取验证码；凭据读 `~/.config/agent-mail/credentials.json` |
| `apple-stt/` | 用系统 Speech 框架做离线语音转写 |
| `web-search/` | 命令行联网搜索 |
| `review.py` | [三路跨厂商会审](references/cross-review-ops.md)：按主审厂商分配 Claude、Gemini 和 GPT，独立优化和调研，再精简 |
| `doc-lint.py` | 检查多份文档里的断引用、跨文件重复句和常驻上下文体积 |

### `references/` — 本机运维经验

- [`agent-orchestration.md`](references/agent-orchestration.md#子代理边界要清楚)：多个 Agent 分工跑长任务时的派活、并行和收尾约定
- `model-pins.md`：换模型时该改哪几处，以及「看到的型号不等于实际发出的型号」这类路由坑
- `dsh-外部控制调研.md`：外部程序控制桌面 Agent 的几条路线对比
- `document-export.md`：本地文档转 PDF / 图片的命令

### `setup-symlinks.sh` — 目录布局与软链

让 `~/.claude`、`~/.codex`、`~/.agents` 共用同一套 skill 和记忆文件，避免多份副本各自漂移。改之前先看清每段是建链还是删链。

## 相关仓库

独立发布的技能与相关资料可以按需选用。

- 目录页：[agentops-skills](https://github.com/ruodou233/agentops-skills)
- 会审：[cross-review](https://github.com/ruodou233/cross-review)
- 审计：[upgrade-audit](https://github.com/ruodou233/upgrade-audit)
- 交接：[handoff](https://github.com/ruodou233/handoff)
- 其他：`agent-orchestration`、`work-to-skill`、`de-ai-taste`、`web-access` 等

## 说明

启用真实任务前，按自己的机器核对路径、账号、服务费用和对外发送权限。

<!-- skill-support -->
<a id="skill-help"></a>

## 需要帮忙，或想给我提个建议？

我是错误乱码。我把平时和 AI 一起干活用的这套工作台整理出来，免费分享给你。

如果你装到一半就卡住了，告诉我停在哪一步就好。你不必先弄懂整套工作台。

遇到困难或想提建议，可以[在 GitHub 公开留言](https://github.com/ruodou233/agentops-playbook/issues/new)，也欢迎直接提 PR。哪怕只留一句话也行。不用 GitHub 的话，在小红书找「错误乱码」、微信公众号找「能工智人错误乱码」，或在 B 站找「若逗道人」。

不知道怎么写，就跟助手说“帮我把刚才的问题整理成给作者的留言”。先看草稿，删掉隐私再发送。只在聊天里说，我还收不到。

**[查看版本](https://github.com/ruodou233/agentops-playbook/tags)** · [更新说明](https://github.com/ruodou233/agentops-playbook/releases)　工作台里的每个技能按自己的版本检查。想让助手用时自动检查，可以说“以后用这个技能时，允许检查 GitHub 上的新版”。支持运行 Python 3.9+ 的助手可用技能目录里的 `python3 -I scripts/skill_update.py --online` 读取本仓库的公开版本清单，结果按仓库在本机缓存 24 小时。GitHub 能看到请求来源，脚本不上传对话或本地文件，也不会安装更新。可以说“以后不用提示，也不要检查更新”。模型或外部服务可能另行收费。
<!-- /skill-support -->
