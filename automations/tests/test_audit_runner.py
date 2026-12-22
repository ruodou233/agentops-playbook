import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_runner as a

m = a.material


def receipt(batch):
    return {"pages": [{"id": p["id"], "state": "已读", "gap": ""} for p in batch], "findings": []}, {
        "input_tokens": 1000,
        "cached_input_tokens": 500,
        "output_tokens": 100,
    }


class Runner(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base / "active"
        self.watermark = self.base / "marks"
        self.end = 1768000000
        self.day = a.iso(self.end)[:10]
        self.report = self.base / (self.day + "-daily.md")
        self.approval = {
            "codex": "reviewed",
            "claude": "reviewed",
            "topic": "agent-memory.md",
            "status": "完成",
        }
        self.original = "".join(
            f"- `{key}`: `{a.iso(self.end - 8 * a.DAY)}`\n" for key in a.SOURCES.values()
        )
        self.watermark.write_text(self.original)
        self.paths = {}
        for k in a.SOURCES:
            home = self.base / k
            home.mkdir()
            self.paths[k] = [str(home / "**/*.jsonl")]
        f = self.base / "codex" / "work.jsonl"
        self.messages = [{"type": "session_meta", "payload": {"id": "task", "source": "vscode"}}]
        for n, offset in enumerate([-7 * a.DAY, -650000 + 60000, -5, -4, -4, 1]):
            self.messages.append(
                {
                    "type": "response_item",
                    "timestamp": a.iso(self.end + offset),
                    "payload": {"type": "message", "role": "user", "content": "用户要求" + str(n)},
                }
            )
        f.write_text("".join(json.dumps(x) + "\n" for x in self.messages))
        self.calls = []

        def post(batch):
            self.calls.extend(x["id"] for x in batch)
            return receipt(batch)

        for ctx in (
            patch.dict(a.SCAN["SOURCE_GROUPS"], self.paths),
            patch.object(m, "run_luna", side_effect=post),
            patch.object(a, "checks", return_value=[]),
            patch.object(a, "usage", return_value=None),
            patch.object(a, "topic", return_value=["agent-memory.md"]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def begin(self):
        a.start(self.folder, self.base, self.watermark, "test", self.end)
        return a.load(self.folder / "run.json")

    def finish(self, run):
        a.finish(self.folder, self.base, self.watermark, run, self.approval, "测试报告", "test")

    def test_window_and_report(self):
        run = self.begin()
        self.assertEqual(len(run["sources"]["codex"]["pages"]), 4)
        self.assertEqual(self.calls, ["codex-2", "codex-3", "codex-4", "codex-1"])
        self.assertEqual(self.watermark.read_text(), self.original)
        self.finish(run)
        self.assertIn("超期未审", self.report.read_text())
        self.assertEqual(set(a.cursors(self.watermark.read_text()).values()), {self.end})
        self.assertFalse(self.folder.exists())
        with self.assertRaises(SystemExit):
            self.begin()

    def test_lock(self):
        with a.exclusive(self.base), self.assertRaises(SystemExit), a.exclusive(self.base):
            pass
        self.begin()
        with self.assertRaises(SystemExit):
            self.begin()

    def test_timestamp_tie_and_independent_empty(self):
        run = self.begin()
        self.approval["codex"] = ["codex-1", "codex-2", "codex-4"]
        self.finish(run)
        self.assertEqual(
            a.cursors(self.watermark.read_text()), {"codex": self.end - 5, "claude": self.end}
        )

    def test_missing_source(self):
        (self.base / "claude").rmdir()
        run = self.begin()
        self.finish(run)
        self.assertEqual(a.cursors(self.watermark.read_text())["claude"], self.end - 8 * a.DAY)

    def test_crash_after_report(self):
        run = self.begin()
        atomic = a.atomic

        def crash(p, v):
            if p == self.watermark:
                self.assertTrue(self.report.exists())
                raise OSError("write failed")
            atomic(p, v)

        with patch.object(a, "atomic", side_effect=crash), self.assertRaises(OSError):
            self.finish(run)
        self.assertEqual(self.watermark.read_text(), self.original)
        a.publish(self.folder, self.report, self.watermark, run)
        self.assertFalse(self.folder.exists())

    def test_foreign_change(self):
        run = self.begin()
        self.watermark.write_text(self.original + "\n")
        with self.assertRaises(ValueError):
            self.finish(run)
        self.assertFalse(self.report.exists())

    def test_no_overwrite(self):
        run = self.begin()
        self.report.write_text("其他提交")
        with self.assertRaises(FileExistsError):
            self.finish(run)
        self.assertEqual(self.report.read_text(), "其他提交")
        self.assertEqual(self.watermark.read_text(), self.original)

    def test_failed_call_retry_only_missing(self):
        with patch.object(m, "run_luna", side_effect=RuntimeError("fail")):
            run = self.begin()
        self.assertEqual(a.ready_pages(self.folder, "codex"), set())
        self.approval["codex"] = ["codex-1"]
        with self.assertRaises(ValueError):
            self.finish(run)
        a.deliver(self.folder, run, retry=True)
        self.assertEqual(len(self.calls), 4)
        a.deliver(self.folder, run, retry=True)
        self.assertEqual(len(self.calls), 4)

    def test_missing_receipt(self):
        def incomplete(batch):
            return receipt([p for p in batch if p["id"] != "codex-2"])

        with patch.object(m, "run_luna", side_effect=incomplete):
            run = self.begin()
        self.assertNotIn("codex-2", a.ready_pages(self.folder, "codex"))
        a.deliver(self.folder, run, retry=True)
        self.assertEqual(self.calls, ["codex-2"])

    def test_invalid_page(self):
        for ids in [("p", "p"), ("foreign",)]:
            with self.assertRaises(ValueError):
                m.validate([{"id": "p"}], receipt([{"id": k} for k in ids])[0])

    def test_unicode_roundtrip(self):
        body = "甲\n🌻ab" * 3000
        chunks = list(m.split_text(body, 400))
        self.assertEqual("".join(chunks), body)
        self.assertTrue(all(m.counter()(m.encode(s)) <= 400 for s in chunks))

    def test_scan_error_stops_one_source(self):
        (self.base / "claude" / "broken.jsonl").write_text("{")
        run = self.begin()
        self.finish(run)
        self.assertEqual(
            a.cursors(self.watermark.read_text()), {"codex": self.end, "claude": self.end - 8 * a.DAY}
        )

    def test_reading_and_evidence_are_different(self):
        pages = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        r, _ = receipt(pages)
        r["pages"][1].update(state="未读", gap="中段丢失")
        r["pages"][2].update(gap="未收尾")
        self.assertEqual(m.validate(pages, r), {"a"})
        r["pages"][0]["state"] = "未指定"
        with self.assertRaises(ValueError):
            m.validate(pages, r)

    def test_failed_delivery_cannot_advance(self):
        with patch.object(m, "run_luna", side_effect=RuntimeError("failed")):
            run = self.begin()
        self.finish(run)
        self.assertEqual(a.cursors(self.watermark.read_text())["codex"], self.end - 8 * a.DAY)

    def test_report_failure_leaves_markers(self):
        run = self.begin()
        with patch.object(a.os, "link", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.finish(run)
        self.assertFalse(self.report.exists())
        self.assertEqual(self.watermark.read_text(), self.original)

    def test_tool_and_correction_clues(self):
        events = [
            {
                "epoch": 1,
                "source": {"file": "input", "line": 1},
                "kind": "tool",
                "name": "Skill",
                "preview": '{"skill":"cross-review"}',
            },
            {
                "epoch": 2,
                "source": {"file": "input", "line": 2},
                "kind": "message",
                "role": "user",
                "text": "这里不对",
            },
        ]
        pages, _, signals = m.prepare(
            {"volumes": [{"task": {"id": "t"}, "turns": [events]}]}, "claude", 0, 3
        )
        self.assertIn("cross-review", pages[0]["body"])
        self.assertEqual(len(signals), 2)

    def test_topic_switch(self):
        run = self.begin()
        run["topics"].append("upgrade-audit.md")
        self.approval["blocked"] = ["upgrade-audit.md"]
        self.finish(run)
        self.assertIn("专题｜upgrade-audit.md｜受阻", self.report.read_text())
        self.assertIn("专题｜agent-memory.md｜完成", self.report.read_text())

    def test_interrupted_retry_invalidates_old_approval(self):
        with patch.object(m, "run_luna", side_effect=RuntimeError("offline")):
            run = self.begin()
        a.save(self.folder / "review.json", self.approval)
        original = a.save

        def interrupted(path, data):
            if path.name == "summary.json":
                raise OSError("interrupted after receipts")
            original(path, data)

        with patch.object(a, "save", side_effect=interrupted), self.assertRaises(OSError):
            a.deliver(self.folder, run, retry=True)
        self.assertEqual(len(a.ready_pages(self.folder, "codex")), 4)
        self.assertFalse((self.folder / "review.json").exists())
        self.assertFalse((self.folder / "summary.json").exists())
        with self.assertRaises(ValueError):
            self.finish(run)
        self.assertEqual(self.watermark.read_text(), self.original)

    def test_unknown_route(self):
        val = {
            "provider": "custom",
            "model": a.MODEL,
            "tokens": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 5},
        }
        with patch.object(a, "usage", return_value=val):
            self.assertIn(
                "主审 未知", a.cost({"owner": "test", "initial_usage": val, "usage": []}, "test")
            )

    def test_usage(self):
        self.assertAlmostEqual(
            a.credits(
                {"input_tokens": 524008, "cached_input_tokens": 486818, "output_tokens": 2460}, a.MODEL
            ),
            14.76618,
        )
        self.assertIsNone(a.credits(None, m.MODEL))


class FirstLaunch(unittest.TestCase):
    def test_fresh_progress_is_explicit_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(a, "HERE", Path(tmp)), patch.object(a, "ROOT", Path(tmp)), contextlib.redirect_stdout(io.StringIO()):
            marks = Path(tmp) / "state/audit-watermarks.md"
            with patch.object(sys, "argv", ["audit_runner.py", "status"]):
                a.main()
                self.assertFalse(marks.exists())
            with patch.object(sys, "argv", ["audit_runner.py", "init"]):
                a.main()
                before = marks.read_text()
                self.assertEqual(set(a.cursors(before)), set(a.SOURCES))
                with self.assertRaises(SystemExit):
                    a.main()
                self.assertEqual(marks.read_text(), before)


if __name__ == "__main__":
    unittest.main()
