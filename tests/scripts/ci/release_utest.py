import os
import shlex
import subprocess
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, call, patch

import yaml

from scripts.ci import release
from scripts.ci.github import GitHub


class ReleaseTest(unittest.TestCase):
    def test_prerelease_workflow_uploads_everything_before_publication(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load((root / ".github" / "workflows" / "pre-release.yml").read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        build = jobs["pre-release"]
        steps = build["steps"]
        prepare = next(step for step in steps if step.get("id") == "prepare_tag")
        upload = next(step for step in steps if step.get("id") == "release")
        self.assertIn("prepare-prerelease", prepare["run"])
        self.assertTrue(upload["with"]["draft"])
        self.assertTrue(upload["with"]["fail_on_unmatched_files"])
        self.assertEqual(upload["with"]["tag_name"], "${{ steps.prepare_tag.outputs.tag_name }}")
        self.assertFalse(any("gh release delete" in step.get("run", "") for step in steps))
        sbom = jobs["sbom"]
        for key in ["tag_name", "commit_sha", "release_id", "uploaded_release_id"]:
            self.assertIn("needs.pre-release.outputs.", sbom["with"][key])
        publish = jobs["publish-release"]
        self.assertIn("sbom", publish["needs"])
        self.assertIn("pre-release", publish["needs"])
        self.assertIn("scripts.ci.release publish", publish["steps"][-1]["run"])
        self.assertIn("needs.pre-release.outputs.assets", publish["steps"][-1]["env"]["UPLOADED_ASSETS"])

    def test_release_generates_pdf_guides_for_the_uploaded_guide_languages(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load((root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"]["tagged-release"]["steps"]
        build = next(step["run"] for step in steps if step.get("name") == "Generate new output file")
        command = next(line for line in build.splitlines() if "scripts/convert.py" in line and "-lt guide" in line)
        args = shlex.split(command)
        self.assertIn("--pdf", args)
        for flag, value in [("-l", "all"), ("-lt", "guide"), ("-v", "3.0"), ("-e", "webapp")]:
            self.assertEqual(args[args.index(flag) + 1], value)
        upload = next(step["with"]["files"] for step in steps if step.get("name") == "Upload assets to the draft")
        odt = {
            line.strip().removesuffix(".odt")
            for line in upload.splitlines()
            if "_guide_bridge_" in line and line.endswith(".odt")
        }
        pdf = {
            line.strip().removesuffix(".pdf")
            for line in upload.splitlines()
            if "_guide_bridge_" in line and line.endswith(".pdf")
        }
        self.assertTrue(odt)
        self.assertEqual(odt, pdf)

    def setUp(self) -> None:
        self.sha = "a" * 40
        self.other_sha = "b" * 40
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
        self.tag = "v3.0.0"
        self.obj: dict[str, Any] | None = {"type": "commit", "sha": self.sha}
        self.tags: dict[str, dict[str, Any]] = {}
        self.master: dict[str, Any] = {"object": {"type": "commit", "sha": "d" * 40}}
        self.comparison_status = "ahead"
        self.merge_base_override: str | None = None
        self.assets = [{"name": "deck.zip", "state": "uploaded", "size": 20}]
        self.github = Mock(spec=GitHub)
        self.github.repo.side_effect = self.repo
        self.github.pages.side_effect = lambda endpoint: (self.releases if endpoint == "releases" else self.assets)
        self.environment = {
            "EVENT_NAME": "push",
            "EVENT_REF": "refs/tags/v3.0.0",
            "PUSH_TAG": "v3.0.0",
            "TAG_NAME": "v3.0.0",
            "COMMIT_SHA": self.sha,
            "RELEASE_ID": "123",
            "UPLOADED_RELEASE_ID": "123",
            "UPLOADED_ASSETS": '[{"name":"deck.zip"}]',
            "GITHUB_RUN_ID": "42",
            "GITHUB_SHA": self.sha,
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
            return refs + ([{"ref": f"refs/tags/{self.tag}", "object": self.obj}] if self.obj is not None else [])
        if endpoint.startswith("git/tags/"):
            return self.tags[endpoint.removeprefix("git/tags/")]
        if endpoint == "git/ref/heads/master":
            return self.master
        if endpoint.startswith("compare/"):
            base = endpoint.removeprefix("compare/").split("...")[0]
            return {
                "status": self.comparison_status,
                "merge_base_commit": {"sha": self.merge_base_override or base},
            }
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

    @patch("scripts.ci.release.subprocess.run")
    def test_only_matching_tag_pushes_are_accepted_before_any_side_effects(self, run: Mock) -> None:
        cases = [
            ("workflow_dispatch", "refs/heads/master"),
            ("schedule", "refs/tags/v3.0.0"),
            ("push", "refs/heads/v3.0.0"),
            ("push", "refs/tags/v2.0.0"),
        ]
        for event, ref in cases:
            with self.subTest(event=event, ref=ref), patch.dict(os.environ, {"EVENT_NAME": event, "EVENT_REF": ref}):
                with self.assertRaisesRegex(ValueError, "tag push"):
                    release.prepare(self.github)
        run.assert_not_called()
        self.github.repo.assert_not_called()
        self.github.pages.assert_not_called()
        self.output.assert_not_called()

    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_tag_selection_uses_the_pushed_tag(self, run: Mock, output: Mock) -> None:
        release.validate_tag()
        output.assert_called_with("tag_name", "v3.0.0")
        run.assert_called_with(["git", "check-ref-format", "refs/tags/v3.0.0"], check=True, capture_output=True)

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
        for tag in versions:
            with self.subTest(tag=tag), patch.dict(os.environ, {"PUSH_TAG": tag, "EVENT_REF": f"refs/tags/{tag}"}):
                self.assertEqual(release.validate_tag(), tag)
                run.assert_called_with(["git", "check-ref-format", f"refs/tags/{tag}"], check=True, capture_output=True)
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
        for tag in versions:
            with self.subTest(tag=tag), patch.dict(os.environ, {"PUSH_TAG": tag}):
                with self.assertRaisesRegex(ValueError, "SemVer 2.0"):
                    release.prepare(self.github)
        run.assert_not_called()
        self.github.repo.assert_not_called()
        self.github.pages.assert_not_called()
        self.output.assert_not_called()

    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_semver_tags_must_also_be_valid_git_refs(self, run: Mock, output: Mock) -> None:
        environment = {"PUSH_TAG": "v1.2.3+build.lock", "EVENT_REF": "refs/tags/v1.2.3+build.lock"}
        with patch.dict(os.environ, environment):
            run.side_effect = subprocess.CalledProcessError(1, ["git"])
            with self.assertRaisesRegex(ValueError, "valid Git tag"):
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
    def test_pushed_tag_gets_a_draft_without_modifying_the_tag(self, run: Mock) -> None:
        self.releases.clear()
        release.prepare(self.github)
        self.github.repo.assert_any_call(
            "releases",
            "POST",
            {"tag_name": "v3.0.0", "target_commitish": self.sha, "name": "v3.0.0", "draft": True},
        )
        self.output.assert_any_call("commit_sha", self.sha)
        self.assertFalse(any(request.args[:2] == ("git/refs", "POST") for request in self.github.repo.call_args_list))

    def test_prerelease_creates_unique_tag_and_draft_and_reuses_them_on_retry(self) -> None:
        self.tag = "pre-release-42"
        self.obj = None
        self.releases.clear()
        with patch.dict(os.environ, {"EVENT_NAME": "push", "EVENT_REF": "refs/heads/master"}):
            release.prepare_prerelease(self.github)
            self.github.repo.assert_any_call("git/refs", "POST", {"ref": f"refs/tags/{self.tag}", "sha": self.sha})
            self.github.repo.assert_any_call(
                "releases",
                "POST",
                {
                    "tag_name": self.tag,
                    "target_commitish": self.sha,
                    "name": self.tag,
                    "draft": True,
                    "prerelease": True,
                },
            )
            self.output.assert_has_calls(
                [call("tag_name", self.tag), call("commit_sha", self.sha), call("release_id", "123")]
            )
            self.github.repo.reset_mock()
            release.prepare_prerelease(self.github)
            self.assertTrue(all(request.args[1:] == () for request in self.github.repo.call_args_list))

    def test_prerelease_preparation_fails_closed_before_mutation(self) -> None:
        self.tag = "pre-release-42"
        self.draft["tag_name"] = self.tag
        cases: list[tuple[dict[str, str], dict[str, Any], str, str]] = [
            ({"EVENT_NAME": "workflow_dispatch"}, {}, self.sha, "push to master"),
            ({"EVENT_REF": "refs/heads/other"}, {}, self.sha, "push to master"),
            ({"GITHUB_RUN_ID": "0"}, {}, self.sha, "Invalid pre-release"),
            ({"GITHUB_SHA": "invalid"}, {}, self.sha, "Invalid pre-release"),
            ({}, {"draft": False}, self.sha, "unpublished"),
            ({}, {"immutable": True}, self.sha, "unpublished"),
            ({}, {"prerelease": False}, self.sha, "pre-release draft"),
            ({}, {"target_commitish": "other"}, self.sha, "different commit"),
            ({}, {}, self.other_sha, "different commit"),
        ]
        for environment, changes, tag_sha, message in cases:
            with self.subTest(environment=environment, changes=changes, message=message):
                self.releases[:] = [{**self.draft, **changes}]
                self.obj = {"type": "commit", "sha": tag_sha}
                self.github.repo.reset_mock()
                with patch.dict(os.environ, {"EVENT_NAME": "push", "EVENT_REF": "refs/heads/master", **environment}):
                    with self.assertRaisesRegex(ValueError, message):
                        release.prepare_prerelease(self.github)
                self.assertFalse(
                    any(request.args[1:2] in [("POST",), ("PATCH",)] for request in self.github.repo.call_args_list)
                )
        self.releases.append({**self.draft, "id": 456})
        with patch.dict(os.environ, {"EVENT_NAME": "push", "EVENT_REF": "refs/heads/master"}):
            with self.assertRaisesRegex(ValueError, "Multiple releases"):
                release.prepare_prerelease(self.github)
        self.releases.clear()
        self.obj = None
        self.comparison_status = "diverged"
        self.github.repo.reset_mock()
        with patch.dict(os.environ, {"EVENT_NAME": "push", "EVENT_REF": "refs/heads/master"}):
            with self.assertRaisesRegex(ValueError, "ancestor of master"):
                release.prepare_prerelease(self.github)
        self.assertFalse(any(request.args[1:2] == ("POST",) for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_only_master_ancestors_and_the_master_tip_are_eligible(self, run: Mock) -> None:
        for status in ["ahead", "identical"]:
            with self.subTest(status=status):
                self.comparison_status = status
                master_sha = self.sha if status == "identical" else "d" * 40
                self.master["object"]["sha"] = master_sha
                release.prepare(self.github)
                self.github.repo.assert_any_call("git/ref/heads/master")
                self.github.repo.assert_any_call(f"compare/{self.sha}...{master_sha}")

    @patch("scripts.ci.release.subprocess.run")
    def test_off_master_commits_are_rejected_before_tag_or_release_mutations(self, run: Mock) -> None:
        for status, merge_base in [("behind", None), ("diverged", None), ("unknown", None), ("ahead", "e" * 40)]:
            for existing_draft in [False, True]:
                with self.subTest(existing_draft=existing_draft, status=status):
                    self.releases[:] = [self.draft] if existing_draft else []
                    self.comparison_status = status
                    self.merge_base_override = merge_base
                    self.github.repo.reset_mock()
                    with self.assertRaisesRegex(ValueError, "ancestor of master"):
                        release.prepare(self.github)
                    self.assertTrue(all(request.args[1:] == () for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_master_ancestry_is_rechecked_before_upload_and_publication(self, run: Mock) -> None:
        release.prepare(self.github)
        self.github.repo.reset_mock()
        self.comparison_status = "diverged"
        with self.assertRaisesRegex(ValueError, "ancestor of master"):
            release.verify(self.github, "v3.0.0", self.sha, 123)
        with self.assertRaisesRegex(ValueError, "ancestor of master"):
            release.publish(self.github, "v3.0.0", self.sha, 123, ["deck.zip"])
        self.assertFalse(any("PATCH" in request.args for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_invalid_or_unavailable_master_evidence_fails_closed(self, run: Mock) -> None:
        for obj in [
            {"type": "tag", "sha": "d" * 40},
            {"type": "commit", "sha": "invalid"},
            {"type": "commit", "sha": None},
        ]:
            with self.subTest(obj=obj):
                self.master["object"] = obj
                with self.assertRaisesRegex(ValueError, "master branch"):
                    release.prepare(self.github)
        self.master["object"] = {"type": "commit", "sha": "d" * 40}
        original = self.github.repo.side_effect

        def unavailable(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
            if endpoint.startswith("compare/"):
                raise RuntimeError("Comparison unavailable")
            return original(endpoint, method, data)

        self.github.repo.side_effect = unavailable
        with self.assertRaisesRegex(RuntimeError, "Comparison unavailable"):
            release.prepare(self.github)
        self.assertFalse(any("POST" in request.args for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_unsafe_preparation_never_creates_or_updates_tags_or_releases(self, run: Mock) -> None:
        cases: list[tuple[dict[str, bool], bool]] = [
            ({"draft": False}, False),
            ({"immutable": True}, False),
            ({}, True),
        ]
        for changes, missing_tag in cases:
            with self.subTest(changes=changes, missing_tag=missing_tag):
                self.releases[:] = [{**self.draft, **changes}]
                self.obj = None if missing_tag else {"type": "commit", "sha": self.sha}
                self.github.repo.reset_mock()
                with self.assertRaises(ValueError):
                    release.prepare(self.github)
                self.assertTrue(all(request.args[1:] == () for request in self.github.repo.call_args_list))

    @patch("scripts.ci.release.subprocess.run")
    def test_duplicate_drafts_are_rejected_before_any_mutations(self, run: Mock) -> None:
        self.releases.append({**self.draft, "id": 456})
        with self.assertRaisesRegex(ValueError, "Multiple releases"):
            release.prepare(self.github)
        self.github.repo.assert_not_called()

    @patch("scripts.ci.release.subprocess.run")
    def test_annotated_tags_are_peeled_and_tag_names_are_url_encoded(self, run: Mock) -> None:
        self.obj = {"type": "tag", "sha": "c" * 40}
        self.tags["c" * 40] = {"object": {"type": "commit", "sha": self.sha}}
        self.assertEqual(release.tag_commit(self.github, "v3.0.0"), self.sha)
        release.prepare(self.github)
        self.github.repo.assert_any_call(f"compare/{self.sha}...{'d' * 40}")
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
        for refs in [None, {"type": "commit", "sha": self.other_sha}]:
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

    def test_cleanup_prereleases_workflow_schedule_and_permissions(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "cleanup-prereleases.yml").read_text(encoding="utf-8")
        )
        # PyYAML parses bare "on" as boolean True
        triggers = workflow.get("on", workflow.get(True))
        self.assertEqual(triggers["schedule"], [{"cron": "0 1 * * *"}])
        self.assertIn("workflow_dispatch", triggers)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        job = workflow["jobs"]["cleanup"]
        self.assertEqual(job["permissions"], {"contents": "write"})
        self.assertIn("step-security/harden-runner@", job["steps"][0]["uses"])
        self.assertEqual(job["steps"][-1]["run"], "python -m scripts.ci.release cleanup-prereleases")

    def test_cleanup_prereleases_keeps_latest_and_in_flight_draft(self) -> None:
        self.releases = [
            {
                "id": 10,
                "tag_name": "pre-release-10",
                "prerelease": True,
                "draft": False,
                "immutable": False,
                "published_at": "2027-01-01T22:00:00Z",
                "created_at": "2027-01-01T21:50:00Z",
            },
            {
                "id": 11,
                "tag_name": "pre-release-11",
                "prerelease": True,
                "draft": True,
                "immutable": False,
                "published_at": None,
                "created_at": "2027-01-02T00:55:00Z",
            },
            {
                "id": 9,
                "tag_name": "pre-release-9",
                "prerelease": True,
                "draft": False,
                "immutable": False,
                "published_at": "2027-01-01T18:00:00Z",
                "created_at": "2027-01-01T17:50:00Z",
            },
            {
                "id": 8,
                "tag_name": "pre-release-8",
                "prerelease": True,
                "draft": True,
                "immutable": False,
                "published_at": None,
                "created_at": "2026-12-30T10:00:00Z",
            },
            {
                "id": 7,
                "tag_name": "pre-release",
                "prerelease": True,
                "draft": True,
                "immutable": False,
                "published_at": None,
                "created_at": "2026-12-16T16:40:25Z",
            },
            {
                "id": 6,
                "tag_name": "pre-release-6",
                "prerelease": True,
                "draft": False,
                "immutable": True,
                "published_at": "2026-12-15T10:00:00Z",
                "created_at": "2026-12-15T09:50:00Z",
            },
            {
                "id": 5,
                "tag_name": "v3.5.16",
                "prerelease": False,
                "draft": False,
                "immutable": False,
                "published_at": "2026-12-29T12:00:00Z",
                "created_at": "2026-12-29T11:50:00Z",
            },
            {
                "id": 4,
                "tag_name": "v3.6.0-rc.1",
                "prerelease": True,
                "draft": False,
                "immutable": False,
                "published_at": "2026-12-10T10:00:00Z",
                "created_at": "2026-12-10T09:50:00Z",
            },
        ]
        existing_tags = {"pre-release-9", "pre-release-8"}
        deleted_releases: list[str] = []
        deleted_tags: list[str] = []

        def api(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
            if method == "DELETE" and endpoint.startswith("releases/"):
                deleted_releases.append(endpoint)
                return None
            if method == "DELETE" and endpoint.startswith("git/refs/tags/"):
                deleted_tags.append(endpoint)
                return None
            if endpoint.startswith("git/matching-refs/tags/"):
                tag = endpoint.removeprefix("git/matching-refs/tags/")
                if tag in existing_tags:
                    return [{"ref": f"refs/tags/{tag}", "object": {"type": "commit", "sha": self.sha}}]
                return []
            raise AssertionError(f"Unexpected API request: {method} {endpoint}")

        self.github.repo.side_effect = api
        deleted = release.cleanup_prereleases(self.github)
        self.assertEqual(deleted, 3)
        self.assertEqual(deleted_releases, ["releases/9", "releases/8", "releases/7"])
        self.assertEqual(deleted_tags, ["git/refs/tags/pre-release-9", "git/refs/tags/pre-release-8"])

    def test_cleanup_prereleases_handles_empty_and_draft_only_repos(self) -> None:
        self.releases = []
        self.assertEqual(release.cleanup_prereleases(self.github), 0)
        self.github.repo.assert_not_called()

        self.releases = [
            {
                "id": 2,
                "tag_name": "pre-release-2",
                "prerelease": True,
                "draft": True,
                "immutable": False,
                "published_at": None,
                "created_at": "2027-01-02T00:00:00Z",
            },
            {
                "id": 1,
                "tag_name": "pre-release-1",
                "prerelease": True,
                "draft": True,
                "immutable": False,
                "published_at": None,
                "created_at": "2027-01-01T00:00:00Z",
            },
        ]
        deleted_releases: list[str] = []

        def api(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
            if method == "DELETE" and endpoint.startswith("releases/"):
                deleted_releases.append(endpoint)
                return None
            if endpoint.startswith("git/matching-refs/tags/"):
                return []
            raise AssertionError(f"Unexpected API request: {method} {endpoint}")

        self.github.repo.side_effect = api
        self.assertEqual(release.cleanup_prereleases(self.github), 1)
        self.assertEqual(deleted_releases, ["releases/1"])

    def test_cleanup_prereleases_skips_tag_deletion_when_shared_with_kept_release(self) -> None:
        self.releases = [
            {
                "id": 2,
                "tag_name": "pre-release",
                "prerelease": True,
                "draft": False,
                "immutable": False,
                "published_at": "2027-01-02T00:00:00Z",
                "created_at": "2027-01-02T00:00:00Z",
            },
            {
                "id": 1,
                "tag_name": "pre-release",
                "prerelease": True,
                "draft": False,
                "immutable": False,
                "published_at": "2027-01-01T00:00:00Z",
                "created_at": "2027-01-01T00:00:00Z",
            },
        ]
        deleted_releases: list[str] = []

        def api(endpoint: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
            if method == "DELETE" and endpoint.startswith("releases/"):
                deleted_releases.append(endpoint)
                return None
            raise AssertionError(f"Unexpected API request: {method} {endpoint}")

        self.github.repo.side_effect = api
        self.assertEqual(release.cleanup_prereleases(self.github), 1)
        self.assertEqual(deleted_releases, ["releases/1"])

    @patch.object(release, "GitHub")
    def test_cli_delegates_to_tested_functions(self, github: Mock) -> None:
        with patch("sys.argv", ["release", "validate-tag"]), patch.object(release, "validate_tag") as validate:
            release.main()
            validate.assert_called_once_with()
        with patch("sys.argv", ["release", "prepare"]), patch.object(release, "prepare") as prepare:
            release.main()
            prepare.assert_called_once_with(github.return_value)
        with patch("sys.argv", ["release", "prepare-prerelease"]), patch.object(
            release, "prepare_prerelease"
        ) as prepare_pre:
            release.main()
            prepare_pre.assert_called_once_with(github.return_value)
        with patch("sys.argv", ["release", "cleanup-prereleases"]), patch.object(
            release, "cleanup_prereleases", return_value=2
        ) as cleanup_pre:
            release.main()
            cleanup_pre.assert_called_once_with(github.return_value)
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
