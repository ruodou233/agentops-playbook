# cross-review 运行细节（ops）

送审材料、分工与裁决见 [cross-review 协议](https://github.com/ruodou233/cross-review/blob/main/SKILL.md)。`tools/review.py` 只用 Python 标准库，可独立运行。模型默认值和三路提示词在这个脚本里维护，通用测试在 `tools/tests/test_review.py`。

## 运行会审

在仓库根目录执行。定稿前先并行跑优化和调研，再把两份原文连同共同材料交给精简会话。主 Agent 直接读取三份结果。实施后单路验收，以最终确认方案、改口和验证证据为准。

```bash
python3 tools/review.py run --phase pre --role all --review-id plan-01 \
  --request request.md --material plan.md
python3 tools/review.py run --phase post --review-id check-01 \
  --request request.md --material approved.md --diff changes.diff
```

单路补审可将 `all` 换成 `optimization`（旧名 `issues`）、`research` 或 `simplification`。离线测试用 `python3 -B -m unittest discover -s tools/tests -p test_review.py`。

## 共用执行器

单独运行此仓库的脚本使用跨审。显式 `--mode cross` 时，定稿前默认完整三路。原来没有模式参数的命令保留原义。`--mode internal` 由本机适配层提供原生模型客户端和角色分工，未接入时直接报缺口，不自动发送到跨审供应商。两种模式复用同一套材料、角色、执行顺序和归档。`-calls.json` 记录请求模式、型号、推理档与结果。

## 按主审厂商分工

默认只用 Gemini。要启用跨厂分工，先在仓库外的配置文件填写同一可信兼容网关的根地址和各组所需的密钥。请求会把送审材料交给所选服务，示例中的占位符请自行替换。

```ini
TOKENSHENGSHENG_BASE_URL=https://gateway.example.invalid
TOKENSHENGSHENG_GEMINI_KEY=<Gemini 分组>
TOKENSHENGSHENG_CLAUDE_KEY=<Claude 分组>
TOKENSHENGSHENG_GPT_KEY=<GPT 分组>
```

```bash
CROSS_REVIEW_LEAD=gpt python3 tools/review.py run --phase pre --role all \
  --review-id plan-02 --request request.md --material material.md
```

| CROSS_REVIEW_LEAD（主审） | 优化或事后对账 | 调研 | 精简 |
|---|---|---|---|
| gpt | Claude | Gemini | Gemini |
| claude | GPT | Gemini | GPT |
| gemini | Claude | GPT | GPT |
| other | Claude | Gemini | GPT |

Claude 走 Messages，GPT 走 Responses。按网关支持的型号设置环境变量 `CROSS_REVIEW_CLAUDE`、`CROSS_REVIEW_GPT`、`CROSS_REVIEW_GEMINI`（型号分别以 claude-、gpt-、gemini- 开头）。`--model` 或 `CROSS_REVIEW_MODEL` 用于统一指定型号，覆盖分工。联网调研只用 Gemini 或 GPT，检查输出是否有可核实来源。分工按所选型号判断，不证明中转实际路由。

## Gemini 单独使用

配置文件默认是 `~/.config/api-keys/your-upstream.env`，也可以用环境变量 `CROSS_REVIEW_KEY_FILE` 指向自己的文件。每行一个 `名称=值`，`TOKENSHENGSHENG_BASE_URL` 填服务根地址，`TOKENSHENGSHENG_GEMINI_KEY` 填密钥。服务需支持 Gemini 原生接口 `/v1beta/models/{model}:generateContent`。按服务支持的型号设置 `CROSS_REVIEW_MODEL` 或传入 `--model`。

默认先试 `gemini-4-neon`，调不通自动退到 `gemini-4-carbon`；`--model` 传单个型号就只用它。
默认 `thinkingLevel=low`，单路约 1 分钟；复杂审查加 `--effort high`，单路 3～6 分钟，能多找到 low 漏掉的矛盾。
单次请求 600 秒超时。仅定稿前的调研位开启谷歌搜索。

材料量大又用 `high` 时会顶到 600 秒上限；重跑一次仍超时就降到 `medium`，别在同一档上反复重试（11-27 的问题路连超两次，第三次 `medium` 才跑通）。
中转常不真的联网（11-28 抽查最近 20 份 research 输出，带检索来源的只有 6 份），这时它给的是模型内置的官方机制，口碑和评测类证据核不了；工具没拿到检索来源会在 stderr 提示，外部证据自己补查。

同一材料重跑，条目数和侧重点会有出入，偶尔整路返回「没有实质发现」；超时或结论明显偏空时重跑一次再裁决。
中转不可用时可用 Codex 单路补审。补跑精简时保留共同材料与本轮优化、调研的两份原文。

```bash
codex exec -s read-only -m gpt-6.1-sol --skip-git-repo-check - < <拼好的单路 prompt 文件>
```

prompt 照 `tools/review.py` 的 `build_prompt` 拼：角色合同 + 用户原始需求 + 待审原文 + 定向问题。型号取 `~/.codex/model-catalogs/` 里当前最强的一档。

## 常见坑

同一 `review-id + phase + role` 一秒内重跑不会互相覆盖（归档时间戳到微秒），
但跨天复用同一个 review-id 会把不同批次混进一个目录，换 id 更清楚。

## 归档保留

脚本默认在所在仓库的 `cross-review/archive/<review-id>/` 保存提示词与输出，发布时排除这些材料。
无活跃复盘需求时可清理被后续轮次取代的中间产物；删除前逐文件核对引用，不按目录批量删。

## Claude 单路补审（作者本机示例）

公开仓未附带 `bin/claude-review`，直接运行 `tools/tests` 全部测试时，依赖该脚本的 4 项仅在安装脚本的环境执行。

`bin/claude-review` 只读传入的材料，适合单路补审或验收。联网调研用上方 Gemini 入口。默认型号为 `claude-opus-5-5`、effort 为 low；复杂审查加 `--effort high`。
它经本机 Claude Desktop 网关 `http://127.0.0.1:15722/v1/messages` 和当前中转调用。
网关返回的模型字段是中转声明，不能单独证明真实上游权重；需要确认路由时，用同一材料和提示
对官方端点与中转端点做 A/B 对照。
事后排查用两条可 grep 的判据：官方线路的消息 ID 前缀是 `msg_011C…` / `toolu_01…`，被转走时为 `msg_POCPP…` / `toolu_Ctur…`；官方思考签名以 `CAQS` 开头，转走时格式不同。`grep -rl msg_POCPP --include='*.jsonl' ~/.claude/projects` 命中的会话就不是官方线路。

材料须为 UTF-8 普通文件且内容自包含（用户原始需求、待审原文、关键约束与证据、单路角色合同），
一次调用审一路。每次调用使用独占结果目录，其父目录须已存在。

```bash
/Users/you/Documents/AgentOps/bin/claude-review \
  --material <材料.md> \
  --outdir <本次独占结果目录> \
  [--effort high]
```

**成功**：退出码 0，解析 stdout JSON 取绝对 `result_path`，再读该文件顶层 `result` 字段
作为审查正文。meta 里 `model_verification.stop_reason` 为 `max_tokens` 说明正文被截断，
按需拆小材料重跑；返回模型名与请求不同只作记录。

**失败**：stdout envelope 只保证 `status`、`exit`，以及已经创建产物时可用的
`run_id` / `meta_path` / `result_path`。若存在 `meta_path`，再读取 meta 中的
`failure_kind` 与 `failure_reason` 做分流和显示；参数错误等早期失败没有 meta，调用方按
`status` / `exit` 记录字段缺失，不等待 stdout 中不存在的失败详情。
