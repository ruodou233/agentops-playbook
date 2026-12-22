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
~/Documents/AgentOps/bin/claude-review \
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


## 可选的原生内审与专用网关适配


在 AgentOps 根目录运行 `python3 tools/review_runtime.py`，参数与送审方式见 `skills/cross-review/SKILL.md`。定稿前用 `--phase pre --role all` 一次发起。工具并行调用优化和调研，再把两份原文连同共同材料交给精简会话。主 Agent 直接读取三份结果。

本机 `tools/review_runtime.py` 负责模型分工、接口和归档位置；通用流程来自 `tools/review.py`，需支持 `models_by_role` 与 `research_summary`。DogAPI 的两把专用密钥放在本机 `~/.config/api-keys/dogapi-review.env`（权限 600）。沿用共享脚本的 `TOKENSHENGSHENG_*` 字段名，实际地址为 `https://www.dogapi.cc`，Claude 和 GPT 共用 default 分组，Gemini 用 gemini 分组。在 AgentOps 根目录用 `python3 -B -m unittest discover -s tools/tests -p 'test_review*.py'` 离线检查。

## 选模型与调用

本机命令按 `skills/cross-review/SKILL.md`。两种模式调用同一执行器。显式选模式的定稿前请求默认三路，补审指定 `--role`。省略模式保持旧的跨审命令语义，包括原有单路默认值和跨厂事后对账。

- `--mode internal` 使用本机 Codex 原生独立会话。优先由入口用 `--model` 指定已授权且胜任的最强可用型号。未指定时，定稿前用原生 `codex debug models` 获取目录，仅采用其中唯一明确标为最强（`most capable`）的可见、支持调用的 GPT。排序不当能力排名。若不明确，由入口指定。目录只说明候选，可用性以本次实际调用为准。事后验收默认 `gpt-6.3-astra`。推理档由 `--effort` 单独指定。内审忽略跨审型号覆盖，调用失败不转中转。
- `--mode cross` 沿用下方供应商分工。主审要求内审时只做内审，不能把同厂意见算作已取得跨厂覆盖。只向获准的通道传送材料。
- 运行记录在原归档目录。按同一文件名前缀配对 `-prompt.md`、`-calls.json` 和成功时的 `-output.md`。调用记录列模式、角色、请求型号、档位和结果。原生会话另记可取得的会话编号和用量。请求型号不证明底层权重。
- 原生调用使用临时目录与独立客户端配置，只链接本机登录。工具的文件权限只读最小系统资源和空工作目录，关闭命令、插件、看图、生成图像、电脑操作和继续派工。平台内置指令仍可能不同。每路只收本轮材料，只有调研开启检索。是否取得检索证据以实际回执为准。

## DogAPI 跨厂分工

按实际主审厂商设 `CROSS_REVIEW_LEAD`。未指定时从 Claude Code、Codex 进程标记推断，无法判断按 other；嵌套调用或换模型时显式指定。

| 主审 | 优化 / 实施后对账 | 调研 | 精简 |
|---|---|---|---|
| gpt | Claude | Gemini | Gemini |
| claude | GPT | Gemini | GPT |
| gemini | Claude | GPT | GPT |
| other | Claude | Gemini | GPT |

Claude 用 Messages，GPT 用 Responses，Gemini Neon 用 Chat Completions。显式 `--model` 或 `CROSS_REVIEW_MODEL` 覆盖自动分工，优先用于单路补审；调研只选 Gemini 或 GPT。三家共用同一中转，模型目录可读不代表生成或搜索一定可用。
默认 `--effort low`，单路约 1 分钟；复杂审查加 `--effort high`，单路 3～6 分钟，能多找到 low 漏掉的矛盾。
单次请求 600 秒超时。仅定稿前的调研位请求联网搜索。DogAPI 对 Claude 有批量调用限制，仅用于日常交互式审查，收到批量警告立即停止。

材料量大且 `high` 超时时，补审可改 `medium`。

### 调研证据与补查

同一轮的 `pre-research-<时间>-evidence.json` 由本机脚本单独写入，与调研提示同名配对。旧归档无此文件、没有配对或使用未适配路由时，相应证据记未知，不能从“检索来源”标题、网址、非空回答或退出码倒推。每次尝试的 requested_model 与 response_model 分列，后者只是服务方声明。same_vendor 缺实际型号时只能按请求推断。

- search_requested 代表要求联网。search_event 仅在看到服务返回的完成事件时记 completed，其他为 unknown。sources 是 DogAPI Chat Completions 返回的结构化来源去重线索，过滤查询参数、片段与敏感路径，原始查询、响应和凭据不复制到证据文件。必要参数被过滤时由主审另找公开原始资料。
- claims_verified 初始为空。主审把会影响决定的主张与原始资料逐条核对，结论与来源写进交付，注明未核实、同厂补位及影响。只涉及本机事实时可说明无需外部核查。新版精简位的检索摘要在出站检查与归档前拼入，最终输入以本轮提示归档为准。同厂信息只保留在证据文件。旧归档若在发送前另加摘要，复原时再附上对应的 attempts 末条 summary。
- 仅缺证据时保留正文，把关键缺口合并补查一次。确需模型补审时用同一材料和 `--role research --research-questions <缺口文件>`，其余两路不自动重跑。新证据推翻前提时重新裁决受影响部分。

请求失败、回答截断或为空时，按同一轮已有尝试仅补失败角色一次。正常返回“没有实质发现”不单独触发重跑。
中转不可用时优先换其他厂商的可用强模型。以实际主审和审查模型所属厂商判断；同厂独立会话仅算补充，必须跨厂审查的治理改动仍需跨厂意见。补跑精简时保留共同材料和前两路原文。

```bash
codex exec -s read-only -m gpt-6.1-sol --skip-git-repo-check - < <拼好的单路 prompt 文件>
```

prompt 照 `tools/review.py` 的 `build_prompt` 拼：角色合同 + 用户原始需求 + 待审原文 + 定向问题。型号取 `~/.codex/model-catalogs/` 里当前最强的一档。

## 常见坑

同一 `review-id + phase + role` 一秒内重跑不会互相覆盖（归档时间戳到微秒），
但跨天复用同一个 review-id 会把不同批次混进一个目录，换 id 更清楚。

## 归档保留

本机入口始终把提示词与输出保存在 `~/Documents/AgentOps/cross-review/archive/<review-id>/`，与公开仓分开。
无活跃复盘需求时可清理被后续轮次取代的中间产物；删除前逐文件核对引用，不按目录批量删。

## Claude 单路补审

`bin/claude-review` 只读传入的材料，适合单路补审或验收。联网调研用上方 Gemini 入口。默认型号为 `claude-opus-5-5`、effort 为 low；复杂审查加 `--effort high`。
它经本机 Claude Desktop 网关 `http://127.0.0.1:15722/v1/messages` 和当前中转调用。
网关返回的模型字段是中转声明，不能单独证明真实上游权重；需要确认路由时，用同一材料和提示
对官方端点与中转端点做 A/B 对照。
事后排查用两条可 grep 的判据：官方线路的消息 ID 前缀是 `msg_011C…` / `toolu_01…`，被转走时为 `msg_POCPP…` / `toolu_Ctur…`；官方思考签名以 `CAQS` 开头，转走时格式不同。`grep -rl msg_POCPP --include='*.jsonl' ~/.claude/projects` 命中的会话就不是官方线路。

材料须为 UTF-8 普通文件且内容自包含（用户原始需求、待审原文、关键约束与证据、单路角色合同），
一次调用审一路。每次调用使用独占结果目录，其父目录须已存在。

```bash
~/Documents/AgentOps/bin/claude-review \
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
