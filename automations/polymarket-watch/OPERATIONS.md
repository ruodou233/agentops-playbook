# 每日资讯简报操作说明

## 启动与材料

本次数据目录 DIR 用 `/Users/you/Library/Application Support/AgentOpsRuntime/repo/automations/state/polymarket-watch-data/<运行日>/run-<时分秒>`，先建好。目录属于整份日报，不依赖任何来源成功。运行成败看 WorkBuddy 自己的运行记录和 `report.md` 里的文档链接。

近期研究记录位于 `/Users/you/Library/Application Support/AgentOpsRuntime/repo/automations/state/polymarket-watch-data/` 各日期目录。按需读取近期 `search-notes.md`，了解已报内容和待跟进线索；旧 `report.md` 不读。

本次 DIR 写两份文件：
- `search-notes.md`：调研全过程，包括选题理由、核查、口径冲突、采集统计、没入选的线索和待跟进事项。
- `brief-input.md`：成稿材料，只放决定写进简报的条目。每条写结论、支撑它的事实、可信度（确认 / 据报道 / 推断）和来源链接。

调研结束后，派一个新的子代理成稿：它只读 SKILL.md 的「写法」和 `brief-input.md`，把简报写入 `report.md`。文件名中的 polymarket 是沿用的存储位置，不代表研究范围。

## 采集工具

每期先运行下面四个脚本拿到当天的数据，再按需要用网页搜索、官方更新或其他来源扩展。各脚本的 `--help` 说明可调整的参数与输出。

- 社区热度：`/Users/you/.local/bin/agentops-polymarket-buzz DIR`。抓 HN、Reddit（AI / 科技 / 政治 / 游戏四组版块）、GitHub Trending、Hugging Face 模型与 Spaces、V2EX 热榜，并与上一份快照对比：`buzz-candidates.json` 里 `new` 是新上榜，`rank_up` 是名次上升，`also_on` 是同一链接在别的社区也出现；`buzz-all.json` 是全集。Reddit 偶尔限流（429），缺了就少这一组，不影响其他来源。
- Polymarket：`/Users/you/.local/bin/agentops-polymarket-scan --data-dir DIR`。`candidates.json` 是 24 小时成交量不低于 1 万美元、价格变化不低于 8 个点的异动（已排除体育赛事盘和 24 小时内到期的盘），按变化幅度×成交量排序；`near-candidates.json` 是成交量或幅度稍低、但与科技或政治相关的盘口；`all.json` 是采集全集。
- App Store：`/Users/you/.local/bin/agentops-polymarket-appstore scan DIR`。中美免费/付费/畅销六榜前 30 及与上次基线的变化，`appstore-changes.json` 的 `top` 保留整榜，`artist` 是开发者。至少一榜成功后运行同一入口的 `commit DIR` 保存基线，不必等待发报。
- MOD：`/Users/you/.local/bin/agentops-polymarket-modwatch DIR`。默认月度口径：Steam 创意工坊各热门游戏的本月最热门、Nexus 近 30 天新 MOD 按推荐数、Modrinth 近 30 天新 MOD 按下载量。`mod-report-input.json` 是候选，`mod-all.json` 是全集；`--candidate-limit 0` 返回全部条目。Steam 访问不稳定，常有部分游戏抓取失败。

OpenRouter 排名（https://openrouter.ai/rankings）没有脚本，需要时直接读页面。

单个工具失败时保留错误信息，自行判断替代来源与报告价值，不因某一来源失败直接终止日报。


## 发布与收尾

1. 用本机飞书命令行工具（`~/.local/bin/lark-cli`），按 lark-doc 技能以用户身份创建飞书文档，标题 `每日资讯简报｜日期`。立即将文档 URL 写回本次 `report.md`，回读核对正文与来源。重试先查已保存 URL，继续同一文档。
2. 按 lark-im 技能，以 bot 身份向用户本人 `ou_00000000000000000000000000000000` 私聊发送今日要点和报告链接。
3. 通知失败记录并说明，不把已发布报告改成失败。

无法完成研究或发布时，在 `report.md` 写明原因；已有文档保留其 URL。最后向用户返回重点和报告链接，必要时说明未完成事项。认证失效记下实际缺口，留待交互处理。
