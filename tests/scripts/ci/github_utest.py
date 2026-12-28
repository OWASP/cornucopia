import io
import json
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import Mock, patch

from scripts.ci.github import GitHub, NoRedirect, http_error_message, output


class GitHubTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        (root / "event.json").write_text('{"pull_request":{"number":1}}')
        self.environment = patch.dict(
            os.environ,
            {
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_API_URL": "https://api.github.com",
                "GITHUB_RUN_ID": "1",
                "GITHUB_EVENT_PATH": str(root / "event.json"),
                "GITHUB_OUTPUT": str(root / "outputs"),
                "GH_TOKEN": "test-token",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    @patch("scripts.ci.github.build_opener")
    def test_api_request_headers_body_bounds_and_error_handling(self, opener: Mock) -> None:
        github = GitHub()
        response = opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = b'{"ok":true}'
        self.assertEqual(github.repo("statuses/head", "POST", {"state": "pending"}), {"ok": True})
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/owner/repo/statuses/head")
        self.assertEqual(json.loads(request.data), {"state": "pending"})
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        response.read.return_value = b""
        self.assertIsNone(github.request("/endpoint"))
        response.read.return_value = b"x" * (16 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            github.request("/endpoint")
        for endpoint in ["https://evil.test", "//evil.test"]:
            with self.assertRaises(ValueError):
                github.request(endpoint)
        for error in [URLError("unavailable"), HTTPError("https://api.github.com", 403, "denied", Message(), None)]:
            opener.return_value.open.side_effect = error
            with self.assertRaisesRegex(RuntimeError, "GitHub API"):
                github.request("/endpoint")

    def test_insecure_api_and_redirects_are_rejected(self) -> None:
        os.environ["GITHUB_API_URL"] = "http://example.test"
        with self.assertRaises(ValueError):
            GitHub()
        NoRedirect().redirect_request(None, None, 302, "", None, "https://other.test")

    def test_error_message_ignores_unexpected_response_bodies(self) -> None:
        for body, expected in [
            (b'{"message":"denied"}', "denied"),
            (b'{"message":403}', ""),
            (b'["denied"]', ""),
            (b"not json", ""),
            (b'{"message":"\xff"}', ""),
        ]:
            with self.subTest(body=body):
                error = HTTPError("https://api.github.com", 403, "Forbidden", Message(), io.BytesIO(body))
                self.assertEqual(http_error_message(error), expected)

    @patch("scripts.ci.github.build_opener")
    def test_api_errors_report_safe_rate_limit_and_permission_diagnostics(self, opener: Mock) -> None:
        github = GitHub()
        cases = [
            (
                b'{"message":"API rate limit exceeded for 192.0.2.1."}',
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "12345"},
                "primary rate limit",
                "reset=12345",
            ),
            (
                b'{"message":"You have exceeded a secondary rate limit."}',
                {"Retry-After": "60"},
                "secondary rate limit",
                "retry-after=60",
            ),
            (
                b'{"message":"Resource not accessible by integration"}',
                {},
                "resource not accessible by integration",
                None,
            ),
            (b'{"message":"test-token\\nmalicious"}', {"Retry-After": "1\ninjected"}, None, None),
            (b"not json", {}, None, None),
        ]
        for body, headers, reason, detail in cases:
            with self.subTest(body=body):
                message = Message()
                for key, value in headers.items():
                    message[key] = value
                opener.return_value.open.side_effect = HTTPError(
                    "https://api.github.com", 403, "Forbidden", message, io.BytesIO(body)
                )
                with self.assertRaises(RuntimeError) as raised:
                    github.request("/endpoint?secret=hidden")
                text = str(raised.exception)
                self.assertIn("HTTP 403", text)
                if reason:
                    self.assertIn(reason, text)
                if detail:
                    self.assertIn(detail, text)
                self.assertNotIn("test-token", text)
                self.assertNotIn("injected", text)
                self.assertNotIn("secret", text)

    @patch.object(GitHub, "repo")
    def test_pagination_requires_complete_lists(self, repo: Mock) -> None:
        github = GitHub()
        repo.side_effect = [[{"id": 1}] * 100, [{"id": 2}]]
        self.assertEqual(len(github.pages("pulls?state=open")), 101)
        self.assertIn("&per_page=100&page=2", repo.call_args.args[0])
        repo.side_effect = None
        repo.return_value = {}
        with self.assertRaises(ValueError):
            github.pages("pulls")
        repo.return_value = [{}] * 100
        with self.assertRaisesRegex(ValueError, "pagination limit"):
            github.pages("pulls")

    @patch.object(GitHub, "request")
    def test_status_pull_request_and_review_queries(self, request: Mock) -> None:
        github = GitHub()
        github.status("head", "context", "pending", "description")
        self.assertEqual(request.call_args.args[2]["target_url"], github.run_url)
        request.return_value = {"number": 1}
        self.assertEqual(github.pull_request(1)["number"], 1)
        request.return_value = []
        with self.assertRaises(ValueError):
            github.pull_request(1)
        request.return_value = {"data": {"repository": {"pullRequest": {"reviewDecision": "APPROVED"}}}}
        self.assertEqual(github.review_state(1)["reviewDecision"], "APPROVED")
        request.return_value = {"errors": [{"message": "failed"}]}
        with self.assertRaises(RuntimeError):
            github.review_state(1)
        request.return_value = {"data": {"repository": {"pullRequest": None}}}
        with self.assertRaises(ValueError):
            github.review_state(1)

    def test_outputs_are_single_line_and_keep_json_booleans(self) -> None:
        output("allowed", True)
        output("items", [1, 2])
        output("sha", "abc")
        self.assertEqual(Path(os.environ["GITHUB_OUTPUT"]).read_text(), "allowed=true\nitems=[1,2]\nsha=abc\n")
        with self.assertRaises(ValueError):
            output("bad", "one\ninjected=two")
