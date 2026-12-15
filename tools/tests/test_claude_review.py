#!/usr/bin/env python3
"""bin/claude-review 测试：本地假网关，不打真网关。"""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import io
import json
import shutil
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "claude-review"


def load_module():
    loader = importlib.machinery.SourceFileLoader("claude_review", str(SCRIPT))
    spec = importlib.util.spec_from_loader("claude_review", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@unittest.skipUnless(SCRIPT.is_file(), "本机专用 bin/claude-review 未随公开仓提供")
class GatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = load_module()
        self.tmp = Path(tempfile.mkdtemp(prefix="cr-gw-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.material = self.tmp / "material.md"
        self.material.write_text("# 审查任务\n请审查：1+1=2。\n")
        self.requests: list[dict] = []
        self.http_status = 200
        self.reply: dict = {"model": "claude-opus-5-5-x", "stop_reason": "end_turn",
                            "content": [{"type": "text", "text": "审查正文"}],
                            "usage": {"output_tokens": 5}}
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers["Content-Length"]))
                test.requests.append(json.loads(body))
                data = json.dumps(test.reply).encode()
                self.send_response(test.http_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.mod.GATEWAY_URL = f"http://127.0.0.1:{self.server.server_port}/v1/messages"

    def run_main(self, *extra: str) -> tuple[int, dict]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.mod.main(["--material", str(self.material),
                                  "--outdir", str(self.tmp / "out"), *extra])
        return code, json.loads(out.getvalue())

    def test_success(self) -> None:
        code, env = self.run_main("--effort", "high")
        self.assertEqual((code, env["status"], env["exit"]), (0, "ok", 0))
        req = self.requests[0]
        self.assertEqual(req["model"], "claude-opus-5-5")
        self.assertEqual(req["output_config"], {"effort": "high"})
        self.assertIn("1+1=2", req["messages"][0]["content"])
        result = json.loads(Path(env["result_path"]).read_text())
        self.assertEqual(result["result"], "审查正文")
        meta = json.loads(Path(env["meta_path"]).read_text())
        self.assertEqual(meta["status"], "ok")
        self.assertEqual(meta["model_verification"]["actual_model"], "claude-opus-5-5-x")

    def test_http_error(self) -> None:
        self.http_status = 500
        self.reply = {"error": {"message": "boom"}}
        code, env = self.run_main()
        self.assertEqual(code, 7)
        self.assertEqual(env["status"], "failed")
        self.assertNotIn("result_path", env)
        meta = json.loads(Path(env["meta_path"]).read_text())
        self.assertEqual(meta["failure_kind"], "structured_api_error")
        self.assertEqual(meta["http_status"], 500)

    def test_max_tokens_truncation_is_kept(self) -> None:
        self.reply["stop_reason"] = "max_tokens"
        self.reply["content"] = [{"type": "text", "text": "截断的审查正文"}]
        code, env = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(Path(env["result_path"]).read_text())["result"], "截断的审查正文")
        meta = json.loads(Path(env["meta_path"]).read_text())
        self.assertEqual(meta["model_verification"]["stop_reason"], "max_tokens")

    def test_argument_error_envelope(self) -> None:
        for argv in ([], ["--material", str(self.material), "--outdir", str(self.tmp / "o"),
                          "--model", "claude-opus-5"]):
            out = io.StringIO()
            with redirect_stdout(out):
                code = self.mod.main(argv)
            env = json.loads(out.getvalue())
            self.assertEqual((code, env["status"], env["exit"]), (2, "failed", 2))
            self.assertNotIn("run_id", env)
        self.assertEqual(self.requests, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
