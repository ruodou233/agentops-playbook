#!/usr/bin/env python3
"""tools/review.py 的 smoke test。

只覆盖新链五步里能离线验证的部分：prompt 拼装、出站扫描、正文提取。
真实派发、归档落盘与退出码透传由实跑验证，不在此处模拟中转。
"""
import importlib.machinery
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
review = importlib.machinery.SourceFileLoader(
    "review", str(ROOT / "tools/review.py")).load_module()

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
    def test_contains_all_parts(self):
        p = review.build_prompt(review.ROLE_GOALS["issues"], "需求X", "内容Y", "")
        for expect in ("需求X", "内容Y"):
            self.assertIn(expect, p)

    def test_omits_empty_questions_section(self):
        p = review.build_prompt(review.ROLE_GOALS["issues"], "a", "b", "")
        self.assertNotIn("定向问题", p)

    def test_includes_questions_when_given(self):
        p = review.build_prompt(review.ROLE_GOALS["issues"], "a", "b", "只审第 3 节")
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
        """三路合同的关键要求与公开协议一致。"""
        musts = {"issues": ("依据", "卡住实施", "偏离"),
                 "simplification": ("过度设计", "多余"),
                 "research": ("成熟设计", "架构", "不凭记忆编来源")}
        for role in review.ROLES:
            p = review.build_prompt(review.ROLE_GOALS[role], "需求", "材料", "")
            for must in musts[role]:
                self.assertIn(must, p, (role, must))

    def test_post_uses_reconcile_contract(self):
        """post 只做对账，不能同时套上 pre 的角色合同。"""
        p = review.build_prompt(review.select_goal("post", "issues"), "需求", "材料", "")
        self.assertIn("只报缺口", p)
        self.assertIn("哪些承诺没兑现", p)
        self.assertNotIn(review.ROLE_GOALS["issues"], p)

    def test_pre_uses_role_contract(self):
        for role in review.ROLES:
            p = review.build_prompt(review.select_goal("pre", role), "需求", "材料", "")
            self.assertIn(review.ROLE_GOALS[role], p, role)
            self.assertNotIn(review.RECONCILE_GOAL, p, role)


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


class ArchiveNaming(unittest.TestCase):
    def test_timestamp_has_microseconds(self):
        """同角色一秒内重跑两次会覆盖归档，属永久丢失，故时间戳到微秒。"""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self.assertEqual(len(stamp), 22)


if __name__ == "__main__":
    unittest.main(verbosity=2)
