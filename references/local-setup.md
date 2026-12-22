# 按需接入本机服务

核心脚本和测试可直接在仓库运行。各客户端、外部服务、登录凭据和定时调度需自行配置。首次试用可只运行 README 中的离线测试。

| 能力 | 使用前准备 |
|---|---|
| 命令行派工 | 按 [agent-call 说明](../tools/agent-call/README.md) 安装实际要调用的客户端。 |
| 会审 | 通用跨审入口是 `tools/review.py`。可选 `tools/review_runtime.py` 提供 Codex 原生内审和专用网关接入。详见[两种入口的配置](cross-review-ops.md)。本地 Claude 网关需要另行配置。 |
| 每日审计 | 在本机写好 `agent-memory.md` 并明确可读的会话范围。先运行 `python3 automations/audit_runner.py status`。新安装时运行 `python3 automations/audit_runner.py init`，从当前时刻开始记录进度，已有进度不会覆盖。完整日审读取真实对话，需配置 Codex 及可用模型，启用前检查 `audit_material.py` 中的模型。 |
| 交付检查 | 若使用前端资料检查，将相对家目录的资料路径写入 `automations/state/delivery.local.json`，例如 `{"front_dir":"Documents/frontend"}`。 |
| 文档检查 | 可在 `~/.config/agentops/doc-lint-ignore` 逐行填写仅本机需要忽略的路径。 |
| 飞书镜像 | 只供另有私有 Git 仓的用户按需启用。需要 lark-cli、私有仓 origin/main 上的 agent-memory.md 和 `AGENTOPS_LARK_DOC_URL` 或 `~/.config/agentops/lark-agent-memory-url`。请勿向公开仓提交个人记忆。 |
| 每日资讯 | 采集与发送可分开使用。操作说明中的本机命令别名需绑定到实际采集脚本，推送前先配置本人收件人。 |
| 微信、浏览器与备份 | 私有微信索引、作者的登录环境、备份仓库和调度配置不随仓库分发。示例中涉及这些入口时可跳过，或换成你自己的服务。 |

修改通用实现直接在此仓进行。子模块内的改动先在各自仓发布，再更新这里记录的提交号。个人工作台只引入已核对的版本。安装不会自动创建定时任务或发送消息。

定时工作示例见[日报交接](../automations/daily-handoff.md)、[涨粉观察](../automations/zhangfen-observation.md)和[前端筛选](../automations/frontend-selection.md)。按需为各客户端设置路径、时间与额度。审计时引用的排除记录与待决清单由使用者自行建立，首次运行可留空。
