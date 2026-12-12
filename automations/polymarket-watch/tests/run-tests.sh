#!/bin/bash
# polymarket-watch 测试：bash -n 前置 + merge.jq/filter.jq fixture 单测 +
# scan.sh 集成测试（fake fetch.sh + 沙箱 STATE_ROOT）+ 锁/陈锁。
# 用法：run-tests.sh（无参数；退出码非零即有用例失败）
set -uo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
WATCH="$(cd "$DIR/.." && pwd)"
FX="$DIR/fixtures"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "  ok - $1"; }
bad()  { FAIL=$((FAIL+1)); echo "  FAIL - $1" >&2; }
check() { # $1=描述 $2=实际值 $3=期望值
  if [[ "$2" == "$3" ]]; then ok "$1"; else bad "$1（期望 $3，实际 $2）"; fi
}

echo "# 语法前置检查"
if python3 -m py_compile "$WATCH/buzz.py" 2>/dev/null; then ok "py_compile buzz.py"; else bad "py_compile buzz.py"; fi
for s in "$WATCH/scan.sh" "$WATCH/fetch.sh" "$WATCH/appstore.sh"; do
  if bash -n "$s" 2>/dev/null; then ok "bash -n $(basename "$s")"; else bad "bash -n $(basename "$s")"; fi
done

DOMAIN_RE='(?i)\b(AI\b|artificial intelligence|GPT|LLM|OpenAI|Anthropic|Claude|Gemini|DeepMind|Nvidia|Google|Alphabet|Meta|Microsoft|Apple|Amazon|chip|semiconductor|TSMC|export control|regulat|antitrust|election|president|congress|senate|tariff|sanction|geopolit|bill|act\b)'

echo "# merge.jq"
jq -cs -f "$WATCH/merge.jq" \
  "$FX/fx-markets.json" "$FX/fx-tag-politics.json" "$FX/fx-tag-technology.json" \
  "$FX/fx-search.json" > "$TMP/all.json"

check "T9 同 slug 双来源合并后补入 eventTitle" \
  "$(jq -r '.[] | select(.slug=="m1-nvidia-6t") | .eventTitle' "$TMP/all.json")" \
  "Nvidia market cap milestones"
check "T9b 非空冲突时先出现的榜单值优先（0.10 不被 search 的 0.01 覆盖）" \
  "$(jq -r '.[] | select(.slug=="m1-nvidia-6t") | .oneDayPriceChange == 0.1' "$TMP/all.json")" \
  "true"
check "T10 顶层 .markets 兼容（m9 进入 all.json）" \
  "$(jq -r '[.[] | select(.slug=="m9-chip-tariff")] | length' "$TMP/all.json")" \
  "1"
jq -cs -f "$WATCH/merge.jq" "$FX/fx-markets.json" > "$TMP/all-nosearch.json"
check "T7 无 search 文件时合并正常（7 条）" \
  "$(jq 'length' "$TMP/all-nosearch.json")" \
  "7"

echo "# filter.jq"
jq -c -f "$WATCH/filter.jq" \
  --slurpfile pol "$FX/fx-tag-politics.json" --slurpfile tech "$FX/fx-tag-technology.json" \
  --arg domainRe "$DOMAIN_RE" "$TMP/all.json" > "$TMP/split.json"
hard() { jq -r --arg s "$1" '[.hard[] | select(.slug==$s)] | length' "$TMP/split.json"; }
near() { jq -r --arg s "$1" '[.near[] | select(.slug==$s)] | length' "$TMP/split.json"; }

check "T1 硬候选（|Δ|=0.10）" "$(hard m1-nvidia-6t)" "1"
check "T2 近阈值+题面领域词入 near" "$(near m2-openai-gpt6)" "1"
check "T3 近阈值无领域相关被排除" "$(( $(near m3-paris-rain) + $(hard m3-paris-rain) ))" "0"
check "T4 停盘钉死市场被排除" "$(( $(near m4-pinned-old) + $(hard m4-pinned-old) ))" "0"
check "T5 数字字符串归一化（|Δ|=0.12 但成交量 5000 不足，入 near）" "$(near m5-anthropic-500b)" "1"
check "T6 多 outcome 且未钉死保留（无成交量，入 near）" "$(near m6-chip-race)" "1"
check "T6b 成交量不足的大幅变动不进 hard" "$(( $(hard m5-anthropic-500b) + $(hard m6-chip-race) ))" "0"
check "T8 题面泛化但 eventTitle 命中入 near" "$(near m7-deal-close)" "1"
check "T8b 官方标签命中入 near（题面无领域词）" "$(near m10-tagged-politics)" "1"
check "T12 缺 oneDayPriceChange 进入 unscored 而非静默丢弃" \
  "$(jq -r '[.unscored[] | select(.slug=="m11-no-change")] | length' "$TMP/split.json")" \
  "1"
check "T12b 非字符串 question 不崩溃" \
  "$(echo '[{"slug":"x","question":123,"oneDayPriceChange":0.06,"volume24hr":10}]' \
     | jq -c -f "$WATCH/filter.jq" --slurpfile pol "$FX/fx-tag-technology.json" \
        --slurpfile tech "$FX/fx-tag-technology.json" --arg domainRe "$DOMAIN_RE" \
     | jq -r '.near | length')" \
  "0"

echo "# scan.sh 集成（fake fetch.sh + 沙箱 STATE_ROOT）"
IT="$TMP/it"; mkdir -p "$IT"
cp "$WATCH/scan.sh" "$WATCH/merge.jq" "$WATCH/filter.jq" "$IT/"
cat > "$IT/fetch.sh" <<'FAKE'
#!/bin/bash
mode="$1"
[[ "${FAKE_ALL_FAIL:-}" == 1 ]] && exit 1
[[ -n "${FAKE_LOG:-}" ]] && printf '%s\n' "$*" >> "$FAKE_LOG"
[[ "${FAKE_PAGE_FAIL:-}" == 1 && "$mode" == markets && "${3:-0}" == 0 ]] && exit 1
case "$mode" in
  markets)
    tag="${2:-}"; off="${3:-0}"
    if [[ -z "$tag" ]]; then
      printf '[{"question":"Will AI regulation pass?","slug":"im-%s","outcomePrices":"[\\"0.5\\",\\"0.5\\"]","oneDayPriceChange":0.09,"volume24hr":20000,"liquidity":10}]\n' "$off"
    else
      echo '[]'
    fi ;;
  search)
    [[ "$2" == "Nvidia" ]] && exit 1
    echo '{"events":[{"title":"E","slug":"e1","markets":[{"question":"Unscored one","slug":"un-1","outcomePrices":null,"oneDayPriceChange":null,"volume24hr":null,"liquidity":null,"eventSlug":"e1","eventTitle":"E"}]}],"markets":[]}' ;;
esac
FAKE
chmod +x "$IT/fetch.sh" "$IT/scan.sh"
export POLYMARKET_STATE_ROOT="$IT/state"
OUT1="$("$IT/scan.sh" 2>/dev/null | tail -1)"
check "T13 集成运行成功且产出目录存在" "$([[ -d "$OUT1" ]] && echo yes)" "yes"
check "T13b sources manifest 共 31 个源（10 榜单 + 21 搜索）" \
  "$(jq '.sources | length' "$OUT1/scan-meta.json")" "31"
check "T13c failedSearches 记录失败关键词" \
  "$(jq -c '.failedSearches' "$OUT1/scan-meta.json")" '["Nvidia"]'
check "T13d 硬候选 6 条（im-0..im-500）" \
  "$(jq 'length' "$OUT1/candidates.json")" "6"
check "T13e unscored 1 条且计数入 meta" \
  "$(jq -r '[.unscoredMarkets, .unscoredWithEventTitle] | join(",")' "$OUT1/scan-meta.json")" "1,1"
check "T13f meta 关键字段齐全" \
  "$(jq -r 'if (.coverage and .runId and .scorableMarkets != null and .sources) then "yes" else "no" end' "$OUT1/scan-meta.json")" "yes"
OUT2="$("$IT/scan.sh" 2>/dev/null | tail -1)"
check "T14 同日重跑独立 run 目录（不覆盖前一轮）" \
  "$([[ -d "$OUT1" && -d "$OUT2" && "$OUT1" != "$OUT2" ]] && echo yes)" "yes"
OUT2B="$("$IT/scan.sh" --run-id rid-test-42 2>/dev/null | tail -1)"
check "T14b --run-id 绑定数据目录名" "$(basename "$OUT2B")" "run-rid-test-42"
if "$IT/scan.sh" --run-id 'bad id!' > /dev/null 2>&1; then bad "T14c 非法 run_id 被拒绝"; else ok "T14c 非法 run_id 被拒绝"; fi
if "$IT/scan.sh" --run-id rid-test-42 extra > /dev/null 2>&1; then
  bad "T14e 多余参数被拒绝"
else ok "T14e 多余参数被拒绝"; fi
# T14f 经 symlink 入口调用：$0 要解析到实体目录才找得到同目录的 merge.jq、fetch.sh；独立 run_id 防旧产物假阳性
mkdir -p "$IT/entry"
ln -sf "$IT/scan.sh" "$IT/entry/agentops-scan-t"
if OUTSYM="$("$IT/entry/agentops-scan-t" --run-id rid-sym-77 2>/dev/null | tail -1)"; then
  check "T14f symlink 入口调用成功" "$(basename "$OUTSYM")" "run-rid-sym-77"
  check "T14f2 symlink 入口产出 all.json/scan-meta.json 非空" \
    "$([[ -s "$OUTSYM/all.json" && -s "$OUTSYM/scan-meta.json" ]] && echo yes)" "yes"
else
  bad "T14f symlink 入口调用成功"
  bad "T14f2 symlink 入口产出 all.json/scan-meta.json 非空"
fi
echo "# fetch.sh 搜索参数"
mkdir -p "$TMP/fetch-bin"
cat > "$TMP/fetch-bin/curl" <<'CURL'
#!/bin/bash
printf '%s\n' "$*" > "$FETCH_URL_LOG"
echo '{"events":[],"markets":[]}'
CURL
chmod +x "$TMP/fetch-bin/curl"
if PATH="$TMP/fetch-bin:$PATH" FETCH_URL_LOG="$TMP/fetch-url" "$WATCH/fetch.sh" search '芯片 & AI' 37 > /dev/null; then
  ok "T29 搜索接受非英文关键词并正确编码"
else bad "T29 搜索接受非英文关键词并正确编码"; fi
check "T29b 搜索 URL 携带自定义数量与编码词" \
  "$(sed 's/.*https:/https:/' "$TMP/fetch-url")" \
  'https://gamma-api.polymarket.com/public-search?q=%E8%8A%AF%E7%89%87%20%26%20AI&limit_per_type=37'

echo "# 自主采集范围与失败覆盖"
if "$IT/scan.sh" --help | grep -q -- '--data-dir'; then
  ok "T29c --help 提供新参数用法"
else bad "T29c --help 提供新参数用法"; fi
CUSTOM="$TMP/independent-data"
export FAKE_LOG="$TMP/fetch-args.log"
if CUSTOM_OUT="$("$IT/scan.sh" --data-dir "$CUSTOM" --run-id independent-42 --market-pages 2 --tag-pages 0 --keyword 'custom topic' --search-limit 37 2>/dev/null)"; then
  ok "T30 独立目录不依赖旧任务状态"
else bad "T30 独立目录不依赖旧任务状态"; fi
check "T30b 自定义范围只请求 3 批" "$(jq '.sources | length' "$CUSTOM/scan-meta.json")" 3
check "T30c 自定义关键词替换默认词集" "$(jq -c .keywords "$CUSTOM/scan-meta.json")" '["custom topic"]'
check "T30d 搜索数量传到 fetch" "$(tail -1 "$FAKE_LOG")" 'search custom topic 37'
if FAKE_PAGE_FAIL=1 "$IT/scan.sh" --data-dir "$CUSTOM" --market-pages 2 --tag-pages 1 --keyword 'custom topic' > /dev/null 2>&1; then
  ok "T31 榜单和标签失败仍产出成功批次"
else bad "T31 榜单和标签失败仍产出成功批次"; fi
check "T31b 部分失败标记 partial" "$(jq -r .status "$CUSTOM/scan-meta.json")" partial
check "T31c 复用目录不混入上次成功的失败页" "$(jq '[.[] | select(.slug=="im-0")] | length' "$CUSTOM/all.json")" 0
check "T31d 后续成功页仍保留" "$(jq '[.[] | select(.slug=="im-100")] | length' "$CUSTOM/all.json")" 1
if FAKE_ALL_FAIL=1 "$IT/scan.sh" --data-dir "$CUSTOM" --market-pages 1 --tag-pages 0 --keyword 'custom topic' > /dev/null 2>&1; then
  bad "T32 全失败返回非零"
else ok "T32 全失败返回非零"; fi
check "T32b 全失败仍留覆盖记录" "$(jq -r .status "$CUSTOM/scan-meta.json")" failed
check "T32c 全失败不回读旧材料" "$(jq length "$CUSTOM/all.json")" 0
unset FAKE_LOG

echo "# 锁"
LOCK="$IT/state/.scan.lock"
mkdir -p "$LOCK"; printf '%s\n' "$$" > "$LOCK/pid"; printf 'alive\n' > "$LOCK/run_id"
if "$IT/scan.sh" > /dev/null 2>&1; then bad "T15 活锁存在时拒绝运行"; else ok "T15 活锁存在时拒绝运行"; fi
check "T15b 活锁未被误删" "$([[ -d "$LOCK" ]] && echo yes)" "yes"
printf '%s\n' "99999999" > "$LOCK/pid"
OUT3="$("$IT/scan.sh" 2>/dev/null | tail -1)"
check "T16 陈锁（属主已死）被接管后正常运行" "$([[ -d "$OUT3" ]] && echo yes)" "yes"
check "T16b 运行结束后锁已释放" "$([[ ! -d "$LOCK" ]] && echo yes)" "yes"
unset POLYMARKET_STATE_ROOT

echo "# appstore.sh（沙箱 APPSTORE_* env）"
if bash -n "$WATCH/appstore.sh" 2>/dev/null; then ok "bash -n appstore.sh"; else bad "bash -n appstore.sh"; fi
PY3="/Library/Developer/CommandLineTools/usr/bin/python3"
[[ -x "$PY3" ]] || PY3="$(command -v python3)"
AS="$TMP/appstore"; mkdir -p "$AS/root/d1" "$AS/root/d2" "$AS/root/d3" "$AS/root/d4" "$AS/root/d5" "$AS/outside"
export APPSTORE_DATA_ROOT="$AS/root" APPSTORE_SNAPSHOT="$AS/snap.json" APPSTORE_SKIP_FETCH=1

# fixtures：day1 为 App1..12 顺位；day2 为 [12,1..10,99]（App12 升 11 位、App1 降 1 位、App11 跌出、App99 新进）
"$PY3" - "$AS" <<'PYFX'
import json, os, sys
base = sys.argv[1]
def v2(ids):
    return {"feed": {"results": [{"id": str(i), "name": f"App{i}", "artistName": f"Dev{i}"} for i in ids]}}
def legacy(ids):
    return {"feed": {"entry": [{"id": {"attributes": {"im:id": str(i)}}, "im:name": {"label": f"App{i}"},
                                "im:artist": {"label": f"Dev{i}"}} for i in ids]}}
day1, day2 = list(range(1, 13)), [12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 99]
for d, ids in (("d1", day1), ("d2", day2), ("d3", day2)):
    for key in ("cn-paid", "us-paid"):
        json.dump(v2(ids), open(os.path.join(base, "root", d, f"raw-appstore-{key}.json"), "w"))
    for key in ("cn-grossing", "us-grossing"):
        json.dump(legacy(ids), open(os.path.join(base, "root", d, f"raw-appstore-{key}.json"), "w"))
# d4：cn-paid 残榜（5 条→判失败）、us-paid 缺文件（判失败）、两畅销榜正常
json.dump(v2(day2[:5]), open(os.path.join(base, "root", "d4", "raw-appstore-cn-paid.json"), "w"))
for key in ("cn-grossing", "us-grossing"):
    json.dump(legacy(day2), open(os.path.join(base, "root", "d4", f"raw-appstore-{key}.json"), "w"))
# d5：四榜全缺
PYFX

# T20 首日基线
"$WATCH/appstore.sh" scan "$AS/root/d1" > /dev/null 2>&1
check "T20 首日无快照 → baseline 模式" \
  "$(jq -r '[.baseline_date, .charts."cn-paid".baseline] | join(",")' "$AS/root/d1/appstore-changes.json")" ",true"
check "T20b scan 不触碰正式快照" "$([[ ! -e "$AS/snap.json" ]] && echo yes)" "yes"

# T21 两阶段提交 + 伪造跨日（把快照日期改成昨天，模拟次日运行）
"$WATCH/appstore.sh" commit "$AS/root/d1" > /dev/null 2>&1
check "T21 commit 后正式快照存在" "$([[ -s "$AS/snap.json" ]] && echo yes)" "yes"
YDAY="$("$PY3" -c 'import datetime;print((datetime.date.today()-datetime.timedelta(days=1)).isoformat())')"
"$PY3" -c "
import json
p = '$AS/snap.json'
s = json.load(open(p))
s['date'] = '$YDAY'
for c in s['charts'].values():
    if isinstance(c, dict):
        c['as_of'] = '$YDAY'
json.dump(s, open(p, 'w'))"

# T22 次日 diff：升/降/新进/跌出/大幅变动
"$WATCH/appstore.sh" scan "$AS/root/d2" > /dev/null 2>&1
CH="$AS/root/d2/appstore-changes.json"
check "T22 基线为昨日快照" "$(jq -r '.baseline_date' "$CH")" "$YDAY"
check "T22a App12 升 11 位（delta=11 up）" \
  "$(jq -r '.charts."cn-paid".top[0] | [.name, (.delta|tostring), .change] | join(",")' "$CH")" "App12,11,up"
check "T22b App1 降 1 位（change=down）" \
  "$(jq -r '.charts."cn-paid".top[1] | [.name, .change] | join(",")' "$CH")" "App1,down"
check "T22c App99 新进榜" \
  "$(jq -r '.charts."cn-paid".highlights.new_in_top.items[0].name' "$CH")" "App99"
check "T22d App11 跌出榜" \
  "$(jq -r '.charts."cn-paid".highlights.dropped.items[0].name' "$CH")" "App11"
check "T22e 变动≥10位入 moved" \
  "$(jq -r '.charts."cn-paid".highlights.moved.items[0].name' "$CH")" "App12"
check "T22f 按榜基线日期为昨日" \
  "$(jq -r '.charts."cn-paid".baseline_date' "$CH")" "$YDAY"

# T23 同日重跑基线锁定：commit d2 后再次 scan，基线仍为前一日期快照
"$WATCH/appstore.sh" commit "$AS/root/d2" > /dev/null 2>&1
check "T23 跨日 commit 后旧快照降级为 prev" "$(jq -r '.prev.date' "$AS/snap.json")" "$YDAY"
"$WATCH/appstore.sh" scan "$AS/root/d3" > /dev/null 2>&1
check "T23b 同日重跑仍用前一日期基线（不与当日快照对比）" \
  "$(jq -r '.baseline_date' "$AS/root/d3/appstore-changes.json")" "$YDAY"

# T24 单榜失败与空/残榜
"$WATCH/appstore.sh" scan "$AS/root/d4" > /dev/null 2>&1
RC24=$?
CH4="$AS/root/d4/appstore-changes.json"
check "T24 残榜（<10条）判失败" "$(jq -r '.sources."cn-paid" | startswith("failed")' "$CH4")" "true"
check "T24a 缺文件判失败" "$(jq -r '.sources."us-paid" | startswith("failed")' "$CH4")" "true"
check "T24b 其余榜正常（部分成功退出码 0）" "${RC24},$(jq -r '.sources."cn-grossing"' "$CH4")" "0,ok"
check "T24c 失败榜在候选快照中沿用旧数据（条数与快照一致）" \
  "$(jq -r '.charts."cn-paid".entries | length' "$AS/root/d4/snapshot-candidate.json")" \
  "$(jq -r '.charts."cn-paid".entries | length' "$AS/snap.json")"
check "T24d 失败榜候选保留旧 as_of（恢复日基线日期如实）" \
  "$(jq -r '.charts."cn-paid".as_of' "$AS/root/d4/snapshot-candidate.json")" \
  "$(jq -r '.charts."cn-paid".as_of' "$AS/snap.json")"

# T25 四榜全失败 → 退出码 2；T26 DATA_DIR 越界 → 退出码 1
"$WATCH/appstore.sh" scan "$AS/root/d5" > /dev/null 2>&1; check "T25 四榜全失败退出码 2" "$?" "2"
"$WATCH/appstore.sh" scan "$AS/outside" > /dev/null 2>&1; check "T26 DATA_DIR 越界被拒" "$?" "1"

# T25b 真实 fetch 失败不得让该榜沿用旧 raw；测试 curl 全失败，不触网。
mkdir -p "$AS/root/d6" "$AS/fake-bin"
cp "$AS/root/d3/raw-appstore-"*.json "$AS/root/d6/"
printf '#!/bin/bash\nexit 22\n' > "$AS/fake-bin/curl"
chmod +x "$AS/fake-bin/curl"
unset APPSTORE_SKIP_FETCH
PATH="$AS/fake-bin:$PATH" "$WATCH/appstore.sh" scan "$AS/root/d6" > /dev/null 2>&1
check "T25b fetch 失败删除旧正式 raw" \
  "$([[ -z "$(find "$AS/root/d6" -name 'raw-appstore-*.json' -print -quit)" ]] && echo yes)" "yes"
check "T25c fetch 失败榜标记缺口" \
  "$(jq -r '[.sources[] | startswith("failed")] | all' "$AS/root/d6/appstore-changes.json")" "true"
export APPSTORE_SKIP_FETCH=1

# T27 run_date 继承日期目录名（跨午夜快照/状态/数据目录同日）；T27b commit 拒绝日期不一致
D27="$AS/root/2020-01-01/run-x1"; mkdir -p "$D27"
cp "$AS/root/d3/raw-appstore-"*.json "$D27/"
APPSTORE_SNAPSHOT="$AS/snap27.json" "$WATCH/appstore.sh" scan "$D27" > /dev/null 2>&1
check "T27 run_date 继承日期目录名" \
  "$(jq -r '.date' "$D27/snapshot-candidate.json")" "2020-01-01"
jq '.date="2019-12-31"' "$D27/snapshot-candidate.json" > "$D27/.t" && mv "$D27/.t" "$D27/snapshot-candidate.json"
if APPSTORE_SNAPSHOT="$AS/snap27.json" "$WATCH/appstore.sh" commit "$D27" > /dev/null 2>&1; then
  bad "T27b commit 拒绝候选日期与启动日不一致"
else ok "T27b commit 拒绝候选日期与启动日不一致"; fi

# T28 快照链不回退：候选日期早于正式快照 → 拒绝
jq '.date="2020-01-01"' "$D27/snapshot-candidate.json" > "$D27/.t" && mv "$D27/.t" "$D27/snapshot-candidate.json"
printf '{"date":"2021-06-06","charts":{}}' > "$AS/snap27.json"
SNAP27_SHA="$(shasum -a 256 "$AS/snap27.json" | cut -d' ' -f1)"
if APPSTORE_SNAPSHOT="$AS/snap27.json" "$WATCH/appstore.sh" commit "$D27" > /dev/null 2>&1; then
  bad "T28 旧 run 迟到提交被拒绝（日期不回退）"
else ok "T28 旧 run 迟到提交被拒绝（日期不回退）"; fi
check "T28a 拒绝后正式快照完整未变（sha256）" \
  "$(shasum -a 256 "$AS/snap27.json" | cut -d' ' -f1)" "$SNAP27_SHA"
rm -f "$AS/snap27.json"

unset APPSTORE_DATA_ROOT APPSTORE_SNAPSHOT APPSTORE_SKIP_FETCH

echo "# modwatch.py"
if bash -n /dev/null 2>/dev/null && "$PY3" -c "import ast; ast.parse(open('$WATCH/modwatch.py').read())" 2>/dev/null; then
  ok "syntax check modwatch.py"
else bad "syntax check modwatch.py"; fi
if "$PY3" "$DIR/test_modwatch.py" 2>/dev/null; then
  ok "test_modwatch.py 全部通过"
else bad "test_modwatch.py 失败"; fi

echo ""
echo "通过 ${PASS}，失败 ${FAIL}"
[[ "$FAIL" -eq 0 ]]
