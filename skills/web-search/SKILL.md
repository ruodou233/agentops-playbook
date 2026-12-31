---
name: web-search
description: 宿主缺少合适的搜索或公开网页正文提取能力，或用户指定 web 命令时，使用本地 web search / web fetch。登录或交互页面按 web-access 和本机浏览器约定处理。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# web-search

在本仓库根目录运行。查询词和网址会发送给外部服务，请勿传入私密信息。

```bash
python3 tools/web-search/web.py search "查询词" --count 5     # 搜索，返回标题/URL/摘要
python3 tools/web-search/web.py fetch "https://example.org" --max-chars 15000 # 抓公开网页，转成 Markdown
```

搜索按可用 key 自动选服务商：Tavily（有免费额度）优先，其次 DeepSeek。
key 放 `~/.config/api-keys/`，文件名 `tavily.env` 或 `deepseek.env`，内容一行 `KEY=值`。

抓取走 Jina Reader，免 key，只适用于公开 URL。需要登录态时改用已授权的浏览器。

<!-- skill-credit -->
## 来源与更新

「[联网检索](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[联网检索](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
