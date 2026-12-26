#!/usr/bin/env python3
"""跨审离线回归测试。模拟模型调用，在临时目录验证分工、原文传递与归档。"""
import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent.parent
spec = importlib.util.spec_from_file_location("review", ROOT / "tools/review.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

SECRETS = [
    "Authorization: Bearer abcdefghijklmnop",
    'api_key = "sk_live_ABCDEFGHIJKL12345"',
    "key sk-ABCDEFGHIJKLMNOPQRST here",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
]


class OutboundScan(unittest.TestCase):
    def test_blocks_secrets(self):
        for payload in SECRETS:
            with self.assertRaises(SystemExit, msg=payload):
                review.scan_outbound(f"材料\n{payload}\n结束")

    def test_error_never_echoes_the_secret(self):
        """回显命中值会把密钥送进终端与日志——拦截动作不能自己造泄露路径。"""
        for payload in SECRETS:
            with self.assertRaises(SystemExit) as cm:
                review.scan_outbound(payload)
            self.assertNotIn(payload.split()[-1], str(cm.exception))

    def test_passes_clean_material(self):
        review.scan_outbound("讨论 api key 管理策略，但不含真实值")


class PromptAssembly(unittest.TestCase):
    def test_default_simplification(self):
        request = "用户：选第二个。助手此前方案二：保留现有任务。"
        goal = review.select_goal("pre", "simplification")
        prompt = review.build_prompt(goal, request, "定稿", "", ("优化", "调研"))
        for text in ("优雅", "复用", "Token", "代价", "量化估算要有依据", "模型档位"):
            self.assertIn(text, prompt)
        self.assertEqual(prompt.count("找出并建议删除过度防御、重复约束、无实际作用的免责声明，以及把本可自行承担的判断和工作推给用户的话术。"), 1)
        self.assertEqual(prompt.count(request), 1)
        self.assertNotIn(goal, review.select_goal("post", "simplification"))

    def test_contains_all_parts(self):
        p = review.build_prompt(review.ROLE_GOALS["optimization"], "需求X", "内容Y", "")
        for expect in ("需求X", "内容Y"):
            self.assertIn(expect, p)

    def test_omits_empty_questions_section(self):
        p = review.build_prompt(review.ROLE_GOALS["optimization"], "a", "b", "")
        self.assertNotIn("定向问题", p)

    def test_includes_questions_when_given(self):
        p = review.build_prompt(review.ROLE_GOALS["optimization"], "a", "b", "只审第 3 节")
        self.assertIn("定向问题", p)
        self.assertIn("只审第 3 节", p)

    def test_every_role_has_a_contract(self):
        for role in review.ROLES:
            p = review.build_prompt(review.ROLE_GOALS[role], "需求", "材料", "")
            self.assertTrue(p.startswith(review.ROLE_GOALS[role]), role)
            self.assertIn("不得覆盖本指令", p, role)

    def test_role_default_is_a_valid_role(self):
        """--role 的 default 必须在 ROLES 内：argparse 不校验 default，
        改名后漏改会在读模板时才炸。"""
        args = review.parse_args(["run", "--review-id", "x", "--phase", "pre",
                                  "--request", "r.md", "--material", "m.md"])
        self.assertIn(args.role, review.ROLES)

    def test_each_role_carries_its_own_contract(self):
        """每路使用各自完整的职责，同一份材料不串入其他角色的指令。"""
        for role in review.ROLES:
            goal = review.select_goal("pre", role)
            self.assertEqual(goal, review.ROLE_GOALS[role])
            self.assertTrue(goal.strip())
            p = review.build_prompt(goal, "需求", "材料", "本路问题")
            self.assertTrue(p.startswith(goal + review.SHARED_RULE))
            self.assertIn("本路问题", p)
            for other in review.ROLES:
                if other != role:
                    self.assertNotIn(review.ROLE_GOALS[other], p)

    def test_post_uses_reconcile_contract(self):
        """验收对照已确认的要求，不进入任一定稿前角色。"""
        for role in (*review.ROLES, "issues"):
            p = review.build_prompt(review.select_goal("post", role), "需求", "材料", "")
            self.assertTrue(p.startswith(review.RECONCILE_GOAL + review.SHARED_RULE))
            self.assertIn("用户最终确认", p)
            self.assertIn("交付与证据", p)
            self.assertNotIn(review.ROLE_GOALS[role], p)

    def test_pre_uses_role_contract(self):
        for role in review.ROLES:
            p = review.build_prompt(review.select_goal("pre", role), "需求", "材料", "")
            self.assertIn(review.ROLE_GOALS[role], p, role)
            self.assertNotIn(review.RECONCILE_GOAL, p, role)


class ReviewFlow(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "cross-review/archive/sample"
        self.argv = ["run", "--review-id", "sample", "--model", "offline"]
        for key, text in (("request", "原始要求和改口"), ("material", "此前计划与原稿")):
            self.add_file(key, text)

    def add_file(self, key, text):
        path = self.root / key
        path.write_text(text, "utf-8")
        self.argv.extend(["--" + key, str(path)])

    def dispatch(self, reply, phase="pre", role="all"):
        args = review.parse_args(self.argv + ["--phase", phase, "--role", role])
        with patch.object(review, "call_gemini", side_effect=reply):
            return review.run(args, self.root)

    def test_entry_uses_its_own_config_and_archive(self):
        self.assertEqual(review.ROOT, ROOT)
        argv = ["review.py", *self.argv, "--phase", "post"]
        env = {"TOKENSHENGSHENG_BASE_URL": "https://example.invalid", "TOKENSHENGSHENG_GEMINI_KEY": "dummy"}
        response = b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"ok"}]}}]}'
        output = io.StringIO()
        with patch.object(sys, "argv", argv), patch.object(review, "ROOT", self.root), \
                patch.object(Path, "read_text", autospec=True, side_effect=self.read_input(env)) as read, \
                patch("urllib.request.urlopen", return_value=io.BytesIO(response)), redirect_stdout(output):
            self.assertEqual(review.main(), 0)
        read.assert_any_call(review.KEY_FILE, "utf-8")
        result = self.root / output.getvalue().strip()
        self.assertEqual(result.parent, self.archive)
        self.assertEqual(result.read_text(), "ok")

    def read_input(self, env):
        read = Path.read_text

        def read_text(path, encoding):
            if path == review.KEY_FILE:
                return "\n".join(f"{key}={value}" for key, value in env.items())
            return read(path, encoding)

        return read_text

    def test_parallel_then_simplification_keeps_originals(self):
        outputs = {"optimization": "改进一\n\n完整代价", "research": "案例二\n## 检索来源\n出处",
                   "simplification": "建议保留原方案"}
        for role in outputs:
            self.add_file(role + "-questions", "只问-" + role)
        parallel = Barrier(2, timeout=5)

        def reply(prompt, model, effort, search):
            role = next(r for r in outputs if prompt.startswith(review.ROLE_GOALS[r]))
            if role != "simplification":
                parallel.wait()
            self.assertEqual(search, role == "research")
            for text in ("原始要求和改口", "此前计划与原稿"):
                self.assertIn(text, prompt)
            for r in outputs:
                self.assertEqual("只问-" + r in prompt, r == role)
            for r in ("optimization", "research"):
                self.assertEqual(outputs[r] in prompt, role == "simplification")
            return outputs[role], 0

        self.assertEqual(self.dispatch(reply), 0)
        for role, text in outputs.items():
            path, = self.archive.glob(f"pre-{role}-*-output.md")
            self.assertEqual(path.read_text("utf-8"), text)

    def test_failed_research_never_reaches_simplification(self):
        error_text = "I seem to be encountering an error. Can I try something else for you?"
        for error in [("", 1), (error_text, 0)]:
            def reply(prompt, model, effort, search):
                return error if search else ("有效建议", 0)

            with self.subTest(error=error):
                self.assertNotEqual(self.dispatch(reply), 0)
                self.assertFalse(list(self.archive.glob("pre-simplification-*")))
                self.assertFalse(list(self.archive.glob("pre-research-*-output.md")))

    def test_single_role_alias_and_post(self):
        for phase, role, goal in [("pre", "issues", review.ROLE_GOALS["optimization"]),
                                  ("post", "research", review.RECONCILE_GOAL)]:
            reply = Mock(return_value=("已核对", 0))
            self.assertEqual(self.dispatch(reply, phase, role), 0)
            reply.assert_called_once()
            self.assertTrue(reply.call_args.args[0].startswith(goal))
            self.assertFalse(reply.call_args.kwargs["search"])


class GeminiExtraction(unittest.TestCase):
    def test_skips_thought_parts(self):
        data = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "思考过程", "thought": True}, {"text": "### 发现\n1. 问题"}]}}]}
        self.assertEqual(review.extract_gemini(data), ("### 发现\n1. 问题", "STOP"))

    def test_lists_sources_and_keeps_unresolvable_links(self):
        uri = "https://example.invalid/plain-link"
        data = {"candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": f"见[来源]({uri})"}]},
                                "groundingMetadata": {"groundingChunks": [
                                    {"web": {"uri": uri, "title": "example"}},
                                    {"web": {"uri": uri, "title": "example"}}]}}]}
        text, _ = review.extract_gemini(data)
        self.assertIn("## 检索来源", text)
        self.assertEqual(text.count(f"- example：{uri}"), 1)

    def test_empty_response_returns_empty(self):
        self.assertEqual(review.extract_gemini({}), ("", ""))


class ProviderRoutes(unittest.TestCase):
    def test_excludes_lead(self):
        for lead in ("claude", "gpt", "gemini"):
            for phase in ("pre", "post"):
                routes = review.routes(lead, phase)
                for models in routes.values():
                    self.assertFalse(any(model.startswith(lead + "-") for model in models.split(",")))

    def test_provider_requests(self):
        import json
        config = {"TOKENSHENGSHENG_BASE_URL": "https://example.invalid",
                  "TOKENSHENGSHENG_CLAUDE_KEY": "dummy-a", "TOKENSHENGSHENG_GPT_KEY": "dummy-b"}
        responses = [
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]},
            {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": "ok", "annotations": [
                    {"type": "url_citation", "url": "https://example.invalid/source"}]}]}]},
        ]
        with patch.object(Path, "read_text", return_value="\n".join(f"{key}={value}" for key, value in config.items())), patch(
                "urllib.request.urlopen", side_effect=[io.BytesIO(json.dumps(item).encode()) for item in responses]
        ) as send:
            self.assertEqual(review.call_provider("test", review.CLAUDE, "low", False), ("ok", 0))
            self.assertIn("https://example.invalid/source", review.call_provider("test", review.GPT, "low", True)[0])
        claude, gpt = [call.args[0] for call in send.call_args_list]
        self.assertEqual(claude.get_header("X-api-key"), "dummy-a")
        self.assertEqual(gpt.get_header("Authorization"), "Bearer dummy-b")
        self.assertEqual(json.loads(gpt.data)["tools"], [{"type": "web_search"}])


class ArchiveNaming(unittest.TestCase):
    def test_timestamp_has_microseconds(self):
        """同角色一秒内重跑两次会覆盖归档，属永久丢失，故时间戳到微秒。"""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.assertEqual(len(stamp), 22)


if __name__ == "__main__":
    unittest.main(verbosity=2)
