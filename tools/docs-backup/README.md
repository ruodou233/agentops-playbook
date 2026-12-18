# docs-backup

后台监听 `~/Documents`，文件一保存就把用户自己项目和文档里的文字与代码提交到独立备份仓库，每分钟推送到自己配置的私有远端。用独立的 Git 目录写入，不碰各项目自己的 `.git`、暂存区和历史。

图片、音频、数据库及 Documents 之外的配置需自行备份。

- 本地仓库：`~/.documents-backup.git`，路径相对 `~/Documents`；`AgentOps/` 对应顶层软链接指向的真实目录
- 备份范围：文档与代码扩展名见 `main.swift` 的 `wantedExts`；单文件超过 10MB 的不进 Git（多是打包出来的单文件网页，每改一次整份进历史），只记日志。`exclude.txt` 排除依赖、构建产物、密钥和私人聊天。首次使用前按自己的目录逐项核对排除规则。
- 日志：`~/Library/Logs/AgentOps/docs-backup.log`，超过 1MB 转存为 `.1`。推送偶尔失败不记，连续失败满一小时记一条，恢复时记一句

## 找回旧版本

```bash
export GIT_DIR=~/.documents-backup.git
git log --format='%h %ci' -- example-project/index.html      # 这个文件的所有版本
git show <提交>:example-project/index.html > /tmp/旧版本.html   # 取出某个版本
git log --format='%h %ci' --before='2026-11-08 14:30' -1    # 某个时间点之前的最后一次提交
```

可恢复的范围取决于私有仓库保留的历史。

## 维护

- 改排除规则后重启：`launchctl kickstart -k gui/$(id -u)/com.agentops.docs-backup`
- 改代码后重新编译再重启：`swiftc -O main.swift -o ~/.local/bin/docs-backup`
- 排除规则只影响之后的快照，已经进了历史的文件还在；要清掉得重建仓库并强推
- 服务配置：`com.agentops.docs-backup.plist`，安装位置 `~/Library/LaunchAgents/`
