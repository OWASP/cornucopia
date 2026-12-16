import os
import subprocess
import unittest
from typing import Any
from unittest.mock import Mock, call, patch

from scripts.ci import release
from scripts.ci.github import GitHub


class ReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sha = "a" * 40
        self.workflow_sha = "b" * 40
        self.draft: dict[str, Any] = {
            "id": 123,
            "tag_name": "v3.0.0",
            "draft": True,
            "immutable": False,
            "target_commitish": "master",
            "body": "Maintainer release notes",
            "prerelease": True,
        }
        self.releases = [self.draft]
        self.obj: dict[str, Any] | None = {"type": "commit", "sha": self.sha}
        self.tags: dict[str, dict[str, Any]] = {}
        self.assets = [{"name": "deck.zip", "state": "uploaded", "size": 20}]
        self.github = Mock(spec=GitHub)
        self.github.repo.side_effect = self.repo
        self.github.pages.side_effect = lambda endpoint: (self.releases if endpoint == "releases" else self.assets)
        self.environment = {
            "EVENT_NAME": "workflow_dispatch",
            "EVENT_REF": "refs/heads/master",
            "INPUT_TAG": "v3.0.0",
            "PUSH_TAG": "v3.0.0",
            "GITHUB_SHA": self.workflow_sha,
            "TAG_NAME": "v3.0.0",
            "COMMIT_SHA": self.sha,
            "RELEASE_ID": "123",
            "UPLOADED_RELEASE_ID": "123",
            "UPLOADED_ASSETS": '[{"name":"deck.zip"}]',
        }
        environment = patch.dict(os.environ, self.environment)
        environment.start()
        self.addCleanup(environment.stop)
        outputs = patch.object(release, "output")
        self.output = outputs.start()
        self.addCleanup(outputs.stop)

    def repo(self, endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
        if endpoint.startswith("git/matching-refs/tags/"):
            refs = [{"ref": "refs/tags/v3.0.0-other", "object": {"type": "commit", "sha": "c" * 40}}]
            return refs + ([{"ref": "refs/tags/v3.0.0", "object": self.obj}] if self.obj is not None else [])
        if endpoint.startswith("git/tags/"):
            return self.tags[endpoint.removeprefix("git/tags/")]
        if method == "POST" and endpoint == "git/refs" and data is not None:
            if self.obj is not None:
                raise RuntimeError("Reference already exists")
            self.obj = {"type": "commit", "sha": data["sha"]}
            return {"ref": data["ref"], "object": self.obj}
        if method == "POST" and endpoint == "releases" and data is not None:
            created = {**data, "id": 123, "immutable": False}
            self.releases.append(created)
            return created
        if endpoint == "releases/123":
            return next(item for item in self.releases if item["id"] == 123)
        raise AssertionError(f"Unexpected API request: {method} {endpoint}")

    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_existing_push_and_manual_tag_selection(self, run: Mock, output: Mock) -> None:
        environment = {
            "EVENT_NAME": "push",
            "EVENT_REF": "refs/tags/v3.0.0",
            "PUSH_TAG": "v3.0.0",
            "INPUT_TAG": "v2.0.0",
        }
        with patch.dict(os.environ, environment):
            release.validate_tag()
            output.assert_called_with("tag_name", "v3.0.0")
            run.assert_called_with(["git", "check-ref-format", "refs/tags/v3.0.0"], check=True, capture_output=True)
            os.environ.update({"EVENT_NAME": "workflow_dispatch", "EVENT_REF": "refs/heads/master"})
            release.validate_tag()
            output.assert_called_with("tag_name", "v2.0.0")

    @patch("scripts.ci.release.subprocess.run")
    def test_strict_semver_accepts_valid_versions_without_normalizing_them(self, run: Mock) -> None:
        versions = [
            "v0.0.0",
            "v1.2.3",
            "v10.20.30",
            "v999999999999999999999.0.0",
            "v1.2.3-0",
            "v1.2.3-alpha.1",
            "v1.2.3-rc.1+build.5",
            "v1.2.3-01a",
            "v1.2.3--",
            "v1.2.3+001.sha-ABC",
        ]
        for event, variable in [("workflow_dispatch", "INPUT_TAG"), ("push", "PUSH_TAG")]:
            for tag in versions:
                with self.subTest(event=event, tag=tag), patch.dict(os.environ, {"EVENT_NAME": event, variable: tag}):
                    self.assertEqual(release.validate_tag(), tag)
                    run.assert_called_with(
                        ["git", "check-ref-format", f"refs/tags/{tag}"], check=True, capture_output=True
                    )
                    self.output.assert_called_with("tag_name", tag)

    @patch("scripts.ci.release.subprocess.run")
    def test_invalid_semver_is_rejected_before_git_api_calls_or_outputs(self, run: Mock) -> None:
        versions = [
            "",
            "vhello",
            "v1",
            "v1.2",
            "v1.2.3.4",
            "1.2.3",
            "1.2.3v",
            "V1.2.3",
            "v01.2.3",
            "v1.02.3",
            "v1.2.03",
            "v1.2.3-01",
            "v1.2.3-alpha.01",
            "v1.2.3-",
            "v1.2.3+",
            "v1.2.3-rc..1",
            "v1.2.3+build..1",
            "v1.2.3+build+more",
            " v1.2.3",
            "v1.2.3 ",
            "v1.2.3\n",
            "v1.2.3\r\ninjected=value",
            "v1.2.3/child",
            "v1.2.3$(id)",
            "v1.2.3-\u00e4",
            "v\u0661.2.3",
        ]
        for event, variable in [("workflow_dispatch", "INPUT_TAG"), ("push", "PUSH_TAG")]:
            for tag in versions:
                with self.subTest(event=event, tag=tag), patch.dict(os.environ, {"EVENT_NAME": event, variable: tag}):
                    with self.assertRaisesRegex(ValueError, "SemVer 2.0"):
                        release.prepare(self.github)
        run.assert_not_called()
        self.github.repo.assert_not_called()
        self.github.pages.assert_not_called()
        self.output.assert_not_called()

    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_wrong_branches_unsupported_events_and_invalid_tags_never_emit_a_release_tag(
        self, run: Mock, output: Mock
    ) -> None:
        environment = {"EVENT_NAME": "workflow_dispatch", "EVENT_REF": "refs/heads/other", "INPUT_TAG": "v3.0.0"}
        with patch.dict(os.environ, environment):
            with self.assertRaises(ValueError):
                release.validate_tag()
            os.environ["EVENT_NAME"] = "schedule"
            with self.assertRaises(ValueError):
                release.validate_tag()
            os.environ.update(
                {"EVENT_NAME": "workflow_dispatch", "EVENT_REF": "refs/heads/master", "INPUT_TAG": "master"}
            )
            with self.assertRaises(ValueError):
                release.validate_tag()
            os.environ["INPUT_TAG"] = "v1.2.3+build.lock"
            run.side_effect = subprocess.CalledProcessError(1, ["git"])
            with self.assertRaises(ValueError):
                release.validate_tag()
        output.assert_not_called()

    @patch("scripts.ci.release.subprocess.run")
    def test_existing_tag_and_exact_draft_are_reused_without_modification(self, run: Mock) -> None:
        self.releases.insert(0, {**self.draft, "id": 456, "tag_name": "v3.0.0-other"})
        original = dict(self.draft)
        release.prepare(self.github)
        self.assertEqual(self.draft, original)
        self.output.assert_has_calls(
            [call("tag_name", "v3.0.0"), call("commit_sha", self.sha), call("release_id", "123")]
        )
        self.assertTrue(all(request.args[1:] == () for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_new_manual_tag_is_created_at_the_run_commit_and_gets_a_draft(self, run: Mock) -> None:
        self.obj = None
        self.releases.clear()
        release.prepare(self.github)
        self.github.repo.assert_any_call("git/refs", "POST", {"ref": "refs/tags/v3.0.0", "sha": self.workflow_sha})
        self.github.repo.assert_any_call(
            "releases",
            "POST",
            {"tag_name": "v3.0.0", "target_commitish": self.workflow_sha, "name": "v3.0.0", "draft": True},
        )
        self.output.assert_any_call("commit_sha", self.workflow_sha)

    @patch("scripts.ci.release.subprocess.run")
    def test_a_pending_draft_keeps_its_notes_and_settings_when_its_tag_is_created(self, run: Mock) -> None:
        self.obj = None
        release.prepare(self.github)
        self.assertEqual(self.draft["body"], "Maintainer release notes")
        self.assertTrue(self.draft["prerelease"])
        self.github.repo.assert_any_call("git/refs", "POST", {"ref": "refs/tags/v3.0.0", "sha": self.workflow_sha})
        self.assertFalse(any(request.args[:2] == ("releases", "POST") for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_unsafe_preparation_never_creates_or_updates_tags_or_releases(self, run: Mock) -> None:
        cases: list[tuple[dict[str, bool | str], bool, dict[str, str]]] = [
            ({"draft": False}, False, {}),
            ({"immutable": True}, False, {}),
            ({"target_commitish": "other"}, True, {}),
            ({}, True, {"EVENT_NAME": "push"}),
            ({}, True, {"GITHUB_SHA": "invalid"}),
        ]
        for changes, missing_tag, environment in cases:
            with self.subTest(changes=changes, environment=environment), patch.dict(os.environ, environment):
                self.releases[:] = [{**self.draft, **changes}]
                self.obj = None if missing_tag else {"type": "commit", "sha": self.sha}
                self.github.repo.reset_mock()
                with self.assertRaises(ValueError):
                    release.prepare(self.github)
                self.assertTrue(all(request.args[1:] == () for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_duplicate_drafts_are_rejected_and_tag_creation_conflicts_are_not_overwritten(self, run: Mock) -> None:
        self.releases.append({**self.draft, "id": 456})
        with self.assertRaisesRegex(ValueError, "Multiple releases"):
            release.prepare(self.github)
        self.releases.pop()
        self.obj = None
        original = self.github.repo.side_effect

        def conflict(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
            if endpoint == "git/refs":
                raise RuntimeError("Reference already exists")
            return original(endpoint, method, data)

        self.github.repo.side_effect = conflict
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            release.prepare(self.github)
        self.assertFalse(any("PATCH" in request.args for request in self.github.repo.call_args_list))

    def test_annotated_tags_are_peeled_and_tag_names_are_url_encoded(self) -> None:
        self.obj = {"type": "tag", "sha": "c" * 40}
        self.tags["c" * 40] = {"object": {"type": "commit", "sha": self.sha}}
        self.assertEqual(release.tag_commit(self.github, "v3.0.0"), self.sha)
        self.github.repo.side_effect = None
        self.github.repo.return_value = [
            {"ref": "refs/tags/v3.0.0+build.1", "object": {"type": "commit", "sha": self.sha}}
        ]
        self.assertEqual(release.tag_commit(self.github, "v3.0.0+build.1"), self.sha)
        self.github.repo.assert_called_with("git/matching-refs/tags/v3.0.0%2Bbuild.1")

    def test_invalid_git_objects_and_excessive_tag_nesting_are_rejected(self) -> None:
        for obj in [{"type": "tree", "sha": self.sha}, {"type": "commit", "sha": "bad"}]:
            self.obj = obj
            with self.assertRaises(ValueError):
                release.tag_commit(self.github, "v3.0.0")
        self.obj = {"type": "tag", "sha": self.sha}
        self.tags[self.sha] = {"object": self.obj}
        with self.assertRaisesRegex(ValueError, "nesting"):
            release.tag_commit(self.github, "v3.0.0")
        self.github.repo.side_effect = None
        for response in [{}, [{"ref": "refs/tags/v3.0.0"}] * 2]:
            self.github.repo.return_value = response
            with self.assertRaises(ValueError):
                release.tag_commit(self.github, "v3.0.0")

    def test_publication_is_bound_to_the_same_tag_commit_and_draft_identity(self) -> None:
        release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])
        self.github.repo.assert_called_with("releases/123", "PATCH", {"draft": False})
        invalid = [
            {"id": 123, "tag_name": "other", "draft": True},
            {**self.draft, "id": "123"},
            {**self.draft, "id": 0},
            {**self.draft, "id": True},
            {**self.draft, "id": 456},
            {**self.draft, "draft": False},
            {**self.draft, "immutable": True},
        ]
        for draft in invalid:
            with self.subTest(draft=draft), patch.object(self.github, "repo", wraps=self.repo) as api:

                def response(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
                    return draft if endpoint == "releases/123" else self.repo(endpoint, method, data)

                api.side_effect = response
                with self.assertRaises(ValueError):
                    release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])
                self.assertFalse(any("PATCH" in request.args for request in api.call_args_list))

    def test_moved_tags_and_replaced_or_ambiguous_drafts_block_publication(self) -> None:
        for refs in [None, {"type": "commit", "sha": self.workflow_sha}]:
            self.obj = refs
            with self.assertRaisesRegex(ValueError, "prepared commit"):
                release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])
        self.obj = {"type": "commit", "sha": self.sha}
        for releases in [[], [{**self.draft, "id": 456}], [self.draft, self.draft]]:
            self.github.pages.side_effect = lambda endpoint: releases
            with self.assertRaisesRegex(ValueError, "unique"):
                release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])

    def test_missing_empty_and_pending_assets_block_publication(self) -> None:
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            release.publish(self.github, "v3.0.0", self.sha, 123, [])
        for assets in [
            [],
            [{"name": "deck.zip", "state": "new", "size": 20}],
            [{"name": "deck.zip", "state": "uploaded", "size": 0}],
        ]:
            self.assets = assets
            with self.assertRaisesRegex(ValueError, "assets are missing"):
                release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])
        self.assertFalse(any("PATCH" in request.args for request in self.github.repo.call_args_list))

    @patch.object(release, "GitHub")
    def test_cli_delegates_to_tested_functions(self, github: Mock) -> None:
        with patch("sys.argv", ["release", "validate-tag"]), patch.object(release, "validate_tag") as validate:
            release.main()
            validate.assert_called_once_with()
        with patch("sys.argv", ["release", "prepare"]), patch.object(release, "prepare") as prepare:
            release.main()
            prepare.assert_called_once_with(github.return_value)
        with patch("sys.argv", ["release", "verify"]), patch.object(release, "verify") as verify:
            release.main()
            verify.assert_called_once_with(github.return_value, "v3.0.0", self.sha, 123)
        with patch("sys.argv", ["release", "publish"]), patch.object(release, "publish") as publish:
            release.main()
            publish.assert_called_once_with(
                github.return_value,
                "v3.0.0",
                self.sha,
                123,
                ["deck.zip", "bom-card.json", "bom-website.json", "bom-engine.json"],
            )
        with patch("sys.argv", ["release", "verify"]), patch.dict(os.environ, {"UPLOADED_RELEASE_ID": "456"}):
            with self.assertRaisesRegex(ValueError, "different release"):
                release.main()
        for assets in ["[]", "{}"]:
            with patch("sys.argv", ["release", "publish"]), patch.dict(os.environ, {"UPLOADED_ASSETS": assets}):
                with self.assertRaisesRegex(ValueError, "inventory"):
                    release.main()
