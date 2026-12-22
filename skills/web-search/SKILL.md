---
name: web-search
description: 宿主缺少合适的搜索或公开网页正文提取能力，或用户指定 web 命令时，使用本地 web search / web fetch。登录或交互页面按 web-access 和本机浏览器约定处理。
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
