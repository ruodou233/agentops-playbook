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
# 本机忽略清单每行一条原始路径，保留 ~，无需引号。
IGNORE_FILE = HOME / ".config/agentops/doc-lint-ignore"
NOT_LOCAL_PATHS = set(IGNORE_FILE.read_text().splitlines()) if IGNORE_FILE.is_file() else set()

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
    """~/.codex/config.toml 里按路径停用的 skill，Codex 不加载，不计入常驻。"""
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


WB_ITEM = "WorkBuddy 最近一次系统消息"


def mode_warnings(report):
    """按已核对版本比较静态入口。运行时来源未知，缺口提醒复核，不改变 verify 退出码。"""
    if report["version"] != "5.13.2":
        return "新版本模式待核"
    modes = report["modes"]
    warnings = []
    for mode in ("ask", "plan", "craft", "expert"):
        entries = modes[mode]
        common = {"files", "mode"} | ({"read_only"} if mode == "ask" else {"skills", "install"})
        for source, prefix, separator in (("应用包", "bundle/resources/plugins/workbuddy-builtin/", "/"),
                                           ("缓存", "cache/", "-")):
            for kind in ("work", "code", "design"):
                key = f"{prefix}welcomemode{separator}{kind}/prompt.tpl"
                expected = common | {"design_tools" if kind == "design" else "tools"}
                if not expected.issubset(entries.get(key, {}).get("present", [])):
                    warnings.append(source + "入口待核")
                    break
        if mode != "plan":
            key = f"bundle/resources/templates/workbuddy-{mode}-coding-prompt.tpl"
            if not {"ClawMemory_2", "ClawMemory_3"}.issubset(entries.get(key, {}).get("present", [])):
                warnings.append("编码记忆占位待核")
    plan = report.get("plan_guard") or {}
    guard = modes["plan"].get("prompt:system-reminder-planmode", {})
    if (not plan.get("checked") or plan.get("with_guard") != plan["checked"]
            or "plan_guard" not in guard.get("present", []) + guard.get("conditional", [])):
        warnings.append(f"计划权限提示待核（{plan.get('with_guard', 0)}/{plan.get('checked', 0)}）")
    return "、".join(dict.fromkeys(warnings))


def workbuddy_health():
    """一次 verify 同时取校验结果和样本。失败也可能带有完整的检查报告。"""
    slim = REPO / "skills/workbuddy-prompt-slim/scripts/slim.py"
    profile = REPO / "tools/workbuddy-slim-profile"
    if not slim.is_file() or not profile.is_dir():
        return {"notice": "检查脚本或配置目录缺失，运行效果未知"}
    try:
        r = subprocess.run(["/usr/bin/python3", str(slim), "verify", "--profile", str(profile), "--json"],
                           capture_output=True, text=True, timeout=360)
    except subprocess.TimeoutExpired:
        return {"notice": "检查超时，运行效果未知"}
    except (OSError, UnicodeError) as e:
        return {"notice": f"检查异常（{type(e).__name__}），运行效果未知"}
    if r.returncode not in (0, 1):
        return {"notice": f"检查异常退出 {r.returncode}，运行效果未知"}
    try:
        d = json.loads(r.stdout)
        if d["schema"] != 1 or bool(d["failures"]) != bool(r.returncode):
            raise ValueError()
        comp, req, cfg, sample = d["compile"], d["required"], d["config"], d["sample"]
        total, failed, broken = comp["total"], comp["failed"], comp["broken_includes"]
        pending, missing, unreviewed = cfg["pending"], len(cfg["missing"]), len(cfg["unreviewed"])
        lost = req["missing"]
        if not all(type(n) is int and n >= 0 for n in (total, failed, broken, pending, req["total"])):
            raise ValueError()
        if comp["engine"] == "nunjucks" and total:
            check = f"编译失败 {failed}/{total}" if failed else f"编译通过 {total} 段"
        else:
            check = f"未完成编译（标签检查 {total} 段，失败 {failed}）"
        if broken:
            check += f"，引用缺失 {broken}"
        required = f"必需项缺 {len(lost)}/{req['total']}"
        if lost:
            required += "（" + "、".join(lost[:3])[:60] + "）"
        mode_note = mode_warnings(d)
        state = {"version": d["version"], "exit": r.returncode, "modified_at": d["modified_at"]}
        reasons = []
        if sample is None:
            reasons.append("无样本")
        else:
            state.update(sample_at=sample["started_at"], complete_at=sample["latest_complete_at"])
            if sample["stale"] is True:
                reasons.append("早于修改")
            elif sample["stale"] is not False or not sample["started_at"] or not d["modified_at"]:
                reasons.append("时间未知")
            if sample["truncated"] is not False:
                reasons.append("截断")
            chars = sample["system_chars"]
            if type(chars) is not int or chars <= 0:
                reasons.append("无有效系统消息")
        if reasons:
            runtime = "运行效果未知（" + "、".join(reasons) + "）"
        elif sample["marker_hits"]:
            runtime = "新样本命中原版特征"
        else:
            runtime = "有完整新样本"
        if (r.returncode or failed or broken or not total or comp["engine"] != "nunjucks"
                or lost or not req["total"] or pending or missing or unreviewed or mode_note or reasons or sample["marker_hits"]):
            state["notice"] = (f"{d['version'] or '版本未知'} 校验退出 {r.returncode}，{check}，{required}，"
                               f"{pending} 个待写对象，{missing} 个目标缺失，{unreviewed} 项未审，{runtime}")
            if mode_note:
                state["notice"] += "，" + mode_note
        if "notice" not in state:
            state["baseline"] = {"chars": chars, "at": sample["started_at"]}
        return state
    except (ValueError, TypeError, KeyError, AttributeError):
        return {"notice": f"无有效结构化结果（退出 {r.returncode}），运行效果未知"}


def report_workbuddy(wb, prev):
    # 旧版快照只留了数字，无法分辨旧样本与新样本，从第一条有时间的证据建立基线。
    last = prev.get("workbuddy", {})
    if "baseline" not in wb and "baseline" in last:
        wb["baseline"] = last["baseline"]
    notice = wb.get("notice")
    if notice:
        # 审计入口只转交缩进的子项。同一异常在完整日志留痕，有新证据时再转交。
        changed = any(wb.get(k) != last.get(k) for k in ("notice", "sample_at", "complete_at", "modified_at"))
        prefix = "  - " if changed else "- "
        when = f"；最近生成 {wb['sample_at']}" if wb.get("sample_at") else ""
        print(f"{prefix}WorkBuddy {notice}{when}")
    elif last.get("notice"):
        print("  - WorkBuddy 校验已恢复，已有完整新样本")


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
    wb = workbuddy_health()
    if "baseline" in wb:
        items[WB_ITEM] = wb["baseline"]["chars"]
    return items, skills, wb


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
    items, skills, wb = resident_load()
    prev = last_snapshot() or {}
    print("## 每次对话常驻体量（字符）\n")
    if prev:
        print(f"对比上次记录 {prev['date']}\n")
    for k, v in items.items():
        old = prev.get("items", {}).get(k)
        if k == WB_ITEM:
            old = prev.get("workbuddy", {}).get("baseline", {}).get("chars")
        n = f"（{len(skills[k])} 个）" if k in skills else ""
        print(f"- {k}{n}: {v}" + ("" if old is None else f"（{v - old:+d}）"))
        before = prev.get("skills", {}).get(k)
        if k in skills and before is not None:
            for name in sorted(set(skills[k]) | set(before)):
                a, b = before.get(name), skills[k].get(name)
                if a != b:
                    print(f"  - {name}: {'新增' if a is None else a} -> {'已移除' if b is None else b}")

    report_workbuddy(wb, prev)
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
            f.write(json.dumps({"date": str(dt.date.today()), "items": items, "skills": skills, "workbuddy": wb}, ensure_ascii=False) + "\n")
        print(f"\n已追加到 {label(STATE)}")


if __name__ == "__main__":
    main()
