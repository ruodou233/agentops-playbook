#!/usr/bin/env python3
"""本机会审分工与供应商适配；角色协议和归档流程复用 agentops-playbook。"""

import json
import os
import re
import sys
import subprocess
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import partial
from ipaddress import ip_address
from pathlib import Path
from runpy import run_path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = Path.home() / ".config/api-keys/dogapi-review.env"
_shared = run_path(str(Path(__file__).with_name("review_core.py" if Path(__file__).name == "review.py" else "review.py")))
_native = partial(_shared["call_gemini"], key_file=KEY_FILE)
_standard = partial(_shared["call_provider"], key_file=KEY_FILE)


def routes(lead, phase):
    result = _shared["routes"](lead, phase)
    if not os.getenv("CROSS_REVIEW_GEMINI"):
        for role, models in result.items():
            if models == "gemini-4-neon,gemini-4-carbon":
                result[role] = "gemini-4-neon"
    return result


# Never infer retrieval from words in a model answer.
_evidence = ContextVar("research_evidence", default=None)


def public_link(value):
    """Keep public citation paths, dropping query strings, fragments and user info."""
    if not isinstance(value, str) or not value.isprintable() or any(c.isspace() for c in value):
        return None
    try:
        u = urlsplit(value)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return None
        host = u.hostname.encode("idna").decode()
        if "." not in host or host.endswith((".local", ".internal")):
            return None
        try:
            if not ip_address(host).is_global:
                return None
        except ValueError:
            pass
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", host):
            return None
        # Never store signed URLs, query parameters or private share paths in the sidecar.
        path = u.path
        if re.search(
            r"/(?:users?|accounts?|share|invite|private|token|auth)(?:/|$)|@|%40|[a-z0-9_-]{40,}",
            path,
            re.IGNORECASE,
        ):
            return None
        url = f"{u.scheme}://{host}{path}"
        _shared["scan_outbound"](url)
        return url
    except (ValueError, UnicodeError, SystemExit):
        return None


def record(**values):
    current = _evidence.get()
    if current is not None:
        current.update(values)


def read_sources(data, msg):
    links = []
    for note in msg.get("annotations") or []:
        if not isinstance(note, dict) or note.get("type") not in (None, "url_citation"):
            continue
        citation = note.get("url_citation")
        if isinstance(citation, dict):
            link = public_link(citation.get("url"))
            if link and link not in links:
                links.append(link)
    # Only trust completed events in the transport envelope, never body text.
    events = [
        item
        for item in data.get("output") or []
        if isinstance(item, dict)
        and item.get("type") == "web_search_call"
        and item.get("status") == "completed"
    ]
    record(search_event="completed" if events else "unknown", sources=links)
    return links


def model_name(name):
    if isinstance(name, str) and re.fullmatch(
        r"(?:[a-z]+/)?(?:claude|gemini|gpt|offline)[a-zA-Z0-9._:-]{0,100}", name
    ):
        return name
    return None


def provider_family(name):
    return next(
        (k for k in ("gpt", "gemini", "claude") if (name or "").split("/")[-1].startswith(k + "-")), None
    )


def research_client(client, args, root, lead):
    """The shared runner calls research on one worker, then simplifies after join."""
    attempts = []
    outdir = root / "cross-review/archive" / args.review_id

    def dispatch(prompt, model, effort, search):
        if not search:
            return client(prompt, model, effort, search=False)

        # Pair by the current worker's archive stem, including retries of identical material.
        filename = _shared["CURRENT_CALL"].get()["prompt_file"]
        evidence_path = outdir / filename.replace("-prompt.md", "-evidence.json")
        entry = {
            "requested_model": model_name(model),
            "response_model": None,
            "route": "shared-adapter",
            "search_requested": True,
            "search_event": "unknown",
            "sources": None,
            "claims_verified": None,
            "outcome": "request_failed",
        }
        token = _evidence.set(entry)
        try:
            text, rc = client(prompt, model, effort, search=True)
            if not rc:
                if text.strip() in _shared["ERROR_REPLIES"]:
                    record(outcome="provider_error")
                else:
                    record(outcome="complete" if text.strip() else "empty")
            return text, rc
        finally:
            _evidence.reset(token)
            family = provider_family(entry["response_model"] or entry["requested_model"])
            entry["same_vendor"] = family == lead if family and lead != "other" else None
            entry["summary"] = summary(entry)
            attempts.append(entry)
            report = {
                "role": "research",
                "mode": args.mode,
                "lead": lead,
                "attempts": attempts,
                "prompt_file": filename,
            }
            # A retry belongs to this invocation. Keep the other invocations intact.
            with NamedTemporaryFile(dir=outdir, mode="w", encoding="utf-8", delete=False) as tmp:
                try:
                    json.dump(report, tmp, ensure_ascii=False, indent=2)
                    tmp.write("\n")
                    tmp.flush()
                    os.replace(tmp.name, evidence_path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
            print(entry["summary"], evidence_path.name, file=sys.stderr)

    return dispatch, lambda: attempts[-1]["summary"]


def summary(entry):
    result = {
        "complete": "已返回正文",
        "empty": "空结果",
        "incomplete": "回答不完整",
        "timeout": "超时",
        "provider_error": "服务返回错误文本",
        "request_failed": "请求失败",
        "invalid_response": "响应异常",
    }[entry["outcome"]]
    event = "已收到完成事件" if entry["search_event"] == "completed" else "检索执行未知"
    links = entry["sources"]
    source = f"结构化来源 {len(links)} 条" if links else "未取得可核实的结构化来源"
    return f"【本机调研记录】{result}，已请求联网，{event}，{source}。关键主张待主审核实。"


def call_gemini(prompt, model, effort, search):
    env = _shared["load_env"](KEY_FILE)
    base = env["TOKENSHENGSHENG_BASE_URL"].rstrip("/")
    if base != "https://www.dogapi.cc":
        record(route="native-gemini")
        return _native(prompt, model, effort, search)
    record(route="dogapi-chat-completions")
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "reasoning_effort": effort,
        "stream": False,
    }
    if search:
        body["web_search_options"] = {}
    req = urllib.request.Request(
        base + "/v1/chat/completions",
        json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + env["TOKENSHENGSHENG_GEMINI_KEY"],
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            data = json.load(resp)
        record(response_model=model_name(data.get("model")))
        if not data.get("choices"):
            if search:
                read_sources(data, {})
            record(outcome="empty")
            return "", 1
        choice = data["choices"][0]
        msg = choice.get("message") or {}
        links = read_sources(data, msg) if search else []
        if choice.get("finish_reason") != "stop":
            record(outcome="incomplete")
            print("Gemini 回答不完整", file=sys.stderr)
            return "", 1
        text = (msg.get("content") or "").strip()
        if not text:
            record(outcome="empty")
            return "", 1
        if text in _shared["ERROR_REPLIES"]:
            record(outcome="provider_error")
            return "", 1
        if search:
            if links:
                text += "\n\n## 检索来源\n" + "\n".join(links)
            elif _evidence.get() is None:
                print("Gemini 未返回可核验的检索标记，主审需补查来源。", file=sys.stderr)
        return text, 0
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            record(outcome="timeout")
        elif not isinstance(exc, OSError):
            record(outcome="invalid_response")
        print("Gemini 调用失败", type(exc).__name__, getattr(exc, "code", ""), file=sys.stderr)
        return "", 1


def call_provider(prompt, model, effort, search):
    if model.startswith("gemini-"):
        return call_gemini(prompt, model, effort, search)
    record(route="shared-responses" if model.startswith("gpt-") else "shared-messages")
    return _standard(prompt, model, effort, search)


# 内审只使用本机原生 Codex，不读取跨审的型号覆盖或供应商凭据。
POST_MODEL = "gpt-6.3-astra"


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


@contextmanager
def native_session():
    """Use a disposable native profile. No project, skill tree or gateway env is inherited."""
    exe = Path.home() / ".local/bin/codex"
    login = codex_home() / "auth.json"
    if not exe.is_file() or not login.is_file():
        raise FileNotFoundError("本机内审需要 Codex 及其登录态")
    with TemporaryDirectory(prefix="agentops-review-") as tmp:
        home = Path(tmp)
        cwd = home / "work"
        cwd.mkdir()
        config = home / ".codex"
        config.mkdir()
        (config / "auth.json").symlink_to(login)
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
        env.update(HOME=tmp, CODEX_HOME=str(config))
        yield str(exe), cwd, env


def native_models():
    with native_session() as (exe, cwd, env):
        res = subprocess.run([exe, "debug", "models"], cwd=cwd, env=env,
                             text=True, capture_output=True, timeout=30, check=True)
        return json.loads(res.stdout)["models"]


def internal_model(args):
    if args.explicit_model:
        return args.model
    if args.phase == "post":
        return POST_MODEL
    # Priority is display order, not a capability score. Do not silently downgrade.
    try:
        (model,) = [m["slug"] for m in native_models()
                    if m.get("visibility") == "list" and m.get("supported_in_api")
                    and re.fullmatch(r"gpt-[0-9][\w.-]*", m.get("slug", ""))
                    and "most capable" in (m.get("description") or "").lower()]
        return model
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit("本机目录未能确认唯一最强型号，请由主审用 --model 指定当前最强可用 GPT。") from exc


def call_internal(prompt, model, effort, search):
    """One fresh native session. Keep only final text and limited evidence."""
    call = _shared["CURRENT_CALL"].get()
    if call is None:
        call = {}
    call["route"] = "codex-exec"
    record(route="codex-exec")
    try:
        with native_session() as (exe, cwd, env):
            home = cwd.parent
            last = home / "reply.txt"
            cmd = [str(exe), "exec", "--ephemeral", "--ignore-user-config", "--no-subagents",
                   "--skip-git-repo-check", "-C", str(cwd), "-c", 'approval_policy="never"',
                   "-c", 'default_permissions="review"',
                   "-c", 'permissions.review.filesystem={":minimal"="read",":workspace_roots"="read"}',
                   "-c", 'permissions.review.network.enabled=false',
                   "-m", model, "-c", f'model_reasoning_effort="{effort}"',
                   "-c", 'web_search="live"' if search else 'web_search="disabled"',
                   "-c", "project_doc_max_bytes=0"]
            for feature in ("plugins", "apps", "memories", "shell_tool", "unified_exec",
                            "view_image", "image_generation", "computer_use", "multi_agent_v2"):
                cmd.extend(["--disable", feature])
            cmd.extend(["--json", "-o", str(last), "-"])
            result = subprocess.run(cmd, input=prompt, cwd=cwd, env=env, text=True,
                                    capture_output=True, timeout=600)
            complete = False
            violation = False
            sources = []
            # Some CLI versions wrap one or more web_search events in a tool_call/exec.
            # Accept that envelope only for research and only if it actually carried a search.
            wrappers = {}
            for line in result.stdout.splitlines():
                if not line.startswith("{"):
                    continue
                ev = json.loads(line)
                typ, item = ev.get("type"), ev.get("item") or {}
                kind = item.get("type")
                if typ == "thread.started" and re.fullmatch(r"[a-zA-Z0-9-]+", ev.get("thread_id") or ""):
                    call["thread_id"] = ev["thread_id"]
                if typ == "turn.completed":
                    complete = True
                    call["usage"] = {k: v for k, v in (ev.get("usage") or {}).items()
                                     if k.endswith("_tokens") and isinstance(v, int)}
                if typ in ("error", "turn.failed"):
                    violation = True
                if kind == "tool_call":
                    event_id = item.get("id")
                    if not search or item.get("tool") != "exec" or not event_id:
                        violation = True
                    elif typ == "item.started" and event_id not in wrappers:
                        wrappers[event_id] = False
                    elif typ == "item.completed":
                        if not wrappers.pop(event_id, False):
                            violation = True
                    else:
                        violation = True
                elif kind in ("web_search", "web_search_call"):
                    if not search:
                        violation = True
                    elif typ == "item.completed" and item.get("status", "completed") == "completed":
                        if wrappers:
                            wrappers[next(reversed(wrappers))] = True
                        call["search_events"] = call.get("search_events", 0) + 1
                        for row in item.get("results") or []:
                            url = public_link(row.get("url") if isinstance(row, dict) else None)
                            if url and url not in sources:
                                sources.append(url)
                        record(search_event="completed", sources=sources or None)
                elif kind and kind not in ("agent_message", "reasoning", "todo_list", "plan"):
                    violation = True
            if wrappers:
                violation = True
            if result.returncode or not complete or not last.is_file() or violation:
                why = next((s for s in ("401", "403", "429", "quota", "unsupported", "not found")
                            if s in (result.stderr + result.stdout).lower()), "incomplete")
                call["failure"] = "unexpected tool or error" if violation else why
                print(f"内审未成功：{result.returncode} / {call['failure']}，未切换通道。", file=sys.stderr)
                return "", 1
            text = last.read_text("utf-8").strip()
            return text, 0 if text else 1
    except subprocess.TimeoutExpired:
        record(outcome="timeout")
        print("内审超时，保留已完成的角色。", file=sys.stderr)
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        print(f"内审失败：{type(exc).__name__}", file=sys.stderr)
    return "", 1


def __getattr__(name):
    """供直接导入 review 的脚本读取角色提示词和工具函数。"""
    if name in _shared:
        return _shared[name]
    raise AttributeError(name)


def run(args, root):
    models = None
    if args.mode == "internal":
        model = internal_model(args)
        models = {role: model for role in (*_shared["ROLES"], "issues")}
        client = call_internal
        lead = "gpt"
    else:
        default = "claude" if os.getenv("CLAUDECODE") else "gpt" if os.getenv("CODEX_THREAD_ID") else "other"
        lead = os.getenv("CROSS_REVIEW_LEAD", default)
        if lead not in ("gpt", "claude", "gemini", "other"):
            raise SystemExit("请指定有效的主审厂商")
        if not args.explicit_model and args.model == _shared["MODEL"] and not os.getenv("CROSS_REVIEW_MODEL"):
            models = routes(lead, args.phase)
        multi = models or any(name.startswith(("gpt-", "claude-")) for name in args.model.split(","))
        client = call_provider if multi else call_gemini
    status = None
    if args.phase == "pre" and args.role in ("research", "all"):
        client, status = research_client(client, args, root, lead)
    return _shared["run"](args, root, client=client, models_by_role=models, research_summary=status)


def main():
    return run(_shared["parse_args"](), ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
