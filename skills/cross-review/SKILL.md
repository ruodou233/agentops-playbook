---
name: cross-review
description: 用户要求内审、跨审或重要方案需要会审时使用。定稿前三路审查，实施后单路对账。普通、低风险、易回滚的改动不触发。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# 本机会审

先读 `https://github.com/ruodou233/cross-review/blob/main/SKILL.md`。在 AgentOps 根目录运行。`--mode internal` 用当前入口的模型做内审，`--mode cross` 按厂商分工做跨审。

跨审按实际主审厂商指定 `CROSS_REVIEW_LEAD`，可选 `gpt`、`claude`、`gemini` 或 `other`。嵌套调用时进程标记可能指向发起方。

两种方式由同一工具组装提示、接收原文并归档。内审由当前入口用原生独立会话收发，按主审选定的模型执行。跨审由现有接口收发。只把获准的相同材料交给各路，只有调研位可检索。

按通用协议「送审材料」组装。`--request` 放原话及必要上下文，`--material` 放其余材料。只传显式获准的内容。

```bash
python3 tools/review_runtime.py run --mode cross --phase pre --role all \
  --review-id ID --request request.md --material material.md
```

主审直接读三路原文，避免摘要遗漏关键反例。定向问题用 `--optimization-questions`、`--research-questions`、`--simplification-questions`。单路补审用 `--role`，补精简时附前两路原文与本轮检索状态。模型和厂商信息记入归档，交给精简位的检索摘要只说明证据状态。

只有调研位请求联网。交付前读配对的 `pre-research-*-evidence.json`，区分联网请求、检索事件、结构化来源和主审已核实的事实。优先核实会改变决定的主张。仅缺证据时补查缺口，保留有效的其他意见。

## 实施后验收

实施后统一用 `--phase post`。通常指定 `--mode internal`，默认用 GPT‑6.3（`gpt-6.3-astra`），需要跨厂验收时指定 `--mode cross`。把最终确认方案及后续改口、交付物和验证证据一起放入 `--material`，全新会话单路对账，不启用搜索。

```bash
python3 tools/review_runtime.py run --mode internal --phase post --review-id ID \
  --request request.md --material plan-and-evidence.md --diff actual.diff
```

原始材料与意见归档在 `cross-review/archive/<review-id>/`，调用前说明位置。送审只使用获准外发的材料。路由、证据、补审和 `bin/claude-review` 见 `references/cross-review-ops.md`。

<!-- skill-credit -->
## 来源与更新

「[独立会审](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[独立会审](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
