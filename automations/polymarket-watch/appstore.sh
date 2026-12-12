#!/bin/bash
# AgentOps polymarket-watch — App Store 榜单受控抓取（中国区+美国区 × 免费榜+付费榜+畅销榜，纯机械无判断）
# 两阶段采集：scan 产出候选快照，采集成功后由主代理调 commit 保存基线，不依赖发报。
# 基线按日期锁定（同日重跑仍与前一日期快照对比）。
# 用法：
#   appstore.sh scan <DATA_DIR>    抓取六榜、对比日期锁定基线 → appstore-{榜}.json、appstore-changes.json、snapshot-candidate.json
#   appstore.sh commit <DATA_DIR>  snapshot-candidate.json → automations/state/appstore-snapshot.json（跨日时旧快照降级为 prev）
# 环境变量（仅测试沙箱用）：APPSTORE_DATA_ROOT、APPSTORE_SNAPSHOT、APPSTORE_SKIP_FETCH=1（跳过 curl，用预置 raw 文件）
# 退出码：0=成功（scan 时至少一榜有效）；1=参数/依赖/路径错误；2=scan 六榜全部失败
set -euo pipefail

MODE="${1:?用法: appstore.sh scan|commit <DATA_DIR>}"
DATA_DIR="${2:?用法: appstore.sh scan|commit <DATA_DIR>}"
PYTHON3="/Library/Developer/CommandLineTools/usr/bin/python3"
[ -x "$PYTHON3" ] || PYTHON3="$(command -v python3)" || { echo "缺少 python3" >&2; exit 1; }

# DATA_DIR 必须位于本任务数据根目录下（防 allowlist 前缀权限被用于任意目录写入）
DATA_ROOT="${APPSTORE_DATA_ROOT:-$HOME/Library/Application Support/AgentOpsRuntime/repo/automations/state/polymarket-watch-data}"
# 两侧都做 symlink 归一化（macOS /var → /private/var），否则前缀比较误拒
if ROOT_REAL="$(cd "$DATA_ROOT" 2>/dev/null && pwd -P)"; then DATA_ROOT="$ROOT_REAL"; fi
REAL_DATA_DIR="$(cd "$DATA_DIR" 2>/dev/null && pwd -P)" || { echo "DATA_DIR 不存在: $DATA_DIR" >&2; exit 1; }
case "$REAL_DATA_DIR" in
  "$DATA_ROOT"/*) ;;
  *) echo "DATA_DIR 必须位于 $DATA_ROOT 下: $REAL_DATA_DIR" >&2; exit 1 ;;
esac

SNAPSHOT="${APPSTORE_SNAPSHOT:-$HOME/Library/Application Support/AgentOpsRuntime/repo/automations/state/appstore-snapshot.json}"

if [ "$MODE" = "commit" ]; then
  "$PYTHON3" - "$REAL_DATA_DIR" "$SNAPSHOT" <<'PY'
import json, os, re, sys, tempfile, datetime

data_dir, snapshot_path = sys.argv[1], sys.argv[2]
# commit 一致性校验（2026-07-11）：候选快照日期须与数据目录父目录（启动日）一致，防旧 run/错目录提交
_parent = os.path.basename(os.path.dirname(os.path.normpath(data_dir)))
with open(os.path.join(data_dir, "snapshot-candidate.json"), encoding="utf-8") as f:
    cand = json.load(f)  # 顺带校验候选为合法 JSON
if re.fullmatch(r"\d{4}-\d{2}-\d{2}", _parent) and cand.get("date") and cand["date"] != _parent:
    sys.exit(f"commit 拒绝：候选快照日期 {cand['date']} 与数据目录启动日 {_parent} 不一致（错目录提交）")
_run_dir = os.path.basename(os.path.normpath(data_dir))
try:
    with open(snapshot_path, encoding="utf-8") as f:
        cur = json.load(f)
except Exception:
    cur = None
today = cand.get("date") or datetime.date.today().isoformat()
# 日期不回退：候选早于正式快照即拒绝（防快照链被倒退、新基线被错误降级为 prev）
# 数据目录名写入快照，便于查是哪一期提交的
run_dir = _run_dir
if cur is None:
    snap = {"date": today, "run_dir": run_dir, "charts": cand["charts"]}
elif cur.get("date") == today:
    # 同日重复提交：只刷新当日榜单，保留既有 prev——日期锁定基线不受影响
    snap = {"date": today, "run_dir": run_dir, "charts": cand["charts"]}
    if cur.get("prev"):
        snap["prev"] = cur["prev"]
elif cur.get("date") and today < cur["date"]:
    sys.exit(f"commit 拒绝：候选日期 {today} 早于正式快照日期 {cur['date']}（旧 run 迟到提交，快照链不回退）")
else:
    # 跨日提交：当前快照降级为 prev（只保留一层，防无限增长）
    snap = {"date": today, "run_dir": run_dir, "charts": cand["charts"],
            "prev": {"date": cur.get("date"), "charts": cur.get("charts", {})}}
os.makedirs(os.path.dirname(snapshot_path), exist_ok=True)
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(snapshot_path), suffix=".tmp")
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(snap, f, ensure_ascii=False, indent=2)
os.replace(tmp, snapshot_path)
print("快照已提交:", snapshot_path)
PY
  exit 0
fi

[ "$MODE" = "scan" ] || { echo "未知模式: $MODE（仅支持 scan|commit）" >&2; exit 1; }

fetch_raw() { # $1=chart key $2=URL；.part 成功后 mv，保持 raw 落盘同样原子
  # 重试：Apple 榜单接口偶发超时（2026-10-27 实测中/美付费榜同时超时，当日两榜全丢），
  # 历史 76 次采集里付费榜失败 13/12 次、其余榜 1-3 次，单次超时不该丢掉一整榜
  if curl -fsS --max-time 30 --connect-timeout 10 --retry 2 --retry-delay 3 \
       "$2" -o "$REAL_DATA_DIR/raw-appstore-$1.json.part"; then
    mv "$REAL_DATA_DIR/raw-appstore-$1.json.part" "$REAL_DATA_DIR/raw-appstore-$1.json"
  else
    rm -f "$REAL_DATA_DIR/raw-appstore-$1.json.part" "$REAL_DATA_DIR/raw-appstore-$1.json"
  fi
}
if [ "${APPSTORE_SKIP_FETCH:-0}" != "1" ]; then
  fetch_raw cn-free "https://rss.marketingtools.apple.com/api/v2/cn/apps/top-free/50/apps.json"
  fetch_raw cn-paid "https://rss.marketingtools.apple.com/api/v2/cn/apps/top-paid/50/apps.json"
  fetch_raw cn-grossing "https://itunes.apple.com/cn/rss/topgrossingapplications/limit=50/json"
  fetch_raw us-free "https://rss.marketingtools.apple.com/api/v2/us/apps/top-free/50/apps.json"
  fetch_raw us-paid "https://rss.marketingtools.apple.com/api/v2/us/apps/top-paid/50/apps.json"
  fetch_raw us-grossing "https://itunes.apple.com/us/rss/topgrossingapplications/limit=50/json"
fi

"$PYTHON3" - "$REAL_DATA_DIR" "$SNAPSHOT" <<'PY'
import json, os, re, sys, tempfile, datetime

data_dir, snapshot_path = sys.argv[1], sys.argv[2]
TOP_N, MIN_VALID, MOVE_THRESHOLD, HIGHLIGHT_CAP = 30, 10, 10, 10

def atomic_write(path, obj):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def parse_v2(raw):  # Apple RSS v2（feed.results），免费榜与付费榜
    return [{"rank": i + 1, "id": str(e["id"]), "name": e["name"], "artist": e.get("artistName", "")}
            for i, e in enumerate(raw["feed"]["results"][:TOP_N])]

def parse_grossing(raw):  # Apple 遗留 RSS（feed.entry）
    return [{"rank": i + 1, "id": str(e["id"]["attributes"]["im:id"]), "name": e["im:name"]["label"],
             "artist": e.get("im:artist", {}).get("label", "")}
            for i, e in enumerate(raw["feed"]["entry"][:TOP_N])]

CHARTS = [("cn-free", parse_v2), ("cn-paid", parse_v2), ("cn-grossing", parse_grossing),
          ("us-free", parse_v2), ("us-paid", parse_v2), ("us-grossing", parse_grossing)]

def load_chart(key, parser):
    raw_path = os.path.join(data_dir, f"raw-appstore-{key}.json")
    try:
        with open(raw_path, encoding="utf-8") as f:
            entries = parser(json.load(f))
    except Exception as e:
        return None, f"failed: {type(e).__name__}"
    if len(entries) < MIN_VALID:  # 空榜/残榜按失败处理，防止误报"全部跌出"
        return None, f"failed: 仅解析到 {len(entries)} 条（<{MIN_VALID}）"
    atomic_write(os.path.join(data_dir, f"appstore-{key}.json"), entries)
    return entries, "ok"

# run_date 继承启动日（2026-07-11 实施后审查修复）：DATA_DIR 形如 <STATE>/polymarket-watch-data/<日期>/run-<id>，
# 父目录名即 scan.sh 从状态文件继承的启动日——跨午夜时快照/基线与状态、数据目录同日，不再取墙钟日期分叉；
# 父目录名非日期格式（人工/测试沙箱路径）时回退当日。
_parent = os.path.basename(os.path.dirname(os.path.normpath(data_dir)))
run_date = _parent if re.fullmatch(r"\d{4}-\d{2}-\d{2}", _parent) else datetime.date.today().isoformat()
try:
    with open(snapshot_path, encoding="utf-8") as f:
        snap_latest = json.load(f)
except Exception:
    snap_latest = None

# 日期锁定基线：取日期早于今日的最近一份快照；当日已提交过 → 用其 prev（昨日），同日重跑不退化
if snap_latest is None:
    baseline = None
elif snap_latest.get("date", "") < run_date:
    baseline = snap_latest
else:
    baseline = snap_latest.get("prev")

def chart_dict(val):  # 兼容 {as_of, entries} 新格式与遗留纯列表
    if isinstance(val, dict):
        return val
    return {"as_of": None, "entries": val or []}

def diff(key, entries):
    if entries is None:
        return {"status": "failed"}
    old_chart = chart_dict((baseline or {}).get("charts", {}).get(key))
    old_list = old_chart["entries"]
    if not old_list:
        return {"status": "ok", "baseline": True, "baseline_date": None,
                "top": [dict(e, prev_rank=None, delta=None, change="baseline") for e in entries]}
    old_by_id = {e["id"]: e for e in old_list}
    new_ids = {e["id"] for e in entries}
    top, new_in, moved = [], [], []
    for e in entries:
        oe = old_by_id.get(e["id"])
        if oe is None:
            item = dict(e, prev_rank=None, delta=None, change="new")
            new_in.append({"rank": e["rank"], "name": e["name"], "artist": e["artist"]})
        else:
            d = oe["rank"] - e["rank"]  # 正数=排名上升
            item = dict(e, prev_rank=oe["rank"], delta=d,
                        change="same" if d == 0 else ("up" if d > 0 else "down"))
            if abs(d) >= MOVE_THRESHOLD:
                moved.append({"name": e["name"], "from": oe["rank"], "to": e["rank"]})
        top.append(item)
    dropped = [{"name": e["name"], "last_rank": e["rank"]} for e in old_list if e["id"] not in new_ids]
    def cap(lst):
        return {"items": lst[:HIGHLIGHT_CAP], "overflow": max(0, len(lst) - HIGHLIGHT_CAP)}
    # 按榜基线日期：部分失败后恢复的榜，其基线可能早于全局 baseline_date，须如实标注
    return {"status": "ok", "baseline": False,
            "baseline_date": old_chart.get("as_of") or (baseline or {}).get("date"),
            "top": top,
            "highlights": {"new_in_top": cap(new_in), "dropped": cap(dropped), "moved": cap(moved)}}

results = {key: load_chart(key, parser) for key, parser in CHARTS}

changes = {
    "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    "baseline_date": (baseline or {}).get("date"),
    "sources": {key: status for key, (entries, status) in results.items()},
    "charts": {key: diff(key, entries) for key, (entries, status) in results.items()},
}
atomic_write(os.path.join(data_dir, "appstore-changes.json"), changes)

# 快照候选：成功榜用今日数据（带按榜 as_of 日期），失败榜沿用最新快照数据
#（避免明天误报大面积新进榜；失败榜保留旧 as_of，恢复日基线日期如实标注）
charts = dict((snap_latest or {}).get("charts", {}))
for key, (entries, status) in results.items():
    if entries is not None:
        charts[key] = {"as_of": run_date, "entries": entries}
atomic_write(os.path.join(data_dir, "snapshot-candidate.json"),
             {"date": run_date, "charts": charts})

if all(entries is None for entries, status in results.values()):
    print("六榜抓取全部失败", file=sys.stderr)
    sys.exit(2)
print("appstore.sh scan 完成：" + " ".join(f"{k}={s}" for k, (e, s) in results.items()))
PY
