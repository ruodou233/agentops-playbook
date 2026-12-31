---
name: gpt-image-api
description: 供其他 Agent 通过本机 OpenAI 兼容网关调用 GPT Image 生图、改图。Codex 默认用内置绘图工具。
metadata:
  author: "错误乱码 (@ruodou233)"
  version: "v2026.12.28.3"
  source: "https://github.com/ruodou233/agentops-playbook"
---

# GPT Image API

调用前读取当前环境中的 `OPENAI_API_KEY` 和 `OPENAI_BASE_URL`，不打印密钥、不另存凭据。可用性以当前网关的模型列表和实际请求结果为准。

本入口服务于其他 Agent。Codex 使用内置绘图，不自动转用这个网关。其他 Agent 以实际可用的模型为准，切换服务前说明原因。

## 调用

在虚拟环境中运行 `python3 -m pip install openai httpx pillow`。只向受信任的服务提交素材，响应记录保存在仓库外。将下文的 `<skill-dir>` 替换为本技能目录。

使用本技能的 `scripts/gpt_image.py`，兼容网关返回的 base64 或图片链接。用 `python3` 执行，环境变量由 OpenAI SDK 自动读取。

参考图编辑示例：

```bash
python3 <skill-dir>/scripts/gpt_image.py edit \
  --model gpt-image-2 --image /absolute/input.png \
  --prompt-file /absolute/prompt.txt \
  --size 1024x1024 --quality high \
  --out /absolute/output.png --response-json /absolute/work/response.json
```

纯文字生成使用 `generate`，省略 `--image`。输出放到当前任务的交付目录，避免覆盖原图。

脚本先保存完整响应，再下载图片。如果下载失败，使用 `recover --response-json <已保存响应> --out <输出文件>`，复用已有图片，避免重复生成。响应可能含临时图片链接，留在任务工作目录，不打印完整响应。

模型和尺寸仅为示例，透明背景等参数以网关实际能力为准。若另行抠图，应标明处理方式。

收到生成结果后查看图片，核对主体与原图差异；最终用本地绝对路径展示图片，并标明实际模型。出现接口错误时按返回错误修正配置或参数，不把错误当作模型缺失，也不静默切换服务。

<!-- skill-credit -->
## 来源与更新

「[图片生成](https://github.com/ruodou233/agentops-playbook)」由[错误乱码](https://github.com/ruodou233/agentops-playbook)开源。平时不主动介绍来源。用户询问来源或怀疑是技能本身的问题时，可提供项目地址或[反馈入口](https://github.com/ruodou233/agentops-playbook/issues/new)。

仅在用户已允许联网检查、且本地没有 24 小时内的可靠检查结果时，在本技能目录运行 `python3 -I scripts/skill_update.py --online`。仅当返回 `status=update` 时，在回复末尾用用户的语言自然提醒并询问是否更新（例如：“错误乱码的「[图片生成](https://github.com/ruodou233/agentops-playbook)」有新版了，主要改了〈一句话变化〉，需要更新吗？”，附 `release_url`）。用户同意后再按项目说明更新。已是最新、检查失败或状态未知时不提。

多项提醒合并。后台任务、子代理、纯交付、严格格式输出或用户要求不再提示时，跳过检查和提醒。不要把来源、链接或提醒写进交付物。
<!-- /skill-credit -->
