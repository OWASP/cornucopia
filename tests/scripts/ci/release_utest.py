import os
import subprocess
import unittest
from unittest.mock import Mock, patch

from scripts.ci import release
from scripts.ci.github import GitHub


class ReleaseTest(unittest.TestCase):
    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_existing_push_and_manual_tag_selection(self, run: Mock, output: Mock) -> None:
        environment = {
            "EVENT_NAME": "push",
            "EVENT_REF": "refs/tags/v3.0",
            "PUSH_TAG": "v3.0",
            "INPUT_TAG": "v2.0",
        }
        with patch.dict(os.environ, environment):
            release.validate_tag()
            output.assert_called_with("tag_name", "v3.0")
            run.assert_called_with(["git", "check-ref-format", "refs/tags/v3.0"], check=True, capture_output=True)
            os.environ.update({"EVENT_NAME": "workflow_dispatch", "EVENT_REF": "refs/heads/master"})
            release.validate_tag()
            output.assert_called_with("tag_name", "v2.0")

    @patch.object(release, "output")
    @patch("scripts.ci.release.subprocess.run")
    def test_wrong_branches_unsupported_events_and_invalid_tags_never_emit_a_release_tag(
        self, run: Mock, output: Mock
    ) -> None:
        environment = {"EVENT_NAME": "workflow_dispatch", "EVENT_REF": "refs/heads/other", "INPUT_TAG": "v3.0"}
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
            os.environ["INPUT_TAG"] = "vbad\ninjected=value"
            run.side_effect = subprocess.CalledProcessError(1, ["git"])
            with self.assertRaises(ValueError):
                release.validate_tag()
        output.assert_not_called()

    def test_publication_is_bound_to_the_exact_tag_and_release_id(self) -> None:
        github = Mock(spec=GitHub)
        github.repo.return_value = {"id": 123, "tag_name": "v3.0/topic"}
        release.publish(github, "v3.0/topic")
        github.repo.assert_any_call("releases/tags/v3.0%2Ftopic")
        github.repo.assert_called_with("releases/123", "PATCH", {"draft": False})
        for invalid in [
            {"id": 123, "tag_name": "other"},
            {"id": "123", "tag_name": "v3.0"},
            {"id": 0, "tag_name": "v3.0"},
        ]:
            github.repo.return_value = invalid
            with self.assertRaises(ValueError):
                release.publish(github, "v3.0")

    @patch.object(release, "GitHub")
    def test_cli_delegates_to_tested_functions(self, github: Mock) -> None:
        with patch("sys.argv", ["release", "validate-tag"]), patch.object(release, "validate_tag") as validate:
            release.main()
            validate.assert_called_once_with()
        with patch("sys.argv", ["release", "publish"]), patch.dict(os.environ, {"TAG_NAME": "v3.0"}), patch.object(
            release, "publish"
        ) as publish:
            release.main()
            publish.assert_called_once_with(github.return_value, "v3.0")
