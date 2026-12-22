"""离线检查同一执行器在两种会审模式下发出的请求及回执。"""

import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
local = runpy.run_path(str(ROOT / "tools/review_runtime.py"))
shared = local["_shared"]
impl = local["run"].__globals__


class ReviewModes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "cross-review/archive"
        self.home = self.root / "account"
        self.home.mkdir()
        self.catalog = self.home / "models_cache.json"
        self.catalog.write_text(json.dumps({"models": [
            dict(slug="gpt-unusable", visibility="list", supported_in_api=False, priority=0),
            dict(slug="gpt-8-hidden", visibility="hide", supported_in_api=True, priority=0),
            dict(slug="gpt-6-luna", visibility="list", supported_in_api=True, priority=1),
            dict(slug="gpt-7-best", visibility="list", supported_in_api=True, priority=2, description="Our most capable model")]}))
        catalog = patch.dict(impl, native_models=lambda: json.loads(self.catalog.read_text())["models"])
        catalog.start()
        self.addCleanup(catalog.stop)
        self.material = self.root / "material"
        self.material.write_text("本轮原始材料")
        self.diff = self.root / "diff"
        self.diff.write_text("实际交付差异")
        env = patch.dict(os.environ, {"CROSS_REVIEW_LEAD": "gpt", "CODEX_HOME": str(self.home)}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def args(self, name, phase="pre", *more):
        return shared["parse_args"](["run", "--phase", phase, "--review-id", name,
                                    "--request", str(self.material), "--material", str(self.material),
                                    "--effort", "medium", *more])

    def test_same_inputs_different_routes(self):
        for phase in ("pre", "post"):
            messages = {}
            for mode in ("internal", "cross"):
                name = f"{phase}-{mode}"
                barrier = Barrier(2, timeout=3)
                seen = {}
                def send(prompt, model, effort, search):
                    meta = shared["CURRENT_CALL"].get()
                    role = meta["role"]
                    seen[role] = prompt
                    self.assertEqual(meta["mode"], mode)
                    self.assertEqual(effort, "medium")
                    self.assertEqual(search, role == "research")
                    saved = self.archive / name / meta["prompt_file"]
                    self.assertEqual(saved.read_bytes(), prompt.encode())
                    if mode == "internal":
                        self.assertEqual(model, "gpt-7-best" if phase == "pre" else "gpt-6.3-astra")
                    else:
                        self.assertFalse(model.startswith("gpt-"))
                    if role in ("research", "optimization"):
                        barrier.wait()
                    elif role == "simplification":
                        for expected in ("output-optimization", "output-research", "本机调研记录"):
                            self.assertIn(expected, prompt)
                        self.assertNotIn("同厂补位", prompt)
                    else:
                        self.assertIn("实际交付差异", prompt)
                        self.assertIn(shared["RECONCILE_GOAL"], prompt)
                    return "output-" + role, 0
                args = self.args(name, phase, "--mode", mode, "--diff", str(self.diff))
                with patch.dict(impl, call_provider=send, call_internal=send):
                    self.assertEqual(local["run"](args, self.root), 0)
                expected = set(shared["ROLES"]) if phase == "pre" else {"reconcile"}
                self.assertEqual(set(seen), expected)
                calls = list((self.archive / name).glob("*-calls.json"))
                self.assertEqual(len(calls), len(expected))
                for path in calls:
                    call, = json.loads(path.read_text())
                    self.assertEqual((call["ok"], call["mode"]), (True, mode))
                if phase == "pre":
                    record, = (self.archive / name).glob("*-evidence.json")
                    self.assertEqual(json.loads(record.read_text())["attempts"][0]["same_vendor"],
                                     mode == "internal")
                messages[mode] = seen
            self.assertEqual(messages["internal"], messages["cross"])

    def test_no_gateway_or_overrides_on_failure(self):
        with patch.dict(os.environ, CROSS_REVIEW_MODEL="gemini-bad", CROSS_REVIEW_GPT="gpt-1",
                        CROSS_REVIEW_LEAD="invalid"):
            args = self.args("clean", "pre", "--mode", "internal")
            def failed(prompt, model, effort, search):
                self.assertEqual(model, "gpt-7-best")
                return ("", 1) if search else ("ok", 0)
            with patch.dict(impl, call_internal=failed, call_provider=self.fail, call_gemini=self.fail):
                self.assertNotEqual(local["run"](args, self.root), 0)
        self.assertFalse(list((self.archive / "clean").glob("*simplification*")))
        with self.assertRaises(SystemExit):
            shared["run"](args, self.root)

    def test_default_must_be_unambiguous(self):
        args = self.args("choice", "pre", "--mode", "internal")
        self.assertEqual(local["internal_model"](args), "gpt-7-best")
        rows = impl["native_models"]()
        rows[2]["description"] = "most capable"
        with patch.dict(impl, native_models=lambda: rows):
            with self.assertRaises(SystemExit):
                local["internal_model"](args)

    def test_catalog_unavailable_and_explicit_model(self):
        self.catalog.unlink()
        with self.assertRaises(SystemExit):
            local["internal_model"](self.args("fail", "pre", "--mode", "internal"))
        args = self.args("given", "pre", "--mode", "internal", "--model=gpt-6.3-astra")
        self.assertEqual(local["internal_model"](args), "gpt-6.3-astra")
        self.assertEqual(local["internal_model"](self.args("post", "post", "--mode", "internal")),
                         "gpt-6.3-astra")
        with self.assertRaises(SystemExit):
            self.args("no", "pre", "--mode", "internal", "--model", "gpt-6.3-astra,gemini-4-neon")

    def test_legacy_role_single_and_explicit_mode(self):
        old = self.args("old", "post")
        self.assertEqual(old.mode, "cross")
        self.assertEqual(self.args("old").role, "optimization")
        self.assertEqual(self.args("cross", "pre", "--mode", "cross").role, "all")
        with patch.dict(impl, call_provider=lambda *a, **kw: ("ok", 0), call_internal=self.fail):
            self.assertEqual(local["run"](old, self.root), 0)
        with patch.dict(impl, call_internal=lambda *a, **kw: ("ok", 0), call_provider=self.fail):
            self.assertEqual(local["run"](self.args("only", "pre", "--mode", "internal",
                                                   "--role", "research"), self.root), 0)
        self.assertEqual(len(list((self.archive / "only").glob("*output.md"))), 1)

    def test_native_isolation_and_web(self):
        fakecli = self.root / ".local/bin/codex"
        fakecli.parent.mkdir(parents=True)
        fakecli.touch()
        (self.home / "auth.json").write_text("fixture")
        folders = set()
        def call(cmd, **kw):
            wd = kw["cwd"]
            folders.add(wd)
            self.assertFalse(any(wd.iterdir()))
            self.assertNotIn("CROSS_REVIEW_MODEL", kw["env"])
            self.assertNotIn("OPENAI_API_KEY", kw["env"])
            self.assertNotEqual(kw["env"]["HOME"], str(self.root))
            self.assertEqual([p.name for p in Path(kw["env"]["CODEX_HOME"]).iterdir()], ["auth.json"])
            for flag in ("--ephemeral", "--ignore-user-config", "--no-subagents",
                         "project_doc_max_bytes=0", "shell_tool", "plugins", "apps", "memories"):
                self.assertIn(flag, cmd)
            self.assertIn('default_permissions="review"', cmd)
            self.assertIn('permissions.review.filesystem={":minimal"="read",":workspace_roots"="read"}', cmd)
            self.assertIn("permissions.review.network.enabled=false", cmd)
            for f in ("view_image", "image_generation", "computer_use"):
                self.assertEqual(cmd[cmd.index(f)-1], "--disable")
            is_search = kw["input"].startswith(shared["ROLE_GOALS"]["research"])
            self.assertIn('web_search="live"' if is_search else 'web_search="disabled"', cmd)
            self.assertNotIn(kw["input"], cmd)
            Path(cmd[cmd.index("-o")+1]).write_text("answer")
            items = [{"type": "thread.started", "thread_id": "session-1"}]
            if is_search:
                items.append({"type": "item.started", "item": {"type": "tool_call", "id": "e1", "tool": "exec"}})
                items.append({"type": "item.completed", "item": {"type": "web_search",
                              "query": "not-to-be-retained",
                              "results": [{"url":"https://example.org/post?ref=private"},
                                          {"url":"https://example.org/post#part"},
                                          {"url":"http://localhost/test"}]}})
                items.append({"type": "item.completed", "item": {"type": "tool_call", "id": "e1", "tool": "exec"}})
            items.append({"type": "turn.completed", "usage": {"output_tokens": 17}})
            return subprocess.CompletedProcess(cmd, 0, "\n".join(map(json.dumps, items)), "")
        with patch.object(Path, "home", return_value=self.root), patch.object(subprocess, "run", side_effect=call):
            self.assertEqual(local["run"](self.args("native", "pre", "--mode", "internal"), self.root), 0)
        self.assertEqual(len(folders), 3)
        self.assertFalse(any(p.exists() for p in folders))
        report, = (self.archive / "native").glob("*evidence.json")
        row, = json.loads(report.read_text())["attempts"]
        self.assertEqual(row["search_event"], "completed")
        self.assertNotIn("not-to-be-retained", report.read_text())
        self.assertEqual(row["sources"], ["https://example.org/post"])

    def test_web_envelope_must_contain_search(self):
        cli = self.root / ".local/bin/codex"
        cli.parent.mkdir(parents=True)
        cli.touch()
        (self.home / "auth.json").touch()
        wrapper = {"type": "tool_call", "tool": "exec", "id": "e1"}
        for search, web, end, expected in [(True, True, True, 0), (True, False, True, 1),
                                          (True, True, False, 1), (False, True, True, 1)]:
            def run(cmd, **kw):
                Path(cmd[cmd.index("-o")+1]).write_text("done")
                rows = [{"type": "item.started", "item": wrapper}]
                if web:
                    rows.append({"type": "item.completed", "item": {"type": "web_search"}})
                if end:
                    rows.append({"type": "item.completed", "item": wrapper})
                rows.append({"type": "turn.completed"})
                return subprocess.CompletedProcess(cmd, 0, "\n".join(map(json.dumps, rows)), "")
            with patch.object(Path, "home", return_value=self.root), patch.object(subprocess, "run", side_effect=run):
                self.assertEqual(local["call_internal"]("test", "gpt-6.3-astra", "low", search)[1], expected)

    def test_failed_native_is_not_a_success(self):
        cli = self.root / ".local/bin/codex"
        cli.parent.mkdir(parents=True)
        cli.touch()
        (self.home / "auth.json").touch()
        for status, kind in [(0, "web_search"), (0, "command_execution"), (1, "agent_message")]:
            def call(cmd, **kw):
                Path(cmd[cmd.index("-o")+1]).write_text("partial")
                event = {"type": "item.completed", "item": {"type": kind}}
                return subprocess.CompletedProcess(cmd, status, json.dumps(event)+'\n{"type":"turn.completed"}', "")
            with patch.object(Path, "home", return_value=self.root), patch.object(subprocess, "run", side_effect=call):
                self.assertNotEqual(local["call_internal"]("test", "gpt-6.3-astra", "low", False)[1], 0)
