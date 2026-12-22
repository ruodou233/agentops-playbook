#!/usr/bin/env python3
"""社区热度采集：抓取各社区热榜，存当日快照，并与上一份快照对比，标出新上榜和升温快的条目。

用法：buzz.py <DATA_DIR>
产出：buzz-all.json（全部条目，含对比字段）、buzz-candidates.json（升温/新上榜/跨社区/各源头部）、
      buzz-meta.json（各源成功与否、基线日期）
退出码：0=至少一源成功；2=全部失败
热度数字只供选题参考，不进日报正文。
"""
import argparse
import html
import http.client
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

DATA_ROOT = Path(os.environ.get(
    "BUZZ_DATA_ROOT",
    Path(__file__).resolve().parents[1] / "state/polymarket-watch-data",
))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
# Reddit 的 JSON 接口会拦截脚本请求，RSS 可用但不带分数，用榜内排名代替。
# 逐版请求很快触发 429，所以按主题合并成多版组合请求（r/A+B），组内排名即热度排序
# r/politics、r/news 的 RSS 对匿名请求基本总是 429，不放进来
REDDIT_GROUPS = {
    "politics": "worldnews+geopolitics+PoliticalDiscussion",
    "ai": "LocalLLaMA+ClaudeAI+singularity+MachineLearning+OpenAI",
    "tech": "technology+programming",
    "games": "gamedev+indiegaming+Games",
}
PER_SOURCE_TOP = 10
RANK_JUMP = 10  # 排名上升至少这么多位算升温


# 瞬时网络错误：TLS 握手中断、超时、连接重置、HTTPException（含 RemoteDisconnected）
TRANSIENT_ERRORS = (urllib.error.URLError, OSError, http.client.HTTPException)


def http_get(url, timeout=30, retry_429=False, attempts=3):
    """抓取文本；瞬时网络错误与 5xx 自动重试（共 attempts 次），429 仅在 retry_429 时等 60s 重试。

    2026-10-27 实测 hf:spaces 因 SSL UNEXPECTED_EOF 直接失败——这类抖动重试一次即可恢复。
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:  # 须先于 URLError 捕获（前者是后者子类）
            if e.code == 429 and retry_429 and attempt < attempts:
                time.sleep(60)
                continue
            if e.code < 500 or attempt == attempts:
                raise
        except TRANSIENT_ERRORS:
            if attempt == attempts:
                raise
        time.sleep(3 * attempt)
    raise RuntimeError(f"抓取失败: {url}")


def age_hours(ts):
    return round((time.time() - ts) / 3600, 1) if ts else None


def norm_url(url):
    if not url:
        return ""
    p = urllib.parse.urlsplit(url)
    host = p.netloc.lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}".lower()


def fetch_hn():
    raw = json.loads(http_get("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=50"))
    items = []
    for i, h in enumerate(raw.get("hits", [])):
        hrs = age_hours(h.get("created_at_i"))
        points = h.get("points") or 0
        items.append({
            "source": "hn", "key": f"hn:{h['objectID']}", "rank": i + 1,
            "title": h.get("title", ""),
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
            "discussion": f"https://news.ycombinator.com/item?id={h['objectID']}",
            "metrics": {"points": points, "comments": h.get("num_comments") or 0,
                        "age_h": hrs, "points_per_h": round(points / max(hrs or 1, 1), 1)},
        })
    return items


def fetch_reddit(group, subs):
    root = ET.fromstring(http_get(f"https://www.reddit.com/r/{subs}/top/.rss?t=day&limit=40",
                                  retry_429=True))
    ns = {"a": "http://www.w3.org/2005/Atom"}
    items = []
    for i, e in enumerate(root.findall("a:entry", ns)):
        link = e.find("a:link", ns).get("href")
        published = e.findtext("a:published", default="", namespaces=ns)
        ts = datetime.fromisoformat(published).timestamp() if published else None
        content = e.findtext("a:content", default="", namespaces=ns)
        # 链接帖的外链在正文里以 [link] 出现，用来跨社区对齐
        ext = re.search(r'<a href="([^"]+)">\[link\]</a>', content)
        ext_url = html.unescape(ext.group(1)) if ext else ""
        sub = e.find("a:category", ns)
        items.append({
            "source": f"reddit:{group}", "key": f"reddit:{e.findtext('a:id', namespaces=ns)}",
            "subreddit": sub.get("term") if sub is not None else None,
            "rank": i + 1, "title": e.findtext("a:title", default="", namespaces=ns),
            "url": ext_url if ext_url and "reddit.com" not in ext_url else link,
            "discussion": link,
            "metrics": {"age_h": age_hours(ts)},
        })
    return items


def fetch_github():
    page = http_get("https://github.com/trending?since=daily")
    items = []
    for i, art in enumerate(page.split('<article class="Box-row">')[1:]):
        repo = re.search(r'<h2[^>]*>\s*<a[^>]*href="/([^"/]+/[^"/]+)"', art)
        if not repo:
            continue
        desc = re.search(r'<p class="col-9[^"]*">\s*(.*?)\s*</p>', art, re.S)
        today = re.search(r"([\d,]+)\s+stars? today", art)
        total = re.search(r'href="/[^"]+/stargazers"[^>]*>.*?</svg>\s*([\d,]+)', art, re.S)
        lang = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        num = lambda m: int(m.group(1).replace(",", "")) if m else None
        items.append({
            "source": "github", "key": f"github:{repo.group(1).lower()}", "rank": i + 1,
            "title": repo.group(1) + (f" — {html.unescape(re.sub(r'<[^>]+>', '', desc.group(1)))}" if desc else ""),
            "url": f"https://github.com/{repo.group(1)}", "discussion": None,
            "metrics": {"stars_today": num(today), "stars": num(total),
                        "language": lang.group(1).strip() if lang else None},
        })
    return items


def fetch_hf(kind):
    raw = json.loads(http_get(f"https://huggingface.co/api/{kind}?sort=trendingScore&limit=30"))
    prefix = "" if kind == "models" else "spaces/"
    return [{
        "source": f"hf:{kind}", "key": f"hf:{kind}:{m['id']}", "rank": i + 1,
        "title": m["id"], "url": f"https://huggingface.co/{prefix}{m['id']}", "discussion": None,
        "metrics": {"trending": m.get("trendingScore"), "likes": m.get("likes"),
                    "downloads": m.get("downloads")},
    } for i, m in enumerate(raw)]


def fetch_v2ex():
    raw = json.loads(http_get("https://www.v2ex.com/api/topics/hot.json"))
    return [{
        "source": "v2ex", "key": f"v2ex:{t['id']}", "rank": i + 1, "title": t.get("title", ""),
        "url": t.get("url"), "discussion": t.get("url"),
        "metrics": {"replies": t.get("replies"), "node": (t.get("node") or {}).get("title"),
                    "age_h": age_hours(t.get("created"))},
    } for i, t in enumerate(raw)]


def collect():
    jobs = [("hn", fetch_hn), ("github", fetch_github),
            ("hf:models", lambda: fetch_hf("models")), ("hf:spaces", lambda: fetch_hf("spaces")),
            ("v2ex", fetch_v2ex)]
    if os.environ.get("REDDIT_RSS_APPROVED") == "1":
        jobs += [(f"reddit:{g}", lambda g=g, s=s: fetch_reddit(g, s)) for g, s in REDDIT_GROUPS.items()]
    items, sources = [], {}
    if os.environ.get("REDDIT_RSS_APPROVED") != "1":
        sources.update({f"reddit:{g}": {"success": False, "error": "未确认自动访问授权，按主题补查"} for g in REDDIT_GROUPS})
    for name, fn in jobs:
        try:
            got = fn()
            items.extend(got)
            sources[name] = {"success": True, "count": len(got)}
        except Exception as e:
            sources[name] = {"success": False, "error": f"{type(e).__name__}: {e}"[:300]}
        if name.startswith("reddit:"):
            time.sleep(10)  # Reddit RSS 对匿名请求限流很紧，间隔太短会 429
    return items, sources


def find_baseline(data_dir, sources):
    """缺失榜单回溯到该源上次有数据的完整采集。"""
    pending = {k for k, v in sources.items() if v.get("success") and v.get("count")}
    dates, baseline = {}, {}
    for day in sorted(DATA_ROOT.iterdir(), reverse=True):
        if not pending:
            break
        if not day.is_dir() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.name) or day.name >= data_dir.parent.name:
            continue
        for run in sorted(day.iterdir(), reverse=True):
            try:
                rows = json.loads((run/"buzz-all.json").read_text())
                meta = json.loads((run/"buzz-meta.json").read_text())["sources"]
                for src in sorted(pending):
                    group = [i for i in rows if i["source"] == src]
                    if group and meta[src]["success"] and len(group) == meta[src]["count"]:
                        baseline.update({i["key"]: i for i in group})
                        dates[src] = day.name
                        pending.remove(src)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return dates, baseline


def annotate(items, baseline):
    by_url = {}
    for it in items:
        by_url.setdefault(norm_url(it["url"]), set()).add(it["source"].split(":")[0])
    for it in items:
        old = baseline.get(it["key"])
        if old and old["source"] != it["source"]:
            old = None
        it["new"] = old is None and any(b["source"] == it["source"] for b in baseline.values())
        it["prev_rank"] = old["rank"] if old else None
        it["rank_up"] = old["rank"] - it["rank"] if old else None
        if old and "points" in it["metrics"]:
            it["points_delta"] = it["metrics"]["points"] - (old["metrics"].get("points") or 0)
        others = by_url.get(norm_url(it["url"]), set()) - {it["source"].split(":")[0]}
        it["also_on"] = sorted(others)
    return items


def pick_candidates(items):
    per_source = {}
    for it in items:
        per_source.setdefault(it["source"], []).append(it)
    picked = {}
    for group in per_source.values():
        for it in sorted(group, key=lambda x: x["rank"])[:PER_SOURCE_TOP]:
            picked[it["key"]] = it
    for it in items:
        if it["new"] and it["rank"] <= 15 or (it["rank_up"] or 0) >= RANK_JUMP or it["also_on"]:
            picked[it["key"]] = it
    return sorted(picked.values(), key=lambda x: (x["source"], x["rank"]))


def validate_data_dir(raw):
    p = Path(raw).resolve()
    root = DATA_ROOT.resolve()
    if not p.is_dir() or root not in p.parents:
        sys.exit(f"DATA_DIR 必须是 {root} 下已存在的目录: {p}")
    return p


def main():
    parser = argparse.ArgumentParser(description="社区热度采集：HN、Reddit、GitHub Trending、Hugging Face、V2EX。")
    parser.add_argument("data_dir", metavar="DATA_DIR")
    args = parser.parse_args()
    data_dir = validate_data_dir(args.data_dir)

    items, sources = collect()
    dates, baseline = find_baseline(data_dir, sources)
    baseline_date = max(dates.values(), default=None)
    items = annotate(items, baseline)
    candidates = pick_candidates(items)

    (data_dir / "buzz-all.json").write_text(json.dumps(items, ensure_ascii=False, indent=1))
    (data_dir / "buzz-candidates.json").write_text(json.dumps(candidates, ensure_ascii=False, indent=1))
    meta = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "baseline_date": baseline_date, "baseline_by_source": dates, "sources": sources,
            "item_count": len(items), "candidate_count": len(candidates)}
    (data_dir / "buzz-meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    ok = [k for k, v in sources.items() if v["success"]]
    failed = [k for k, v in sources.items() if not v["success"]]
    print(f"buzz 完成：{len(ok)} 源成功，{len(items)} 条，候选 {len(candidates)} 条，基线 {baseline_date or '无'}"
          + (f"；失败：{', '.join(failed)}" if failed else ""))
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
