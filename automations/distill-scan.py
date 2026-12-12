#!/usr/bin/env python3
"""按任务提取可读对话与工具索引；默认 semantic。

用法：distill-scan.py 起始时间 --until 结束时间 --source codex --output-dir 目录
语义模式流式解析日志，时间窗为 (since, until]，按完整轮次分卷。
字符目标仅控制阅读体量，不估算精确 token。输出不是审阅完成记录或水位。
"""
import argparse, os, sys, re, json, glob, time, datetime
from pathlib import Path

SOURCE_GROUPS = {
    "codex": [
        os.path.expanduser("~/.codex/sessions/**/*.jsonl"),
        os.path.expanduser("~/.codex/archived_sessions/**/*.jsonl"),
    ],
    "claude": [os.path.expanduser("~/.claude/projects/**/*.jsonl")],
}
SOURCES = SOURCE_GROUPS["codex"] + SOURCE_GROUPS["claude"]
# 平台注入的样板，不是用户真实输入
NOISE = ("<recommended_plugins>", "<system-reminder>", "<command-name>",
         "<local-command-stdout>", "Caveat: The messages below")


def parse_ts(s):
    """ISO 8601 → epoch。取不到返回 None。"""
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def parse_boundary(value):
    """YYYY-MM-DD 或 ISO 8601 → epoch；边界参数无效时直接报错。"""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return datetime.datetime.strptime(value, "%Y-%m-%d").timestamp()
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(f"无效时间边界: {value}") from exc


def add_file_error(file_errors, path, kind, error, line=None, operation=None):
    """把读取/解析异常按文件聚合，供 JSON 调用方披露局部缺口。"""
    entry = file_errors.setdefault(path, {
        "file": path, "read_errors": [], "parse_errors": [],
    })
    detail = {"error": f"{type(error).__name__}: {error}"}
    if line is not None:
        detail["line"] = line
    if operation is not None:
        detail["operation"] = operation
    entry[kind].append(detail)


def compact_index(value, limit=1200):
    """索引只展示参数/结果的一小段；大正文始终通过 source 回读。"""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return {"preview": text[:limit], "characters": len(text), "omitted": len(text) > limit}


def semantic_events(record):
    """只由结构确定角色；不按正文前缀猜测注入或引用。"""
    outer = record.get("type")
    msg = record.get("payload", record.get("message", record))
    if not isinstance(msg, dict):
        return []
    kind, role = msg.get("type"), msg.get("role")
    # Claude queue-operation 是入队/出队记录；真实消息由 user/assistant 事件承载。
    # api-request-blob 是整次 API 请求的重放：没有时间戳，内容与正常消息重复，每天造成上万条假缺口。
    if outer in ("session_meta", "turn_context", "event_msg", "world_state",
                 "token_usage_record", "inter_agent_communication_metadata", "queue-operation",
                 "api-request-blob"):
        return []
    if record.get("isMeta") is True or role in ("system", "developer") or outer == "system":
        return []
    if kind == "reasoning" or msg.get("channel") == "analysis":
        return []
    if kind in ("function_call", "custom_tool_call", "function_call_output",
                "custom_tool_call_output", "web_search_call", "computer_call"):
        return [{"kind": "tool", "name": msg.get("name", kind),
                 "call_id": msg.get("call_id", msg.get("id")),
                 "status": msg.get("status", "未确定"),
                 "action": "result" if kind.endswith("output") else "call",
                 **compact_index(msg.get("arguments", msg.get("input", msg.get("output", ""))))}]
    if outer == "attachment":
        return [{"kind": "attachment", **compact_index(record.get("attachment", {}), 500)}]
    if kind == "agent_message":
        role = "agent"
    content = msg.get("content")
    if content is None:
        return []
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    if not isinstance(blocks, list):
        return [{"kind": "unknown", "role": "未确定", **compact_index(content)}]
    events, texts, attachments = [], [], []
    for i, block in enumerate(blocks):
        if not isinstance(block, dict):
            events.append({"kind": "unknown", "role": "未确定", "block": i,
                           **compact_index(block)})
            continue
        typ = block.get("type")
        if typ in ("text", "input_text", "output_text"):
            texts.append(block.get("text", ""))
        elif typ in ("thinking", "redacted_thinking", "encrypted_content"):
            continue
        elif typ in ("tool_use", "tool_result"):
            events.append({"kind": "tool", "block": i, "name": block.get("name", typ),
                           "call_id": block.get("tool_use_id", block.get("id")),
                           "action": "result" if typ == "tool_result" else "call",
                           "status": ("error" if block.get("is_error") else "未确定"),
                           **compact_index(block.get("input", block.get("content", "")))})
        else:
            attachments.append({"block": i, "type": typ, **compact_index(block, 500)})
    if texts or attachments:
        event = {"kind": "message", "role": role if role in ("user", "assistant", "agent") else "未确定",
                 "channel": msg.get("channel", "未标注"), "text": "\n".join(texts),
                 "attachments": attachments}
        if role == "agent":
            event.update(author=msg.get("author"), recipient=msg.get("recipient"))
        events.insert(0, event)
    return events


def task_metadata(record, current):
    """仅使用实际 metadata；文件路径只是未知归属时的定位键。"""
    if record.get("type") == "session_meta":
        # 文件首条 metadata 属于本线程；子线程可在后文继承父 metadata，不能覆盖归属。
        if current["metadata"].get("record_type") == "session_meta":
            return
        meta = record.get("payload", {})
        # Codex session_id 可指向共享的父会话；id 才是当前线程身份。
        current["id"] = meta.get("id") or meta.get("session_id") or current["id"]
        current["metadata"] = {k: meta[k] for k in
                               ("id", "session_id", "source", "thread_source", "originator", "agent_path", "automation_id") if k in meta}
        current["metadata"]["record_type"] = "session_meta"
        source = meta.get("source")
        subagent = source.get("subagent", {}) if isinstance(source, dict) else {}
        spawn = subagent.get("thread_spawn", {}) if isinstance(subagent, dict) else {}
        current["parent_id"] = meta.get("parent_thread_id") or spawn.get("parent_thread_id")
        if current["parent_id"] or meta.get("thread_source") == "subagent" or (isinstance(source, dict) and "subagent" in source):
            current["ownership"] = "child"
        elif meta.get("automation_id") or meta.get("thread_source") == "automation" or source == "automation":
            current["ownership"] = "automation"
        elif source in ("cli", "vscode", "exec", "app") or meta.get("thread_source") in ("cli", "vscode", "app"):
            current["ownership"] = "main"
    if record.get("sessionId"):
        current["id"] = record["sessionId"]
        if record.get("agentId"):
            current["parent_id"] = record["sessionId"]
            current["id"] = record["sessionId"] + "/" + record["agentId"]
        if record.get("isSidechain") or record.get("agentId"):
            current["ownership"] = "child"
        elif record.get("isSidechain") is False:
            current["ownership"] = "main"
        current["metadata"].update({k: record[k] for k in ("isSidechain", "agentId", "entrypoint") if k in record})


def semantic_scan(since_ts, until_ts=None, sources=None, target_chars=120000, budget_sec=600):
    """逐行解析所有结构；正文按轮次保留，工具正文仅存小索引。"""
    import hashlib
    until_ts = time.time() if until_ts is None else until_ts
    t0, errors, gaps, tasks = time.monotonic(), {}, [], []
    seen_paths, seen_files, seen_events = set(), set(), set()
    files, truncated = 0, False
    for pattern in SOURCES if sources is None else sources:
        for path in sorted(glob.glob(pattern, recursive=True)):
            path = os.path.abspath(path)
            if path in seen_paths:
                continue
            seen_paths.add(path)
            task = {"id": path, "ownership": "unknown", "parent_id": None,
                    "metadata": {}, "files": [path], "turns": [], "original_goal": None}
            local_gaps, turns, turn, turn_id = [], [], [], None
            digest = hashlib.sha256()
            file_event_keys = set()
            first_goal = None
            files += 1
            try:
                with open(path, encoding="utf-8") as source:
                    for lineno, line in enumerate(source, 1):
                        if time.monotonic() - t0 > budget_sec:
                            truncated = True
                            local_gaps.append({"file": path, "line": lineno, "reason": "时间预算耗尽，从此行续读"})
                            break
                        digest.update(line.encode("utf-8"))
                        try:
                            record = json.loads(line)
                            if not isinstance(record, dict):
                                raise ValueError("top-level JSON value is not an object")
                        except (ValueError, TypeError) as exc:
                            add_file_error(errors, path, "parse_errors", exc, line=lineno)
                            continue
                        task_metadata(record, task)
                        msg = record.get("payload", record.get("message", {}))
                        msg = msg if isinstance(msg, dict) else {}
                        if record.get("type") == "turn_context" or (record.get("type") == "event_msg" and msg.get("type") == "task_started"):
                            next_id = msg.get("turn_id")
                            if next_id and turn_id and next_id != turn_id and turn:
                                turns.append(turn)
                                turn = []
                            turn_id = next_id or turn_id
                        events = semantic_events(record)
                        if not events:
                            continue
                        ts = parse_ts(record.get("timestamp"))
                        if ts is not None and ts > until_ts:
                            continue
                        # UUID/response item ID 是事件身份；Claude message.id 可跨内容块共用，不用它去重。
                        event_id = record.get("uuid") or (msg.get("id") if record.get("type") == "response_item" else None)
                        key = (task["id"], event_id, hashlib.sha256(json.dumps(events, sort_keys=True, ensure_ascii=False).encode()).hexdigest()) if event_id else None
                        if key and (key in seen_events or key in file_event_keys):
                            continue
                        if key:
                            file_event_keys.add(key)
                        for event in events:
                            event.update(source={"file": path, "line": lineno}, timestamp=record.get("timestamp"),
                                         epoch=ts, turn_id=turn_id, event_id=event_id)
                            if record.get("parentUuid"):
                                event["parent_event_id"] = record["parentUuid"]
                            # 下界前的记录仅作前文，不能变成本窗口水位缺口。
                            if event.get("role") == "未确定" and (ts is None or ts > since_ts):
                                local_gaps.append({**event["source"], "reason": "消息角色未确定"})
                            if ts is None:
                                local_gaps.append({**event["source"], "reason": "事件时间缺失或无效；需查证后才能推进水位"})
                            if event.get("role") == "user":
                                if first_goal is None:
                                    first_goal = event
                                if turn and (not turn_id or any(e.get("role") == "user" for e in turn)):
                                    turns.append(turn)
                                    turn = []
                            turn.append(event)
            except (OSError, UnicodeError) as exc:
                add_file_error(errors, path, "read_errors", exc, operation="read")
            if turn:
                turns.append(turn)
            # 只有完整文件的内容完全一致才确认为序列化副本，绝不用文件名/大小。
            fingerprint = digest.hexdigest()
            if not truncated and path not in errors and fingerprint in seen_files:
                continue
            if not truncated and path not in errors:
                seen_files.add(fingerprint)
            seen_events.update(file_event_keys)
            gaps.extend(local_gaps)
            selected = [t for t in turns if any(e["epoch"] is not None and since_ts < e["epoch"] <= until_ts for e in t)]
            if selected:
                task["turns"] = selected
                task["original_goal"] = first_goal
                task["prior_context"] = {"file": path, "start_line": 1,
                                         "end_line": selected[0][0]["source"]["line"] - 1,
                                         "note": "目标是首条结构化用户消息，非语义摘要；前文裁决与未决问题须沿原日志回读"}
                if task["ownership"] == "unknown":
                    gaps.append({"file": path, "reason": "任务归属未确定，不能假定为人工主对话"})
                tasks.append(task)
            if truncated:
                break
        if truncated:
            break
    # 同一任务的不同日志片段归入同一组；原文件位置仍保留。
    grouped = {}
    for task in tasks:
        key = (task["id"], task["ownership"])
        if key not in grouped:
            grouped[key] = task
        else:
            grouped[key]["turns"].extend(task["turns"])
            grouped[key]["files"].extend(task["files"])
    volumes = []
    for task in grouped.values():
        task["turns"].sort(key=lambda t: (next((e["epoch"] for e in t if e["epoch"] is not None), float("inf")), t[0]["source"]["file"], t[0]["source"]["line"]))
        chunks, chunk, count = [], [], 0
        for turn in task.pop("turns"):
            size = len(json.dumps(turn, ensure_ascii=False))
            if chunk and count + size > target_chars:
                chunks.append(chunk)
                chunk, count = [], 0
            chunk.append(turn)
            count += size
        if chunk:
            chunks.append(chunk)
        for part, turns in enumerate(chunks, 1):
            volumes.append({"volume": len(volumes) + 1, "task": task, "part": part,
                            "parts": len(chunks), "turns": turns,
                            "readable_characters": sum(len(e.get("text", "")) for t in turns for e in t),
                            "previous_context": (chunks[part-2][-1] if part > 1 else []),
                            "note": "完整轮次可超过字符目标。附件与工具大正文按 source 定位展开；本卷不代表已审阅。"})
    return {"mode": "semantic", "since": since_ts, "until": until_ts,
            "files_scanned": files, "source_patterns": SOURCES if sources is None else sources,
            "target_characters": target_chars, "truncated": truncated,
            "file_errors": sorted(errors.values(), key=lambda x: x["file"]), "gaps": gaps,
            "volumes": volumes}


def semantic_markdown(volume):
    task = volume["task"]
    lines = [f"# 任务 {task['id']} · {volume['part']}/{volume['parts']}",
             f"归属：{task['ownership']}；parent：{task['parent_id']}", volume["note"],
             "\n原始目标/前文定位：", json.dumps(task["prior_context"], ensure_ascii=False)]
    goal = task.get("original_goal")
    if goal:
        lines += ["\n首条用户原文（保留引用身份，不自动视作新授权）：", goal.get("text", ""),
                  json.dumps(goal["source"], ensure_ascii=False)]
    if volume["previous_context"]:
        lines.append("\n## 上卷邻接上下文（重复供续读）")
        lines.append(json.dumps(volume["previous_context"], ensure_ascii=False, indent=2))
    for n, turn in enumerate(volume["turns"], 1):
        lines.append(f"\n## 轮次 {n}")
        for event in turn:
            source = event["source"]
            lines.append(f"\n### {event.get('role', event['kind'])} · {event.get('timestamp')} · {source['file']}:{source['line']}")
            lines.append(event.get("text", json.dumps(event, ensure_ascii=False)))
            if event.get("attachments"):
                lines.append("附件引用：" + json.dumps(event["attachments"], ensure_ascii=False))
    return "\n".join(lines) + "\n"


def write_semantic(result, output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    output.chmod(0o700)
    manifest = {k: v for k, v in result.items() if k != "volumes"}
    manifest["volumes"] = []
    for volume in result["volumes"]:
        name = f"volume-{volume['volume']:04d}"
        (output / (name + ".json")).write_text(json.dumps(volume, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (output / (name + ".md")).write_text(semantic_markdown(volume), encoding="utf-8")
        manifest["volumes"].append({"file": name + ".json", "markdown": name + ".md",
                                    "task_id": volume["task"]["id"], "part": volume["part"],
                                    "readable_characters": volume["readable_characters"]})
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 缺口必须能被纯 Markdown 阅读者看到，不能只藏在 JSON。
    (output / "index.md").write_text("# 语义阅读分卷\n\n" +
        "\n".join(f"- [{v['markdown']}]({v['markdown']})：{v['task_id']}" for v in manifest["volumes"]) +
        "\n\n## 未读与待查证缺口\n\n" + json.dumps({k: manifest[k] for k in ("truncated", "gaps", "file_errors")}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("since", type=parse_boundary)
    parser.add_argument("--until", type=parse_boundary)
    parser.add_argument("--source", choices=("codex", "claude", "all"), default="all")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--output-dir")
    parser.add_argument("--target-chars", type=int, default=120000)
    args = parser.parse_args()
    until = args.until if args.until is not None else time.time()
    if until <= args.since:
        parser.error("--until 必须晚于起始时间")

    sources = SOURCES if args.source == "all" else SOURCE_GROUPS[args.source]
    if args.target_chars <= 0:
        parser.error("--target-chars 必须为正整数")
    result = semantic_scan(args.since, until, sources=sources, target_chars=args.target_chars)
    if args.output_dir:
        result = write_semantic(result, args.output_dir)
    if args.json or args.output_dir:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for volume in result["volumes"]:
            print(semantic_markdown(volume))
        print("未读与待查证缺口：" + json.dumps({k: result[k] for k in ("truncated", "gaps", "file_errors")}, ensure_ascii=False))



if __name__ == "__main__":
    main()
