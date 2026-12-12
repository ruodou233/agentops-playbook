#!/usr/bin/env python3
"""升级审计的机械检查：各平台常驻上下文体量、断路径引用（每天），跨文件重复句（每周）。

只出报告、不拦任何东西；判断留给审计模型。用法：
    python3 tools/doc-lint.py --save            # 每天：常驻体量（与上次记录对比）+ 断路径，并记下本次体量
    python3 tools/doc-lint.py --save --weekly   # 每周：再加跨文件重复句
"""
import argparse
import datetime as dt
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME = Path.home()
STATE = REPO / "automations/state/resident-load.jsonl"

# 与审计合同「文档与代码」的范围一致；历史归档、日报不查。
SCOPE_GLOBS = [
    "agent-memory.md", "upgrade-audit.md", "automations/*.md", "automations/*/*.md",
    "references/*.md", "skills/*/SKILL.md", "skills/*/references/*.md", "tools/**/README.md",
]
EXTRA_FILES = [HOME / ".claude/CLAUDE.md", HOME / ".codex/AGENTS.md"]
SKIP_PREFIXES = ()
# 这份本来就记录已删除的东西，不查断路径。
HISTORY_DOCS = ("references/audit-triage.md",)
# 这几个路径本来就不在本机，或要运行时才生成；每天报出来只会让审计重复写一遍「误报」。
NOT_LOCAL_PATHS = (
    "~/apps/peiliao",                 # 陪聊服务，在 Mac mini 上
    "~/.free-token-eggs-links.json",  # free-token-eggs 运行时写入
    "~/Documents/竞对监控",            # zhangfen-daily 的 watch.mjs 运行时创建
)

MIN_SENTENCE = 30
PATH_EXT = re.compile(r"\.(md|py|sh|json|jsonl|jq|mjs|plist|ya?ml|txt|tpl)$")


def scope_files():
    files = set()
    for g in SCOPE_GLOBS:
        files.update(p for p in REPO.glob(g) if p.is_file() and "archive" not in p.parts)
    seen = {f.resolve() for f in files}
    files.update(p for p in EXTRA_FILES if p.is_file() and p.resolve() not in seen)
    return sorted(p for p in files if not label(p).startswith(SKIP_PREFIXES))


def label(p):
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return "~/" + str(p.relative_to(HOME))


def norm(s):
    s = re.sub(r"^[\s>#*\-+|0-9.、）)]+", "", s)
    s = re.sub(r"[`*_]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def duplicates(files):
    seen = defaultdict(list)
    for p in files:
        in_code = False
        for no, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_code = not in_code
                continue
            if in_code or line.lstrip().startswith("|"):
                continue
            for part in re.split(r"(?<=[。！？；])", line):
                n = norm(part)
                if len(n) >= MIN_SENTENCE:
                    seen[n].append(f"{label(p)}:{no}")
    groups = [(s, locs) for s, locs in seen.items() if len(set(locs)) > 1]
    return sorted(groups, key=lambda g: -len(g[0]))


def path_candidates(text):
    for m in re.finditer(r"`([^`\n]+)`|\]\(([^)\s]+)\)", text):
        c = (m.group(1) or m.group(2)).strip()
        # /api/ 开头的是 HTTP 路由，不是文件
        if "://" in c or " " in c or any(ch in c for ch in "<>*{}$|=\"'") or c.startswith(("-", "/tmp/", "/api/")):
            continue
        c = c.split("#")[0]
        c = re.sub(r":\d+(-\d+)?$", "", c)
        # 只查明确像文件路径的：带目录且有扩展名，或以 ~ / ./ 开头的多段路径；裸文件名多是上下文相对的，不查。
        if "/" in c and (PATH_EXT.search(c) or (c.startswith(("~", "./", "/")) and c.count("/") > 1)):
            yield c


def broken_paths(files):
    out = []
    for p in files:
        if label(p) in HISTORY_DOCS:
            continue
        for no, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            for c in path_candidates(line):
                if not c or c in (".", "/") or c in NOT_LOCAL_PATHS:
                    continue
                if c.startswith("~"):
                    tries = [Path(c).expanduser()]
                elif c.startswith("/"):
                    tries = [Path(c)]
                else:
                    tries = [REPO / c, p.parent / c]
                    skill = next((REPO / "skills" / q for q in p.parts[1:] if (REPO / "skills" / q).is_dir()), None)
                    if skill:
                        tries.append(skill / c)
                if not any(t.exists() for t in tries):
                    out.append((f"{label(p)}:{no}", c))
    return out


def codex_disabled_skills():
    """~/.codex/config.toml 里按路径停用的 skill（如 ChatCut 那批），Codex 不加载，不计入常驻。"""
    cfg = HOME / ".codex/config.toml"
    if not cfg.is_file():
        return set()
    return {Path(m) for m in re.findall(r'^path\s*=\s*"([^"]+)"\s*\nenabled\s*=\s*false', cfg.read_text(), re.M)}


def skill_descriptions(root, disabled=frozenset()):
    sizes = {}
    if not root.is_dir():
        return sizes
    for d in root.iterdir():
        f = d / "SKILL.md"
        if d.name.startswith(".") or not f.is_file() or f in disabled:
            continue
        text = f.read_text(errors="ignore")
        fm = re.match(r"---\n(.*?)\n---", text, re.S)
        m = re.search(r"^description:(.*?)(?=^\S[\w-]*:|\Z)", fm.group(1) if fm else "", re.S | re.M)
        if m:
            sizes[d.name] = len(re.sub(r"\s+", " ", m.group(1).strip(" >|\n")))
    return sizes


def workbuddy_system_chars():
    slim = REPO / "skills/workbuddy-prompt-slim/scripts/slim.py"
    profile = REPO / "tools/workbuddy-slim-profile"
    if not slim.is_file():
        return None
    r = subprocess.run(["/usr/bin/python3", str(slim), "verify", "--profile", str(profile)],
                       capture_output=True, text=True)
    m = re.search(r"系统消息 \d+ 条，共 (\d+) 字符", r.stdout)
    return int(m.group(1)) if m else None


def resident_load():
    items, skills = {}, {}
    for name, p in [("agent-memory.md", REPO / "agent-memory.md"),
                    ("~/.claude/CLAUDE.md", HOME / ".claude/CLAUDE.md"),
                    ("~/.codex/AGENTS.md", HOME / ".codex/AGENTS.md")]:
        # ~/.codex/AGENTS.md 是指向 agent-memory.md 的软链，不重复计
        if p.is_file() and not (p.is_symlink() and p.resolve() == (REPO / "agent-memory.md").resolve()):
            items[name] = len(p.read_text(errors="ignore"))
    disabled = codex_disabled_skills()
    # Codex 主目录是 ~/.agents/skills（AgentOps skill 与 lark-cli 装的飞书 skill）；~/.codex/skills 是兼容旧位置
    for name, root in [("Claude skill 描述", HOME / ".claude/skills"), ("Codex skill 描述", HOME / ".codex/skills"),
                       ("Codex 系统 skill 描述", HOME / ".codex/skills/.system"),
                       ("Codex ~/.agents skill 描述", HOME / ".agents/skills")]:
        sizes = skill_descriptions(root, disabled)
        items[name] = sum(sizes.values())
        skills[name] = sizes
    wb = workbuddy_system_chars()
    if wb is not None:
        items["WorkBuddy 最近一次系统消息"] = wb
    return items, skills


def last_snapshot():
    if not STATE.is_file():
        return None
    lines = [l for l in STATE.read_text().splitlines() if l.strip()]
    return json.loads(lines[-1]) if lines else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--save", action="store_true", help="把本次常驻体量追加进 resident-load.jsonl")
    ap.add_argument("--weekly", action="store_true", help="加查跨文件重复句")
    args = ap.parse_args()
    files = scope_files()

    print(f"# 文档体检 {dt.date.today()}（{len(files)} 个文件）\n")
    items, skills = resident_load()
    prev = last_snapshot() or {}
    print("## 每次对话常驻体量（字符）\n")
    if prev:
        print(f"对比上次记录 {prev['date']}\n")
    for k, v in items.items():
        old = prev.get("items", {}).get(k)
        n = f"（{len(skills[k])} 个）" if k in skills else ""
        print(f"- {k}{n}: {v}" + ("" if old is None else f"（{v - old:+d}）"))
        before = prev.get("skills", {}).get(k)
        if k in skills and before is not None:
            for name in sorted(set(skills[k]) | set(before)):
                a, b = before.get(name), skills[k].get(name)
                if a != b:
                    print(f"  - {name}: {'新增' if a is None else a} -> {'已移除' if b is None else b}")

    broken = broken_paths(files)
    print(f"\n## 指向不存在路径的引用：{len(broken)} 处\n")
    for loc, c in broken:
        print(f"- {loc}  `{c}`")

    if args.weekly:
        dups = duplicates(files)
        print(f"\n## 重复句（≥{MIN_SENTENCE} 字，出现在 2 处以上）：{len(dups)} 组\n")
        for s, locs in dups[:60]:
            print(f"- {s[:80]}{'…' if len(s) > 80 else ''}\n  {'；'.join(sorted(set(locs)))}")

    if args.save:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        with STATE.open("a") as f:
            f.write(json.dumps({"date": str(dt.date.today()), "items": items, "skills": skills}, ensure_ascii=False) + "\n")
        print(f"\n已追加到 {label(STATE)}")


if __name__ == "__main__":
    main()
