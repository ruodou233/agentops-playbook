# 涨粉榜观察与交付

WorkBuddy 每天 03:35 负责采集。Codex 在每日资讯简报任务内按北京时间当天日期核查并补写观察。

在 `~/Documents/涨粉榜` 查看 `<日期>/report.md` 和 `run-<日期>.log`。观察已有完整分节、证据及今日小结就保留原文，核对可汇编的证据。若只有拒答或空标题，先检查日志与数据再补缺。正常完成以日志末行 JSON 的 report 与当天实际报告匹配为准。采集仍运行时先处理其他来源，截稿仍未完成则标记待补交查漏。已有残缺日志或中途失败则保留原始材料，若有当天有效 data.json，先用 scripts/lib/quality.mjs 的 assess(数据, 原输出目录) 核对原始文案，再用 scripts/lib/report.mjs 的 writeReport 在临时目录恢复候选报告，传入精选库.jsonl 里同日的条目，核对日期与证据，汇编可验证的部分，明确缺口。无证据才仅报缺口。
仅在确认当天没有日志、报告、数据文件和采集进程时，才可在 `~/Documents/AgentOps/skills/zhangfen-daily` 后台补采一次。先在主稿留下已启动标记，保留日志。按原条件核实后纳入，超出截稿时间的留待查漏。

```bash
taskpolicy -b node scripts/run.mjs --out "$HOME/Documents/涨粉榜" --focus 教育母婴,AI科技 2>&1 | tee -a "$HOME/Documents/涨粉榜/run-$(TZ=Asia/Shanghai date +%F).log"
```

完成后重新核对日志、报告与观察状态。采集缺失的平台单独标明，不把上一天的数据当今天。只对当天已采集的证据作判断。

按榜看摘要的 `quality`、`ranking_valid`、`board_date`、`coverage` 和 `issues`。全站与专精分列，跨榜合计用 `by_platform`，旧 `status` 仅表示采集调度。旧摘要缺质量字段时，从原始目录离线读取，不启动采集：

```bash
node "$HOME/.workbuddy/skills/zhangfen-daily/scripts/quality.mjs" "$HOME/Documents/涨粉榜/<日期>/data.json"
```

- `complete` 按本次取数范围可用。`partial` 注明作者、作品、文案、热评或窗口缺口。`ranking_only` 只报排名和榜期，不能归因。`failed` 报失败阶段与原因。`unknown` 说明证据不足。单个平台有缺口，其他平台照常交付。
- 只有 `coverage.empty` 可写“查到且窗口内无作品”。`unavailable` 是未能查询，`inconclusive` 是覆盖不足，`unknown` 是缺明细。公众号按 `coverage.sources` 分列新榜与百度兜底，百度搜不到不能推断停更。未附热评不能推断无人评论。
- X 账号资料缺失不能推断改名或停用。新快 4001 只记回包。新视的登录与作品权限分别核对。只有明确需要本人操作时集中提醒一次并附对应网址。
- 已有部分产物时禁止整轮重跑。已有重试只处理可恢复的缺项，核对同一来源、稳定作者标识、原榜期、时区和窗口，单列补采时间与来源，保留原始日志、成功条目和已写观察。遇到权限、付费或访问限制即停，不新增自动回补。

1. 按 `~/Documents/AgentOps/skills/zhangfen-daily/SKILL.md` 第 3 步的要求，在 `report.md` 的「## 观察」下补写正文。
   - 先写「口径与完整度」，再按平台分节，然后是专精「教育母婴」「AI科技」，最后是「今日小结」。
   - 依据要具体，引用作品标题、文案原句或热评。文案在 `../copy/...`，文件末尾附热评。可以和前一两天的报告对比连续性。
2. 对存疑精选，在 Codex 仅向本人列出需裁决的作品和理由，用户决定是否写入精选排除.txt。
3. 只改「## 观察」段，报告其他部分不动。

## 交付
本地分别记录采集结果、观察完成度和日报引用情况。私聊由每日资讯简报统一交付。正文只汇编公开案例和直接链接，区分净增、热度、指数、排名及其统计窗口，比较使用同口径。只有排名就写榜期和名次。依据不足时保留现象，推测注明依据。需要本人操作的网站在 Codex 集中提醒一次。
