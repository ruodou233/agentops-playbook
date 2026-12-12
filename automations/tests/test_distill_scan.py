import importlib.util
import contextlib
import io
import os
import sys
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "distill-scan.py"
SPEC = importlib.util.spec_from_file_location("distill_scan", SCRIPT)
distill_scan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(distill_scan)


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.since = distill_scan.parse_boundary("2026-08-30T11:00:00+08:00")
        self.until = distill_scan.parse_boundary("2026-08-30T12:00:00+08:00")

    def tearDown(self):
        self.tempdir.cleanup()

    def write(self, name, records):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")
        return path

    def codex(self, role, text, at="2026-08-30T11:30:00+08:00", **kwargs):
        return {"type": "response_item", "timestamp": at, "payload": {
            "type": "message", "role": role, "content": [{"type": "input_text", "text": text}], **kwargs}}

    def scan(self, **kwargs):
        return distill_scan.semantic_scan(self.since, self.until,
                                         sources=[str(self.root / "**/*.jsonl")], **kwargs)

    def events(self, result):
        return [e for v in result["volumes"] for t in v["turns"] for e in t]

    def test_roles_quotes_long_text_and_no_keyword_are_not_filtered(self):
        text = "<system-reminder>这是用户引用</system-reminder>" + "普通内容" * 500
        self.write("a.jsonl", [self.codex("system", "系统注入"),
                  self.codex("user", text), self.codex("assistant", "私有推理", channel="analysis"),
                  self.codex("assistant", "完成", channel="final"), self.codex(None, "未知角色")])
        result = self.scan()
        events = self.events(result)
        self.assertEqual([e["text"] for e in events], [text, "完成", "未知角色"])
        self.assertEqual(events[-1]["role"], "未确定")
        self.assertTrue(any("角色" in g["reason"] for g in result["gaps"]))

    def test_claude_nested_tools_thinking_and_attachments(self):
        base = {"sessionId": "session", "isSidechain": True, "agentId": "child", "timestamp": "2026-08-30T11:30:00+08:00"}
        self.write("claude.jsonl", [{**base, "type": "assistant", "uuid": "a", "message": {
            "role": "assistant", "id": "shared", "content": [{"type": "thinking", "thinking": "hidden"},
            {"type": "tool_use", "id": "tool1", "name": "Read", "input": {"file_path": "/tmp/a"}}]}},
            {**base, "type": "user", "uuid": "b", "parentUuid": "a", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tool1", "is_error": True, "content": "FAIL" * 10000}]}},
            {**base, "type": "assistant", "uuid": "c", "message": {"role": "assistant", "id": "shared", "content": [{"type": "text", "text": "结论"}]}},
            {**base, "type": "user", "uuid": "d", "message": {"role": "user", "content": [{"type": "image", "source": {"type": "base64", "data": "abc"}}]}}])
        result = self.scan()
        events = self.events(result)
        self.assertEqual([e["kind"] for e in events], ["tool", "tool", "message", "message"])
        self.assertTrue(events[1]["omitted"])
        self.assertEqual(events[1]["status"], "error")
        self.assertEqual(events[1]["parent_event_id"], "a")
        self.assertEqual(events[-1]["attachments"][0]["type"], "image")
        self.assertEqual(result["volumes"][0]["task"]["parent_id"], "session")
        self.assertEqual(result["volumes"][0]["task"]["ownership"], "child")

    def test_window_retains_whole_turn_goal_and_missing_time_gap(self):
        self.write("window.jsonl", [self.codex("user", "原始目标", "2026-08-29T11:00:00+08:00"),
                  self.codex("assistant", "旧裁决", "2026-08-29T12:00:00+08:00"),
                  self.codex("user", "本轮开始", "2026-08-30T10:00:00+08:00"),
                  self.codex("assistant", "下界后结果"),
                  self.codex("assistant", "未来", "2026-08-30T12:01:00+08:00"),
                  self.codex("assistant", "缺时间", None)])
        result = self.scan()
        self.assertEqual([e["text"] for e in self.events(result)], ["本轮开始", "下界后结果", "缺时间"])
        task = result["volumes"][0]["task"]
        self.assertEqual(task["original_goal"]["text"], "原始目标")
        self.assertEqual(task["prior_context"]["end_line"], 2)
        self.assertTrue(any("时间" in g["reason"] for g in result["gaps"]))

    def test_untimed_event_alone_does_not_select_old_turn(self):
        self.write("old.jsonl", [self.codex("user", "旧轮次", "2026-08-29T11:00:00+08:00"),
                  self.codex("assistant", "旧回复", "2026-08-29T11:05:00+08:00"),
                  self.codex("assistant", "无时间旧轮", None)])
        self.assertEqual(self.scan()["volumes"], [])
        self.write("mixed.jsonl", [self.codex("user", "旧轮次", "2026-08-29T11:00:00+08:00"),
                  self.codex("assistant", "无时间旧轮", None),
                  self.codex("user", "窗口内轮次", "2026-08-30T11:10:00+08:00"),
                  self.codex("assistant", "无时间窗口轮", None)])
        texts = [e["text"] for e in self.events(self.scan())]
        self.assertEqual(texts, ["窗口内轮次", "无时间窗口轮"])

    def test_no_basename_size_or_mtime_filter_and_exact_copy_dedup(self):
        records = [self.codex("user", "甲甲")]
        first = self.write("a/same.jsonl", records)
        self.write("b/same.jsonl", [self.codex("user", "乙乙")])
        self.write("c/copy.jsonl", records)
        os.utime(first, (1, 1))
        result = self.scan()
        self.assertEqual(sorted(e["text"] for e in self.events(result)), ["乙乙", "甲甲"])

    def test_trusted_event_id_and_repeated_content(self):
        meta = {"type": "session_meta", "payload": {"id": "t", "source": "cli"}}
        first = self.codex("user", "同文", id="1")
        self.write("a.jsonl", [meta, first, first, self.codex("user", "同文", id="2")])
        self.assertEqual(len(self.events(self.scan())), 2)

    def test_whole_turn_volumes_and_readable_gap_files(self):
        self.write("split.jsonl", [self.codex("user", "目标"), self.codex("assistant", "答复" * 100),
                  self.codex("user", "继续"), self.codex("assistant", "完成")])
        result = self.scan(target_chars=1)
        self.assertEqual(len(result["volumes"]), 2)
        self.assertEqual([len(v["turns"][0]) for v in result["volumes"]], [2, 2])
        self.assertTrue(result["volumes"][1]["previous_context"])
        manifest = distill_scan.write_semantic(result, self.root / "output")
        self.assertEqual(len(manifest["volumes"]), 2)
        self.assertIn("归属未确定", (self.root / "output/index.md").read_text())
        self.assertIn("完成", (self.root / "output/volume-0002.md").read_text())

    def test_all_json_lines_parse_and_assistant_only_stage(self):
        p = self.write("a.jsonl", [self.codex("assistant", "独立结论")])
        with p.open("a") as f:
            f.write("broken without role string\n")
        result = self.scan()
        self.assertEqual(self.events(result)[0]["text"], "独立结论")
        self.assertEqual(result["file_errors"][0]["parse_errors"][0]["line"], 2)

    def test_codex_metadata_injection_and_agent_message(self):
        self.write("a.jsonl", [{"type": "session_meta", "payload": {"id": "child", "parent_thread_id": "parent", "source": {"subagent": {}}}},
                  {"type": "response_item", "timestamp": "2026-08-30T11:30:00+08:00", "payload": {
                      "type": "agent_message", "author": "/root", "recipient": "/root/worker", "content": [{"type": "input_text", "text": "派工"}]}},
                  self.codex("developer", "注入"), self.codex("assistant", "完成", channel="final")])
        result = self.scan()
        self.assertEqual(result["volumes"][0]["task"]["ownership"], "child")
        self.assertEqual(result["volumes"][0]["task"]["parent_id"], "parent")
        self.assertEqual(self.events(result)[0]["role"], "agent")

    def test_old_unknown_is_context_not_current_gap_and_queue_is_not_dialogue(self):
        meta = {"type": "session_meta", "payload": {"id": "task", "source": "cli"}}
        self.write("a.jsonl", [meta,
                  self.codex("user", "保留原始目标", "2026-08-29T09:00:00+08:00"),
                  self.codex(None, "历史未知", "2026-08-29T10:00:00+08:00"),
                  {"type": "queue-operation", "operation": "enqueue", "sessionId": "task",
                   "timestamp": "2026-08-29T10:01:00+08:00", "content": "历史入队文本"},
                  {"type": "queue-operation", "operation": "enqueue", "sessionId": "task",
                   "timestamp": "2026-08-30T11:01:00+08:00", "content": "当前入队文本"},
                  self.codex("assistant", "当日结果")])
        self.write("old-only.jsonl", [self.codex(None, "无关历史", "2026-08-29T10:00:00+08:00")])
        result = self.scan()
        self.assertEqual(result["gaps"], [])
        self.assertEqual([e["text"] for e in self.events(result)], ["保留原始目标", "历史未知", "当日结果"])
        self.assertEqual(result["volumes"][0]["task"]["original_goal"]["text"], "保留原始目标")
        self.write("current-unknown.jsonl", [meta, self.codex(None, "当前未知")])
        result = self.scan()
        role_gaps = [g for g in result["gaps"] if g["reason"] == "消息角色未确定"]
        self.assertEqual(len(role_gaps), 1)
        self.assertTrue(role_gaps[0]["file"].endswith("current-unknown.jsonl"))

    def test_claude_api_request_blob_is_not_dialogue_or_gap(self):
        base = {"sessionId": "session", "isSidechain": False}
        self.write("claude.jsonl", [
            {**base, "type": "user", "uuid": "u", "timestamp": "2026-08-30T11:30:00+08:00",
             "message": {"role": "user", "content": "真实提问"}},
            {"type": "api-request-blob", "sessionId": "session", "hash": "h",
             "message": {"role": "user", "content": [{"type": "text", "text": "真实提问"}]}},
            {"type": "api-request-blob", "sessionId": "session", "hash": "h2",
             "message": {"role": "assistant", "content": [{"type": "text", "text": "重放回答"}]}}])
        result = self.scan()
        self.assertEqual(result["gaps"], [])
        self.assertEqual([e["text"] for e in self.events(result)], ["真实提问"])

    def test_codex_thread_id_wins_shared_session_and_inherited_parent_metadata(self):
        parent = {"type": "session_meta", "payload": {
            "id": "parent", "session_id": "parent", "source": "vscode", "thread_source": "user"}}
        for child in ("worker-a", "worker-b"):
            own = {"type": "session_meta", "payload": {
                "id": child, "session_id": "parent", "parent_thread_id": "parent",
                "thread_source": "subagent", "agent_path": "/root/" + child,
                "source": {"subagent": {"thread_spawn": {"parent_thread_id": "parent", "depth": 1}}}}}
            self.write(child + ".jsonl", [own, parent, self.codex("assistant", "结果", id="shared-event-id")])
        self.write("parent.jsonl", [parent, self.codex("assistant", "父结果")])
        result = self.scan()
        tasks = {v["task"]["id"]: v["task"] for v in result["volumes"]}
        self.assertEqual(set(tasks), {"parent", "worker-a", "worker-b"})
        for child in ("worker-a", "worker-b"):
            self.assertEqual(tasks[child]["ownership"], "child")
            self.assertEqual(tasks[child]["parent_id"], "parent")
            self.assertEqual(tasks[child]["metadata"]["session_id"], "parent")
            self.assertEqual(tasks[child]["metadata"]["id"], child)
        self.assertEqual(tasks["parent"]["ownership"], "main")
        self.assertEqual(len(self.events(result)), 3)

    def test_cli_defaults_to_semantic(self):
        self.write("a.jsonl", [self.codex("assistant", "普通结论")])
        out = io.StringIO()
        with mock.patch.object(distill_scan, "SOURCES", [str(self.root / "*.jsonl")]), mock.patch.object(sys, "argv", [str(SCRIPT), "2026-08-01", "--json"]), contextlib.redirect_stdout(out):
            distill_scan.main()
        self.assertEqual(json.loads(out.getvalue())["mode"], "semantic")


if __name__ == "__main__":
    unittest.main()
