# 工作台技能

保留完整仓库目录，按需把含 `SKILL.md` 的子目录链接到客户端的技能目录。日审、长任务和命令行入口依赖同仓文档或工具。通过软链接打开时，请按实际文件所在位置解析相对链接。

| 入口 | 示例请求 | 使用条件 |
| --- | --- | --- |
| [cross-review](cross-review/SKILL.md) | 从不同角度复核方案 | 内审需 Codex，跨审需配置网关 |
| [daily-audit](daily-audit/SKILL.md) | 检查这周重复出现的纠正，列出值得长期保留的规则 | 先指定可审计的材料 |
| [overnight-task](overnight-task/SKILL.md) | 分批核对这批资料，明早交付并列出未完成项 | 复用长任务规范，定时唤醒需要宿主支持 |
| [agent-call](agent-call/SKILL.md) | 让另一个客户端只读审阅当前改动 | 安装同仓命令和目标客户端 |
| [web-search](web-search/SKILL.md) | 抓取公开页面并归纳主要观点 | 搜索需要服务商密钥，抓取用外部服务 |
| [account-signup](account-signup/SKILL.md) | 用指定邮箱登录这个网站 | 使用已授权的浏览器和邮箱 |
| [gpt-image-api](gpt-image-api/SKILL.md) | 按这份提示词生成图片，保留可恢复的响应 | 自备兼容服务与凭据，调用可能收费 |
| [materialize-emotion-art](materialize-emotion-art/SKILL.md) | 把雨停后的安静做成交互作品，先验证水面运动 | 可单独使用方法、模板和检查脚本 |

[代码动画技术资料](code-animation/README.md)供制作时查阅，保留了[来源和许可](code-animation/references/NOTICE.md)，无独立技能入口。其他独立发布的技能见[技能目录](https://github.com/ruodou233/agentops-skills)。
