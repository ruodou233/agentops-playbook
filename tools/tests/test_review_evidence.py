"""本机适配器离线证据与归档对照，不读真实账号、不调用上游。"""

import io
import json
import os
import runpy
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

R = runpy.run_path(str(Path(__file__).resolve().parents[1] / "review_runtime.py"))
CONFIG = {"TOKENSHENGSHENG_BASE_URL": "https://www.dogapi.cc", "TOKENSHENGSHENG_GEMINI_KEY": "dummy"}


def response(content="ok", annotations=None, finish="stop", **extra):
    return {
        "model": "gemini-4-neon",
        "choices": [
            {"finish_reason": finish, "message": {"content": content, "annotations": annotations}}
        ],
        **extra,
    }


def citation(url):
    return {"type": "url_citation", "url_citation": {"url": url}}


class Evidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "cross-review/archive/test"
        (self.root / "input").write_text("internal brief")
        self.sent = []

    def review(self, replies, role="research", phase="pre", lead="gpt", models="gemini-4-neon"):
        args = R["_shared"]["parse_args"](
            [
                "run",
                "--review-id",
                "test",
                "--role",
                role,
                "--phase",
                phase,
                "--model",
                models,
                "--request",
                str(self.root / "input"),
                "--material",
                str(self.root / "input"),
            ]
        )

        def mock_send(req, **kwargs):
            body = json.loads(req.data)
            self.sent.append(body)
            if "web_search_options" in body:
                reply = replies.pop(0)
                if isinstance(reply, Exception):
                    raise reply
            else:
                reply = response("other role")
            return io.BytesIO(json.dumps(reply).encode())

        with (
            patch.dict(os.environ, {"CROSS_REVIEW_LEAD": lead}),
            patch.dict(R["_shared"], {"load_env": lambda _: CONFIG}),
            patch("urllib.request.urlopen", side_effect=mock_send),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            return R["run"](args, self.root)

    def evidence(self):
        (path,) = self.archive.glob("*-evidence.json")
        self.assertTrue(Path(str(path).replace("-evidence.json", "-prompt.md")).is_file())
        return json.loads(path.read_text())["attempts"]

    def test_link_only_and_forged_heading_are_unverified(self):
        text = "## 检索来源\nhttps://example.com/body-only"
        self.assertEqual(self.review([response(text)], role="all"), 0)
        (row,) = self.evidence()
        self.assertEqual(row["outcome"], "complete")
        self.assertEqual(row["sources"], [])
        self.assertIsNone(row["claims_verified"])
        self.assertEqual(row["search_event"], "unknown")
        self.assertEqual(sum("web_search_options" in x for x in self.sent), 1)
        last = self.sent[-1]["messages"][0]["content"]
        self.assertIn(text, last)
        self.assertIn(row["summary"], last)
        self.assertNotIn("internal brief", json.dumps(row))
        self.assertNotIn("body-only", json.dumps(row))

    def test_citations_without_search_event_are_not_verification(self):
        notes = [
            citation("https://example.org/doc?session=private"),
            citation("https://example.org/doc#x"),
            citation("http://localhost/local"),
            citation("https://example.org/users/customer"),
            citation("https://user:password@example.org"),
            citation("file:///tmp/not-public"),
            {"url_citation": "wrong"},
            None,
        ]
        self.assertEqual(self.review([response(annotations=notes)], lead="gemini"), 0)
        (row,) = self.evidence()
        self.assertTrue(row["same_vendor"])
        self.assertEqual(row["sources"], ["https://example.org/doc"])
        self.assertEqual(row["search_event"], "unknown")
        self.assertIsNone(row["claims_verified"])
        self.assertEqual(row["route"], "dogapi-chat-completions")
        self.assertEqual(row["response_model"], "gemini-4-neon")
        self.assertNotIn("session=", next(self.archive.glob("*output.md")).read_text())

    def test_event_only(self):
        self.review([response(output=[{"type": "web_search_call", "status": "completed"}])])
        (row,) = self.evidence()
        self.assertEqual(row["search_event"], "completed")
        self.assertEqual(row["sources"], [])
        self.assertIsNone(row["claims_verified"])

    def test_uncompleted_tool_request_is_not_an_event(self):
        self.review([response(output=[{"type": "web_search_call", "status": "in_progress"}])])
        self.assertEqual(self.evidence()[0]["search_event"], "unknown")

    def test_attempt_history_on_fallback(self):
        self.assertEqual(
            self.review(
                [
                    URLError(TimeoutError()),
                    response(finish="length"),
                    response(""),
                    response(annotations=[citation("https://example.org/final")]),
                ],
                models="gemini-a,gemini-b,gemini-c,gemini-d",
            ),
            0,
        )
        self.assertEqual(
            [x["outcome"] for x in self.evidence()], ["timeout", "incomplete", "empty", "complete"]
        )
        self.assertEqual(self.evidence()[-1]["requested_model"], "gemini-d")

    def test_malformed_response_preserves_failure(self):
        self.assertEqual(self.review([{"choices": [{}]}]), 1)
        self.assertEqual(self.evidence()[0]["outcome"], "incomplete")
        self.assertEqual(len(list(self.archive.glob("*output.md"))), 0)

    def test_provider_error_cannot_be_rescued_by_url(self):
        body = next(iter(R["_shared"]["ERROR_REPLIES"]))
        self.assertEqual(
            self.review([response(body, annotations=[citation("https://example.org/doc")])], role="all"),
            1,
        )
        self.assertEqual(self.evidence()[0]["outcome"], "provider_error")
        self.assertFalse(list(self.archive.glob("pre-simplification-*")))

    def test_successful_event_and_annotation_do_not_verify_claims(self):
        self.review(
            [
                response(
                    annotations=[citation("https://example.org/doc")],
                    output=[{"type": "web_search_call", "status": "completed"}],
                )
            ]
        )
        (row,) = self.evidence()
        self.assertEqual(row["sources"], ["https://example.org/doc"])
        self.assertEqual(row["search_event"], "completed")
        self.assertIsNone(row["claims_verified"])

    def test_no_extra_calls_for_missing_markers(self):
        self.assertEqual(self.review([response()], models="gemini-a,gemini-b"), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.evidence()[0]["requested_model"], "gemini-a")

    def test_default_mixed_run_forwards_only_research_evidence(self):
        args = R["_shared"]["parse_args"](
            [
                "run",
                "--review-id",
                "test",
                "--phase",
                "pre",
                "--role",
                "all",
                "--request",
                str(self.root / "input"),
                "--material",
                str(self.root / "input"),
            ]
        )

        def send(req, **kw):
            body = json.loads(req.data)
            self.sent.append(body)
            if req.full_url.endswith("/messages"):
                value = {
                    "stop_reason": "end_turn",
                    "content": [{"type": "text", "text": "optimizer text"}],
                }
            elif "web_search_options" in body:
                value = response(
                    "research text", annotations=[citation("https://example.org/help#source")]
                )
            else:
                value = response("simplification")
            return io.BytesIO(json.dumps(value).encode())

        config = dict(CONFIG, TOKENSHENGSHENG_CLAUDE_KEY="dummy")
        with (
            patch.dict(os.environ, {"CROSS_REVIEW_LEAD": "gpt", "CROSS_REVIEW_MODEL": ""}),
            patch.dict(R["_shared"], {"load_env": lambda _: config}),
            patch("urllib.request.urlopen", side_effect=send),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            shared_globals = R["_standard"].func.__globals__
            with patch.dict(shared_globals, {"load_env": lambda _: config}):
                self.assertEqual(R["run"](args, self.root), 0)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(sum("web_search_options" in b for b in self.sent), 1)
        final = self.sent[-1]["messages"][0]["content"]
        self.assertIn("optimizer text", final)
        self.assertIn("research text", final)
        self.assertIn("结构化来源 1 条", final)
        self.assertIn("检索执行未知", final)
        self.assertEqual(self.evidence()[0]["sources"], ["https://example.org/help"])

    def test_post_and_historical_runs(self):
        self.assertEqual(self.review([], phase="post"), 0)
        self.assertFalse(list(self.archive.glob("*evidence.json")))
        self.assertNotIn("web_search_options", self.sent[0])

    def test_two_runs_with_same_id_stay_separate(self):
        self.review([response(annotations=[citation("https://example.org/doc")])])
        self.review([response()])
        files = sorted(self.archive.glob("*-evidence.json"))
        self.assertEqual(len(files), 2)
        self.assertEqual(
            [len(json.loads(f.read_text())["attempts"][0]["sources"]) for f in files], [1, 0]
        )
