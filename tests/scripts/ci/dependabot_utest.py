import copy
import hashlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import yaml

from scripts.ci import dependabot
from scripts.ci.github import GitHub

FILES: list[dict[str, Any]] = [{"filename": "Pipfile", "status": "modified"}]
PR: dict[str, Any] = {
    "number": 1,
    "state": "open",
    "draft": False,
    "user": {"login": "dependabot[bot]"},
    "base": {"sha": "base", "ref": "master"},
    "head": {"sha": "head", "ref": "dependabot/example", "repo": {"full_name": "owner/repo"}},
    "merge_commit_sha": "merge",
    "mergeable": True,
    "changed_files": 1,
    "created_at": "2026-01-01T00:00:00Z",
}
NOW = datetime(2026, 1, 3, tzinfo=timezone.utc)


class DependabotTest(unittest.TestCase):
    def test_approval_runs_on_completed_gate_workflows_and_hourly(self) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-approval.yml"
        config = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        self.assertEqual(config[True]["schedule"], [{"cron": "0 * * * *"}])
        self.assertEqual(
            config[True]["workflow_run"],
            {
                "workflows": [
                    "Dependabot approval eligibility",
                    "Dependency Review",
                    "Dependency safety",
                    "Run tests status check.",
                ],
                "types": ["completed"],
            },
        )
        for job in config["jobs"].values():
            checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
            self.assertEqual(checkout["with"]["ref"], "${{ github.sha }}")
            self.assertFalse(checkout["with"]["persist-credentials"])

    def test_conflict_rebase_workflow_runs_on_events_and_every_two_hours(self) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-rebase-conflicts.yml"
        config = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        self.assertEqual(config[True]["schedule"], [{"cron": "0 */2 * * *"}])
        self.assertEqual(config[True]["push"], {"branches": ["master"]})
        self.assertEqual(config[True]["pull_request_target"]["branches"], ["master"])
        job = config["jobs"]["rebase-conflicts"]
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "write"})
        self.assertEqual(job["steps"][-1]["run"], "python -m scripts.ci.dependabot rebase-conflicts")
        self.assertEqual(job["steps"][1]["with"]["ref"], "${{ github.sha }}")
        self.assertFalse(job["steps"][1]["with"]["persist-credentials"])

    def setUp(self) -> None:
        info = patch("scripts.ci.dependabot.logging.info")
        info.start()
        self.addCleanup(info.stop)
        self.github = Mock(spec=GitHub)
        self.github.repository = "owner/repo"
        self.github.server = "https://github.com"
        self.github.run_id = "1"
        self.github.event = {"pull_request": copy.deepcopy(PR)}
        self.github.pull_request.return_value = copy.deepcopy(PR)
        self.files = copy.deepcopy(FILES)
        self.policy: dict[str, Any] = {
            "id": 1,
            "context": "dependabot-patch-policy/pr-1",
            "state": "success",
            "creator": {"login": "github-actions[bot]"},
            "description": f"files-sha256:{dependabot.files_digest(self.files, 1)}",
            "target_url": "https://github.com/owner/repo/actions/runs/10",
        }
        self.safety = {
            "id": 2,
            "context": "Dependency safety",
            "state": "success",
            "creator": {"login": "github-actions[bot]"},
            "description": "base:base",
            "target_url": "https://github.com/owner/repo/actions/runs/11",
        }
        self.policy_run = {
            "path": ".github/workflows/dependabot-auto-merge.yml",
            "event": "pull_request_target",
            "status": "completed",
            "conclusion": "success",
            "head_sha": "head",
            "head_branch": "dependabot/example",
            "head_repository": {"full_name": "owner/repo"},
        }
        self.safety_run = {
            "path": ".github/workflows/dependency-safety.yml",
            "event": "pull_request_target",
            "status": "completed",
            "conclusion": "success",
            "display_title": "Dependency safety PR 1 head base",
        }
        self.build: dict[str, Any] = {
            "total_count": 1,
            "workflow_runs": [
                {
                    "id": 10,
                    "head_branch": "dependabot/example",
                    "head_repository": {"full_name": "owner/repo"},
                    "status": "completed",
                    "conclusion": "success",
                    "referenced_workflows": [{"ref": "refs/pull/1/merge", "sha": "merge"}],
                }
            ],
        }
        self.dependency_review: dict[str, Any] = {
            "total_count": 1,
            "workflow_runs": [
                {
                    "id": 12,
                    "head_sha": "head",
                    "head_branch": "dependabot/example",
                    "head_repository": {"full_name": "owner/repo"},
                    "event": "pull_request",
                    "path": ".github/workflows/dependency-review.yml",
                    "status": "completed",
                    "conclusion": "success",
                }
            ],
        }
        self.reviews: list[dict[str, Any]] = []
        self.github.pages.side_effect = self.pages
        self.github.repo.side_effect = self.repo
        self.github.review_state.return_value = {"reviewDecision": "REVIEW_REQUIRED", "autoMergeRequest": None}

    def pages(self, endpoint: str) -> list[dict[str, Any]]:
        return {
            "commits/head/statuses": [self.policy, self.safety],
            "pulls/1/files": self.files,
            "pulls/1/reviews": self.reviews,
            "issues/1/comments": [],
        }[endpoint]

    def repo(self, endpoint: str, method: str = "GET", data: Any = None) -> Any:
        if method == "POST":
            return {}
        if endpoint.startswith("actions/workflows/dependency-review.yml/"):
            return self.dependency_review
        if endpoint.startswith("actions/workflows/"):
            return self.build
        return {
            "actions/runs/10": self.policy_run,
            "actions/runs/11": self.safety_run,
            "dependency-graph/compare/base...head": [],
        }[endpoint]

    def test_allowlist_fingerprint_and_source_branches(self) -> None:
        expected = hashlib.sha256(json.dumps([("Pipfile", "")], separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(dependabot.files_digest(FILES, 1), expected)
        allowed_paths = {"Pipfile"}
        self.assertTrue(dependabot.files_allowed(FILES, allowed_paths))
        for files in [[], [{"filename": "CODEOWNERS"}], [{"filename": "Pipfile", "previous_filename": "evil.py"}]]:
            self.assertFalse(dependabot.files_allowed(files, allowed_paths))
        with self.assertRaises(ValueError):
            dependabot.files_digest(FILES, 2)
        self.assertTrue(dependabot.eligible(PR, "OWNER/REPO"))
        self.assertFalse(dependabot.eligible({**PR, "head": {**PR["head"], "repo": None}}, "owner/repo"))

    @patch.dict(os.environ, {"ALLOWED_DEPENDENCY_FILES": "Pipfile"})
    @patch.object(dependabot, "output")
    def test_event_policy_outputs_pending_and_same_leading_number_status(self, output: Mock) -> None:
        dependabot.start_policy(self.github)
        self.assertEqual(self.github.status.call_args.args[2], "pending")
        dependabot.file_policy(self.github)
        self.assertEqual(output.call_args_list[0].args, ("files_allowed", True))
        environment = {
            "FILES_SHA": "a" * 64,
            "METADATA_RESULT": "success",
            "UPDATED_DEPENDENCIES": json.dumps([{"prevVersion": "3.19", "newVersion": "3.22"}]),
            "FILES_ALLOWED": "true",
        }
        with patch.dict(os.environ, environment):
            dependabot.record_policy(self.github)
            self.assertEqual(self.github.status.call_args.args[2], "success")
            self.assertEqual(self.github.status.call_args.args[3], f"files-sha256:{'a' * 64}")
            for key, value in [
                ("UPDATED_DEPENDENCIES", json.dumps([{"prevVersion": "3.22", "newVersion": "4.0"}])),
                ("METADATA_RESULT", "failure"),
                ("FILES_ALLOWED", "false"),
                ("FILES_SHA", "invalid"),
            ]:
                with patch.dict(os.environ, {key: value}):
                    dependabot.record_policy(self.github)
                self.assertEqual(self.github.status.call_args.args[2], "success")
                self.assertEqual(self.github.status.call_args.args[3], "Not eligible for automatic approval")
        self.github.pull_request.return_value["head"] = {"sha": "changed"}
        with self.assertRaises(ValueError):
            dependabot.start_policy(self.github)

    @patch.object(dependabot, "output")
    def test_file_policy_uses_workflow_allowlist_and_rejects_invalid_configuration(self, output: Mock) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-auto-merge.yml"
        config = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        step = next(step for step in config["jobs"]["dependabot-metadata"]["steps"] if step.get("id") == "file_policy")
        allowed_paths = step["env"]["ALLOWED_DEPENDENCY_FILES"]
        self.files = [{"filename": "install_cornucopia_deps.txt", "status": "modified"}]
        with patch.dict(os.environ, {"ALLOWED_DEPENDENCY_FILES": allowed_paths}):
            dependabot.file_policy(self.github)
        output.assert_any_call("files_allowed", True)
        with patch.dict(os.environ, {"ALLOWED_DEPENDENCY_FILES": "Pipfile"}):
            dependabot.file_policy(self.github)
        self.assertEqual(output.call_args_list[-2].args, ("files_allowed", False))
        for invalid in ["", "../Pipfile", "/Pipfile", "Pipfile\n*.txt", "Pipfile\n\nrequirements.txt"]:
            with self.subTest(invalid=invalid), patch.dict(os.environ, {"ALLOWED_DEPENDENCY_FILES": invalid}):
                with self.assertRaisesRegex(ValueError, "allowlist"):
                    dependabot.file_policy(self.github)

    @patch.object(dependabot, "output")
    def test_file_policy_allows_all_existing_workflows(self, output: Mock) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow_dir = root / ".github" / "workflows"
        config = yaml.safe_load((workflow_dir / "dependabot-auto-merge.yml").read_text(encoding="utf-8"))
        step = next(step for step in config["jobs"]["dependabot-metadata"]["steps"] if step.get("id") == "file_policy")
        allowed_paths = step["env"]["ALLOWED_DEPENDENCY_FILES"]
        self.files = [
            {"filename": path.relative_to(root).as_posix(), "status": "modified"}
            for path in workflow_dir.iterdir()
            if path.suffix in {".yml", ".yaml"} and path.is_file()
        ]
        self.github.pull_request.return_value["changed_files"] = len(self.files)
        with patch.dict(os.environ, {"ALLOWED_DEPENDENCY_FILES": allowed_paths}):
            dependabot.file_policy(self.github)
        output.assert_any_call("files_allowed", True)

    def test_docker_and_scanner_updates_are_configured_and_allowed(self) -> None:
        root = Path(__file__).resolve().parents[3]
        updates = yaml.safe_load((root / ".github" / "dependabot.yml").read_text(encoding="utf-8"))["updates"]
        configured = {(item["package-ecosystem"], item["directory"].strip("/")) for item in updates}
        self.assertTrue(
            {
                ("docker", ""),
                ("docker", ".clusterfuzzlite"),
                ("docker", "copi.owasp.org"),
                ("docker", "cornucopia.owasp.org"),
                ("docker-compose", "copi.owasp.org"),
                ("pip", "scripts/ci"),
            }
            <= configured
        )
        workflow = root / ".github" / "workflows" / "dependabot-auto-merge.yml"
        config = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        step = next(step for step in config["jobs"]["dependabot-metadata"]["steps"] if step.get("id") == "file_policy")
        paths = {
            "Dockerfile",
            ".clusterfuzzlite/Dockerfile",
            "copi.owasp.org/Dockerfile",
            "cornucopia.owasp.org/Dockerfile",
            "copi.owasp.org/docker-compose.test.yml",
            "scripts/ci/guarddog-requirements.in",
            "scripts/ci/guarddog-requirements.txt",
        }
        self.assertTrue(all((root / path).is_file() for path in paths))
        self.assertTrue(
            dependabot.files_allowed(
                [{"filename": path} for path in paths], set(step["env"]["ALLOWED_DEPENDENCY_FILES"].splitlines())
            )
        )

    def test_version_policy_accepts_non_semver_updates_and_checks_every_group_member(self) -> None:
        environment = {"FILES_SHA": "a" * 64, "METADATA_RESULT": "success", "FILES_ALLOWED": "true"}
        for previous, current in [
            ("3.19", "3.22"),
            ("1.2.3", "1.9.0"),
            ("0.2", "0.9"),
            ("2026.1", "2026.12"),
            ("v2.0", "v2.1"),
            ("2.0rc1", "2.0"),
            ("2026-01-01", "2026-12-18"),
            ("1", "1.2"),
        ]:
            with self.subTest(previous=previous, current=current), patch.dict(
                os.environ,
                {**environment, "UPDATED_DEPENDENCIES": json.dumps([{"prevVersion": previous, "newVersion": current}])},
            ):
                dependabot.record_policy(self.github)
                self.assertEqual(self.github.status.call_args.args[2], "success")
        grouped = [{"prevVersion": "1.0", "newVersion": "1.1"}, {"prevVersion": "2.0", "newVersion": "2.2"}]
        with patch.dict(os.environ, {**environment, "UPDATED_DEPENDENCIES": json.dumps(grouped)}):
            dependabot.record_policy(self.github)
            self.assertEqual(self.github.status.call_args.args[2], "success")
        grouped[1]["newVersion"] = "3.0"
        with patch.dict(os.environ, {**environment, "UPDATED_DEPENDENCIES": json.dumps(grouped)}):
            dependabot.record_policy(self.github)
            self.assertEqual(self.github.status.call_args.args[2:], ("success", "Not eligible for automatic approval"))

    def test_version_policy_rejects_unverifiable_metadata_with_explicit_warnings(self) -> None:
        invalid_metadata = [
            "",
            "not json",
            "null",
            "{}",
            "[]",
            "[null]",
            json.dumps([{"prevVersion": "", "newVersion": "1.2"}]),
            json.dumps([{"prevVersion": "1.2"}]),
            json.dumps([{"prevVersion": 1, "newVersion": "1.2"}]),
            json.dumps([{"prevVersion": "latest", "newVersion": "1.2"}]),
            json.dumps([{"prevVersion": "a" * 40, "newVersion": "b" * 40}]),
            json.dumps([{"prevVersion": "1" * 129, "newVersion": "1.2"}]),
            json.dumps([{"prevVersion": "1.0", "newVersion": "1.1"}, {"prevVersion": "", "newVersion": "2.0"}]),
        ]
        for metadata in invalid_metadata:
            with self.subTest(metadata=metadata), self.assertLogs("root", level="WARNING") as logs:
                self.assertIsNone(dependabot.version_changes(metadata))
            self.assertIn("Cannot confirm dependency version eligibility", logs.output[0])

    def test_major_version_change_is_commented_even_when_files_are_ineligible(self) -> None:
        environment = {
            "FILES_SHA": "a" * 64,
            "METADATA_RESULT": "success",
            "UPDATED_DEPENDENCIES": json.dumps(
                [
                    {"dependencyName": "actions/example", "prevVersion": "4.8.2", "newVersion": "5.0.1"},
                    {"dependencyName": "@team/pkg\nnotice", "prevVersion": "1.0", "newVersion": "2.0"},
                    {"prevVersion": "2.0", "newVersion": "2.1"},
                ]
            ),
            "FILES_ALLOWED": "false",
        }
        with patch.dict(os.environ, environment):
            dependabot.record_policy(self.github)
        self.assertEqual(self.github.status.call_args.args[2:], ("success", "Not eligible for automatic approval"))
        comment = next(
            call.args[2]["body"]
            for call in self.github.repo.call_args_list
            if call.args[:2] == ("issues/1/comments", "POST")
        )
        self.assertIn("actions/example", comment)
        self.assertIn("&#64;team/pkg notice", comment)
        self.assertIn("`1.0` to `2.0`", comment)
        self.assertIn("4.8.2", comment)
        self.assertIn("5.0.1", comment)
        self.assertIn("head", comment)
        self.assertIn("manual", comment.lower())
        self.assertNotIn("2.1", comment)
        self.github.repo.reset_mock()
        self.github.pages.side_effect = lambda endpoint: (
            [{"user": {"login": "github-actions[bot]"}, "body": comment}] if endpoint == "issues/1/comments" else []
        )
        with patch.dict(os.environ, environment):
            dependabot.record_policy(self.github)
        self.assertFalse(
            any(call.args[:2] == ("issues/1/comments", "POST") for call in self.github.repo.call_args_list)
        )
        self.github.pages.side_effect = lambda endpoint: (
            [{"user": {"login": "someone-else"}, "body": comment}] if endpoint == "issues/1/comments" else []
        )
        with patch.dict(os.environ, environment):
            dependabot.record_policy(self.github)
        self.github.repo.assert_any_call("issues/1/comments", "POST", {"body": comment})

    def test_incomplete_or_same_version_metadata_does_not_claim_major_change(self) -> None:
        environment = {"FILES_SHA": "a" * 64, "METADATA_RESULT": "success", "FILES_ALLOWED": "true"}
        for metadata in [
            json.dumps([{"prevVersion": "4.8", "newVersion": "4.9"}]),
            json.dumps([{"prevVersion": "4.8", "newVersion": "unknown"}]),
        ]:
            with self.subTest(metadata=metadata), patch.dict(
                os.environ, {**environment, "UPDATED_DEPENDENCIES": metadata}
            ):
                self.github.repo.reset_mock()
                dependabot.record_policy(self.github)
                self.assertFalse(
                    any(call.args[:2] == ("issues/1/comments", "POST") for call in self.github.repo.call_args_list)
                )

    def test_major_version_comment_is_not_posted_for_a_stale_revision(self) -> None:
        self.github.pull_request.return_value["head"]["sha"] = "new-head"
        with self.assertRaisesRegex(ValueError, "revision changed"):
            dependabot.comment_version_changes(self.github, PR, [("example", "1.0", "2.0")])
        self.github.repo.assert_not_called()

    def test_workflow_passes_all_updated_dependency_versions_not_semver_classification(self) -> None:
        workflow_path = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-auto-merge.yml"
        jobs = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))["jobs"]
        self.assertEqual(jobs["record-policy"]["permissions"]["pull-requests"], "write")
        self.assertEqual(
            jobs["dependabot-metadata"]["outputs"]["updated_dependencies"],
            "${{ steps.metadata.outputs.updated-dependencies-json }}",
        )
        record = next(
            step
            for step in jobs["record-policy"]["steps"]
            if step.get("name") == "Record eligibility for this revision"
        )
        self.assertEqual(
            record["env"]["UPDATED_DEPENDENCIES"], "${{ needs.dependabot-metadata.outputs.updated_dependencies }}"
        )
        self.assertNotIn("UPDATE_TYPE", record["env"])

    @patch.object(dependabot, "current_event_pr")
    def test_file_policy_rejects_changes_during_collection(self, current: Mock) -> None:
        current.side_effect = [PR, {**PR, "merge_commit_sha": "changed"}]
        with self.assertRaises(ValueError):
            dependabot.file_policy(self.github)

    @patch.object(dependabot, "output")
    def test_discovery_limits_candidates(self, output: Mock) -> None:
        self.github.pages.side_effect = None
        self.github.pages.return_value = [PR, {**PR, "draft": True}]
        dependabot.discover(self.github)
        output.assert_any_call("pull_requests", [1])
        self.github.pages.return_value = [PR] * 257
        with self.assertRaises(ValueError):
            dependabot.discover(self.github)

    @patch.object(dependabot, "output")
    def test_discovery_targets_current_head_for_completed_workflow(self, output: Mock) -> None:
        self.github.pages.side_effect = None
        self.github.pages.return_value = [PR, {**PR, "number": 2, "head": {**PR["head"], "sha": "other"}}]
        run = {
            "event": "pull_request",
            "head_sha": "head",
            "head_branch": "dependabot/example",
            "head_repository": {"full_name": "owner/repo"},
        }
        self.github.event = {"workflow_run": run}
        dependabot.discover(self.github)
        output.assert_any_call("pull_requests", [1])
        changes: list[dict[str, Any]] = [
            {"head_sha": "old"},
            {"head_branch": "different"},
            {"event": "push"},
            {"head_repository": {"full_name": "fork/repo"}},
        ]
        for change in changes:
            with self.subTest(change=change):
                output.reset_mock()
                self.github.event = {"workflow_run": {**run, **change}}
                dependabot.discover(self.github)
                output.assert_any_call("pull_requests", [])
                output.assert_any_call("has_candidates", False)

    @patch("scripts.ci.dependabot.subprocess.run")
    @patch.object(dependabot, "output")
    def test_completed_workflow_discovers_and_approves_a_new_ready_pr(self, output: Mock, run: Mock) -> None:
        self.github.event = {
            "workflow_run": {
                "event": "pull_request_target",
                "head_sha": "head",
                "head_branch": "dependabot/example",
                "head_repository": {"full_name": "owner/repo"},
            }
        }
        self.github.pull_request.return_value["created_at"] = NOW.isoformat()
        original_pages = self.github.pages.side_effect
        self.github.pages.side_effect = lambda endpoint: (
            [PR] if endpoint == "pulls?state=open&base=master" else original_pages(endpoint)
        )
        dependabot.discover(self.github)
        self.assertEqual(output.call_args_list[0].args, ("pull_requests", [1]))
        dependabot.approve(self.github, output.call_args_list[0].args[1][0], NOW)
        self.github.repo.assert_any_call("pulls/1/reviews", "POST", {"commit_id": "head", "event": "APPROVE"})
        run.assert_called_once()

    def test_conflict_rebase_comments_only_on_confirmed_conflicting_dependabot_prs(self) -> None:
        self.github.event = {}
        self.github.pages.side_effect = None
        self.github.pages.return_value = [PR, {**PR, "user": {"login": "contributor"}}]
        self.github.repo.side_effect = lambda endpoint, *args: (
            {"behind_by": 2} if endpoint.startswith("compare/") else {}
        )
        for mergeable, state, comment in [
            (False, "dirty", True),
            (True, "clean", False),
            (False, "blocked", False),
            (None, "unknown", False),
            (None, "dirty", False),
            (True, "dirty", False),
        ]:
            with self.subTest(mergeable=mergeable, state=state):
                self.github.repo.reset_mock()
                self.github.pull_request.reset_mock()
                self.github.pull_request.return_value = {**PR, "mergeable": mergeable, "mergeable_state": state}
                dependabot.rebase_conflicts(self.github)
                self.assertEqual(self.github.pull_request.call_count, 2 if comment else 1)
                if comment:
                    self.github.repo.assert_any_call("compare/base...head")
                    self.github.repo.assert_any_call("issues/1/comments", "POST", {"body": "@dependabot rebase"})
                else:
                    self.github.repo.assert_not_called()

    def test_conflict_rebase_rechecks_pr_eligibility_and_surfaces_api_errors(self) -> None:
        self.github.event = {}
        self.github.pages.side_effect = None
        self.github.pages.return_value = [PR]
        changes: list[dict[str, Any]] = [
            {"state": "closed"},
            {"draft": True},
            {"user": {"login": "contributor"}},
            {"base": {**PR["base"], "ref": "other"}},
            {"head": {**PR["head"], "repo": {"full_name": "fork/repo"}}},
        ]
        for change in changes:
            with self.subTest(change=change):
                self.github.repo.reset_mock()
                self.github.pull_request.return_value = {**PR, "mergeable": False, "mergeable_state": "dirty", **change}
                dependabot.rebase_conflicts(self.github)
                self.github.repo.assert_not_called()
        self.github.pull_request.return_value = {**PR, "mergeable": False, "mergeable_state": "dirty"}
        self.github.repo.side_effect = RuntimeError("GitHub unavailable")
        with self.assertRaisesRegex(RuntimeError, "GitHub unavailable"):
            dependabot.rebase_conflicts(self.github)

    def test_rebase_requires_behind_and_unchanged_conflicting_revision(self) -> None:
        self.github.event = {"pull_request": PR}
        self.github.pages.side_effect = None
        conflict = {**PR, "mergeable": False, "mergeable_state": "dirty"}
        self.github.pull_request.return_value = conflict
        for comparison in [{"behind_by": 0}, {"behind_by": 1}]:
            with self.subTest(comparison=comparison):
                self.github.repo.reset_mock()
                self.github.repo.side_effect = None
                self.github.repo.return_value = comparison
                self.github.pull_request.side_effect = (
                    [conflict, {**conflict, "head": {**PR["head"], "sha": "new"}}]
                    if comparison["behind_by"] == 1
                    else None
                )
                dependabot.rebase_conflicts(self.github)
                self.assertFalse(any(call.args[1:2] == ("POST",) for call in self.github.repo.call_args_list))
        self.github.pull_request.side_effect = None
        for invalid_comparison in [None, {}, {"behind_by": True}, {"behind_by": -1}]:
            self.github.repo.return_value = invalid_comparison
            with self.subTest(comparison=invalid_comparison), self.assertRaisesRegex(
                ValueError, "invalid branch comparison"
            ):
                dependabot.rebase_conflicts(self.github)

    def test_pull_request_event_requests_rebase_only_for_that_conflicting_pr(self) -> None:
        self.github.event = {"pull_request": PR}
        self.github.pull_request.return_value = {**PR, "mergeable": False, "mergeable_state": "dirty"}
        self.github.repo.side_effect = lambda endpoint, *args: (
            {"behind_by": 1} if endpoint.startswith("compare/") else {}
        )
        dependabot.rebase_conflicts(self.github)
        self.github.pages.assert_not_called()
        self.github.repo.assert_any_call("issues/1/comments", "POST", {"body": "@dependabot rebase"})

    @patch("scripts.ci.dependabot.subprocess.run")
    def test_approval_is_bound_to_current_successful_evidence(self, run: Mock) -> None:
        self.github.pull_request.return_value["created_at"] = NOW.isoformat()
        dependabot.approve(self.github, 1, NOW)
        self.github.repo.assert_any_call("pulls/1/reviews", "POST", {"commit_id": "head", "event": "APPROVE"})
        run.assert_called_once_with(
            ["gh", "pr", "merge", "--auto", "--merge", "https://github.com/owner/repo/pull/1"], check=True
        )
        self.github.repo.reset_mock()
        run.reset_mock()
        self.github.review_state.return_value = {
            "reviewDecision": "APPROVED",
            "autoMergeRequest": {"enabledAt": "earlier"},
        }
        self.reviews = [
            {
                "user": {"login": "github-actions[bot]"},
                "state": "APPROVED",
                "commit_id": "head",
                "submitted_at": "2026-01-02",
            },
        ]
        dependabot.approve(self.github, 1, NOW)
        self.assertFalse(any(call.args[1:2] == ("POST",) for call in self.github.repo.call_args_list))
        run.assert_not_called()

    def test_build_evidence_only_queries_runs_for_the_current_head(self) -> None:
        self.assertTrue(dependabot.build_evidence(self.github, self.github.pull_request.return_value))
        endpoints = [call.args[0] for call in self.github.repo.call_args_list]
        self.assertEqual(len(endpoints), 2)
        for endpoint in endpoints:
            self.assertIn("head_sha=head&", endpoint)

    @patch("scripts.ci.dependabot.subprocess.run")
    def test_ineligible_success_status_never_approves_or_enables_auto_merge(self, run: Mock) -> None:
        env = {
            "FILES_SHA": "a" * 64,
            "METADATA_RESULT": "success",
            "FILES_ALLOWED": "true",
            "UPDATED_DEPENDENCIES": json.dumps([{"prevVersion": "3.22", "newVersion": "4.0"}]),
        }
        with patch.dict(os.environ, env):
            dependabot.record_policy(self.github)
        _, _, state, description = self.github.status.call_args.args
        self.assertEqual((state, description), ("success", "Not eligible for automatic approval"))
        self.policy.update(state=state, description=description)
        self.github.repo.reset_mock()
        dependabot.approve(self.github, 1, NOW)
        self.assertFalse(any(call.args[1:2] == ("POST",) for call in self.github.repo.call_args_list))
        run.assert_not_called()

    @patch("scripts.ci.dependabot.subprocess.run")
    def test_every_gate_rejects_unready_stale_or_untrusted_evidence(self, run: Mock) -> None:
        mutations: list[tuple[dict[str, Any], str, Any]] = [
            (self.github.pull_request.return_value, "draft", True),
            (self.github.pull_request.return_value, "mergeable", None),
            (self.policy, "state", "pending"),
            (self.policy, "creator", {"login": "someone-else"}),
            (self.policy, "description", "files-sha256:" + "f" * 64),
            (self.policy_run, "head_sha", "old"),
            (self.policy_run, "path", "other.yml"),
            (self.build["workflow_runs"][0], "conclusion", "failure"),
            (self.dependency_review["workflow_runs"][0], "conclusion", "failure"),
            (self.dependency_review["workflow_runs"][0], "head_sha", "old"),
            (self.safety, "description", "base:old"),
            (self.safety, "state", "failure"),
            (self.safety_run, "display_title", "wrong revision"),
            (self.github.review_state.return_value, "reviewDecision", "CHANGES_REQUESTED"),
        ]
        for target, key, value in mutations:
            with self.subTest(key=key, value=value):
                previous = target[key]
                target[key] = value
                try:
                    self.github.repo.reset_mock()
                    dependabot.approve(self.github, 1, NOW)
                    self.assertFalse(any(call.args[1:2] == ("POST",) for call in self.github.repo.call_args_list))
                    run.assert_not_called()
                finally:
                    target[key] = previous
        self.github.pull_request.side_effect = [PR, {**PR, "merge_commit_sha": "changed"}]
        dependabot.approve(self.github, 1, NOW)
        run.assert_not_called()

    def test_run_urls_build_limits_and_latest_status_selection(self) -> None:
        for url in ["https://evil.test/10", "https://github.com/owner/repo/actions/runs/not-a-number", None]:
            with self.assertRaises(ValueError):
                dependabot.evidence_run(self.github, {"target_url": url})
        self.github.repo.side_effect = None
        self.github.repo.return_value = None
        with self.assertRaises(ValueError):
            dependabot.evidence_run(self.github, self.policy)
        with self.assertRaises(ValueError):
            dependabot.matching_build({"total_count": 101}, PR, "owner/repo")
        with self.assertRaises(ValueError):
            dependabot.matching_dependency_review({"total_count": 101}, PR, "owner/repo")
        self.assertFalse(dependabot.matching_build({"total_count": 0, "workflow_runs": []}, PR, "owner/repo"))
        self.assertFalse(
            dependabot.matching_dependency_review({"total_count": 0, "workflow_runs": []}, PR, "owner/repo")
        )
        self.assertIsNone(dependabot.latest_status([], "unknown"))
        self.assertEqual(
            dependabot.latest_status([self.policy, {**self.policy, "id": 3}], self.policy["context"]),
            {**self.policy, "id": 3},
        )

    @patch("scripts.ci.dependabot.GitHub")
    def test_cli_dispatches_trusted_commands_and_retains_approval_logs(self, constructor: Mock) -> None:
        for command in ["start-policy", "file-policy", "record-policy", "discover", "rebase-conflicts"]:
            name = command.replace("-", "_")
            with patch("sys.argv", ["dependabot", command]), patch.object(dependabot, name) as target:
                dependabot.main()
                target.assert_called_once_with(constructor.return_value)
        with tempfile.TemporaryDirectory() as directory:
            with patch("sys.argv", ["dependabot", "approve"]), patch.dict(
                os.environ, {"PR_NUMBER": "1", "RUNNER_TEMP": directory}
            ), patch.object(dependabot, "approve") as approve:
                dependabot.main()
                approve.assert_called_once_with(constructor.return_value, 1)
                self.assertTrue((Path(directory) / "dependabot-approval.log").exists())
                approve.side_effect = ValueError("invalid evidence")
                with patch("sys.stderr", io.StringIO()), self.assertRaises(ValueError):
                    dependabot.main()
                self.assertIn("invalid evidence", (Path(directory) / "dependabot-approval.log").read_text())
