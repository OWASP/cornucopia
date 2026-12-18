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
    def test_nightly_approval_runs_three_times_two_hours_apart(self) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-nightly-approval.yml"
        schedule = yaml.safe_load(workflow.read_text(encoding="utf-8"))[True]["schedule"]
        self.assertEqual(schedule, [{"cron": "0 0,2,4 * * *"}])

    def test_conflict_rebase_workflow_runs_hourly_midnight_through_six_utc(self) -> None:
        workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-rebase-conflicts.yml"
        config = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        self.assertEqual(config[True], {"schedule": [{"cron": "0 0-6 * * *"}]})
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
        self.reviews: list[dict[str, Any]] = []
        self.github.pages.side_effect = self.pages
        self.github.repo.side_effect = self.repo
        self.github.review_state.return_value = {"reviewDecision": "REVIEW_REQUIRED", "autoMergeRequest": None}

    def pages(self, endpoint: str) -> list[dict[str, Any]]:
        return {
            "commits/head/statuses": [self.policy, self.safety],
            "pulls/1/files": self.files,
            "pulls/1/reviews": self.reviews,
        }[endpoint]

    def repo(self, endpoint: str, method: str = "GET", data: Any = None) -> Any:
        if method == "POST":
            return {}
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
        self.assertTrue(dependabot.files_allowed(FILES))
        for files in [[], [{"filename": "CODEOWNERS"}], [{"filename": "Pipfile", "previous_filename": "evil.py"}]]:
            self.assertFalse(dependabot.files_allowed(files))
        with self.assertRaises(ValueError):
            dependabot.files_digest(FILES, 2)
        self.assertTrue(dependabot.eligible(PR, "OWNER/REPO"))
        self.assertFalse(dependabot.eligible({**PR, "head": {**PR["head"], "repo": None}}, "owner/repo"))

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
                self.assertFalse(dependabot.versions_allowed(metadata))
            self.assertIn("Cannot confirm dependency version eligibility", logs.output[0])

    def test_workflow_passes_all_updated_dependency_versions_not_semver_classification(self) -> None:
        workflow_path = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "dependabot-auto-merge.yml"
        jobs = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))["jobs"]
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

    def test_conflict_rebase_comments_only_on_confirmed_conflicting_dependabot_prs(self) -> None:
        self.github.pages.side_effect = None
        self.github.pages.return_value = [PR, {**PR, "user": {"login": "contributor"}}]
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
                self.github.pull_request.assert_called_once_with(1)
                if comment:
                    self.github.repo.assert_called_once_with(
                        "issues/1/comments", "POST", {"body": "@dependabot rebase"}
                    )
                else:
                    self.github.repo.assert_not_called()

    def test_conflict_rebase_rechecks_pr_eligibility_and_surfaces_api_errors(self) -> None:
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

    @patch("scripts.ci.dependabot.subprocess.run")
    @patch("scripts.ci.dependency_safety.check_release_ages", return_value=[])
    def test_approval_is_bound_to_current_successful_evidence(self, ages: Mock, run: Mock) -> None:
        dependabot.approve(self.github, 1, NOW)
        self.github.repo.assert_any_call("pulls/1/reviews", "POST", {"commit_id": "head", "event": "APPROVE"})
        run.assert_called_once_with(["gh", "pr", "merge", "--auto", "https://github.com/owner/repo/pull/1"], check=True)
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
        dependabot.approve(self.github, 1, NOW)
        self.assertFalse(any(call.args[1:2] == ("POST",) for call in self.github.repo.call_args_list))
        run.assert_not_called()

    @patch("scripts.ci.dependabot.subprocess.run")
    @patch("scripts.ci.dependency_safety.check_release_ages", return_value=[])
    def test_every_gate_rejects_unready_stale_or_untrusted_evidence(self, ages: Mock, run: Mock) -> None:
        mutations: list[tuple[dict[str, Any], str, Any]] = [
            (self.github.pull_request.return_value, "draft", True),
            (self.github.pull_request.return_value, "created_at", "2026-01-02T23:59:59Z"),
            (self.github.pull_request.return_value, "mergeable", None),
            (self.policy, "state", "pending"),
            (self.policy, "creator", {"login": "someone-else"}),
            (self.policy, "description", "files-sha256:" + "f" * 64),
            (self.policy_run, "head_sha", "old"),
            (self.policy_run, "path", "other.yml"),
            (self.build["workflow_runs"][0], "conclusion", "failure"),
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
        ages.return_value = [{"ready": False}]
        dependabot.approve(self.github, 1, NOW)
        run.assert_not_called()
        ages.return_value = []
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
        self.assertFalse(dependabot.matching_build({"total_count": 0, "workflow_runs": []}, PR, "owner/repo"))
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
