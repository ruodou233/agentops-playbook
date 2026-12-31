---
name: overnight-task
description: >
  agent-orchestration 的别名入口，加载 references/agent-orchestration.md 共享规范。
  触发："过夜任务""后台跑一晚上""无人值守任务""overnight task"，以及明确要求跨会话续跑或由多代理在后台持续交付的任务。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# overnight-task — 共享入口

执行时先读[长任务治理规范](../../references/agent-orchestration.md)，按本次授权确定检查时间、停止条件和交付方式。

<!-- skill-credit -->
## 来源与更新

「[过夜任务](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[过夜任务](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
