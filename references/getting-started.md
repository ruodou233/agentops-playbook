# 从一份共用记忆开始

每开一个新对话都要重新交代“先给方案，等我确认再动”，很容易漏掉。可以把这句话写进工作规则，再把只在特定任务里用到的步骤留给对应技能。

想看一份已经用起来的写法，读[共用偏好示例](../agent-memory.example.md)。想自己从空白开始，读[分层记忆模板](https://github.com/ruodou233/upgrade-audit/blob/main/templates/agent-memory-template.md)。

## 先试一条规则

把下面这段放进一个空白测试项目的 `AGENTS.md`，用 Codex 打开这个项目，新建对话。已有同名文件时只合并需要的段落，保留原内容。

> 当我问“怎么改”时，先说明现状、建议和代价。等我明确说“按这个改”再执行。完成后列出结果和验证证据。

试着问「这个项目的 README 怎么改会更清楚？」。预期是先返回建议，文件保持原样。接着选一条授权修改，看看它是否只改了指定部分。

## 多个窗口如何共用

在作者的 Mac 上，Codex 用户级入口 `~/.codex/AGENTS.md` 通过软链接指向同一份 `agent-memory.md`。技能目录 `~/.agents/skills/` 下的每个技能各有一个 `SKILL.md`。软链接让不同入口读取同一份文件，避免维护多份副本。其他客户端要分别配置它们自己的入口。

- 全局记忆放稳定偏好，如用什么语言、问句意味着什么、何时需要会审。
- 项目约定只写当前仓库的构建方式、修改范围和验收办法。
- 技能负责具体步骤，参考文档放参数、例外、排查办法。
- 定时任务需要单独注册。打开新窗口会让助手有机会读到规则，是否触发技能仍取决于任务判断。把“重要方案”写成可识别的条件，例如迁移线上数据库、改变权限或增加持续费用。

### 在新 Mac 上接入 Codex

先安装并登录 Codex，再在终端运行以下命令。已有这份仓库的读者可以从进入仓库目录那一步开始。

```bash
git clone https://github.com/ruodou233/agentops-playbook.git
cd agentops-playbook
mkdir -p "$HOME/.codex" "$HOME/.config/agentops"
memory="$HOME/.config/agentops/agent-memory.md"
entry="$HOME/.codex/AGENTS.md"
if [ ! -e "$memory" ] && [ ! -L "$memory" ]; then
  cp -n agent-memory.example.md "$memory"
fi
printf '请先编辑这份私人副本 %s\n' "$memory"
```

先打开私人副本删掉不需要的工具、偏好和授权。示例里的相对路径以作者本机的 AgentOps 根目录为起点，部分私有工具与配置未随包分发。把文件复制到仓库外后，请把要用的链接改成自己机器上的完整路径。确认后在同一终端运行下一段。这个示例把私人副本放在仓库之外，和作者的整机布局分开。

```bash
if [ -f "$memory" ] && [ ! -e "$entry" ] && [ ! -L "$entry" ]; then
  ln -s "$memory" "$entry"
  readlink "$entry"
else
  echo "没有建链。检查私人副本和现有入口，保留已有规则，按需手动合并。"
fi
```

在没有项目指令的新目录开一次对话，用前面的问句测试。若要撤销本例新建的链接，只在 `readlink "$entry"` 指向刚才的私人副本时移除该链接，私人副本和已有配置都保留。仓库里的 `setup-symlinks.sh` 是整机布局示例，包含更新已有链接的操作，试用一份记忆无需运行它。

## 想让助手做什么？

| 需求 | 从这里继续 |
|---|---|
| 请另一个助手只读复核 | 填写[任务书](agent-orchestration.md#子代理边界要清楚)，再用 [agent-call](../tools/agent-call/README.md) 派工。 |
| 设计线上迁移方案 | [三路会审](cross-review-ops.md)前，剔除凭据、客户资料和私人聊天，核对接收方和费用。 |
| 让下一位接着做 | 按[交接指南](https://github.com/ruodou233/handoff)留下有效决定和接收方能访问的证据。 |
| 同一个误解反复出现 | 按[升级审计](../upgrade-audit.md)判断应改全局偏好还是项目规则。需要定期复盘时再配置[每日流程](../automations/audit-pipeline.md)。 |
