# mail-mcp — Agent 共用的邮件接口

一封邮件从这儿进出：MCP（stdio / JSON-RPC 2.0）服务，只用 Python 标准库，系统自带 `/usr/bin/python3` 就能跑，装不了依赖也不影响。

## 工具

| 工具 | 做什么 | 主要参数 |
|---|---|---|
| `mail_send` | 发信，纯文本或 html，可带本地附件 | `to`（必填，数组）、`subject`（必填）、`body`、`cc`、`bcc`、`html`、`attachments`（本机绝对路径）、`from_name` |
| `mail_list` | 列某文件夹最近的邮件，新的在前 | `folder`（默认 INBOX）、`limit`、`unread`、`since`（YYYY-MM-DD） |
| `mail_read` | 读一封的正文和附件清单，默认不标已读 | `uid`（必填）、`folder`、`mark_read`、`body_limit` |
| `mail_search` | 按关键词搜标题、发件人、正文 | `q`（必填）、`folder`、`limit` |
| `mail_folders` | 文件夹列表（找归档、已发送、垃圾箱） | — |
| `mail_accounts` | 已接入的邮箱和默认账号 | — |

dsh 里工具名带前缀：`mcp__mail__mail_send`；Claude Code 里是 `mcp__agent-mail__mail_send`；Codex 里是 `agent-mail.mail_send` 这一类。

`mail_list` 返回的 `uid` 只在同一个文件夹里有效。正文默认截到 8000 字，`mail_read` 的 `body_limit` 可调。附件只报文件名和大小，不下到本地——要给人看的附件让用户自己在客户端下。

## 账号

`~/.config/agent-mail/credentials.json`，权限 600。单账号写下面这样一个对象；多个邮箱写成 `{"accounts": [ {...}, {...} ]}`，第一个是默认账号，每个工具都有可选参数 `account`（邮箱地址）选用哪个，`mail_accounts` 列出全部账号：

```json
{
  "address": "you@gmail.com",
  "app_password": "16 位应用专用密码",
  "display_name": "可选，发信显示名",
  "smtp_host": "smtp.gmail.com", "smtp_port": 465,
  "imap_host": "imap.gmail.com", "imap_port": 993
}
```

除 `address` / `app_password` 外都是 Gmail 默认值，其他邮箱（iCloud 是 `smtp.mail.me.com:587`、`imap.mail.me.com:993`，用户名可以是 Apple ID 邮箱）把这四项写明（授权码不是登录密码，在邮箱网页版设置里生成）。收发都走 SSL。

没配好时工具会直接返回「邮箱未配置」并说明缺哪个字段，不会静默失败。

## 接进各家

- **dsh**：`~/.dsh/profiles/<profile>/cordis.patch.yml` 末尾的 `mcp-agent-mail` 段（desktop 和 headless 都写了），重启 dsh 生效。
- **Claude Code**：`claude mcp add agent-mail -s user -- /usr/bin/python3 <本文件绝对路径>`，或写进 `~/.claude.json` 的 `mcpServers`。
- **Codex**：`~/.codex/config.toml` 的 `[mcp_servers.agent-mail]`。
- **WorkBuddy**：`~/.workbuddy/mcp.json` 的 `mcpServers.agent-mail`（`command` + `args`，同上），重启应用生效。

## 单独试

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"mail_list","arguments":{"limit":3}}}' \
  | /usr/bin/python3 mail_mcp.py
```

返回 `isError` 就是账号或网络问题，文本里有原因。
