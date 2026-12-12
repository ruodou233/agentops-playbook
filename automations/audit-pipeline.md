# 每日升级审计 · 执行合同

本文件是每日升级审计的执行合同，由 Claude 桌面版定时任务每天跑一轮：扫描、判断、改文档、提交在一个会话里做完，靠水位衔接，错过一次只是推迟。什么配写进文档、谁能改什么，见 `upgrade-audit.md`，开工前先读它。

## 约定

- 仓库 `/Users/you/Documents/AgentOps`（它是指向 `~/Library/Application Support/AgentOpsRuntime/repo` 的软链，同一份）。日期时间一律 Asia/Shanghai，开工先 `date`。
- **队列** `audit-reports/pending.md`，两节：「待处理」放已确认、本轮没做完的事，下一轮先接着做；「待用户决定」放 `upgrade-audit.md`「谁能改什么」里归用户先拍板的事。条目 `### <YYMMDD-NN>｜<一句话问题>`，正文写目标路径、问题和证据（文件:行、命令输出或对话原文定位）。处理完移出。
- **否决记录**：单独一份文件，只记容易被反复提出的否决结论，以及值得继续观察的信号。已在队列或该文件里的事项不再提，除非有新证据。
- **日报** `audit-reports/<运行日>-daily.md`（不进 git）：只写扫描窗口、改了什么（commit 号）、新的待用户决定、失败与未读区间；没有改动也没有异常时，一行写扫描窗口和「无事」。证据留在提交说明或队列条目里。无事那天不必为体检数字、备份正常这类常态各写一段——写「无事」，或最多再加一行周一重读。
- **改与提交**：编辑前重读目标文件（交互会话可能同时在改这个仓库），提交前看 diff，按路径提交，其余按 `upgrade-audit.md`「收尾规范」。提交后 `git push`。
- **通知**：用你习惯的 IM 私聊自己（本文用飞书 CLI），每轮需要通知的事合并成一条，同一事项没有新进展不重复提醒。要发的情况：本轮落地了改变 Agent 行为或用户偏好的改动（一句一条，用户可回复否决）；有新的待用户决定；持续失败且需要用户介入。
- 临时目录用 `mktemp -d` 建，结束前删掉。

## 一轮怎么做

### 1. 扫描

1. 对话来源：`codex`（`~/.codex/sessions`、`~/.codex/archived_sessions`）、`claude`（`~/.claude/projects`）。用户已授权完整读取。
2. 固定 `t0`（本轮开始时间），每个来源从自己的水位跑：

   ```bash
   /usr/bin/python3 "<repo>/automations/distill-scan.py" <水位> --until <t0> \
     --source <codex|claude> --output-dir <临时目录>
   ```

   水位在 `automations/state/audit-watermarks.md`。按分卷与原文定位阅读，关键词只作线索；量大时可派只读子代理分片读、只回结论。
3. 先读完 `[t0-24h, t0]`，剩余预算从旧水位往后补。水位只推进到连续读完的位置；`t0 - 水位 > 7 天` 时直接抬到 `t0-7d`。
4. 文档与代码：上一轮以来变更的文件及其引用邻域，范围是 `agent-memory.md`、`upgrade-audit.md`、本文件、`references/*.md`、`skills/*/SKILL.md` 及其脚本、`automations/`、`tools/`、`bin/`、`~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md`。找不到上一轮日报作基线时做全量检查。改了代码或发现相关故障时，跑对应的测试。
5. 每天的体检：只看改动会漏掉两类问题——没人碰过的文档之间的断引用，以及每次对话固定加载的上下文在悄悄变大。所以每轮跑 `/usr/bin/python3 tools/doc-lint.py --save`：
   - 看各平台常驻体量比上次涨了什么。新增或变长的 skill 描述，判断能否改成按需加载；WorkBuddy 系统消息变长，多半是升级把内置提示词加回来了，用 `skills/workbuddy-prompt-slim` 重放并 verify。
   - 处理它列出的全范围断路径。
   - 看备份还在不在跑：`~/Library/Logs/AgentOps/docs-backup.log` 最后一次「已推送」超过一天，才写进日报并看失败原因；正常就不提。备份停了没人会发现，等到要恢复时才知道就晚了。
6. 每周一那一轮改跑 `--save --weekly`，另做三件事：
   - 读它列出的跨文件重复句，连同全范围的矛盾一起判断；
   - 跑全部现有测试（`automations/tests/`、`tools/tests/`、`automations/polymarket-watch/tests/run-tests.sh`）；
   - 挑一份最久没被重读的治理文档全文重读，查过时事实、冗余和互相矛盾的规则，日报写一行「本轮重读：<文件>」（翻最近几份周一日报就知道读过哪些）。

### 2. 判断

按 `upgrade-audit.md` 判断，代码问题一并看。对话里的信号（用户纠正或否决、反复交代、踩坑与绕过、被采用却没固化的做法）只说明值得看：结合用户原话和任务上下文判断适用范围，用户说成默认做法、或在不同任务里都站得住的才算长期偏好，其余留在那次任务里。纠正的意思已有文档或 skill 覆盖时，说明它这次没起作用，先查它为什么没起作用，在原处修。一轮什么都不提是正常结果。

### 3. 落地

按 `upgrade-audit.md`「谁能改什么」决定直接改、送审后改、还是进「待用户决定」。需要跨厂审查时，同一轮的几条合并成一份材料，按 `cross-review` 协议执行（模式与路数由该协议定义，本文不重复）：

```bash
# 具体路数与参数见 cross-review skill 的「方案定稿前三路」
python3 tools/review.py run --review-id <日期-主题> --phase pre --role <角色> \
  --request <请求.md> --material <材料.md>
```

各路意见都产出后逐条裁决再落地；审查跑不通、或拿不准的，不落地，记「待处理」或进「待用户决定」。验证失败的改动不提交，还原后记「待处理」。

### 4. 收尾

更新水位（本机文件，不进 git）、写日报、按需发飞书、删临时目录。
