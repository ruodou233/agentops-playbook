#!/usr/bin/env bash
#
# setup-symlinks.sh — 把 AgentOps 自有 skill 软链接到 Codex（~/.agents/skills）和 Claude Code（各平台清单不同）
#
# skill 分发约定（每个 skill 只有一份运行副本）：
#   - 各平台 skill 目录不存副本，只放指向 AgentOps/skills/<name> 的软链，免得各侧副本各自漂移。
#   - 公开的 skill 在 AgentOps 里是公开仓 submodule（清单见 .gitmodules）；写作入口 ~/Documents/<name>
#     是指向 submodule 的软链，在 main 上改，改完推回公开仓再推进 AgentOps 指针，否则推进指针时丢失。
#     发布前扫描见 skills/prepare-skill-release。
#   - 内容以本机实际使用体验为准，公开仓只是分发渠道：README 等宣传性改动不反向约束运行版本，
#     两边分叉时 SKILL.md 与 references 按本机体验裁决。
#   - 没公开的 skill（cross-review 本机适配层、daily-audit、overnight-task、prepare-skill-release、
#     code-animation、account-signup、gpt-image-api、materialize-emotion-art）直接放在 AgentOps 里；平台内置 skill（docx/xlsx/pptx/pdf/skill-creator 等）不在这里维护。
#   - skill 和薄入口里引用 AgentOps 文件时写相对根目录的路径（如「见 upgrade-audit.md」），不写死绝对路径；
#     automations 合同和 launchd 用的绝对路径不受此限。
#   - 本脚本先初始化 submodule 再建链接，链接路径不变。
#   - WorkBuddy 不在本脚本里：~/.workbuddy/skills/zhangfen-daily、mac-game-library-advisor 是手工建的软链，指向同一个 submodule。
#   - workbuddy-prompt-slim 的本机配置在 tools/workbuddy-slim-profile/，skill 目录下的 profile 是指向它的软链。
#
# 在你自己的电脑终端运行：
#     bash ~/Documents/AgentOps/setup-symlinks.sh
#
# 幂等：可反复运行。已经是正确链接的会跳过；冲突目标只报告，不自动迁移或覆盖。
#
set -euo pipefail

[ "$#" -eq 0 ] || { echo "用法: $0" >&2; exit 2; }

SRC="$HOME/Documents/AgentOps/skills"

# A 类 skill 是公开仓 submodule：新 clone 未初始化时先补齐（失败不中断，逐 skill 的 SKILL.md 检查兜底）
# 只初始化还没初始化的（status 以 - 开头）；已初始化的不动，免得把本地领先的提交检出走
for p in $(git -C "$HOME/Documents/AgentOps" submodule status | awk '/^-/ {print $2}'); do
  git -C "$HOME/Documents/AgentOps" submodule update --init --recursive -- "$p" || echo "⚠ $p 初始化失败，将被跳过"
done
# submodule update 检出的是游离 HEAD，在上面直接提交会悬空；没挂在分支上的切到 main。
# 只在 main 不存在或能快进到当前提交时切：本地 main 上若有没推送的提交，重置会让它们从分支上消失
git -C "$HOME/Documents/AgentOps" submodule foreach -q '
  git symbolic-ref -q HEAD >/dev/null && exit 0
  if ! git rev-parse -q --verify main >/dev/null || git merge-base --is-ancestor main HEAD; then
    git checkout -q -B main
  else
    echo "⚠ $name：本地 main 有当前提交之外的提交，未切换，请手动处理"
  fi'
# Codex 的全局指令直接软链到 agent-memory.md：子代理和 codex exec 也读到正文，不靠「先去读某文件」的指针
[ -d "$HOME/.codex" ] && ln -sfn "$HOME/Documents/AgentOps/agent-memory.md" "$HOME/.codex/AGENTS.md"

# Codex 纳入管理的自有 skill（官方 skill 如 docx/xlsx/pdf/pptx/schedule 不碰）
CODEX_SKILLS=(
  overnight-task
  daily-audit
  audio-transcribe
  domain-explorer
  de-ai-taste
  connect-computers
  cross-review
  prepare-skill-release
  smart-buyer
  code-animation
  workbuddy-prompt-slim
  account-signup
  gpt-image-api
  materialize-emotion-art
  jiaojie
  agent-call
  work-to-skill
)

# Claude 只链常用项：skill 描述每个对话常驻上下文，低频项走 Codex 或按需读 SKILL.md。
# code-animation 补的是前端审美，Opus 5.5 及以上不需要，只给 Codex 侧用。
CLAUDE_SKILLS=(
  cross-review
  de-ai-taste
  smart-buyer
  prepare-skill-release
  jiaojie
  agent-call
  work-to-skill
)

# 只处理已经安装的平台，不反向创建产品根目录。
LINK_TARGETS=()
# Codex 的用户 skill 目录是 ~/.agents/skills；~/.codex/skills 在 Codex 源码里标为兼容旧位置，两处都放会列两遍
[ -d "$HOME/.codex" ] && LINK_TARGETS+=("$HOME/.agents/skills")
[ -d "$HOME/.claude" ] && LINK_TARGETS+=("$HOME/.claude/skills")

linked=0; skipped=0; conflicts=0

echo "源目录: $SRC"
[ -d "$SRC" ] || { echo "❌ 源目录不存在: $SRC"; exit 1; }

for tgt in "${LINK_TARGETS[@]}"; do
  echo
  echo "=== 目标: $tgt ==="
  mkdir -p "$tgt"

  if [ "$tgt" = "$HOME/.claude/skills" ]; then
    active_skills=("${CLAUDE_SKILLS[@]}")
  else
    active_skills=("${CODEX_SKILLS[@]}")
  fi

  # 1) 建立/修复 symlink
  for s in "${active_skills[@]}"; do
    src_path="$SRC/$s"
    dst_path="$tgt/$s"
    if [ ! -f "$src_path/SKILL.md" ]; then
      echo "  ⚠ 跳过 ${s}：源缺失或未初始化（${src_path} 下无 SKILL.md）"
      continue
    fi
    if [ -L "$dst_path" ] && [ "$(readlink "$dst_path")" = "$src_path" ]; then
      echo "  ✓ ${s} 已是正确链接，跳过"
      skipped=$((skipped+1))
      continue
    fi
    if [ -e "$dst_path" ] || [ -L "$dst_path" ]; then
      echo "  ⚠ 冲突 ${s}：${dst_path} 已存在且不是正确链接，未修改"
      conflicts=$((conflicts+1))
      continue
    fi
    ln -s "$src_path" "$dst_path"
    echo "  🔗 ${s} → ${src_path}"
    linked=$((linked+1))
  done
done

echo
echo "完成：新建链接 ${linked}，跳过 ${skipped}，冲突 ${conflicts}"
