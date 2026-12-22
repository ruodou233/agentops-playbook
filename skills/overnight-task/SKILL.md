---
name: overnight-task
description: >
  agent-orchestration 的别名入口，加载 references/agent-orchestration.md 共享规范。
  触发："过夜任务""后台跑一晚上""无人值守任务""overnight task"，以及明确要求跨会话续跑或由多代理在后台持续交付的任务。
---

# overnight-task — 共享入口

执行时先读[长任务治理规范](../../references/agent-orchestration.md)，按本次授权确定检查时间、停止条件和交付方式。
