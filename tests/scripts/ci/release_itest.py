import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch
from urllib.parse import urlparse
from urllib.request import Request

from scripts.ci import release
from scripts.ci.github import GitHub


@unittest.skipUnless(shutil.which("git"), "Git is required for release integration tests")
class ReleaseIntegrationTest(unittest.TestCase):
    def git(self, *args: str) -> str:
        return subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "-c",
                "commit.gpgsign=false",
                "-c",
                f"core.hooksPath={self.root / 'disabled-hooks'}",
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()

    def git_response(self, endpoint: str, method: str, data: dict[str, Any]) -> Any:
        if endpoint.startswith("git/matching-refs/tags/"):
            tag = endpoint.removeprefix("git/matching-refs/tags/")
            ref_name = f"refs/tags/{tag}"
            ref = subprocess.run(
                ["git", "-C", str(self.root), "show-ref", "--verify", "--hash", ref_name],
                capture_output=True,
                text=True,
                timeout=30,
            )
            return (
                [] if ref.returncode else [{"ref": ref_name, "object": {"type": "commit", "sha": ref.stdout.strip()}}]
            )
        if endpoint == "git/refs" and method == "POST":
            self.git("update-ref", data["ref"], data["sha"], "0" * 40)
            self.mutations.append((method, endpoint))
            return {"ref": data["ref"], "object": {"type": "commit", "sha": data["sha"]}}
        if endpoint == "git/ref/heads/master":
            return {"object": {"type": "commit", "sha": self.git("rev-parse", "refs/heads/master")}}
        if endpoint.startswith("compare/"):
            base, head = endpoint.removeprefix("compare/").split("...")
            merge_base = self.git("merge-base", base, head)
            if base == head:
                status = "identical"
            elif merge_base == base:
                status = "ahead"
            elif merge_base == head:
                status = "behind"
            else:
                status = "diverged"
            return {"status": status, "merge_base_commit": {"sha": merge_base}}
        raise AssertionError(f"Unexpected Git API request: {method} {endpoint}")

    def respond(self, request: Request, timeout: int) -> io.BytesIO:
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(timeout, 30)
        endpoint = urlparse(request.full_url).path.removeprefix("/repos/owasp/example/")
        method = request.get_method()
        body = request.data
        data: dict[str, Any] = {}
        if body is not None:
            assert isinstance(body, bytes)
            data = json.loads(body)
        result: Any
        if endpoint.startswith(("git/", "compare/")):
            result = self.git_response(endpoint, method, data)
        elif endpoint == "releases" and method == "POST":
            result = {**data, "id": 123, "immutable": False}
            self.releases.append(result)
            self.mutations.append((method, endpoint))
        elif endpoint == "releases":
            result = self.releases
        elif endpoint == "releases/123/assets":
            result = self.assets
        elif endpoint == "releases/123":
            result = self.releases[0]
            if method == "PATCH":
                self.assertEqual(data, {"draft": False})
                self.assertEqual(len(self.assets), 4)
                result.update({"draft": False, "immutable": True})
                self.mutations.append((method, endpoint))
        else:
            raise AssertionError(f"Unexpected API request: {method} {endpoint}")
        return io.BytesIO(json.dumps(result).encode())

    def test_tag_push_reuses_or_creates_a_draft_and_publishes_last_without_modifying_the_tag(self) -> None:
        for existing_draft in [False, True]:
            with self.subTest(existing_draft=existing_draft), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.root = root
                self.git("init", "--initial-branch=master")
                self.git(
                    "-c",
                    "user.name=Release Tests",
                    "-c",
                    "user.email=release-tests@example.test",
                    "commit",
                    "--allow-empty",
                    "-m",
                    "Release fixture",
                )
                sha = self.git("rev-parse", "HEAD")
                self.git("update-ref", "refs/tags/v3.0.0", sha, "0" * 40)
                event = root / "event.json"
                event.write_text("{}", encoding="utf-8")
                outputs = root / "outputs"
                draft = {
                    "id": 123,
                    "tag_name": "v3.0.0",
                    "target_commitish": "master",
                    "draft": True,
                    "immutable": False,
                    "body": "Existing maintainer notes",
                    "prerelease": True,
                }
                self.releases: list[dict[str, Any]] = [draft] if existing_draft else []
                self.assets: list[dict[str, Any]] = []
                self.mutations: list[tuple[str, str]] = []

                environment = {
                    "GITHUB_REPOSITORY": "owasp/example",
                    "GITHUB_SERVER_URL": "https://github.com",
                    "GITHUB_API_URL": "https://api.github.com",
                    "GITHUB_RUN_ID": "1",
                    "GITHUB_EVENT_PATH": str(event),
                    "GITHUB_OUTPUT": str(outputs),
                    "GH_TOKEN": "test-token",
                    "EVENT_NAME": "push",
                    "EVENT_REF": "refs/tags/v3.0.0",
                    "PUSH_TAG": "v3.0.0",
                }
                opener = Mock()
                opener.open.side_effect = self.respond
                with patch.dict(os.environ, environment), patch("scripts.ci.github.build_opener", return_value=opener):
                    with patch.dict(os.environ, {"EVENT_NAME": "workflow_dispatch"}), patch(
                        "sys.argv", ["release", "prepare"]
                    ), self.assertRaisesRegex(ValueError, "tag push"):
                        release.main()
                    opener.open.assert_not_called()
                    self.assertFalse(outputs.exists())
                    with patch.dict(os.environ, {"PUSH_TAG": "v1.2"}), patch(
                        "sys.argv", ["release", "prepare"]
                    ), self.assertRaisesRegex(ValueError, "SemVer 2.0"):
                        release.main()
                    opener.open.assert_not_called()
                    self.assertFalse(outputs.exists())
                    with patch("sys.argv", ["release", "prepare"]):
                        release.main()
                    prepared = dict(line.split("=", 1) for line in outputs.read_text(encoding="utf-8").splitlines())
                    self.assertEqual(prepared, {"tag_name": "v3.0.0", "commit_sha": sha, "release_id": "123"})
                    self.assertEqual(self.git("rev-parse", "refs/tags/v3.0.0"), sha)
                    self.assertEqual(self.releases[0]["draft"], True)
                    if existing_draft:
                        self.assertEqual(self.releases[0], draft)
                    os.environ.update(
                        {
                            "TAG_NAME": prepared["tag_name"],
                            "COMMIT_SHA": prepared["commit_sha"],
                            "RELEASE_ID": prepared["release_id"],
                            "UPLOADED_RELEASE_ID": "123",
                            "UPLOADED_ASSETS": '[{"name":"deck.zip"}]',
                        }
                    )
                    with patch("sys.argv", ["release", "verify"]):
                        release.main()
                    for name in ["deck.zip", "bom-card.json", "bom-website.json", "bom-engine.json"]:
                        self.assets.append({"name": name, "state": "uploaded", "size": 20})
                    with patch("sys.argv", ["release", "publish"]):
                        release.main()
                    self.assertFalse(self.releases[0]["draft"])
                    self.assertTrue(self.releases[0]["immutable"])
                    self.assertEqual(self.mutations[-1], ("PATCH", "releases/123"))
                    self.assertNotIn(("POST", "git/refs"), self.mutations)
                    with patch("sys.argv", ["release", "prepare"]), self.assertRaises(ValueError):
                        release.main()

    def test_prerelease_draft_and_sboms_are_bound_to_a_real_unique_tag_before_publication(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.root = Path(directory)
            self.git("init", "--initial-branch=master")
            self.git(
                "-c",
                "user.name=Release Tests",
                "-c",
                "user.email=release-tests@example.test",
                "commit",
                "--allow-empty",
                "-m",
                "Pre-release fixture",
            )
            sha = self.git("rev-parse", "HEAD")
            event = self.root / "event.json"
            event.write_text("{}", encoding="utf-8")
            outputs = self.root / "outputs"
            self.releases = []
            self.assets = []
            self.mutations = []
            environment = {
                "GITHUB_REPOSITORY": "owasp/example",
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_API_URL": "https://api.github.com",
                "GITHUB_RUN_ID": "42",
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_OUTPUT": str(outputs),
                "GH_TOKEN": "test-token",
                "EVENT_NAME": "push",
                "EVENT_REF": "refs/heads/master",
                "GITHUB_SHA": sha,
            }
            opener = Mock()
            opener.open.side_effect = self.respond
            with patch.dict(os.environ, environment), patch("scripts.ci.github.build_opener", return_value=opener):
                with patch("sys.argv", ["release", "prepare-prerelease"]):
                    release.main()
                prepared = dict(line.split("=", 1) for line in outputs.read_text(encoding="utf-8").splitlines())
                self.assertEqual(prepared, {"tag_name": "pre-release-42", "commit_sha": sha, "release_id": "123"})
                self.assertEqual(self.git("rev-parse", "refs/tags/pre-release-42"), sha)
                self.assertTrue(self.releases[0]["draft"])
                self.assertTrue(self.releases[0]["prerelease"])
                os.environ.update(
                    {
                        "TAG_NAME": prepared["tag_name"],
                        "COMMIT_SHA": sha,
                        "RELEASE_ID": "123",
                        "UPLOADED_RELEASE_ID": "123",
                        "UPLOADED_ASSETS": '[{"name":"deck.zip"}]',
                    }
                )
                self.assets.append({"name": "deck.zip", "state": "uploaded", "size": 20})
                with patch("sys.argv", ["release", "publish"]), self.assertRaisesRegex(
                    ValueError, "assets are missing"
                ):
                    release.main()
                self.assertTrue(self.releases[0]["draft"])
                for name in ["bom-card.json", "bom-website.json", "bom-engine.json"]:
                    self.assets.append({"name": name, "state": "uploaded", "size": 20})
                with patch("sys.argv", ["release", "prepare-prerelease"]):
                    release.main()
                self.assertEqual(self.mutations.count(("POST", "git/refs")), 1)
                self.assertEqual(self.mutations.count(("POST", "releases")), 1)
                with patch("sys.argv", ["release", "publish"]):
                    release.main()
                self.assertEqual(self.mutations[-1], ("PATCH", "releases/123"))
                self.assertTrue(self.releases[0]["immutable"])
                with patch("sys.argv", ["release", "prepare-prerelease"]), self.assertRaises(ValueError):
                    release.main()

    def test_master_ancestry_against_a_real_git_history(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.root = Path(directory)
            self.git("init", "--initial-branch=master")
            self.git("config", "user.name", "Release Tests")
            self.git("config", "user.email", "release-tests@example.test")
            self.git("commit", "--allow-empty", "-m", "Shared ancestor")
            ancestor = self.git("rev-parse", "HEAD")
            self.git("commit", "--allow-empty", "-m", "Master tip")
            master = self.git("rev-parse", "HEAD")
            github = Mock(spec=GitHub)
            github.repo.side_effect = lambda endpoint: self.git_response(endpoint, "GET", {})
            for sha in [ancestor, master]:
                with self.subTest(accepted=sha):
                    release.require_master_ancestor(github, sha)

            self.git("checkout", "-b", "unmerged", ancestor)
            self.git("commit", "--allow-empty", "-m", "Unmerged work")
            unmerged = self.git("rev-parse", "HEAD")
            self.git("checkout", "-b", "ahead-of-master", master)
            self.git("commit", "--allow-empty", "-m", "Work ahead of master")
            ahead = self.git("rev-parse", "HEAD")
            for sha in [unmerged, ahead]:
                with self.subTest(rejected=sha), self.assertRaisesRegex(ValueError, "ancestor of master"):
                    release.require_master_ancestor(github, sha)

            self.git("checkout", "master")
            self.git("merge", "--no-ff", "unmerged", "-m", "Merge approved work")
            release.require_master_ancestor(github, unmerged)
            self.git("update-ref", "refs/heads/master", ancestor)
            with self.assertRaisesRegex(ValueError, "ancestor of master"):
                release.require_master_ancestor(github, master)
