#!/usr/bin/env python3
"""Daily local audit. start -> human/model review -> finish. Only finish advances cursors."""

import argparse
import concurrent.futures
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import audit_outputs
import audit_material as material

SCAN = runpy.run_path(str(HERE / "distill-scan.py"))
CST = ZoneInfo("Asia/Shanghai")
SOURCES = {"codex": "codex_sessions_last_scanned", "claude": "claude_projects_last_scanned"}
DAY = 86400
MODEL = "gpt-6.3-astra"


def iso(t):
    return dt.datetime.fromtimestamp(t, CST).isoformat()


def atomic(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(value)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load(path):
    return json.loads(path.read_text())


@contextlib.contextmanager
def exclusive(state):
    with (state / "audit.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("已有审计命令在执行")
        yield


def pattern(source):
    return r"(`" + SOURCES[source] + r"`:\s*`)([^`]+)(`)"


def cursors(text):
    result = {}
    for source in SOURCES:
        rows = re.findall(pattern(source), text)
        if len(rows) != 1:
            raise ValueError("进度缺失或重复：" + source)
        value = dt.datetime.fromisoformat(rows[0][1])
        if value.tzinfo is None:
            raise ValueError("时间缺少时区")
        result[source] = value.timestamp()
    return result


def scan(source, old, end):
    start = max(old, end - 7 * DAY)
    if old > end:
        raise ValueError("进度晚于截止时间")
    errors = []

    def onerror(error):
        errors.append(str(error))

    # glob silently ignores unreadable directories. Check them independently.
    for glob in SCAN["SOURCE_GROUPS"][source]:
        base = Path(glob.split("**")[0])
        for directory, _, files in os.walk(base, onerror=onerror):
            if any(f.endswith(".jsonl.zst") for f in files):
                for name in files:
                    if name.endswith(".jsonl.zst") and (Path(directory) / name).stat().st_mtime > start:
                        errors.append("窗口内存在尚未核实的压缩会话 " + name)
    data = SCAN["semantic_scan"](start, end, sources=SCAN["SOURCE_GROUPS"][source])
    if data["truncated"]:
        errors.append("扫描截断")
    errors.extend(data["gaps"])
    errors.extend(data["file_errors"])
    pages, files, signals = material.prepare(data, source, start, end)
    return {
        "old": old,
        "start": start,
        "errors": errors,
        "files": files,
        "signals": signals,
        "scanned": data["files_scanned"],
        "pages": pages,
    }


def progress(info, reviewed, end):
    """Conservative boundary: stop before the first unresolved event, including timestamp ties."""
    if info["errors"]:
        return info["old"]
    pending = [p["span"][0] for p in info["pages"] if p["id"] not in reviewed]
    if not pending:
        return end
    stop = min(pending)
    return max(
        [info["old"]]
        + [p["span"][1] for p in info["pages"] if p["id"] in reviewed and p["span"][1] < stop]
    )


def usage(thread):
    """Only count the current main thread, never its separately metered ephemeral children."""
    if not thread or not re.fullmatch(r"[a-zA-Z0-9_-]+", thread):
        return None
    for root in ("sessions", "archived_sessions"):
        for path in (Path.home() / ".codex" / root).rglob("*" + thread + ".jsonl"):
            model = provider = last = None
            with path.open(errors="replace") as fp:
                for line in fp:
                    if not any(k in line for k in ('"session_meta"', '"turn_context"', '"token_count"')):
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    p = row.get("payload") or {}
                    if row.get("type") == "session_meta" and p.get("id") == thread:
                        provider = p.get("model_provider")
                    if row.get("type") == "turn_context":
                        model = p.get("model")
                    if p.get("type") == "token_count":
                        last = (p.get("info") or {}).get("total_token_usage") or last
            return {"provider": provider, "model": model, "tokens": last} if last else None
    return None


def credits(u, model):
    # Standard personal plan rate card; cache writes are not separately billed.
    if not u or model not in (MODEL, material.MODEL):
        return None
    a, b, c = (200, 10, 1000) if model == MODEL else (2.5, 0.25, 12.5)
    try:
        cold, cached, out = (
            u["input_tokens"] - u["cached_input_tokens"],
            u["cached_input_tokens"],
            u["output_tokens"],
        )
    except KeyError:
        return None
    if min(cold, cached, out) < 0:
        return None
    return (a * cold + b * cached + c * out) / 1e6


def cost(state, thread):
    now, before = usage(thread), state["initial_usage"]
    delta = None
    if (
        now
        and before
        and state["owner"] == thread
        and all(
            item.get("provider") == "openai" and item.get("model") == MODEL for item in (now, before)
        )
    ):
        delta = {k: v - before["tokens"].get(k, 0) for k, v in now["tokens"].items()}
    lead = credits(delta, MODEL)
    child = [credits(x, material.MODEL) for x in state["usage"]]

    def money(n):
        return "未知" if n is None else f"约 ¥{n * 0.2684:.2f}"

    known = sum(n for n in child if n is not None)
    incomplete = None in child
    return (
        "额度折价（仅 start 到 finish 前可见增量，个人标准档参考 ¥0.2684/积分） 主审 "
        + money(lead)
        + "，Luna 按请求模型参考 "
        + money(known)
        + ("，部分调用未知" if incomplete else "")
        + ("，合计 " + money(lead + known) if lead is not None and not incomplete else "")
        + "。服务端路由、实际新增现金和独立跨审费用未核实，实扣未知。"
    )


def checks(day, folder):
    results = []
    results.extend(audit_outputs.inspect_outputs(day, Path.home(), HERE / 'state/polymarket-watch-data'))
    weekly = dt.date.fromisoformat(day).weekday() == 0
    commands = [
        ("lint", ["/usr/bin/python3", "tools/doc-lint.py", "--save"] + (["--weekly"] if weekly else []))
    ]
    if weekly:
        commands += [
            (x.split("/")[0], ["/usr/bin/python3", "-B", "-m", "unittest", "discover", "-s", x])
            for x in ("automations/tests", "tools/tests")
        ]
        commands.append(("watch", ["/bin/bash", "automations/polymarket-watch/tests/run-tests.sh"]))
    for name, cmd in commands:
        try:
            r = subprocess.run(cmd, cwd=ROOT, timeout=600, check=False, capture_output=True, text=True)
            (folder / (name + ".log")).write_text(r.stdout + r.stderr)
            if r.returncode:
                results.append(f"{name} 失败 {r.returncode}")
            if name == "lint":
                for s in r.stdout.splitlines():
                    if (
                        re.search(r"（\+[1-9]", s)
                        or s.startswith(("  - ", "- references/", "- skills/"))
                        or "指向不存在路径" in s
                        and "：0 处" not in s
                    ):
                        results.append(s[:250])
                if weekly:
                    results.append("周一核查 lint.log 重复句")
        except (OSError, subprocess.TimeoutExpired) as err:
            results.append(name + " " + type(err).__name__)
    log = Path.home() / "Library/Logs/AgentOps/docs-backup.log"
    try:
        last = next(s for s in reversed(log.read_text(errors="replace").splitlines()) if "已推送" in s)
        if dt.datetime.now(CST) - dt.datetime.fromisoformat(last.split()[0]) > dt.timedelta(days=1):
            results.append("备份超过一天未推送")
    except (OSError, ValueError, TypeError, StopIteration):
        results.append("备份时间未知")
    return results


def topic(reports):
    done, pending = {}, set()
    for f in sorted(reports.glob("????-??-??-daily.md")):
        for key, status in re.findall(
            r"^专题｜([^｜\n]+)｜(完成|未完|受阻)", f.read_text(), re.MULTILINE
        ):
            pending.discard(key)
            if status in ("完成", "受阻"):
                done[key] = f.name[:10]
            elif status == "未完":
                pending.add(key)
    files = [ROOT / f for f in ["agent-memory.md", "upgrade-audit.md", "automations/audit-pipeline.md"]]
    files += [Path.home() / ".claude/CLAUDE.md", Path.home() / ".codex/AGENTS.md"]
    for pat in [
        "references/*.md",
        "skills/*/SKILL.md",
        "automations/*.md",
        "automations/*/SKILL.md",
        "automations/*/OPERATIONS.md",
        "tools/*/README.md",
        "tools/*.py",
        "bin/*",
        "automations/*.py",
    ]:
        files.extend(sorted(ROOT.glob(pat)))
    keys = {}
    for f in files:
        if f.is_file():
            keys.setdefault(f.resolve(), str(f.relative_to(ROOT)) if f.is_relative_to(ROOT) else str(f))
    return sorted(keys.values(), key=lambda k: (k not in pending, done.get(k, "")))


def deliver(folder, run, retry=False):
    # Old approvals must never cover receipts that arrived during an interrupted retry.
    (folder / "summary.json").unlink(missing_ok=True)
    (folder / "review.json").unlink(missing_ok=True)

    def one(source):
        info = run["sources"][source]
        path = folder / (source + "-results.json")
        records = load(path) if path.exists() else []
        seen = set().union(*(set(x["ok"]) for x in records))
        todo = [p for p in info["pages"] if p["id"] not in seen]
        for batch in material.pack(todo, run["end"], material.BATCH // 2 if retry else material.BATCH):
            row = {"ids": [p["id"] for p in batch], "ok": [], "findings": [], "usage": None}
            try:
                reply, row["usage"] = material.run_luna(batch)
                row["ok"] = sorted(material.validate(batch, reply))
                row["findings"] = reply["findings"]
                row["states"] = reply["pages"]
            except (
                RuntimeError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                subprocess.SubprocessError,
                OSError,
            ) as err:
                row["error"] = str(err)[:180] if isinstance(err, RuntimeError) else type(err).__name__
            records.append(row)
            save(path, records)
            if "error" in row:
                break
        return records

    jobs = list(run["sources"])
    parallel = len(jobs) > 1 and any(
        p["span"][0] < run["end"] - DAY for j in jobs for p in run["sources"][j]["pages"]
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2 if parallel else 1) as pool:
        groups = list(pool.map(one, jobs))
    run["usage"] = [x["usage"] for rows in groups for x in rows] + run.get("topic_usage", [])
    summary = {"day": run["day"], "checks": run["checks"], "topic": run["topics"][:3], "sources": {}}
    for source, rows in zip(jobs, groups):
        info = run["sources"][source]
        all_ids = {p["id"] for p in info["pages"]}
        ok = set().union(*(set(x["ok"]) for x in rows))
        missing = all_ids - ok
        summary["sources"][source] = {
            "window": [iso(info["start"]), iso(run["end"])],
            "pages": len(all_ids),
            "ok": len(ok),
            "missing": sorted(missing),
            "errors": info["errors"][:6],
            "delivery_errors": [x["error"] for x in rows if "error" in x][-2:],
            "findings": sum(len(x["findings"]) for x in rows),
            "signals": len(info["signals"]),
        }
        if info["old"] < info["start"]:
            summary["sources"][source]["expired"] = [iso(info["old"]), iso(info["start"])]
        save(
            folder / (source + "-review.json"),
            {
                "files": info["files"],
                "signals": info["signals"],
                "index": [
                    [p["id"], p["task"], p["body"].split("]", 1)[0][:60], p["part"]]
                    for p in info["pages"]
                ],
                "findings": [f for row in rows for f in row["findings"]],
            },
        )
    save(folder / "run.json", run)
    save(folder / "summary.json", summary)
    print(material.encode(summary)[:2200], flush=True)


def start(folder, reports, watermark, owner, end):
    """Persist only this run's material in the git-ignored private working directory."""
    day = iso(end)[:10]
    report = reports / (day + "-daily.md")
    if folder.exists():
        raise SystemExit("有未收尾审计。核对 status，确认原会话停止后再接手。")
    if report.exists():
        raise SystemExit("本日已有日报，不重复执行")
    raw = watermark.read_text()
    previous = cursors(raw)
    run = {
        "owner": owner,
        "day": day,
        "end": end,
        "original": raw,
        "initial_usage": usage(owner),
        "topics": topic(reports),
        "sources": {},
        "usage": [],
        "checks": [],
    }
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".audit-") as tmp:
        work = Path(tmp)
        for source in SOURCES:
            try:
                info = scan(source, previous[source], end)
            except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
                info = {
                    "old": previous[source],
                    "start": previous[source],
                    "errors": [type(err).__name__ + " " + str(err)[:120]],
                    "files": {},
                    "signals": [],
                    "pages": [],
                }
            run["sources"][source] = info
            print(source, "pages", len(info["pages"]), "errors", len(info["errors"]), flush=True)
        run["checks"] = checks(day, work)
        save(work / "run.json", run)
        # Rename staging directory; TemporaryDirectory cleans only its original name.
        work.rename(folder)
    deliver(folder, run)


def review_topic(folder, run, key):
    if key not in run["topics"]:
        raise ValueError("专题超出本轮清单")
    path = ROOT / key
    text = path.read_text()
    chunks = list(material.split_text(text, material.PAGE - 220))
    if "".join(chunks) != text:
        raise ValueError("专题分片不完整")
    pages = []
    offset = 0
    for i, s in enumerate(chunks):
        pages.append(
            {"id": f"doc-{i + 1}", "task": key, "offset": offset, "span": [run["end"]] * 2, "body": s}
        )
        offset += len(s)
    records = []
    for batch in material.pack(pages, run["end"]):
        result, u = material.run_luna(batch)
        run.setdefault("topic_usage", []).append(u)
        run["usage"].append(u)
        save(folder / "run.json", run)
        ok = material.validate(batch, result)
        records.append(result)
        save(folder / "topic.json", {"path": key, "records": records})
        if len(ok) != len(batch):
            raise ValueError("专题缺证据，主审补读或记未完")
    print("专题回执", folder / "topic.json")


def ready_pages(folder, source):
    path = folder / (source + "-results.json")
    return {p for row in load(path) for p in row["ok"]} if path.exists() else set()


def finish(folder, reports, watermark, run, approval, body, owner):
    """The reviewer's decisions may restrict machine coverage, never expand it."""
    if not (folder / "summary.json").is_file():
        raise ValueError("投递未完成，请先 resume")
    if not body.strip():
        raise ValueError("空日报")
    if watermark.read_text() != run["original"]:
        raise ValueError("水位已变化，停止收尾")
    if approval["topic"] not in run["topics"] or approval["status"] not in ("完成", "未完", "受阻"):
        raise ValueError("请指定实际审阅专题和状态")
    lines = []
    updated = run["original"]
    for source in SOURCES:
        info = run["sources"][source]
        ready = ready_pages(folder, source)
        all_ids = {p["id"] for p in info["pages"]}
        decision = approval[source]
        reviewed = (
            ready if decision == "reviewed" else set(decision) if isinstance(decision, list) else None
        )
        if reviewed is None or not reviewed <= ready <= all_ids:
            raise ValueError("无效复核范围 " + source)
        end = progress(info, reviewed, run["end"])
        if end < info["old"] or end > run["end"]:
            raise ValueError("异常截止时间")
        if end > info["old"]:
            updated = re.sub(pattern(source), lambda m, cutoff=end: m[1] + iso(cutoff) + m[3], updated)
        lines.append(
            f"{source} ({iso(info['start'])}, {iso(run['end'])}] 已核对 Luna 初读回执 {len(reviewed)}/{len(all_ids)} 页。"
        )
        if info["start"] > info["old"]:
            lines.append(f"超期未审 ({iso(info['old'])}, {iso(info['start'])}]")
        if end < run["end"]:
            lines.append(
                f"未连续完成 ({iso(end)}, {iso(run['end'])}]，扫描问题 {len(info['errors'])} 项。"
            )
    if run["checks"]:
        lines.append("体检提示 " + str(len(run["checks"])) + " 项，结论见本轮复核说明。")
    blocked = approval.get("blocked", [])
    if not isinstance(blocked, list) or any(
        x not in run["topics"] or x == approval["topic"] for x in blocked
    ):
        raise ValueError("受阻专题与清单不符")
    lines.extend("专题｜" + key + "｜受阻" for key in blocked)
    lines += ["专题｜" + approval["topic"] + "｜" + approval["status"], cost(run, owner)]
    report = reports / (run["day"] + "-daily.md")
    draft = body.strip() + "\n\n" + "\n".join(lines) + "\n"
    if report.exists():
        raise FileExistsError("日报已存在，拒绝覆盖")
    # Journal recovery for interruption between the two durable writes.
    save(folder / "commit.json", {"draft": draft, "updated": updated})
    publish(folder, report, watermark, run)


def publish(folder, report, watermark, run):
    journal = load(folder / "commit.json")
    if not report.exists():
        if watermark.read_text() != run["original"]:
            raise ValueError("水位已变化")
        tmp = folder / "daily.md"
        atomic(tmp, journal["draft"])
        os.link(tmp, report)  # atomic no-replace, both directories in same repo
    if report.read_text() != journal["draft"]:
        raise ValueError("日报与本轮不符，停止推进")
    if watermark.read_text() == run["original"]:
        atomic(watermark, journal["updated"])
    elif watermark.read_text() != journal["updated"]:
        raise ValueError("水位冲突，不覆盖")
    print(report, journal["draft"].splitlines()[-1])
    shutil.rmtree(folder)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "start", "status", "resume", "finish", "topic"])
    parser.add_argument("--path", help="topic 指定本轮清单里的主文件")
    parser.add_argument("--takeover", metavar="PREVIOUS_OWNER", help="仅在已核实原会话退出时传入")
    args = parser.parse_args()
    state = HERE / "state"
    folder = state / "audit-active"
    reports = ROOT / "audit-reports"
    watermark = state / "audit-watermarks.md"
    if args.action == "status" and not (folder / "run.json").exists():
        print("没有进行中的审计" if watermark.exists() else "尚未初始化，请先运行 init")
        return
    if args.action == "init":
        state.mkdir(mode=0o700, exist_ok=True)
        reports.mkdir(mode=0o700, exist_ok=True)
        with exclusive(state):
            if watermark.exists() or folder.exists():
                raise SystemExit("已有进度，保留现状")
            now = iso(int(dt.datetime.now(CST).timestamp()))
            atomic(watermark, "".join(f"- `{key}`: `{now}`\n" for key in SOURCES.values()))
        print("已初始化，日审从当前时间开始")
        return
    if not watermark.is_file():
        raise SystemExit("尚未初始化，请先运行 init")
    owner = os.environ.get("CODEX_THREAD_ID", "")
    if not owner:
        raise SystemExit("需要 Codex 会话标识")
    with exclusive(state):
        if args.action == "start":
            start(folder, reports, watermark, owner, int(dt.datetime.now(CST).timestamp()))
            return
        if not (folder / "run.json").exists():
            raise SystemExit("没有进行中的审计")
        run = load(folder / "run.json")
        if args.action == "status":
            print(run["owner"], run["day"], folder)
            if (folder / "summary.json").exists():
                print((folder / "summary.json").read_text()[:2200])
            return
        if owner != run["owner"]:
            if args.takeover != run["owner"]:
                raise SystemExit("其他会话尚未收尾，先检查 status")
            run.update(owner=owner, initial_usage=None)
            save(folder / "run.json", run)
        if (folder / "commit.json").exists():
            publish(folder, reports / (run["day"] + "-daily.md"), watermark, run)
        elif args.action == "topic":
            review_topic(folder, run, args.path)
        elif args.action == "resume":
            deliver(folder, run, retry=True)
        else:
            if not (folder / "summary.json").exists():
                raise SystemExit("先 resume 完成摘要")
            finish(
                folder,
                reports,
                watermark,
                run,
                load(folder / "review.json"),
                (folder / "report.md").read_text(),
                owner,
            )


if __name__ == "__main__":
    main()
