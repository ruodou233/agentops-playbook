# docs-backup

后台监听 `~/Documents`，文件一保存就把用户自己项目和文档里的文字与代码提交到独立备份仓库，每分钟推送到私有远端 `ruodou233/documents-backup`。用独立的 Git 目录写入，不碰各项目自己的 `.git`、暂存区和历史。

图片音频、数据和 Documents 之外的配置不在这里，也不另做备份（用户 11-19：Mac mini 没有重要内容，不需要备份）。

- 本地仓库：`~/.documents-backup.git`，路径相对 `~/Documents`；`AgentOps/` 对应顶层软链接指向的真实目录
- 备份范围：文档与代码扩展名见 `main.swift` 的 `wantedExts`；单文件超过 10MB 的不进 Git（多是打包出来的单文件网页，每改一次整份进历史），只记日志。`exclude.txt` 排除依赖与构建产物、密钥、和朋友的聊天原文，以及不重要的目录：Codex 会话只留 `outputs/` 里的成品，「电脑调试」、研究数据、第三方代码整个不备份
- 日志：`~/Library/Logs/AgentOps/docs-backup.log`，超过 1MB 转存为 `.1`。推送偶尔失败不记，连续失败满一小时记一条，恢复时记一句

## 找回旧版本

```bash
export GIT_DIR=~/.documents-backup.git
git log --format='%h %ci' -- qinhan-scroll/index.html      # 这个文件的所有版本
git show <提交>:qinhan-scroll/index.html > /tmp/旧版本.html   # 取出某个版本
git log --format='%h %ci' --before='2026-11-08 14:30' -1    # 某个时间点之前的最后一次提交
```

2026-11-07 收窄范围、清掉含密钥和聊天记录的旧历史后从头开始，更早的版本不在这里。2026-07～08 的整机快照与迁移备份在 `~/Archive/`，目录说明见其 `README.md`。

## 维护

- 改排除规则后重启：`launchctl kickstart -k gui/$(id -u)/com.agentops.docs-backup`
- 改代码后重新编译再重启：`swiftc -O main.swift -o ~/.local/bin/docs-backup`
- 排除规则只影响之后的快照，已经进了历史的文件还在；要清掉得重建仓库并强推
- 服务配置：`com.agentops.docs-backup.plist`，安装位置 `~/Library/LaunchAgents/`
