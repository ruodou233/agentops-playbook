#!/bin/bash
# Polymarket 采集工具：原始市场数据和异动候选供研究参考，不限定选题范围。
# 用法：scan.sh [--data-dir <目录>] [--run-id <id>] [--market-pages N]
#              [--tag-pages N] [--keyword <词> ...] [--search-limit N]
# 默认总榜 6 页、Politics/Technology 各 2 页，每页 100 条；搜索每类 20 条。
# --keyword 替换默认关键词；页数可为 0。--data-dir 直接写入指定目录，独立于旧状态。
# 未指定目录时写到 state/polymarket-watch-data/<日期>/run-<run-id>。stdout 最后一行为输出目录。
# 每批覆盖情况见 scan-meta.json；部分失败继续，全部失败返回非零。
set -euo pipefail
shopt -s nullglob

# 经 symlink 入口（~/.local/bin/agentops-polymarket-*）调用时须先解析实体路径，否则 $0 的目录
# 是 symlink 所在目录，找不到同目录辅助文件；解析失败显式终止，不静默回退到当前工作目录
SCRIPT_PATH="$(readlink -f "$0")" || { echo "scan.sh error: 无法解析脚本实体路径：$0" >&2; exit 1; }
DIR="$(dirname "$SCRIPT_PATH")"
# POLYMARKET_STATE_ROOT 环境变量仅供测试沙箱覆盖，默认不变
STATE_ROOT="${POLYMARKET_STATE_ROOT:-$HOME/Library/Application Support/AgentOpsRuntime/repo/automations/state}"
STATE_DIR="$STATE_ROOT/polymarket-watch-data"
DATE="$(date +%F)"
RUN_ID=""
OUT=""
MARKET_PAGES=6
TAG_PAGES=2
SEARCH_LIMIT=20
KEYWORDS=()
die() { echo "scan.sh error: $*" >&2; exit 1; }
while [[ $# -gt 0 ]]; do
  if [[ "$1" == --help || "$1" == -h ]]; then
    sed -n '2,8s/^# //p' "$SCRIPT_PATH"
    exit 0
  fi
  [[ $# -ge 2 && -n "$2" ]] || die "参数需要值：$1"
  case "$1" in
    --run-id) RUN_ID="$2" ;;
    --data-dir) OUT="$2" ;;
    --market-pages) MARKET_PAGES="$2" ;;
    --tag-pages) TAG_PAGES="$2" ;;
    --search-limit) SEARCH_LIMIT="$2" ;;
    --keyword) KEYWORDS+=("$2") ;;
    *) die "未知参数：$1" ;;
  esac
  shift 2
done
for n in "$MARKET_PAGES" "$TAG_PAGES"; do
  [[ "$n" =~ ^(0|[1-9][0-9]*)$ ]] && (( n <= 100 )) || die "页数应为 0-100"
done
[[ "$SEARCH_LIMIT" =~ ^[1-9][0-9]*$ ]] || die "搜索数量应为正整数"
if [[ -n "$RUN_ID" ]]; then
  [[ "$RUN_ID" =~ ^[A-Za-z0-9_-]{4,64}$ ]] || die "--run-id 只允许 4-64 位字母数字_-"
else
  RUN_ID="$(date +%H%M%S)-$$"
fi
OUT="${OUT:-$STATE_DIR/$DATE/run-$RUN_ID}"
mkdir -p "$OUT" "$STATE_ROOT"

# --- 并发锁（互斥靠 mkdir/mv 原子操作；pid/run_id 为属主元数据）---
LOCK="$STATE_ROOT/.scan.lock"
acquire_lock() {
  mkdir "$LOCK" 2>/dev/null || return 1
  printf '%s\n' "$$" > "$LOCK/pid"
  printf '%s\n' "$RUN_ID" > "$LOCK/run_id"
}
release_lock() {
  [[ -d "$LOCK" ]] || return 0
  [[ "$(cat "$LOCK/pid" 2>/dev/null || true)" == "$$" ]] || return 0
  [[ "$(cat "$LOCK/run_id" 2>/dev/null || true)" == "$RUN_ID" ]] || return 0
  rm -rf "$LOCK"
}
if ! acquire_lock; then
  oldpid="$(cat "$LOCK/pid" 2>/dev/null || true)"
  if [[ -n "$oldpid" ]] && kill -0 "$oldpid" 2>/dev/null; then
    echo "scan.sh error: 另一实例正在运行（pid $oldpid），退出" >&2
    exit 1
  fi
  # 陈锁：原子 mv 隔离（多个竞争者只有一个 mv 成功），复核属主已死后再删
  Q="$LOCK.stale.$RUN_ID"
  if mv "$LOCK" "$Q" 2>/dev/null; then
    qpid="$(cat "$Q/pid" 2>/dev/null || true)"
    if [[ -n "$qpid" ]] && kill -0 "$qpid" 2>/dev/null; then
      # 极窄竞态：属主其实存活，归还锁并退出
      mv "$Q" "$LOCK" 2>/dev/null || rm -rf "$Q"
      echo "scan.sh error: 锁属主仍存活（pid $qpid），退出" >&2
      exit 1
    fi
    rm -rf "$Q"
  fi
  acquire_lock || { echo "scan.sh error: 清陈锁后仍无法获取锁（另一竞争者已接管）" >&2; exit 1; }
fi
trap release_lock EXIT

if [[ ${#KEYWORDS[@]} -eq 0 ]]; then
  KEYWORDS=(OpenAI Anthropic Nvidia AI Google Meta Microsoft semiconductor chip
            "export controls" regulation tariff election
            China Taiwan Ukraine Russia Iran Israel Trump sanctions)
fi
COVERAGE="请求覆盖：总榜 $MARKET_PAGES 页 + Politics/Technology 各 $TAG_PAGES 页（100 条/页，volume24hr 降序）+ ${#KEYWORDS[@]} 个关键词（每类最多 $SEARCH_LIMIT 条）；实际成功批次见 sources，结果可能截断"
INPUTS=()
POL_INPUTS=()
TECH_INPUTS=()
FAILED_SEARCHES=()
SOURCES_JSONL="$OUT/.sources.jsonl"
: > "$SOURCES_JSONL"

# 拍平后的 market 数（manifest 的 count 统一口径）
market_count() {
  jq '[ if type == "object" then ([.events[]?.markets[]?] + [.markets[]?]) else . end ]
      | flatten | map(select(type == "object")) | length' "$1"
}

record_source() { # $1=name $2=ok(true/false) $3=count $4=error(空=null)
  jq -cn --arg name "$1" --argjson ok "$2" --argjson count "$3" --arg error "$4" \
    '{name: $name, ok: $ok, count: $count, error: (if $error == "" then null else $error end)}' \
    >> "$SOURCES_JSONL"
}

# fetch_to <源名> <输出文件> <fetch.sh 参数...>：临时文件原子写，失败不留半截文件
fetch_to() {
  local name="$1" dest="$2"; shift 2
  local tmp="$dest.part"
  if "$DIR/fetch.sh" "$@" > "$tmp"; then
    mv "$tmp" "$dest"
    record_source "$name" true "$(market_count "$dest")" ""
    INPUTS+=("$dest")
    case "$name" in
      tag-politics-*) POL_INPUTS+=("$dest") ;;
      tag-technology-*) TECH_INPUTS+=("$dest") ;;
    esac
    return 0
  else
    rm -f "$tmp"
    record_source "$name" false 0 "fetch 失败"
    return 1
  fi
}

# 批次独立执行，某页不可用不会阻断其他材料。
for ((page=0; page<MARKET_PAGES; page++)); do
  offset=$((page * 100))
  fetch_to "markets-$offset" "$OUT/markets-$offset.json" markets "" "$offset" || true
done
for ((page=0; page<TAG_PAGES; page++)); do
  offset=$((page * 100))
  fetch_to "tag-politics-$offset" "$OUT/tag-politics-$offset.json" markets 2 "$offset" || true
  # tech 标签用 1401（Tech）。原用 22（technology），该标签已近乎停用：2026-10-27 实测前 300 条内
  # 只有 11 个在售盘，两页科技榜长期只采到 15 条，科技方向实际全靠关键词搜索兜底；
  # 1401 同口径两页各满 100 条，且覆盖 AI 标签（439）前 100 条中的 70 条。
  fetch_to "tag-technology-$offset" "$OUT/tag-technology-$offset.json" markets 1401 "$offset" || true
done
for index in "${!KEYWORDS[@]}"; do
  kw="${KEYWORDS[$index]}"
  fetch_to "search-$kw" "$OUT/search-$index.json" search "$kw" "$SEARCH_LIMIT" \
    || { FAILED_SEARCHES+=("$kw"); echo "scan.sh warn: search '$kw' 失败，已跳过" >&2; }
done

# 仅合并本次成功批次，复用目录时不混入旧文件。榜单先于搜索，保留价格优先级。
if [[ ${#INPUTS[@]} -gt 0 ]]; then
  jq -cs -f "$DIR/merge.jq" "${INPUTS[@]}" > "$OUT/all.json"
else
  echo '[]' > "$OUT/all.json"
fi
if [[ ${#POL_INPUTS[@]} -gt 0 ]]; then
  jq -cs 'add' "${POL_INPUTS[@]}" > "$OUT/.tag-politics-all.json"
else
  echo '[]' > "$OUT/.tag-politics-all.json"
fi
if [[ ${#TECH_INPUTS[@]} -gt 0 ]]; then
  jq -cs 'add' "${TECH_INPUTS[@]}" > "$OUT/.tag-technology-all.json"
else
  echo '[]' > "$OUT/.tag-technology-all.json"
fi

# 领域词（英文题面匹配，含大厂/芯片/监管/政治，供近阈值候选筛选用）
DOMAIN_RE='(?i)\b(AI\b|artificial intelligence|GPT|LLM|OpenAI|Anthropic|Claude|Gemini|DeepMind|Nvidia|Google|Alphabet|Meta|Microsoft|Apple|Amazon|chip|semiconductor|TSMC|export control|regulat|antitrust|election|president|congress|senate|tariff|sanction|geopolit|bill|act\b|China|Taiwan|Ukraine|Russia|Iran|Israel|Trump|war\b|ceasefire)'

jq -c -f "$DIR/filter.jq" \
      --slurpfile pol "$OUT/.tag-politics-all.json" --slurpfile tech "$OUT/.tag-technology-all.json" \
      --arg domainRe "$DOMAIN_RE" \
      "$OUT/all.json" > "$OUT/.split.tmp"
jq -c '.hard'     "$OUT/.split.tmp" > "$OUT/candidates.json"
jq -c '.near'     "$OUT/.split.tmp" > "$OUT/near-candidates.json"
jq -c '.unscored' "$OUT/.split.tmp" > "$OUT/unscored.json"
rm -f "$OUT/.split.tmp" "$OUT/.tag-politics-all.json" "$OUT/.tag-technology-all.json"

# scan-meta.json：source manifest + 覆盖描述 + 数量（供报告覆盖说明直接引用）
jq -cn --arg date "$DATE" --arg runId "$RUN_ID" --arg coverage "$COVERAGE" \
      --slurpfile sources_raw "$SOURCES_JSONL" \
      --argjson total "$(jq length "$OUT/all.json")" \
      --argjson hard  "$(jq length "$OUT/candidates.json")" \
      --argjson near  "$(jq length "$OUT/near-candidates.json")" \
      --argjson unscored "$(jq length "$OUT/unscored.json")" \
      --argjson unscoredEv "$(jq '[.[] | select(.eventTitle != null)] | length' "$OUT/unscored.json")" \
      --arg keywords "$(printf '%s\n' "${KEYWORDS[@]}")" \
      --arg failed   "$(printf '%s\n' "${FAILED_SEARCHES[@]:-}")" '
  {date: $date, runId: $runId, coverage: $coverage, sources: $sources_raw,
   status: (if all($sources_raw[]; .ok == false) then "failed"
            elif any($sources_raw[]; .ok == false) then "partial" else "complete" end),
   totalMarkets: $total, scorableMarkets: ($total - $unscored),
   unscoredMarkets: $unscored, unscoredWithEventTitle: $unscoredEv,
   hardCandidates: $hard, nearCandidates: $near,
   keywords: ($keywords | split("\n") | map(select(length > 0))),
   failedSearches: ($failed | split("\n") | map(select(length > 0)))}
' > "$OUT/scan-meta.json"
rm -f "$SOURCES_JSONL"

echo "scan.sh: 采集完成——市场 $(jq length "$OUT/all.json")（未参与数值筛选 $(jq length "$OUT/unscored.json")），硬候选 $(jq length "$OUT/candidates.json")，近阈值领域候选 $(jq length "$OUT/near-candidates.json")，搜索失败 ${#FAILED_SEARCHES[@]} 个" >&2
echo "$OUT"
[[ ${#INPUTS[@]} -gt 0 ]] || { echo "scan.sh error: 全部批次失败，覆盖详情见 $OUT/scan-meta.json" >&2; exit 1; }
