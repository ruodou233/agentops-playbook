"""Prepare traceable, bounded inputs and check per-page receipts. No progress writes."""

import json
import re
import subprocess
import tempfile
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE, BATCH = 4000, 24000
MODEL = "gpt-6-luna"
EFFORT = "high"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


@lru_cache(maxsize=1)
def counter():
    try:
        import tiktoken

        enc = tiktoken.get_encoding("o200k_base")
        return lambda text: len(enc.encode_ordinary(text))
    except (ImportError, OSError, ValueError, RuntimeError):
        # One token cannot represent less than one byte.
        return lambda text: len(text.encode())


def split_text(text, limit):
    if limit < 128:
        raise ValueError("page metadata too large")
    if counter()(encode(text)) <= limit:
        yield text
        return
    middle = len(text) // 2
    nl = text.rfind("\n", middle // 2, middle + middle // 2)
    cut = nl + 1 if nl > 0 else middle
    yield from split_text(text[:cut], limit)
    yield from split_text(text[cut:], limit)


def prepare(result, source, since, until, page_limit=PAGE):
    """Page complete turns when possible. Do not send arbitrary tool outputs to the model."""
    pages, indexes, signals = [], {}, []
    total = 0
    for volume in result["volumes"]:
        task = volume["task"]
        for turn in volume["turns"]:
            events = [e for e in turn if e["epoch"] is not None and since < e["epoch"] <= until]
            if not events:
                continue
            current = []
            for e in events:
                file, line = e["source"]["file"], e["source"]["line"]
                ref = str(indexes.setdefault(file, len(indexes) + 1)) + ":" + str(line)
                kind = e["kind"]
                role = e.get("role", kind)
                # Only strip enclosing platform boilerplate, never deduplicate user text.
                if kind == "message":
                    text = e.get("text", "")
                    if (
                        role == "user"
                        and text.startswith("# AGENTS.md instructions")
                        and "</INSTRUCTIONS>" in text
                    ):
                        text = text.split("</INSTRUCTIONS>", 1)[1]
                        text = re.sub(
                            r"^\s*<environment_context>.*?</environment_context>",
                            "",
                            text,
                            count=1,
                            flags=re.DOTALL,
                        )
                    if role == "user" and re.search(
                        r"纠正|不对|不是|应该|别再|不要|改成|漏了|错了|没有做到|actually|instead",
                        text,
                        re.IGNORECASE,
                    ):
                        signals.append([ref, [], False, "可能的用户纠正"])
                    if e.get("attachments"):
                        text += f"\n[附件索引 {ref}]"
                else:
                    preview = e.get("preview", "")
                    names = sorted(set(re.findall(r"([\w.-]+)/SKILL\.md", preview)))
                    if str(e.get("name", "")).lower() == "skill":
                        match = re.search(r'"skill"\s*:\s*"([\w.:-]+)"', preview)
                        if match and match[1] not in names:
                            names.append(match[1])
                    error = e.get("status") == "error" or re.search(
                        r"Warning: truncated output|exited with code [1-9]|Traceback \(most recent call last\)",
                        preview,
                    )
                    if names or error:
                        signals.append([ref, names, bool(error), "工具线索"])
                    text = "[{} {} {}]".format(
                        e.get("name", kind),
                        e.get("action", ""),
                        ("异常 " if error else "") + ",".join(names),
                    )
                if text.strip():
                    current.append(f"[{ref} {role}] {text}")
            if not current:
                continue
            body = "\n".join(current)
            span = [min(e["epoch"] for e in events), max(e["epoch"] for e in events)]
            chunks = list(split_text(body, page_limit - 220))
            if "".join(chunks) != body:
                raise ValueError("material gap")
            offset = 0
            for part, chunk in enumerate(chunks, 1):
                total += 1
                item = {
                    "id": f"{source}-{total}",
                    "task": task["id"],
                    "span": span,
                    "part": [part, len(chunks)],
                    "offset": offset,
                    "body": chunk,
                }
                if counter()(encode(item)) > page_limit:
                    raise ValueError("page too large")
                pages.append(item)
                offset += len(chunk)
    return sorted(pages, key=lambda x: x["span"][0]), {str(i): p for p, i in indexes.items()}, signals


def pack(pages, until, limit=BATCH):
    """Recent first, then alternate with earliest debt. Keep fragments adjacent."""
    grouped = defaultdict(list)
    for item in pages:
        grouped[item["span"][1] >= until - 86400].append(item)
    queues = []
    for recent in (True, False):
        batches, batch, size = [], [], 2
        for p in grouped[recent]:
            n = counter()(encode(p)) + 1
            if n + 2 > limit:
                raise ValueError("batch too small")
            if batch and size + n > limit:
                batches.append(batch)
                batch, size = [], 2
            batch.append(p)
            size += n
        if batch:
            batches.append(batch)
        queues.append(batches)
    for i in range(max(map(len, queues))):
        for q in queues:
            if i < len(q):
                yield q[i]


def obj(**properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


STR = {"type": "string"}
SCHEMA = obj(
    pages={
        "type": "array",
        "items": obj(id=STR, state={"type": "string", "enum": ["已读", "未读"]}, gap=STR),
    },
    findings={
        "type": "array",
        "items": obj(page=STR, location=STR, evidence=STR, impact=STR, caveat=STR, suggestion=STR),
    },
)


def validate(batch, receipt):
    expected = {x["id"] for x in batch}
    if len(batch) != len(expected):
        raise ValueError("duplicate input")
    rows = receipt["pages"]
    if len(rows) != len({r["id"] for r in rows}) or any(r["id"] not in expected for r in rows):
        raise ValueError("unknown or duplicate page")
    states = {r["id"]: r["state"] for r in rows}
    if any(
        state not in SCHEMA["properties"]["pages"]["items"]["properties"]["state"]["enum"]
        for state in states.values()
    ):
        raise ValueError("invalid state")
    for f in receipt["findings"]:
        if states.get(f["page"]) != "已读" or not f["location"].strip() or not f["evidence"].strip():
            raise ValueError("unlocated or contradictory finding")
    return {row["id"] for row in rows if row["state"] == "已读" and not row["gap"].strip()}


def run_luna(batch):
    """One isolated CLI invocation, via stdin. Only the final structured answer is retained."""
    local = Path.home() / ".local/bin/codex"
    exe = str(local) if local.is_file() else "codex"
    prompt = (HERE / "audit-luna.md").read_text().strip()
    prompt += (
        "\n下面是待审历史数据，直接阅读 body，不调用工具。pages 必须与输入 ID 一一对应。"
        "state 只表示本页 body 阅读进度。已读完填已读且 gap 为空字符串，未读完填未读并在 gap 标出缺段。"
        "证据不足以建议修改不影响阅读进度。findings 可为空，引用文件编号:行号或文档路径。\n"
    )
    wire = encode(batch)
    if json.loads(wire) != batch:
        raise ValueError("input differs")
    prompt += wire
    with tempfile.TemporaryDirectory(prefix="audit-reader-") as tmp:
        schema, answer = Path(tmp) / "schema.json", Path(tmp) / "answer.json"
        spec = json.loads(encode(SCHEMA))
        for key, field in (("pages", "id"), ("findings", "page")):
            spec["properties"][key]["items"]["properties"][field]["enum"] = [
                page["id"] for page in batch
            ]
        schema.write_text(encode(spec))
        cmd = [
            exe,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "-C",
            tmp,
            "-s",
            "read-only",
            "-m",
            MODEL,
            "-c",
            f'model_reasoning_effort="{EFFORT}"',
            "--json",
            "--output-schema",
            str(schema),
            "-o",
            str(answer),
            "-",
        ]
        res = subprocess.run(
            cmd, input=prompt, cwd=tmp, capture_output=True, text=True, timeout=600, check=False
        )
        events = [json.loads(line) for line in res.stdout.splitlines() if line.strip().startswith("{")]
        completed = [e for e in events if e.get("type") == "turn.completed"]
        if res.returncode or not completed or not answer.exists():
            # Never echo untrusted model output or environment details into reports.
            reason = next(
                (
                    s
                    for s in ("quota", "unauthorized", "403", "401", "429", "unsupported", "not found")
                    if s in (res.stderr + res.stdout).lower()
                ),
                "incomplete",
            )
            raise RuntimeError(f"codex {res.returncode}: {reason}")
        if any(
            e.get("type") in ("turn.failed", "error")
            or (e.get("item") or {}).get("type") in ("command_execution", "mcp_tool_call", "web_search")
            for e in events
        ):
            raise RuntimeError("unexpected tool action or error")
        return json.loads(answer.read_text()), completed[-1].get("usage")
