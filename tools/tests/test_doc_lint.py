import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("doc_lint", Path(__file__).resolve().parents[1] / "doc-lint.py")
lint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lint)


class WorkBuddyHealthTest(unittest.TestCase):
    def setUp(self):
        self.report = {
            "schema": 1, "version": "5.13.2", "failures": 0, "modified_at": "2026-01-01T00:00:00Z",
            "compile": {"total": 353, "failed": 0, "engine": "nunjucks", "broken_includes": 0},
            "required": {"total": 26, "missing": []},
            "config": {"missing": [], "unreviewed": [], "pending": 0},
            "sample": {"stale": False, "started_at": "2026-01-02T00:00:00Z",
                       "latest_complete_at": "2026-01-02T00:00:00Z",
                       "truncated": False, "system_chars": 123, "marker_hits": []},
        }

        self.report["plan_guard"] = {"checked": 6, "with_guard": 6}
        self.report["modes"] = {}
        for mode in ("ask", "plan", "craft", "expert"):
            entries = {}
            for kind in ("work", "code", "design"):
                for root in ("bundle/resources/plugins/workbuddy-builtin/welcomemode/", "cache/welcomemode-"):
                    entries[root + kind + "/prompt.tpl"] = {
                        "present": ["files", "mode", "read_only", "skills", "install", "tools", "design_tools"]}
            entries[f"bundle/resources/templates/workbuddy-{mode}-coding-prompt.tpl"] = {
                "present": ["ClawMemory_2", "ClawMemory_3"]}
            self.report["modes"][mode] = entries

        self.report["modes"]["plan"]["prompt:system-reminder-planmode"] = {"conditional": ["plan_guard"]}

    def health(self, code=0, stdout=None):
        r = subprocess.CompletedProcess([], code, json.dumps(self.report) if stdout is None else stdout, "")
        with patch.object(Path, "is_file", return_value=True), patch.object(Path, "is_dir", return_value=True), \
                patch.object(subprocess, "run", return_value=r) as run:
            wb = lint.workbuddy_health()
        run.assert_called_once()
        self.assertIn("--json", run.call_args.args[0])
        return wb

    def test_unexpected_exit_and_absent_result(self):
        for code, output, expected in [(1, "", "无有效结构化结果"), (2, None, "异常退出 2"),
                                       (0, "{}", "无有效结构化结果"), (-9, "", "异常退出 -9"),
                                       (0, "系统消息 1 条，共 388 字符", "无有效结构化结果")]:
            wb = self.health(code, output)
            self.assertIn(expected, wb["notice"])
            self.assertNotIn("baseline", wb)

    def test_timeout_does_not_abort_lint(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(Path, "is_dir", return_value=True), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("verify", 360)):
            self.assertIn("超时", lint.workbuddy_health()["notice"])

    def test_verify_failure_is_readable_without_promoting_sample(self):
        self.report["failures"] = 2
        self.report["config"].update(pending=49, unreviewed=["one", "two"])
        self.report["required"]["missing"] = ["ClawMemory_1"]
        self.report["sample"].update(stale=True, truncated=True)
        wb = self.health(1)
        for part in ("编译通过 353 段", "ClawMemory_1", "49 个待写对象", "2 项未审", "早于修改、截断"):
            self.assertIn(part, wb["notice"])
        self.assertNotIn("baseline", wb)

    def test_mode_gap_alert_even_if_legacy_verify_passed(self):
        self.report["modes"]["plan"]["cache/welcomemode-work/prompt.tpl"]["present"].remove("skills")
        self.assertIn("缓存入口待核", self.health()["notice"])
        self.report["version"] = "unknown"
        self.assertIn("新版本模式待核", self.health()["notice"])

    def test_bad_modes_do_not_replace_valid_baseline(self):
        for key, changes in [("plan_guard", {"with_guard": 2}), ("compile", {"engine": "tags"}),
                             ("config", {"unreviewed": ["new"]})]:
            with patch.dict(self.report[key], changes):
                wb = self.health()
                self.assertNotIn("baseline", wb)
                if key == "plan_guard":
                    self.assertIn("计划权限提示待核（2/6）", wb["notice"])

    def test_no_unreliable_samples(self):
        for changes, reason in [({"stale": True}, "早于修改"), ({"truncated": True}, "截断"),
                                ({"stale": None}, "时间未知"), ({"system_chars": None}, "无有效系统消息")]:
            with patch.dict(self.report["sample"], changes):
                wb = self.health()
                self.assertIn(reason, wb["notice"])
                self.assertNotIn("baseline", wb)
        self.report["sample"] = None
        self.assertIn("无样本", self.health()["notice"])

    def test_save_once_repeat_recovery_and_delta(self):
        def save(wb):
            out = io.StringIO()
            with patch.object(lint, "workbuddy_health", return_value=wb) as verify, \
                    patch.object(lint, "scope_files", return_value=[]), \
                    patch("sys.argv", ["doc-lint.py", "--save"]), contextlib.redirect_stdout(out):
                lint.main()
            verify.assert_called_once()
            return out.getvalue(), lint.last_snapshot()

        with tempfile.TemporaryDirectory() as folder, patch.object(lint, "STATE", Path(folder) / "state.jsonl"), \
                patch.object(lint, "REPO", Path(folder)), patch.object(lint, "HOME", Path(folder)):
            lint.STATE.write_text(json.dumps({"date": "legacy", "items": {lint.WB_ITEM: 388}}) + "\n")
            out, state = save(self.health())
            self.assertNotIn("-265", out)
            self.assertEqual(state["items"][lint.WB_ITEM], 123)
            self.report["sample"]["stale"] = True
            out, state = save(self.health())
            self.assertIn("  - WorkBuddy", out)
            self.assertNotIn(lint.WB_ITEM, state["items"])
            self.assertEqual(state["workbuddy"]["baseline"]["chars"], 123)
            out, _ = save(self.health())
            self.assertNotIn("  - WorkBuddy", out)
            self.assertIn("运行效果未知", out)
            self.report["sample"].update(stale=False, system_chars=140)
            out, _ = save(self.health())
            self.assertIn("（+17）", out)
            self.assertIn("校验已恢复", out)


if __name__ == "__main__":
    unittest.main()
