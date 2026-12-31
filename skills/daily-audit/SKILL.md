---
name: daily-audit
description: 每日审计、daily audit、扫描对话或跨任务提出长期规则建议时，读取 upgrade-audit.md。单次流程转技能用 work-to-skill。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# 共享升级审计入口

先读 [升级审计原则](../../upgrade-audit.md)。定向审查按用户指定范围取材。全量审计或处理待决事项时再读 [日审流程](../../automations/audit-pipeline.md)，避免把完整日审流程套在一次局部咨询上。

<!-- skill-credit -->
## 来源与更新

「[每日审计](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[每日审计](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
