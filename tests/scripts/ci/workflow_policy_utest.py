import tempfile
import unittest
from pathlib import Path

import yaml

from scripts.ci.workflow_policy import validate_use, validate_workflows


class WorkflowPolicyTest(unittest.TestCase):
    def test_release_can_only_be_triggered_by_version_tag_pushes(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load(
            (root / ".github/workflows/release.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )
        self.assertEqual(workflow["on"], {"push": {"tags": ["v*"]}})

    def test_external_actions_must_be_approved_and_fully_pinned(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            validate_use("actions/checkout@" + "a" * 40, root)
            for value in ["actions/checkout@v6", "unknown/action@" + "a" * 40, "actions/checkout"]:
                with self.assertRaises(ValueError):
                    validate_use(value, root)

    def test_local_workflow_paths_cannot_escape_or_reference_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".github/workflows").mkdir(parents=True)
            (root / ".github/workflows/child.yml").write_text("jobs: {}")
            validate_use("./.github/workflows/child.yml", root)
            for value in ["./.github/workflows/missing.yml", "./.github/workflows/../../outside"]:
                with self.assertRaises(ValueError):
                    validate_use(value, root)

    def test_dependency_safety_action_is_explicitly_trusted_and_checks_nested_actions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            use = "./.github/actions/dependency-safety"
            with self.assertRaises(ValueError):
                validate_use(use, root)
            action = root / ".github/actions/dependency-safety/action.yml"
            action.parent.mkdir(parents=True)
            for steps, valid in [
                ([{"shell": "bash", "run": "python -m scripts.ci.dependency_safety prepare"}], True),
                ([{"uses": "actions/checkout@" + "a" * 40}], True),
                ([{"uses": "actions/checkout@v6"}], False),
                ([{"uses": "unknown/action@" + "a" * 40}], False),
                ([{"uses": "./.github/actions/dependency-safety"}], False),
            ]:
                action.write_text(yaml.safe_dump({"runs": {"using": "composite", "steps": steps}}))
                if valid:
                    validate_use(use, root)
                else:
                    with self.assertRaises(ValueError):
                        validate_use(use, root)
            action.write_text(yaml.safe_dump({"runs": {"using": "node24"}}))
            with self.assertRaises(ValueError):
                validate_use(use, root)
            with self.assertRaises(ValueError):
                validate_use("./.github/actions/other", root)

    def test_only_hardening_inside_each_executing_job_satisfies_policy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflows = root / ".github/workflows"
            workflows.mkdir(parents=True)
            with self.assertRaises(ValueError):
                validate_workflows(root)
            hardening = {"uses": "step-security/harden-runner@" + "a" * 40, "with": {"egress-policy": "audit"}}
            valid_job = {
                "runs-on": "ubuntu-latest",
                "steps": [hardening, {"uses": "actions/checkout@" + "a" * 40}, {"run": "true"}],
            }
            (workflows / "child.yml").write_text("jobs: {}")
            (workflows / "ignored.txt").write_text("not YAML")
            cases = [
                (valid_job, True),
                ({**valid_job, "runs-on": "windows-latest"}, False),
                ({**valid_job, "steps": [{"run": "echo missing hardening"}]}, False),
                ({**valid_job, "steps": [{**hardening, "if": False}]}, False),
                ({**valid_job, "steps": [{**hardening, "with": {}}]}, False),
            ]
            for job, valid in cases:
                (workflows / "main.yml").write_text(
                    yaml.safe_dump({"jobs": {"execute": job, "child": {"uses": "./.github/workflows/child.yml"}}})
                )
                if valid:
                    validate_workflows(root)
                else:
                    with self.assertRaises(ValueError):
                        validate_workflows(root)
