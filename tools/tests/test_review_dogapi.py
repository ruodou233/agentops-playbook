"""离线验证 DogAPI 的 Gemini 聊天接口和检索标记。"""
import io
import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

review = runpy.run_path(str(Path(__file__).resolve().parents[1] / "review_runtime.py"))


class DogAPI(unittest.TestCase):
    def invoke(self, search, finish="stop"):
        reply = {"choices": [{"finish_reason": finish, "message": {"content": "ok"}}]}
        config = "TOKENSHENGSHENG_BASE_URL=https://www.dogapi.cc\nTOKENSHENGSHENG_GEMINI_KEY=dummy"
        with patch.object(Path, "read_text", return_value=config), patch(
            "urllib.request.urlopen", return_value=io.BytesIO(json.dumps(reply).encode())
        ) as send:
            result = review["call_provider"]("test", "gemini-4-neon", "low", search)
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, "https://www.dogapi.cc/v1/chat/completions")
        self.assertEqual(req.get_header("Authorization"), "Bearer dummy")
        self.assertEqual("web_search_options" in json.loads(req.data), search)
        return result

    def test_research(self):
        self.assertEqual(self.invoke(True), ("ok", 0))

    def test_truncation(self):
        self.assertEqual(self.invoke(False, "length"), ("", 1))
