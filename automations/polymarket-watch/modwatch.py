#!/usr/bin/env python3
"""MOD 观察采集工具：保留完整采集记录，默认另产出精简候选。

用法：modwatch.py <DATA_DIR> [--help]
退出码：0=至少一源成功；2=三源全败
"""
import argparse
import json
import os
import re
import sys
import time
import html
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_ROOT = Path(
    os.environ.get(
        "MODWATCH_DATA_ROOT",
        os.path.expanduser(
            "~/Library/Application Support/AgentOpsRuntime/repo/"
            "automations/state/polymarket-watch-data"
        ),
    )
)
CONFIG_PATH = os.environ.get(
    "MODWATCH_CONFIG", str(SCRIPT_DIR / "modwatch-config.json")
)

STEAM_EXCLUDE_TAGS = {"Map", "Skin", "Sound", "Spray"}
STEAM_EXCLUDE_APPIDS = {"431960"}  # Wallpaper Engine：动态壁纸软件，不是游戏
NEXUS_UA_HEADERS = {
    "Application-Name": "AgentOps-ModWatch",
    "Application-Version": "1.0",
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}
MIN_BASELINE_FOR_RELATIVE = 10


def load_config():
    defaults = {
        "steam_game_count": 30,
        "steam_days": 30,
        "nexus_days": 30,
        "modrinth_days": 30,
        "modrinth_index": "downloads",
        "snapshot_compare_days": 7,
        "per_source_per_signal_cap": 10,
        "per_source_candidate_cap": 30,
        "per_game_cap": 8,
        "minecraft_cap": 12,
        "total_candidate_cap": 60,
    }
    try:
        with open(CONFIG_PATH) as f:
            user = json.load(f)
        defaults.update(user)
    except FileNotFoundError:
        pass
    return defaults


def validate_data_dir(data_dir: str) -> Path:
    dd = Path(data_dir).resolve()
    root = DATA_ROOT.resolve()
    if not str(dd).startswith(str(root) + os.sep):
        print(f"DATA_DIR 必须位于 {root} 下: {dd}", file=sys.stderr)
        sys.exit(1)
    if not dd.is_dir():
        print(f"DATA_DIR 不存在: {dd}", file=sys.stderr)
        sys.exit(1)
    return dd


def extract_run_id(data_dir: Path) -> str:
    for part in reversed(data_dir.parts):
        if part.startswith("run-"):
            return part
    return f"run-{int(time.time())}"


def http_get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def http_post(url, data, headers=None, timeout=30, content_type=None):
    if isinstance(data, str):
        data = data.encode("utf-8")
    hdrs = dict(headers or {})
    if content_type:
        hdrs["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


# ── Source adapters ──────────────────────────────────────────────────


def fetch_nexus(config):
    """Nexus Mods GraphQL v2: recent mods sorted by endorsements."""
    cutoff = int(time.time()) - config["nexus_days"] * 86400
    query = """
    query RecentEndorsed($filter: ModsFilter, $sort: [ModsSort!]) {
      mods(filter: $filter, sort: $sort, count: 50, offset: 0) {
        nodes {
          modId
          name
          summary
          createdAt
          updatedAt
          endorsements
          game { domainName name }
          tags { name }
        }
        totalCount
      }
    }
    """
    variables = {
        "filter": {"createdAt": {"value": str(cutoff), "op": "GT"}},
        "sort": [{"endorsements": {"direction": "DESC"}}],
    }
    body = json.dumps({"query": query, "variables": variables})
    raw = http_post(
        "https://api.nexusmods.com/v2/graphql",
        data=body,
        headers=NEXUS_UA_HEADERS,
        timeout=30,
    )
    parsed = json.loads(raw)
    if "errors" in parsed and not parsed.get("data"):
        raise ValueError(f"Nexus GraphQL error: {parsed['errors']}")
    nodes = parsed.get("data", {}).get("mods", {}).get("nodes", [])
    total = parsed.get("data", {}).get("mods", {}).get("totalCount", 0)
    items = []
    for i, n in enumerate(nodes):
        game_domain = (n.get("game") or {}).get("domainName", "unknown")
        game_name = (n.get("game") or {}).get("name", game_domain)
        items.append({
            "source": "nexus",
            "mod_id": str(n["modId"]),
            "title": n.get("name", ""),
            "summary": n.get("summary", ""),
            "game": game_name,
            "appid": None,
            "tags": [t["name"] for t in (n.get("tags") or [])],
            "url": f"https://www.nexusmods.com/{game_domain}/mods/{n['modId']}",
            "created_at": n.get("createdAt", ""),
            "popularity_metric": "endorsements",
            "popularity_value": n.get("endorsements", 0),
            "rank": i + 1,
            "rank_scope": "nexus:global:recent_endorsed",
        })
    return items, total, "nexus:global:recent_endorsed"


def fetch_steam_game_list(count):
    """Stage 1: get top workshop-enabled games from Steam search."""
    url = (
        "https://store.steampowered.com/search/results/"
        f"?category2=30&filter=topsellers&start=0&count={count}"
        "&infinite=1&json=1"
    )
    raw = http_get(url, timeout=30)
    parsed = json.loads(raw)
    results_html = parsed.get("results_html", "")
    appids = re.findall(r'data-ds-appid="(\d+)"', results_html)
    return appids[:count]


def fetch_steam_workshop_trending(appid, days=30):
    """Stage 2: get trending workshop item IDs + order from HTML."""
    url = (
        f"https://steamcommunity.com/workshop/browse/"
        f"?appid={appid}&browsesort=trend&days={days}"
        "&section=readytouseitems"
    )
    raw = http_get(url, timeout=30)

    # Try new SSR format: IDs are in URLs now
    url_pattern = r'/sharedfiles/filedetails/\?id=(\d+)'
    file_ids = re.findall(url_pattern, raw)
    if file_ids:
        # Remove duplicates while preserving order
        seen = set()
        unique_ids = []
        for fid in file_ids:
            if fid not in seen:
                seen.add(fid)
                unique_ids.append(fid)
        return unique_ids

    # Fallback to old SharedFileBindMouseHover pattern
    pattern = r'SharedFileBindMouseHover\(\s*"sharedfile_(\d+)"'
    file_ids = re.findall(pattern, raw)
    if file_ids:
        return file_ids

    # Fallback to rgSharedFiles array
    json_match = re.search(
        r'var rgSharedFiles\s*=\s*(\[.*?\]);', raw, re.DOTALL
    )
    if json_match:
        try:
            shared = json.loads(json_match.group(1))
            file_ids = [str(f.get("publishedfileid", "")) for f in shared if f.get("publishedfileid")]
            return file_ids
        except (json.JSONDecodeError, TypeError):
            pass

    return []


def fetch_steam_details(file_ids):
    """Stage 3: GetPublishedFileDetails for descriptions."""
    if not file_ids:
        return {}
    params = {"itemcount": str(len(file_ids))}
    for i, fid in enumerate(file_ids):
        params[f"publishedfileids[{i}]"] = fid
    body = urllib.parse.urlencode(params).encode("utf-8")
    raw = http_post(
        "https://api.steampowered.com/ISteamRemoteStorage/"
        "GetPublishedFileDetails/v1/",
        data=body,
        content_type="application/x-www-form-urlencoded",
        timeout=30,
    )
    parsed = json.loads(raw)
    details = {}
    for item in (
        parsed.get("response", {}).get("publishedfiledetails", [])
    ):
        fid = str(item.get("publishedfileid", ""))
        if fid and item.get("result") == 1:
            details[fid] = item
    return details


def fetch_steam(config):
    """Full Steam 3-stage pipeline."""
    game_count = config["steam_game_count"]
    appids = config.get("steam_appids") or fetch_steam_game_list(game_count)
    appids = [a for a in appids if str(a) not in STEAM_EXCLUDE_APPIDS]
    days = config["steam_days"]
    all_items = []
    scopes = {}

    for appid in appids:
        scope_key = f"steam:{appid}:trend{days}d"
        try:
            file_ids = fetch_steam_workshop_trending(appid, days)
            if not file_ids:
                scopes[scope_key] = {
                    "success": True, "item_count": 0,
                    "captured_limit": 30,
                }
                continue
            details = fetch_steam_details(file_ids[:30])
            scope_items = []
            for rank_idx, fid in enumerate(file_ids[:30]):
                det = details.get(fid, {})
                tags = [
                    t.get("tag", "") for t in (det.get("tags") or [])
                ]
                title = det.get("title", f"Workshop item {fid}")
                scope_items.append({
                    "source": "steam",
                    "mod_id": fid,
                    "title": title,
                    "summary": (det.get("description") or "")[:500],
                    "game": det.get("app_name", f"appid:{appid}"),
                    "appid": int(appid),
                    "tags": tags,
                    "url": (
                        f"https://steamcommunity.com/sharedfiles/"
                        f"filedetails/?id={fid}"
                    ),
                    "created_at": det.get("time_created", 0),
                    "popularity_metric": "lifetime_subscriptions",
                    "popularity_value": det.get(
                        "lifetime_subscriptions", 0
                    ),
                    "rank": rank_idx + 1,
                    "rank_scope": scope_key,
                })
            all_items.extend(scope_items)
            scopes[scope_key] = {
                "success": True,
                "item_count": len(scope_items),
                "captured_limit": 30,
            }
        except Exception as e:
            scopes[scope_key] = {
                "success": False,
                "error": str(e)[:200],
            }
    return all_items, scopes


def fetch_modrinth(config):
    """Modrinth: first 50 Minecraft mods created in the window, in the requested sort order."""
    index = config["modrinth_index"]
    scope = f"modrinth:minecraft:{index}"
    since = (datetime.now(timezone.utc) - timedelta(days=config["modrinth_days"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    facets = json.dumps([
        ["project_type:mod"],
        [f"date_created>={since}"],
    ])
    url = (
        f"https://api.modrinth.com/v2/search"
        f"?index={index}&limit=50"
        f"&facets={urllib.parse.quote(facets)}"
    )
    raw = http_get(url, headers={"User-Agent": "AgentOps-ModWatch/1.0"}, timeout=30)
    parsed = json.loads(raw)
    if "hits" not in parsed:
        raise ValueError(f"Modrinth unexpected response: {list(parsed.keys())}")
    items = []
    total = parsed.get("total_hits", 0)
    for i, hit in enumerate(parsed["hits"]):
        items.append({
            "source": "modrinth",
            "mod_id": hit.get("project_id", ""),
            "title": hit.get("title", ""),
            "summary": hit.get("description", ""),
            "game": "Minecraft",
            "appid": None,
            "tags": hit.get("categories", []),
            "url": f"https://modrinth.com/mod/{hit.get('slug', hit.get('project_id', ''))}",
            "created_at": hit.get("date_created", ""),
            "popularity_metric": "follows",
            "popularity_value": hit.get("follows", 0),
            "rank": i + 1,
            "rank_scope": scope,
        })
    return items, total, scope


# ── Age bucket ───────────────────────────────────────────────────────


def compute_age_bucket(created_at):
    now = time.time()
    if isinstance(created_at, str) and created_at:
        try:
            dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - dt).days
        except ValueError:
            age_days = -1
    elif isinstance(created_at, (int, float)) and created_at > 0:
        age_days = int((now - created_at) / 86400)
    else:
        age_days = -1

    if age_days < 0:
        return ">90d", age_days
    if age_days <= 7:
        return "<=7d", age_days
    if age_days <= 30:
        return "8-30d", age_days
    if age_days <= 90:
        return "31-90d", age_days
    return ">90d", age_days


# ── Snapshot & comparison ────────────────────────────────────────────


def find_baseline_snapshot(data_dir: Path, compare_days: int):
    """Find the most recent successful run snapshot from ~compare_days ago."""
    target_date = datetime.now() - timedelta(days=compare_days)
    target_str = target_date.strftime("%Y-%m-%d")
    state_root = data_dir.parent.parent
    best = None
    best_date = None

    for date_dir in sorted(state_root.iterdir(), reverse=True):
        if not date_dir.is_dir():
            continue
        dir_date = date_dir.name
        if dir_date > target_str:
            continue
        for run_dir in sorted(date_dir.iterdir(), reverse=True):
            if not run_dir.is_dir():
                continue
            for snap in run_dir.glob("mod-snapshot-*.json"):
                try:
                    with open(snap) as f:
                        data = json.load(f)
                    if best is None or dir_date > best_date:
                        best = data
                        best_date = dir_date
                except (json.JSONDecodeError, OSError):
                    continue
        if best is not None:
            break
    return best, best_date


def compare_with_baseline(current_items, current_scopes, baseline):
    """Add comparison signals to items based on baseline snapshot."""
    if baseline is None:
        for item in current_items:
            item["matched_signals"] = item.get("matched_signals", [])
        return

    baseline_scopes = {}
    for scope_info in baseline.get("scopes", []):
        baseline_scopes[scope_info["rank_scope"]] = scope_info

    baseline_items = {}
    for bi in baseline.get("items", []):
        key = f"{bi['source']}:{bi['mod_id']}"
        baseline_items[key] = bi

    for item in current_items:
        signals = item.get("matched_signals", [])
        scope = item["rank_scope"]
        item_key = f"{item['source']}:{item['mod_id']}"

        cur_scope = current_scopes.get(scope, {})
        base_scope = baseline_scopes.get(scope)

        can_compare = (
            base_scope is not None
            and base_scope.get("success")
            and cur_scope.get("success")
            and base_scope.get("query_signature") == cur_scope.get("query_signature")
        )

        if can_compare:
            if item_key not in baseline_items:
                signals.append("new_to_scope")
            else:
                old = baseline_items[item_key]
                old_val = old.get("popularity_value", 0)
                new_val = item.get("popularity_value", 0)
                abs_delta = new_val - old_val
                if abs_delta > 0:
                    signals.append("absolute_growth")
                    item["absolute_delta"] = abs_delta
                if old_val >= MIN_BASELINE_FOR_RELATIVE and old_val > 0:
                    rel = abs_delta / old_val
                    if rel > 0:
                        signals.append("relative_growth")
                        item["relative_growth"] = round(rel, 4)
                old_rank = old.get("rank")
                new_rank = item.get("rank")
                if old_rank and new_rank and old_rank - new_rank >= 5:
                    signals.append("rank_rise")
                    item["rank_delta"] = old_rank - new_rank

        item["matched_signals"] = signals


# ── Candidate funnel ─────────────────────────────────────────────────


def build_candidates(items, config, current_scopes, baseline):
    """Apply 4-signal recall, quota rotation, game caps, total cap."""
    compare_with_baseline(items, current_scopes, baseline)

    for item in items:
        bucket, age_days = compute_age_bucket(item["created_at"])
        item["age_bucket"] = bucket
        item["age_days"] = age_days

    if config["total_candidate_cap"] == 0:
        return list(items)

    by_source = {}
    for item in items:
        if item["source"] == "steam" and STEAM_EXCLUDE_TAGS & set(item.get("tags", [])):
            continue
        by_source.setdefault(item["source"], []).append(item)

    per_signal = config["per_source_per_signal_cap"]
    per_source = config["per_source_candidate_cap"]

    source_candidates = {}
    for source, src_items in by_source.items():
        buckets = {
            "recent_hot": [],
            "absolute_growth": [],
            "relative_growth": [],
            "scope_change": [],
        }
        recent = [
            it for it in src_items
            if it["age_bucket"] in ("<=7d", "8-30d", "31-90d")
        ]
        recent.sort(key=lambda x: x["popularity_value"], reverse=True)
        buckets["recent_hot"] = recent[:per_signal]

        with_abs = [
            it for it in src_items if "absolute_growth" in it.get("matched_signals", [])
        ]
        with_abs.sort(key=lambda x: x.get("absolute_delta", 0), reverse=True)
        buckets["absolute_growth"] = with_abs[:per_signal]

        with_rel = [
            it for it in src_items if "relative_growth" in it.get("matched_signals", [])
        ]
        with_rel.sort(key=lambda x: x.get("relative_growth", 0), reverse=True)
        buckets["relative_growth"] = with_rel[:per_signal]

        scope_changes = [
            it for it in src_items
            if {"new_to_scope", "rank_rise"} & set(it.get("matched_signals", []))
        ]
        buckets["scope_change"] = scope_changes[:per_signal]

        seen = set()
        merged = []
        signal_lists = [
            buckets["recent_hot"],
            buckets["absolute_growth"],
            buckets["relative_growth"],
            buckets["scope_change"],
        ]
        max_len = max((len(sl) for sl in signal_lists), default=0)
        for idx in range(max_len):
            for sl in signal_lists:
                if idx < len(sl):
                    key = f"{sl[idx]['source']}:{sl[idx]['mod_id']}"
                    if key not in seen:
                        seen.add(key)
                        merged.append(sl[idx])
                        if len(merged) >= per_source:
                            break
            if len(merged) >= per_source:
                break
        source_candidates[source] = merged

    per_game = config["per_game_cap"]
    mc_cap = config["minecraft_cap"]
    total_cap = config["total_candidate_cap"]

    game_counts = {}
    mc_count = 0
    final = []

    all_candidates = []
    for source in ["nexus", "steam", "modrinth"]:
        all_candidates.extend(source_candidates.get(source, []))

    for item in all_candidates:
        game = item.get("game", "unknown")
        is_mc = game.lower() == "minecraft"

        if is_mc:
            if mc_count >= mc_cap:
                continue
        else:
            gc = game_counts.get(game, 0)
            if gc >= per_game:
                continue

        final.append(item)
        if is_mc:
            mc_count += 1
        else:
            game_counts[game] = game_counts.get(game, 0) + 1

        if len(final) >= total_cap:
            break

    return final


def build_scope_rank_display(item):
    scope = item.get("rank_scope", "")
    rank = item.get("rank", "?")
    parts = scope.split(":")
    if parts[0] == "steam" and len(parts) >= 2:
        appid = parts[1]
        window = parts[2].removeprefix("trend").removesuffix("d") if len(parts) > 2 else "7"
        return f"Steam appid {appid} {window} 日趋势首页（最多采集 30 条）中第 {rank}"
    elif parts[0] == "nexus":
        return f"本次 Nexus 查询结果第 {rank}"
    elif parts[0] == "modrinth":
        return f"本次 Modrinth 查询结果第 {rank}"
    return f"第 {rank}"


# ── Main ─────────────────────────────────────────────────────────────


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="采集 MOD 信息，默认生成配额筛选候选；mod-all.json 保留全部已采集条目。",
        epilog="默认月度口径：Nexus 最近 30 天创建、按推荐数前 50；Steam 每个游戏本月最热门首页最多 30 条；"
               "Modrinth 最近 30 天创建、按下载量前 50。",
    )
    parser.add_argument("data_dir", metavar="DATA_DIR")
    parser.add_argument("--steam-days", type=int,
                        help="Steam 趋势天数（1–365），默认 30（本月最热门）")
    parser.add_argument("--steam-appids", nargs="+", type=int,
                        help="指定 Steam 游戏 appid，替代自动挑选游戏")
    parser.add_argument("--modrinth-index", choices=("relevance", "downloads", "follows", "newest", "updated"),
                        help="Modrinth 排序，默认 downloads")
    parser.add_argument("--candidate-limit", type=int,
                        help="候选总上限；正数仍用默认信号/游戏配额，0 返回全部已采集条目")
    parser.add_argument("--compare-days", type=int, help="历史快照比较间隔，默认来自配置；不是采集窗口")
    args = parser.parse_args(argv)
    if args.steam_days is not None and not 1 <= args.steam_days <= 365:
        parser.error("--steam-days 必须为 1–365")
    if args.candidate_limit is not None and args.candidate_limit < 0:
        parser.error("--candidate-limit 必须 >= 0")
    if args.compare_days is not None and args.compare_days < 1:
        parser.error("--compare-days 必须 >= 1")
    if args.steam_appids and any(appid < 1 for appid in args.steam_appids):
        parser.error("Steam appid 必须为正整数")
    return args


def main():
    args = parse_args()
    data_dir = validate_data_dir(args.data_dir)
    run_id = extract_run_id(data_dir)
    config = load_config()
    for key in ("steam_days", "steam_appids", "modrinth_index"):
        if getattr(args, key) is not None:
            config[key] = getattr(args, key)
    if args.candidate_limit is not None:
        config["total_candidate_cap"] = args.candidate_limit
    if args.compare_days is not None:
        config["snapshot_compare_days"] = args.compare_days

    meta = {
        "observed_at": datetime.now().strftime("%Y-%m-%d"),
        "run_id": run_id,
        "sources": {},
    }

    all_items = []
    all_scopes = {}

    # Nexus
    try:
        nexus_items, nexus_total, nexus_scope = fetch_nexus(config)
        all_items.extend(nexus_items)
        sig = f"createdAt>{config['nexus_days']}d:endorsements:DESC:limit50"
        all_scopes[nexus_scope] = {
            "rank_scope": nexus_scope,
            "success": True,
            "item_count": len(nexus_items),
            "captured_limit": 50,
            "query_signature": sig,
        }
        meta["sources"]["nexus"] = {
            "success": True,
            "item_count": len(nexus_items),
            "total_available": nexus_total,
        }
    except Exception as e:
        meta["sources"]["nexus"] = {
            "success": False,
            "error": str(e)[:300],
        }

    # Steam
    try:
        steam_items, steam_scopes = fetch_steam(config)
        all_items.extend(steam_items)
        for sk, sv in steam_scopes.items():
            sv["rank_scope"] = sk
            sv["query_signature"] = f"trend{config['steam_days']}d:readytouseitems:limit30"
            all_scopes[sk] = sv
        success_count = sum(
            1 for v in steam_scopes.values() if v.get("success")
        )
        meta["sources"]["steam"] = {
            "success": success_count > 0,
            "games_queried": len(steam_scopes),
            "games_succeeded": success_count,
            "item_count": len(steam_items),
        }
    except Exception as e:
        meta["sources"]["steam"] = {
            "success": False,
            "error": str(e)[:300],
        }

    # Modrinth
    try:
        mr_items, mr_total, mr_scope = fetch_modrinth(config)
        all_items.extend(mr_items)
        sig = f"project_type:mod:created>{config['modrinth_days']}d:index={config['modrinth_index']}:limit50"
        all_scopes[mr_scope] = {
            "rank_scope": mr_scope,
            "success": True,
            "item_count": len(mr_items),
            "captured_limit": 50,
            "query_signature": sig,
        }
        meta["sources"]["modrinth"] = {
            "success": True,
            "item_count": len(mr_items),
            "total_available": mr_total,
        }
    except Exception as e:
        meta["sources"]["modrinth"] = {
            "success": False,
            "error": str(e)[:300],
        }

    any_success = any(
        s.get("success") for s in meta["sources"].values()
    )
    if not any_success:
        meta_path = data_dir / "mod-meta.json"
        with open(meta_path, "w") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print("三源全败", file=sys.stderr)
        sys.exit(2)

    # Snapshot (immutable per run)
    snapshot = {
        "observed_at": meta["observed_at"],
        "run_id": run_id,
        "scopes": list(all_scopes.values()),
        "items": [
            {
                "source": it["source"],
                "game": it["game"],
                "appid": it.get("appid"),
                "rank_scope": it["rank_scope"],
                "mod_id": it["mod_id"],
                "rank": it["rank"],
                "popularity_value": it["popularity_value"],
                "popularity_metric": it["popularity_metric"],
            }
            for it in all_items
        ],
    }
    snap_path = data_dir / f"mod-snapshot-{run_id}.json"
    tmp_path = data_dir / f".mod-snapshot-{run_id}.tmp"
    with open(tmp_path, "w") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
    tmp_path.rename(snap_path)

    # Baseline comparison
    baseline, baseline_date = find_baseline_snapshot(
        data_dir, config["snapshot_compare_days"]
    )
    if baseline_date:
        meta["baseline_date"] = baseline_date

    days_since_start = 0
    state_root = data_dir.parent.parent
    if state_root.is_dir():
        date_dirs = sorted(
            d.name for d in state_root.iterdir()
            if d.is_dir() and any(
                (d / rd).glob("mod-snapshot-*.json")
                for rd in d.iterdir() if rd.is_dir()
            )
        )
        if date_dirs:
            try:
                first = datetime.strptime(date_dirs[0], "%Y-%m-%d")
                days_since_start = (datetime.now() - first).days
            except ValueError:
                pass
    meta["days_since_start"] = days_since_start
    meta["is_warmup"] = days_since_start < 7

    # Candidate funnel
    candidates = build_candidates(all_items, config, all_scopes, baseline)

    with open(data_dir / "mod-all.json", "w") as f:
        json.dump({"observed_at": meta["observed_at"], "scopes": list(all_scopes.values()),
                   "items": all_items}, f, ensure_ascii=False, indent=2)

    # Build report input with stable keys
    report_items = []
    for item in candidates:
        stable_key = f"m_{item['source']}_{item['mod_id']}"
        report_items.append({
            "key": stable_key,
            "source": item["source"],
            "mod_id": item["mod_id"],
            "game": item["game"],
            "appid": item.get("appid"),
            "title": item["title"],
            "summary": item.get("summary", "")[:500],
            "tags": item.get("tags", []),
            "url": item["url"],
            "created_at": item.get("created_at", ""),
            "popularity_metric": item["popularity_metric"],
            "popularity_value": item["popularity_value"],
            "age_bucket": item.get("age_bucket", ">90d"),
            "scope_rank_display": build_scope_rank_display(item),
            "matched_signals": item.get("matched_signals", []),
        })

    report_input = {
        "observed_at": meta["observed_at"],
        "is_warmup": meta["is_warmup"],
        "source_status": {
            k: {"success": v["success"]}
            for k, v in meta["sources"].items()
        },
        "candidate_count": len(report_items),
        "items": report_items,
    }

    ri_path = data_dir / "mod-report-input.json"
    with open(ri_path, "w") as f:
        json.dump(report_input, f, ensure_ascii=False, indent=2)

    meta_path = data_dir / "mod-meta.json"
    with open(meta_path, "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print(
        f"完成：{len(report_items)} 条候选（"
        f"Nexus {meta['sources'].get('nexus', {}).get('item_count', 0)}"
        f" / Steam {meta['sources'].get('steam', {}).get('item_count', 0)}"
        f" / Modrinth {meta['sources'].get('modrinth', {}).get('item_count', 0)}"
        f"）"
    )


if __name__ == "__main__":
    main()
