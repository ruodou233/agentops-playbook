# 每日资讯简报操作说明

## 角色

WorkBuddy 使用免费模型只采集和初筛，写完两份材料就结束，禁止成稿、建文档、发消息。仅 Codex 定时任务可执行发布与收尾。

## 启动与材料

本次数据目录 DIR 用 `~/Documents/AgentOps/automations/state/polymarket-watch-data/<运行日>/run-<时分秒>`，先查当天全部运行目录和进程。沿用已有有效材料，没有目录才创建。采集、成稿、送达分别核对。

近期研究记录位于 `~/Documents/AgentOps/automations/state/polymarket-watch-data/` 各日期目录。按需读取近期 `search-notes.md`，了解已报内容和待跟进线索；按送达记录确认已报事实，记录不明时核对当期文档与私聊，不能凭笔记认定已报。

本次 DIR 写两份文件：
- `search-notes.md`：调研全过程，包括选题理由、核查、口径冲突、采集统计、没入选的线索和待跟进事项。
- `brief-input.md`：成稿材料，只放决定写进简报的条目。每条写结论、支撑它的事实、可信度（确认 / 据报道 / 推断）和来源链接。

## 覆盖检查

按北京时间，在 search-notes.md 记各源最后成功核查时间、本次截止时间、异常及替代证据。正常项合并写，异常单列。失败不推进该源时间。可检索事件从上次有效时间补至截稿，无法回溯的日榜保留缺口。首次运行注明实际检索时段。

- 社区对照 buzz-meta.json 和 buzz-all.json 逐源核数，区分 HF 模型与空间及 Reddit 四组。Reddit 自动访问先确认授权，不可用时分别从国际新闻与政策原文、模型发布与开发者讨论、技术社区、游戏开发者公告补政治、AI、技术和游戏线索。合并已有检索，替代内容不能用于推算 Reddit 排名。
- 市场核对 scan-meta.json 的页、标签和关键词与实际批次，按本次配置判断，漏批、截断、无法评分分别注明。无候选先查抓取是否有效。
- App Store 中美免费、付费、畅销各核 30 个不同应用。MOD 对照 mod-meta.json、mod-all.json 的各游戏和平台范围，部分游戏失败不能算全覆盖。比较只用同一榜或同一范围最近成功快照，标明间隔，无有效基线不称新上榜。
- WorkBuddy 分开核查科技、AI、Polymarket、政治、游戏 MOD 平台。在 search-notes.md 逐方向留来源、实际查到的时间和缺口。核原始公告、政策原文和独立报道，特别看未上榜的重大事件。除游戏作品榜外，另查平台公告 [Steamworks](https://steamcommunity.com/groups/steamworks/announcements/)、[Nexus Mods](https://www.nexusmods.com/news)、[Vortex 更新](https://github.com/Nexus-Mods/Vortex/releases)、[Modrinth](https://modrinth.com/news)，区分平台、客户端和单个作品。公告入口读不到时找可核实的官方原文，注明未覆盖范围。Codex 另核涨粉观察。
- 同一主体、事件和进展合并一条，保留首发及独立证据；转载不算独立证实。候选、待跟进和已送达分开。此前未送达且仍重要的内容重新评估，不当作续报。

WorkBuddy 完成材料即结束。GPT‑6.3 low 按 daily-handoff.md 补缺和新增时段，核对事实、因果、冲突和涨粉证据，写入唯一主稿 report.md。截稿前用已有 agentops-polymarket-scan --data-dir 指向主批次内新建的 market-时分秒 子目录，分开核 scan-meta.json、all.json 和 unscored.json。取最新有效快照，保留原时间，核对漏页和截断。入选合约再查官方市场页，核实结果方向、结算文字、澄清和订单簿价差。展示价与接口采样的取值分开写，缺方向或规则时只给能核实的事实。24 小时变化用同次快照口径，午间与夜间价差另标区间。补扫失败时只引用带时间的旧快照。

## 采集工具

首次采集运行下面四个脚本，续跑只补缺失数据，再按需查外部来源。`appstore.sh` 用法为 `appstore.sh scan|commit <DATA_DIR>`；其余参数见相应脚本说明。

- 社区热度：`~/.local/bin/agentops-polymarket-buzz DIR`。抓 HN、Reddit（AI / 科技 / 政治 / 游戏四组版块）、GitHub Trending、Hugging Face 模型与 Spaces、V2EX 热榜，并与上一份快照对比：`buzz-candidates.json` 里 `new` 是新上榜，`rank_up` 是名次上升，`also_on` 是同一链接在别的社区也出现；`buzz-all.json` 是全集。未确认授权时跳过 Reddit 自动请求，按主题补查。
- Polymarket：`~/.local/bin/agentops-polymarket-scan --data-dir DIR`。`candidates.json` 是 24 小时成交量不低于 1 万美元、价格变化不低于 8 个点的异动（已排除体育赛事盘和 24 小时内到期的盘），按变化幅度×成交量排序；`near-candidates.json` 是成交量或幅度稍低、但与科技或政治相关的盘口；`all.json` 是采集全集。
- App Store：`~/.local/bin/agentops-polymarket-appstore scan DIR`。中美免费/付费/畅销六榜前 30 及与上次基线的变化，`appstore-changes.json` 的 `top` 保留整榜，`artist` 是开发者。至少一榜成功后运行同一入口的 `commit DIR` 保存基线，不必等待发报。
- MOD：`~/.local/bin/agentops-polymarket-modwatch DIR`。默认月度口径：Steam 创意工坊各热门游戏的本月最热门、Nexus 近 30 天新 MOD 按推荐数、Modrinth 近 30 天新 MOD 按下载量。`mod-report-input.json` 是候选，`mod-all.json` 是全集；`--candidate-limit 0` 返回全部条目。Steam 访问不稳定，常有部分游戏抓取失败。

OpenRouter 排名（https://openrouter.ai/rankings）没有脚本，需要时直接读页面。

单个工具失败时保留错误信息，自行判断替代来源与报告价值，不因某一来源失败直接终止日报。


采集结束运行 python3 ~/Documents/AgentOps/automations/coverage.py "本次目录绝对路径"，核对异常。

## 发布与收尾（仅 GPT）

沿用 daily-handoff.md 的日期锁。按北京时间日期、本人、标题和链接核实飞书文档与原私聊。目标仅限原本人私聊和原私有文档范围。飞书只写可分享的资讯、公开证据和结论，回执、原始数据、本机路径及私人信息留本机。

本地主稿首行写 `# 每日资讯简报｜YYYY-MM-DD`。文末本地保留文档 URL 和独立行 `<!-- 待补：栏目与原因 -->`（齐全填「无」）。确认发送成功或查到原消息后，按实际记录写入独立行 `<!-- recipient: 收件人ID -->` 和 `<!-- message_id: 消息ID -->`。旧稿缺字段先查原私聊。

1. 本机 ~/.local/bin/lark-cli 按 lark-doc 技能以用户身份沿用或创建「每日资讯简报｜日期」。先保存文档地址到主稿，回读正文与来源。修改已有文档前核实当前版本，保留用户改动。若有必要更正或补入新证据，标出更新时刻，更新原文档。
2. 发布前再查本人消息。今日消息存在就记录原 message_id，跳过发送。确认未发才将当日、本人对应的稳定 UUID 与待发摘要写入主稿，按 lark-im 技能以 bot 身份使用 im +messages-send --idempotency-key 向原收件人 〔沿用现有本人收件标识〕 发送一次，写入 message_id。私聊写截稿时间、最重要的变化、影响和链接。全部查实无变化时写短文档和一句结论。所有方向都无法核实时只记故障，交查漏接续。
3. 建档或发送超时，先查原记录和远端实际结果。不能确认时保留待核，在 Codex 提醒，避免重复创建或发送。即使超过一小时也先查记录。原稿已送达时，迟到的内容只更新文档。
