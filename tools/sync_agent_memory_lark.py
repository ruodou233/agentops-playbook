#!/usr/bin/env python3
"""Mirror origin/main:agent-memory.md to the fixed Feishu document.

The remote Git blob is the only accepted source. A dirty working tree is never
read, and Feishu is touched only after fetch confirms origin/main.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import datetime, timezone


REPO = Path(__file__).resolve().parents[1]
STATE_DIR = Path.home() / ".local/state/agentops"
STATE_FILE = STATE_DIR / "lark-agent-memory-sync.json"
LOCK_FILE = STATE_DIR / "lark-agent-memory-sync.lock"
LOG_FILE = Path.home() / "Library/Logs/AgentOps/lark-agent-memory-sync.log"
# GitHub 间歇连不上时这一轮失败、下一轮就好；连续失败超过这么久才记日志和 stderr
FAIL_QUIET_SECONDS = 3600
FAIL_FILE = STATE_DIR / "lark-agent-memory-sync.failing"
DOC_URL_FILE = Path.home() / ".config/agentops/lark-agent-memory-url"
DOC_URL = os.environ.get("AGENTOPS_LARK_DOC_URL", "").strip()
if not DOC_URL and DOC_URL_FILE.is_file():
    DOC_URL = DOC_URL_FILE.read_text().strip()


class SyncError(RuntimeError):
    pass


def log(message: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # 超过 1MB 改名成 .1 重开；本脚本每次运行都重新打开日志，改名安全
    if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
        LOG_FILE.replace(LOG_FILE.with_name(LOG_FILE.name + ".1"))
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")


def note_failure(exc: Exception) -> bool:
    """记下连续失败的起点；连续失败超过 FAIL_QUIET_SECONDS 才返回 True（该记日志了）。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = datetime.now(timezone.utc).timestamp()
    try:
        since, reported = (float(x) for x in FAIL_FILE.read_text().split())
    except (OSError, ValueError):
        since, reported = now, 0.0
    due = now - since >= FAIL_QUIET_SECONDS and now - reported >= FAIL_QUIET_SECONDS
    FAIL_FILE.write_text(f"{since} {now if due else reported}")
    return due


def clear_failure() -> None:
    if FAIL_FILE.exists():
        since = float(FAIL_FILE.read_text().split()[0])
        FAIL_FILE.unlink()
        minutes = (datetime.now(timezone.utc).timestamp() - since) / 60
        if minutes >= FAIL_QUIET_SECONDS / 60:
            log(f"recovered after {minutes:.0f} min of failures")


def run(argv: list[str], *, cwd: Path = REPO, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(argv, cwd=cwd, input=stdin, text=True, capture_output=True, timeout=180)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise SyncError(f"{' '.join(argv[:3])}: {detail[:500]}")
    return proc


def json_run(argv: list[str], *, stdin: str | None = None) -> dict:
    proc = run(argv, stdin=stdin)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise SyncError(f"non-JSON response from {argv[0]}: {proc.stdout[:300]}") from exc
    if payload.get("ok") is False:
        raise SyncError(f"{argv[0]} returned ok=false: {payload.get('error')}")
    return payload


def atomic_write(payload: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".lark-sync-", dir=STATE_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, STATE_FILE)
        dir_fd = os.open(STATE_DIR, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def read_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SyncError(f"invalid state file: {exc}") from exc
    if not isinstance(value, dict) or value.get("version") != 1:
        raise SyncError("unsupported sync state")
    return value


def fetch_doc() -> tuple[str, int]:
    payload = json_run([
        "lark-cli", "docs", "+fetch", "--as", "user", "--doc", DOC_URL,
        "--doc-format", "markdown", "--detail", "simple", "--format", "json",
    ])
    doc = payload.get("data", {}).get("document", {})
    doc_id = doc.get("document_id")
    revision = doc.get("revision_id")
    if not isinstance(doc_id, str) or not isinstance(revision, int):
        raise SyncError("Feishu fetch omitted document_id/revision_id")
    return doc_id, revision


def remote_source() -> tuple[str, str, str]:
    run(["git", "fetch", "origin", "main"])
    commit = run(["git", "rev-parse", "refs/remotes/origin/main"]).stdout.strip()
    blob = run(["git", "rev-parse", "refs/remotes/origin/main:agent-memory.md"]).stdout.strip()
    content = run(["git", "show", "refs/remotes/origin/main:agent-memory.md"]).stdout
    if not commit or not blob or not content:
        raise SyncError("origin/main agent-memory source is incomplete")
    return commit, blob, content


def sync() -> int:
    if not DOC_URL:
        raise SystemExit(f"请设置 AGENTOPS_LARK_DOC_URL 或将飞书文档 URL 写入 {DOC_URL_FILE}")
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(STATE_DIR, 0o700)
    lock_fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("skip: another reconciliation is running")
        return 0

    try:
        state = read_state()
        commit, blob, content = remote_source()
        doc_id, current_revision = fetch_doc()

        if (state.get("document_id") == doc_id and state.get("blob_oid") == blob and state.get("phase") == "complete"
                and state.get("revision_id") == current_revision):
            return 0

        if not (state.get("document_id") == doc_id and state.get("blob_oid") == blob and state.get("phase") == "doc_synced"
                and state.get("revision_id") == current_revision):
            result = json_run([
                "lark-cli", "docs", "+update", "--as", "user", "--doc", DOC_URL,
                "--command", "overwrite", "--doc-format", "markdown",
                "--revision-id", str(current_revision), "--content", "-", "--format", "json",
            ], stdin=content)
            updated = result.get("data", {}).get("document", {})
            revision = updated.get("revision_id")
            if not isinstance(revision, int):
                raise SyncError("Feishu update omitted revision_id")
            verify_id, verify_revision = fetch_doc()
            if verify_id != doc_id or verify_revision != revision:
                raise SyncError("Feishu post-update revision verification failed")
            state = {
                "version": 1, "phase": "doc_synced", "remote_commit": commit,
                "blob_oid": blob, "document_id": doc_id, "revision_id": revision,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            atomic_write(state)
            current_revision = revision

        auth = json_run(["lark-cli", "auth", "status", "--json"])
        open_id = auth.get("identities", {}).get("user", {}).get("openId")
        if not isinstance(open_id, str) or not open_id.startswith("ou_"):
            raise SyncError("user openId unavailable")
        key = f"agent-memory-{blob[:24]}"
        message = (
            f"Agent memory 已从 Git 远程 main 同步。\n\n"
            f"[打开飞书镜像]({DOC_URL})\n\nGit: `{commit[:12]}`"
        )
        sent = json_run([
            "lark-cli", "im", "+messages-send", "--as", "user", "--user-id", open_id,
            "--markdown", message, "--idempotency-key", key, "--format", "json",
        ])
        message_id = sent.get("data", {}).get("message_id") or sent.get("data", {}).get("message", {}).get("message_id")
        state.update({
            "phase": "complete", "revision_id": current_revision,
            "message_id": message_id, "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        atomic_write(state)
        log(f"complete blob={blob[:12]} revision={current_revision}")
        return 0
    finally:
        os.close(lock_fd)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reconcile", action="store_true", help="reconcile origin/main to Feishu")
    args = parser.parse_args()
    if not args.reconcile:
        parser.error("--reconcile is required")
    try:
        code = sync()
        clear_failure()
        return code
    except (SyncError, OSError, subprocess.SubprocessError) as exc:
        if note_failure(exc):
            log(f"failed for over an hour: {exc}")
            print(f"agent-memory Feishu sync failing for over an hour: {exc}", file=sys.stderr)
            return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
