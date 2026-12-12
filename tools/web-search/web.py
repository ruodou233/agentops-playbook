#!/usr/bin/env python3
"""联网搜索与正文抓取。

用法：
    web.py search "查询词" [--count 5]
    web.py fetch <url> [--max-chars 15000]

search 按可用 key 自动选服务商：Tavily（有免费额度）优先，其次 DeepSeek（5 元/1000 次）。
fetch 走 Jina Reader（免 key），把公开网页转成 Markdown；需要登录态的页面用 agent-chrome。

产出只保留标题、URL、摘要，控制进上下文的量。失败时退出码非 0 并打印一行原因。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KEY_DIR = Path.home() / ".config/api-keys"
TIMEOUT = 30
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def read_key(name):
    """从 ~/.config/api-keys/<name>.env 读第一个非注释的 KEY=VALUE。"""
    p = KEY_DIR / f"{name}.env"
    if not p.exists():
        return None
    for line in p.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        _, v = line.split("=", 1)
        v = v.strip().strip("'\"")
        if v:
            return v
    return None


def post(url, payload, key, auth_header="Authorization"):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", auth_header: f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def search_tavily(q, count, key):
    data = post(
        "https://api.tavily.com/search",
        {"query": q, "max_results": count, "search_depth": "basic"},
        key,
    )
    return [
        (r.get("title", ""), r.get("url", ""), r.get("content", ""))
        for r in data.get("results", [])
    ]


def search_deepseek(q, count, key):
    data = post(
        "https://api.deepseek.com/v1/tools/search",
        {"query": q, "count": count, "need_content": False},
        key,
    )
    return [
        (r.get("title", ""), r.get("url", ""), r.get("summary", ""))
        for r in data.get("results", [])
    ]


def cmd_search(args):
    q = args.query
    count = args.count
    tried = []
    for name, fn in (("tavily", search_tavily), ("deepseek", search_deepseek)):
        key = read_key(name)
        if not key:
            continue
        tried.append(name)
        try:
            hits = fn(q, count, key)
        except urllib.error.HTTPError as e:
            print(f"[{name}] HTTP {e.code}: {e.read()[:200].decode(errors='replace')}", file=sys.stderr)
            continue
        except Exception as e:
            print(f"[{name}] {type(e).__name__}: {e}", file=sys.stderr)
            continue
        if not hits:
            print(f"[{name}] 返回 0 条", file=sys.stderr)
            continue
        for i, (t, u, s) in enumerate(hits[:count], 1):
            s = " ".join((s or "").split())
            print(f"{i}. {t}")
            print(f"   {u}")
            if s:
                print(f"   {s[:220]}")
        return 0
    if not tried:
        print("没有可用的搜索 key：在 ~/.config/api-keys/ 放 tavily.env 或 deepseek.env", file=sys.stderr)
    else:
        print(f"全部服务商失败（已试 {', '.join(tried)}）", file=sys.stderr)
    return 1


def cmd_fetch(args):
    url = args.url
    if not url.startswith(("http://", "https://")):
        print("只接受 http(s) URL", file=sys.stderr)
        return 2
    target = "https://r.jina.ai/" + url
    req = urllib.request.Request(target, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        print(f"抓取失败 HTTP {e.code}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"抓取失败 {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if len(text) > args.max_chars:
        text = text[: args.max_chars] + f"\n\n[已截断，原文 {len(text)} 字符]"
    print(text)
    return 0


def main():
    ap = argparse.ArgumentParser(prog="web")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="搜索网页")
    s.add_argument("query")
    s.add_argument("--count", type=int, default=5)
    s.set_defaults(fn=cmd_search)

    f = sub.add_parser("fetch", help="抓公开网页正文")
    f.add_argument("url")
    f.add_argument("--max-chars", type=int, default=15000, dest="max_chars")
    f.set_defaults(fn=cmd_fetch)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
