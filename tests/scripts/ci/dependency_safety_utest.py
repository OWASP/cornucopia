import base64
import copy
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import yaml

from scripts.ci import dependency_safety as safety
from scripts.ci.github import GitHub

PACKAGE = {"ecosystem": "npm", "name": "@example/package", "version": "1.2.3"}
CLEAN: dict[str, Any] = {"scanned": 1, "findings": [], "manualReview": []}
FLAGGED: dict[str, Any] = {
    **CLEAN,
    "findings": [
        {**PACKAGE, "rules": ["typosquatting"], "risk_score": {"score": 7.0, "label": "high_risk"}, "risks": []}
    ],
}
NO_HEX: dict[str, Any] = {"scanned": False, "findings": [], "manualReview": []}
NO_VET: dict[str, Any] = {"scanned": 0, "findings": [], "manualReview": []}


def workflow_settings() -> dict[str, str]:
    root = Path(__file__).resolve().parents[3]
    workflow = yaml.safe_load((root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8"))
    report = next(
        step for step in workflow["jobs"]["report"]["steps"] if step.get("with", {}).get("command") == "report"
    )
    return {
        "guarddog_rate_limit": safety.DEFAULT_GUARDDOG_RATE_LIMIT,
        "hex_scanner_version": report["with"]["hex-scanner-version"],
        "vet_scanner_version": report["with"]["vet-scanner-version"],
        "vet_blocking_score": report["with"]["vet-blocking-score"],
        "guarddog_blocking_score": report["with"]["guarddog-blocking-score"],
        **{key.removeprefix("DEPENDENCY_SAFETY_").lower(): value for key, value in workflow["env"].items()},
    }


def setUpModule() -> None:
    settings = workflow_settings()
    configured = patch.object(safety, "SETTINGS", safety.load_settings(settings), create=True)
    configured.start()
    unittest.addModuleCleanup(configured.stop)


def settings_args() -> list[str]:
    return [f"--{name.replace('_', '-')}={value}" for name, value in workflow_settings().items()]


def bot(body: str) -> dict[str, Any]:
    return {"user": {"login": "github-actions[bot]"}, "body": body}


def github_fixture() -> Mock:
    github = Mock(spec=GitHub)
    github.repository = "owner/repo"
    github.run_id = "1"
    github.run_url = "https://github.com/owner/repo/actions/runs/1"
    github.server = "https://github.com"
    github.event = {"pull_request": {"number": 1, "head": {"sha": "head"}, "base": {"sha": "base"}, "changed_files": 1}}
    github.pull_request.return_value = {**github.event["pull_request"], "state": "open"}
    github.pages.return_value = []
    github.repo.return_value = {"id": 123}
    return github


class DependencyPolicyTest(unittest.TestCase):
    def test_exact_registry_versions_and_invalid_identifiers(self) -> None:
        added = {**PACKAGE, "change_type": "added"}
        self.assertEqual(safety.packages_from_diff([added, added, {**added, "change_type": "removed"}]), [PACKAGE])
        self.assertEqual(safety.packages_from_diff([{**added, "ecosystem": "hex"}]), [])
        self.assertEqual(
            safety.packages_from_diff(
                [{**added, "ecosystem": "pip", "name": "some_python-package", "version": "1.0rc1"}]
            )[0]["ecosystem"],
            "pypi",
        )
        for invalid in [
            {"name": "../payload"},
            {"name": "--option"},
            {"version": "^1.2.3"},
            {"version": "https://example.test/x"},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                safety.packages_from_diff([{**added, **invalid}])
        with self.assertRaises(ValueError):
            safety.packages_from_diff(json.loads("null"))
        with self.assertRaises(ValueError):
            safety.packages_from_diff([{**added, "version": f"1.0.{number}"} for number in range(201)])

    def test_file_coverage_is_not_borrowed_from_unrelated_changes(self) -> None:
        diff = [{**PACKAGE, "change_type": "added", "manifest": "site/pnpm-lock.yaml"}]

        def changed(filename: str) -> dict[str, str]:
            return {"filename": filename, "status": "modified"}

        self.assertEqual(
            safety.dependency_policy([changed("site/package.json"), changed("site/pnpm-lock.yaml")], diff)[
                "manualReview"
            ],
            [],
        )
        uncovered = safety.dependency_policy([changed("site/pnpm-lock.yaml"), changed("requirements.txt")], diff)
        self.assertEqual(uncovered["packages"], [PACKAGE])
        self.assertEqual(len(uncovered["warnings"]), 1)
        self.assertIn("requirements.txt", uncovered["warnings"][0])
        for files, changes in [
            ([changed("site/pnpm-lock.yaml")], []),
            ([{"filename": "site/pnpm-lock.yaml", "status": "removed"}], diff),
            (
                [{"filename": "site/pnpm-lock.yaml", "previous_filename": "old/pnpm-lock.yaml", "status": "renamed"}],
                diff,
            ),
            ([changed("go.mod")], []),
            ([changed("copi.owasp.org/mix.exs")], []),
        ]:
            result = safety.dependency_policy(files, changes)
            self.assertTrue(result["manualReview"] or result["warnings"])
        self.assertEqual(
            safety.dependency_policy([changed("README.md"), changed("copi.owasp.org/mix.lock")], [])["manualReview"], []
        )
        for ecosystem in ["npm", "pip", "hex", "unsupported"]:
            filename = {"npm": ".npmrc", "pip": "pyproject.toml", "hex": "mix.lock", "unsupported": "Dockerfile"}[
                ecosystem
            ]
            self.assertEqual(safety.dependency_kind(filename), ecosystem)

    def test_non_registry_and_unsupported_entries_require_review(self) -> None:
        entry = {**PACKAGE, "change_type": "added", "manifest": "pnpm-lock.yaml"}
        for invalid in [
            {"version": "git+https://example.test/repo"},
            {"package_url": "pkg:npm/example@1.2.3?repository_url=other"},
            {"ecosystem": "cargo"},
        ]:
            result = safety.dependency_policy([], [{**entry, **invalid}])
            self.assertFalse(result["packages"])
            self.assertTrue(result["manualReview"])
        self.assertEqual(
            safety.dependency_policy([], [{**entry, "ecosystem": "hex", "manifest": "copi.owasp.org/mix.lock"}])[
                "manualReview"
            ],
            [],
        )
        scanner_lock = "scripts/ci/vet-scanner/mix.lock"
        self.assertEqual(
            safety.dependency_policy(
                [{"filename": scanner_lock, "status": "modified"}],
                [{**entry, "ecosystem": "hex", "manifest": scanner_lock}],
            )["manualReview"],
            [],
        )
        self.assertEqual(safety.dependency_policy([], [{**entry, "change_type": "removed"}])["packages"], [])

    def test_actions_do_not_require_unsupported_ecosystem_review(self) -> None:
        filename = ".github/workflows/zap-nightly-scan.yml"
        files = [{"filename": filename, "status": "modified"}]
        action = {"change_type": "added", "ecosystem": "actions", "manifest": filename}
        policy = safety.dependency_policy(files, [action])
        self.assertEqual(policy["manualReview"], [])
        self.assertEqual(policy["warnings"], [])


class ScannerTest(unittest.TestCase):
    def test_workflow_passes_consistent_settings_as_action_inputs(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8")
        )
        self.assertNotIn("DEPENDENCY_SAFETY_STANDALONE_LOCKFILES", workflow["env"])
        inputs = {
            "manifest-locks": "MANIFEST_LOCKS",
            "requirement-files": "REQUIREMENT_FILES",
        }
        settings = workflow_settings()
        for job, command in (
            ("prepare", "prepare"),
            ("guarddog", "guarddog"),
            ("vet", "vet"),
            ("hex", "hex"),
            ("report", "report"),
        ):
            step = next(
                step for step in workflow["jobs"][job]["steps"] if step.get("with", {}).get("command") == command
            )
            self.assertNotIn("standalone-lockfiles", step["with"])
            for name, suffix in inputs.items():
                expected = "${{ env.DEPENDENCY_SAFETY_" + suffix + " }}"
                self.assertEqual(step["with"][name], expected)
            if command in {"guarddog", "report"}:
                self.assertEqual(step["with"]["guarddog-blocking-score"], settings["guarddog_blocking_score"])
            else:
                self.assertNotIn("guarddog-blocking-score", step["with"])
            if command in {"vet", "report"}:
                self.assertEqual(step["with"]["vet-scanner-version"], settings["vet_scanner_version"])
                self.assertEqual(step["with"]["vet-blocking-score"], settings["vet_blocking_score"])
            else:
                self.assertNotIn("vet-scanner-version", step["with"])
                self.assertNotIn("vet-blocking-score", step["with"])
            if command in {"hex", "report"}:
                self.assertEqual(
                    step["with"]["hex-scanner-version"],
                    "${{ steps.hex_version.outputs.hex_version }}" if job == "hex" else settings["hex_scanner_version"],
                )
            else:
                self.assertNotIn("hex-scanner-version", step["with"])
        hex_version = next(
            step for step in workflow["jobs"]["hex"]["steps"] if step.get("with", {}).get("command") == "hex-version"
        )
        self.assertEqual(hex_version["with"]["hex-scanner-version"], settings["hex_scanner_version"])
        scanner_mix = (root / "scripts" / "ci" / "vet-scanner" / "mix.exs").read_text(encoding="utf-8")
        scanner_lock = (root / "scripts" / "ci" / "vet-scanner" / "mix.lock").read_text(encoding="utf-8")
        self.assertIn(f'{{:vet_cli, "{settings["vet_scanner_version"]}", runtime: false}}', scanner_mix)
        self.assertIn(f'"vet_cli": {{:hex, :vet_cli, "{settings["vet_scanner_version"]}"', scanner_lock)

    def test_generic_rate_limit_default_can_be_overridden(self) -> None:
        settings = safety.load_settings({**workflow_settings(), "guarddog_rate_limit": None})
        self.assertEqual(settings.guarddog_rate_limit, safety.DEFAULT_GUARDDOG_RATE_LIMIT)
        settings = safety.load_settings({**workflow_settings(), "guarddog_rate_limit": r"rate limit \d+"})
        self.assertEqual(settings.guarddog_rate_limit, r"rate limit \d+")

    def test_cache_commands_do_not_require_scanner_settings(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            for command in ("seed-guarddog-cache", "warm-guarddog-cache"):
                with self.subTest(command=command), patch.object(
                    sys, "argv", ["dependency_safety", command]
                ), patch.object(safety, command.replace("-", "_")) as target:
                    safety.main()
                    target.assert_called_once_with()

    def test_hex_version_action_cli_uses_explicit_input(self) -> None:
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            environment = {
                **{key: value for key, value in os.environ.items() if not key.startswith("DEPENDENCY_SAFETY_")},
                "GITHUB_OUTPUT": str(output),
            }
            subprocess.run(
                [sys.executable, "-m", "scripts.ci.dependency_safety", "hex-version", "--hex-scanner-version=3.2.1"],
                cwd=root,
                env=environment,
                check=True,
                capture_output=True,
            )
            self.assertEqual(output.read_text(), "hex_version=3.2.1\n")

    def test_cli_ignores_legacy_scanner_environment(self) -> None:
        settings = workflow_settings()
        environment = {f"DEPENDENCY_SAFETY_{name.upper()}": value for name, value in settings.items()}
        with patch.dict(os.environ, environment), patch.object(safety, "GitHub"), patch.object(safety, "prepare"):
            for name in ("manifest_locks", "requirement_files"):
                arguments = [f"--{key.replace('_', '-')}={value}" for key, value in settings.items() if key != name]
                with self.subTest(name=name), patch.object(sys, "argv", ["dependency_safety", "prepare", *arguments]):
                    with self.assertRaises(ValueError):
                        safety.main()
            arguments = [
                f"--{key.replace('_', '-')}={value}" for key, value in settings.items() if key != "guarddog_rate_limit"
            ]
            os.environ["DEPENDENCY_SAFETY_GUARDDOG_RATE_LIMIT"] = "legacy value"
            with patch.object(safety, "SETTINGS", safety.SETTINGS), patch.object(
                sys, "argv", ["dependency_safety", "prepare", *arguments]
            ):
                safety.main()
                self.assertEqual(safety.SETTINGS.guarddog_rate_limit, safety.DEFAULT_GUARDDOG_RATE_LIMIT)

    def test_configured_inputs_are_used_for_scanning_and_threshold(self) -> None:
        settings = safety.load_settings(
            {
                "manifest_locks": '{"project/Pipfile":"project/Pipfile.lock"}',
                "requirement_files": '["project/deps.txt"]',
                "hex_scanner_version": "3.1.4",
                "vet_scanner_version": "0.1.0",
                "vet_blocking_score": "50",
                "guarddog_blocking_score": "8.5",
                "guarddog_rate_limit": r"rate limit \d+",
            }
        )
        with patch.object(safety, "SETTINGS", settings):
            self.assertEqual(safety.dependency_kind("project/deps.txt"), "pip")
            packages, _ = safety.locked_packages("project/deps.txt", "example==2.0\n")
            self.assertEqual(packages[0]["version"], "2.0")
            lock = {
                "_meta": {"sources": [{"name": "pypi", "url": "https://pypi.org/simple", "verify_ssl": True}]},
                "default": {"example": {"version": "==2.0"}},
                "develop": {},
            }
            packages, _ = safety.locked_packages("project/Pipfile.lock", json.dumps(lock))
            self.assertEqual(packages[0]["version"], "2.0")
            self.assertFalse(safety.blocking_guarddog_finding({"risk_score": {"score": 8.4}}))
            self.assertTrue(safety.blocking_guarddog_finding({"risk_score": {"score": 8.5}}))
            self.assertIn("8.5/10", safety.comment_body(CLEAN, NO_HEX, "sha", "https://example.test", True))
            self.assertTrue(safety.is_guarddog_rate_limit("rate limit 429"))
            self.assertFalse(safety.is_guarddog_rate_limit("another error"))
            self.assertEqual(safety.scanner_version("hex"), "3.1.4")
            from scripts.ci.dependency_sources import inspect_source_report

            risks, _ = inspect_source_report(
                {"filename": "project/deps.txt", "before": "", "after": "example @ https://evil.test/pkg"},
                settings.requirement_files,
            )
            self.assertTrue(risks)

    def test_inventory_includes_manifest_companions(self) -> None:
        settings = safety.load_settings(workflow_settings())
        expected_locks = {
            "Pipfile.lock",
            "copi.owasp.org/assets/package-lock.json",
            "cornucopia.owasp.org/pnpm-lock.yaml",
        }
        self.assertEqual(set(settings.lockfiles), expected_locks)
        self.assertEqual(len(settings.lockfiles), len(expected_locks))
        self.assertIsNone(settings.manifest_locks[".clusterfuzzlite/Pipfile"])
        policy: dict[str, Any] = {"warnings": []}
        with patch.object(safety, "SETTINGS", settings), patch.object(
            safety,
            "discover_lockfiles",
            return_value=[*expected_locks, "copi.owasp.org/package-lock.json", "scripts/ci/vet-scanner/mix.lock"],
        ), patch.object(safety, "read_content", return_value="content"):
            result = safety.prepare_lockfiles(github_fixture(), "head", [], [], policy)
        self.assertEqual({source["filename"] for source in result}, set(settings.scan_inputs))
        self.assertEqual(len(result), len(settings.scan_inputs))
        self.assertTrue(any("copi.owasp.org/package-lock.json" in warning for warning in policy["warnings"]))
        self.assertFalse(any("scripts/ci/vet-scanner/mix.lock" in warning for warning in policy["warnings"]))
        with patch.object(safety, "SETTINGS", settings), patch.object(
            safety, "discover_lockfiles", return_value=list(expected_locks - {"Pipfile.lock"})
        ), self.assertRaisesRegex(ValueError, "Expected lockfiles are missing"):
            safety.prepare_lockfiles(github_fixture(), "head", [], [], {"warnings": []})

    def test_config_rejects_invalid_paths_values_and_regex_characters(self) -> None:
        invalid = [
            {"manifest_locks": '{"Pipfile":"Pipfile.lock","Pipfile":null}'},
            {"manifest_locks": '{"project/package.json":null}'},
            {"manifest_locks": '{"project/package.json":"project/../package-lock.json"}'},
            {"manifest_locks": '{"../Pipfile":"../Pipfile.lock"}'},
            {"manifest_locks": '{".git/Pipfile":".git/Pipfile.lock"}'},
            {"manifest_locks": '{"bad;command/package.json":"bad;command/package-lock.json"}'},
            {"manifest_locks": '{"project/package.json":"project/yarn.lock"}'},
            {"requirement_files": '["other.txt\\nmalicious"]'},
            {"hex_scanner_version": "2.8.0;command"},
            {"hex_scanner_version": "٢.8.0"},
            {"vet_scanner_version": "0.1.0;command"},
            {"vet_blocking_score": "100.1"},
            {"guarddog_blocking_score": "NaN"},
            {"guarddog_blocking_score": "10.1"},
            {"guarddog_blocking_score": ""},
            {"guarddog_rate_limit": "x;command"},
            {"guarddog_rate_limit": "x\ncommand"},
            {"guarddog_rate_limit": "("},
        ]
        for override in invalid:
            with self.subTest(override=override), self.assertRaises(ValueError):
                safety.load_settings({**workflow_settings(), **override})
        with self.assertRaisesRegex(ValueError, "Missing or unknown dependency safety configuration inputs"):
            safety.load_settings({})

    def test_regex_timeout_is_reported(self) -> None:
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("regex", 2)), self.assertRaisesRegex(
            ValueError, "timed out"
        ):
            safety.is_guarddog_rate_limit("rate limited")

    def test_blocking_guarddog_scores_have_a_prominent_alert(self) -> None:
        report = {
            **CLEAN,
            "findings": [
                {**PACKAGE, "name": "softprops/action-gh-release", "risk_score": {"score": 8.8}, "rules": ["threat"]},
                {**PACKAGE, "name": "another", "project": "test.project", "risk_score": {"score": 7.0}, "rules": []},
                {**PACKAGE, "name": "informational", "risk_score": {"score": 4.9}, "rules": []},
            ],
        }
        body = safety.comment_body(report, NO_HEX, "sha", "https://example.test", True)
        alert = body.split("> [!WARNING]\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("softprops/action\\-gh\\-release", alert)
        self.assertIn("**8.8/10**", alert)
        self.assertIn("another", alert)
        self.assertIn("(test\\.project)", alert)
        self.assertIn("**7.0/10**", alert)
        self.assertNotIn("informational", alert)
        message = (
            "**Risky dependencies detected. This pull-request require a manual review. "
            "If the dependencies stated has been updated, ensure they are not malicious.**"
        )
        self.assertIn(message, body)
        clean_body = safety.comment_body(CLEAN, NO_HEX, "sha", "https://example.test", True)
        self.assertNotIn(message, clean_body)
        self.assertNotIn("> [!WARNING]", clean_body)

    def test_composite_action_preserves_commands_outputs_and_trusted_workflow_boundaries(self) -> None:
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        self.assertTrue(action["inputs"]["command"]["required"])
        self.assertNotIn("standalone-lockfiles", action["inputs"])
        self.assertEqual(action["runs"]["using"], "composite")
        step = action["runs"]["steps"][0]
        self.assertEqual(step["env"]["DEPENDENCY_SAFETY_COMMAND"], "${{ inputs.command }}")
        self.assertIn('python -m scripts.ci.dependency_safety "$DEPENDENCY_SAFETY_COMMAND"', step["run"])
        self.assertNotIn("${{", step["run"])
        self.assertEqual(step["shell"], "bash")
        self.assertEqual(step["working-directory"], "${{ github.workspace }}")
        for name in (
            "manifest-locks",
            "requirement-files",
            "hex-scanner-version",
            "vet-scanner-version",
            "vet-blocking-score",
            "guarddog-rate-limit",
        ):
            self.assertEqual(step["env"]["INPUT_" + name.upper().replace("-", "_")], "${{ inputs." + name + " }}")
        for name in (
            "prepare-result",
            "guarddog-result",
            "guarddog-report-path",
            "vet-result",
            "vet-report-path",
            "vet-report",
            "hex-result",
            "hex-report",
            "guarddog-cache-result",
        ):
            self.assertIn(name, action["inputs"])
        self.assertEqual(
            step["env"]["INPUT_GUARDDOG_REPORT_PATH"],
            "${{ inputs.guarddog-report-path }}",
        )
        for name in ["date", "packages", "needs_hex", "needs_scan", "report", "hex_version"]:
            self.assertEqual(action["outputs"][name]["value"], "${{ steps.command.outputs." + name + " }}")
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8")
        )
        commands: list[str] = []
        for job in workflow["jobs"].values():
            checkout = next(item for item in job["steps"] if item.get("uses", "").startswith("actions/checkout@"))
            self.assertEqual(checkout["with"]["ref"], "${{ github.event.pull_request.base.sha }}")
            self.assertFalse(checkout["with"]["persist-credentials"])
            commands.extend(
                item["with"]["command"]
                for item in job["steps"]
                if item.get("uses") == "./.github/actions/dependency-safety"
            )
        self.assertEqual(
            commands,
            [
                "prepare",
                "seed-guarddog-cache",
                "warm-guarddog-cache",
                "guarddog",
                "vet",
                "hex-version",
                "hex",
                "report",
                "complete",
            ],
        )
        hex_step = next(
            item for item in workflow["jobs"]["hex"]["steps"] if item.get("with", {}).get("command") == "hex"
        )
        self.assertEqual(hex_step["with"]["hex-scanner-version"], "${{ steps.hex_version.outputs.hex_version }}")
        steps = workflow["jobs"]["report"]["steps"]
        complete = next(index for index, item in enumerate(steps) if item.get("with", {}).get("command") == "complete")
        self.assertEqual(steps[complete - 1]["name"], "Preserve dependency gate decision")
        self.assertNotIn("continue-on-error", steps[complete - 1])

    def test_action_rejects_injection_inputs_before_invoking_python(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute the composite Action script")
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        script = 'python() { printf "%s\\n" "$@" > invocation.txt; }\n' + action["runs"]["steps"][0]["run"]
        allowed = [
            "prepare",
            "guarddog",
            "vet",
            "seed-guarddog-cache",
            "warm-guarddog-cache",
            "hex-version",
            "hex",
            "report",
            "complete",
        ]
        rejected = [
            "",
            "--help",
            "unknown",
            "prepare guarddog",
            " prepare",
            "prepare ",
            "prepare; touch injected",
            "$(touch injected)",
            "`touch injected`",
            'prepare"; touch injected; #',
            "prepare\n touch injected\n::error::forged",
            "prepare\r\n::error::forged",
        ]
        for command in allowed + rejected:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as directory:
                result = subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                    cwd=directory,
                    env={
                        **os.environ,
                        "DEPENDENCY_SAFETY_COMMAND": command,
                        "INPUT_PREPARE_RESULT": "success",
                        "INPUT_GUARDDOG_RESULT": "success",
                        "INPUT_VET_RESULT": "success",
                        "INPUT_HEX_RESULT": "success",
                        "INPUT_GUARDDOG_CACHE_RESULT": "",
                    },
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                invocation = Path(directory) / "invocation.txt"
                self.assertFalse((Path(directory) / "injected").exists())
                if command in allowed:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(
                        invocation.read_text(encoding="utf-8").startswith(
                            f"-m\nscripts.ci.dependency_safety\n{command}\n"
                        )
                    )
                else:
                    self.assertEqual(result.returncode, 2)
                    self.assertFalse(invocation.exists())
                    self.assertEqual(result.stderr, "::error::Unsupported dependency-safety command\n")
                    self.assertEqual(result.stdout, "")

    def test_action_passes_explicit_arguments_without_shell_interpretation(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute the composite Action script")
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        script = 'python() { printf "%s\\0" "$@" > invocation; }\n' + action["runs"]["steps"][0]["run"]
        report = '{"detail":"$(touch injected)"}'
        environment = {
            "DEPENDENCY_SAFETY_COMMAND": "report",
            "INPUT_MANIFEST_LOCKS": '{\n  "Pipfile": "Pipfile.lock"\n}',
            "INPUT_REQUIREMENT_FILES": '["requirements.txt"]',
            "INPUT_HEX_SCANNER_VERSION": "2.8.0",
            "INPUT_VET_SCANNER_VERSION": "0.1.0",
            "INPUT_VET_BLOCKING_SCORE": "50",
            "DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE": "7.0",
            "INPUT_GUARDDOG_RATE_LIMIT": r"rate limit \d+",
            "INPUT_PREPARE_RESULT": "success",
            "INPUT_GUARDDOG_RESULT": "failure",
            "INPUT_GUARDDOG_REPORT_PATH": "dependency-results/guarddog.json",
            "INPUT_VET_RESULT": "success",
            "INPUT_VET_REPORT_PATH": "dependency-results/vet.json",
            "INPUT_VET_REPORT": "",
            "INPUT_HEX_RESULT": "skipped",
            "INPUT_HEX_REPORT": report,
            "INPUT_GUARDDOG_CACHE_RESULT": "failure",
        }
        with tempfile.TemporaryDirectory() as directory:
            process = subprocess.run(
                [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                cwd=directory,
                env={**os.environ, **environment},
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            arguments = (Path(directory) / "invocation").read_bytes().decode().split("\0")
            self.assertEqual(arguments[:3], ["-m", "scripts.ci.dependency_safety", "report"])
            for name, env_name in (
                ("manifest-locks", "INPUT_MANIFEST_LOCKS"),
                ("requirement-files", "INPUT_REQUIREMENT_FILES"),
                ("hex-scanner-version", "INPUT_HEX_SCANNER_VERSION"),
                ("vet-scanner-version", "INPUT_VET_SCANNER_VERSION"),
                ("vet-blocking-score", "INPUT_VET_BLOCKING_SCORE"),
                ("guarddog-blocking-score", "DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE"),
                ("guarddog-rate-limit", "INPUT_GUARDDOG_RATE_LIMIT"),
                ("prepare-result", "INPUT_PREPARE_RESULT"),
                ("guarddog-result", "INPUT_GUARDDOG_RESULT"),
                ("guarddog-report-path", "INPUT_GUARDDOG_REPORT_PATH"),
                ("vet-result", "INPUT_VET_RESULT"),
                ("vet-report-path", "INPUT_VET_REPORT_PATH"),
                ("hex-result", "INPUT_HEX_RESULT"),
                ("hex-report", "INPUT_HEX_REPORT"),
                ("guarddog-cache-result", "INPUT_GUARDDOG_CACHE_RESULT"),
            ):
                self.assertIn(f"--{name}={environment[env_name]}", arguments)
            self.assertFalse((Path(directory) / "injected").exists())
            process = subprocess.run(
                [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                cwd=directory,
                env={
                    **os.environ,
                    **environment,
                    "GUARDDOG_REPORT_PATH": "/legacy/guarddog.json",
                    "INPUT_GUARDDOG_REPORT_PATH": "",
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            arguments = (Path(directory) / "invocation").read_bytes().decode().split("\0")
            self.assertFalse(any(arg.startswith("--guarddog-report-path=") for arg in arguments))

    def test_scanner_commands_keep_only_their_configuration(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute the composite Action script")
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        script = 'python() { printf "%s\\0" "$@" > invocation; }\n' + action["runs"]["steps"][0]["run"]
        common = {
            **os.environ,
            "INPUT_MANIFEST_LOCKS": "{}",
            "INPUT_REQUIREMENT_FILES": "[]",
            "INPUT_HEX_SCANNER_VERSION": "2.8.0",
            "INPUT_VET_SCANNER_VERSION": "0.1.0",
            "INPUT_VET_BLOCKING_SCORE": "50",
            "DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE": "7.0",
            "INPUT_GUARDDOG_RATE_LIMIT": "rate limited",
        }
        for command, expected, excluded in [
            ("prepare", "--manifest-locks={}", "--vet-scanner-version"),
            ("guarddog", "--guarddog-blocking-score=7.0", "--vet-scanner-version"),
            ("vet", "--vet-blocking-score=50", "--guarddog-blocking-score"),
        ]:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as directory:
                subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                    cwd=directory,
                    env={**common, "DEPENDENCY_SAFETY_COMMAND": command},
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=True,
                )
                arguments = (Path(directory) / "invocation").read_bytes().decode().split("\0")
                self.assertIn(expected, arguments)
                self.assertFalse(any(argument.startswith(excluded) for argument in arguments))

    @patch.object(safety, "run_guarddog")
    def test_native_package_risk_score_controls_blocking_not_rule_matches(self, run: Mock) -> None:
        rules = {"capability-network-outbound": ["match"], "threat-runtime-obfuscation-unicode": ["match"]}
        risks = [{"severity": "low", "threat_rule": "threat-runtime-obfuscation-unicode"}]
        for score, label, blocked in [
            (0.0, "no_risks_detected", False),
            (4.9, "low", False),
            (5.0, "suspicious", False),
            (6.9, "suspicious", False),
            (7.0, "high_risk", True),
            (10.0, "high_risk", True),
        ]:
            with self.subTest(score=score):
                data = {
                    "package": PACKAGE["name"],
                    "issues": 2,
                    "results": rules,
                    "errors": {},
                    "risk_score": {"score": score, "label": label, "score_breakdown": {"severity_component": 0.1}},
                    "risks": risks,
                }
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), "")
                report = safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []})
                self.assertEqual(report["scanned"], 1)
                self.assertEqual(report["warnings"], [])
                self.assertEqual(report["findings"][0]["risk_score"], data["risk_score"])
                self.assertEqual(report["findings"][0]["risks"], risks)
                self.assertEqual(safety.flagged(report, NO_HEX), blocked)
        data.update({"issues": 0, "results": {}})
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), "")
        self.assertTrue(safety.flagged(safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []}), NO_HEX))

    @patch.object(safety, "run_guarddog")
    def test_missing_and_invalid_risk_assessments_warn_without_inventing_a_verdict(self, run: Mock) -> None:
        data = {"package": PACKAGE["name"], "issues": 1, "results": {"typosquatting": "match"}, "errors": {}}
        assessments: list[dict[str, Any]] = [
            {},
            {"risk_score": 8.5, "risks": []},
            {"risk_score": {"score": True}, "risks": []},
            {"risk_score": {"score": "7"}, "risks": []},
            {"risk_score": {"score": float("nan")}, "risks": []},
            {"risk_score": {"score": float("inf")}, "risks": []},
            {"risk_score": {"score": -1}, "risks": []},
            {"risk_score": {"score": 11}, "risks": []},
            {"risk_score": {"score": 5}, "risks": {}},
            {"risk_score": {"score": 5}, "risks": ["invalid"]},
        ]
        for assessment in assessments:
            with self.subTest(assessment=assessment):
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps({**data, **assessment}), "")
                report = safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []})
                self.assertIn("risk assessment missing or invalid", report["warnings"][0])
                self.assertEqual(report["findings"][0]["rules"], ["typosquatting"])
                self.assertFalse(safety.flagged(report, NO_HEX))

    @patch.object(safety, "run_guarddog")
    def test_changed_github_actions_are_scanned_at_their_exact_refs(self, run: Mock) -> None:
        sha = "a" * 40
        old = "b" * 40
        before = f"jobs:\n  build:\n    steps:\n      - uses: owner/repo@{old}\n      - uses: other/repo@{old}\n"
        after = (
            f"jobs:\n  reuse:\n    uses: owner/repo/.github/workflows/build.yml@{sha}\n"
            f"  build:\n    steps:\n      - uses: owner/repo/subdir@{sha}\n      - uses: other/repo@{old}\n"
        )
        context = {
            "manualReview": [],
            "sources": [],
            "workflowSources": [{"filename": ".github/workflows/build.yml", "before": before, "after": after}],
            "dependencyReviewChanges": [
                {"ecosystem": "actions", "change_type": "added", "name": "owner/repo", "version": sha}
            ],
        }
        data = {"package": "owner/repo", "issues": 1, "results": {"malicious-code": ["finding"]}, "errors": {}}
        data.update({"risk_score": {"score": 7.0, "label": "high_risk"}, "risks": []})
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), "")
        report = safety.scan_guarddog([], context)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(
            run.call_args.args[0],
            ["guarddog", "github_action", "scan", "owner/repo", "--version", sha, "--output-format", "json"],
        )
        self.assertEqual(report["scanned"], 1)
        self.assertTrue(safety.flagged(report, NO_HEX))
        self.assertEqual(report["findings"][0]["rules"], ["malicious-code"])

    @patch.object(safety, "run_guarddog")
    def test_action_findings_survive_scanner_errors_and_mixed_project_reporting(self, run: Mock) -> None:
        data = {"package": "owner/repo", "issues": 1, "results": {"malicious-code": ["finding"]}, "errors": {"x": "y"}}
        data.update({"risk_score": {"score": 7.0, "label": "high_risk"}, "risks": []})
        run.return_value = subprocess.CompletedProcess([], 1, json.dumps(data), "network error")
        context = {
            "dependencyReviewChanges": [
                {"ecosystem": "actions", "change_type": "added", "name": "owner/repo", "version": "a" * 40}
            ]
        }
        report: dict[str, Any] = {
            "scanned": 1,
            "findings": [{**FLAGGED["findings"][0], "project": "site"}],
            "manualReview": [],
            "warnings": [],
            "projects": {"site": {"files": ["site/package.json"], "excludedSources": [], "scanned": 1}},
        }
        result = safety.scan_guarddog_actions(report, context)
        self.assertEqual(result["scanned"], 1)
        self.assertTrue(result["warnings"])
        self.assertEqual(result["findings"][1]["project"], ".github")
        self.assertTrue(safety.flagged(result, NO_HEX))
        body = safety.comment_body(result, NO_HEX, "head", "https://example.test", True)
        self.assertIn("malicious", body)
        self.assertIn("typosquatting", body)

    def test_invalid_workflow_inputs_warn_without_hiding_other_references(self) -> None:
        context = {
            "workflowSources": [
                {"filename": ".github/workflows/invalid.yml", "before": None, "after": "jobs: ["},
                {"filename": ".github/workflows/valid.yml", "before": None, "after": "jobs:\n  x:\n    uses: a/b@v1"},
            ]
        }
        actions, warnings, _ = safety.action_scan_inputs(context)
        self.assertEqual(actions[0]["name"], "a/b")
        self.assertTrue(any("invalid.yml" in warning and "incomplete" in warning for warning in warnings))

    def test_incomplete_action_inputs_and_scan_limit_are_reported(self) -> None:
        context = {
            "workflowSources": [
                {"filename": ".github/workflows/missing.yml", "before": None, "after": None},
                {"filename": ".github/workflows/invalid.yml", "before": None, "after": "jobs:\n  x:\n    uses: 42"},
            ],
            "dependencyReviewChanges": [
                {"ecosystem": "actions", "change_type": "added", "name": "a/b", "version": None},
                *[
                    {"ecosystem": "actions", "change_type": "added", "name": f"a/repo{index}", "version": "a" * 40}
                    for index in range(201)
                ],
            ],
        }
        actions, warnings, _ = safety.action_scan_inputs(context)
        self.assertEqual(len(actions), 200)
        self.assertTrue(any("Only 200 of 201" in warning for warning in warnings))
        self.assertTrue(any("invalid name or version" in warning for warning in warnings))
        self.assertEqual(sum("incomplete" in warning for warning in warnings), 2)

    def test_action_inputs_warn_on_invalid_references_and_scan_mutable_refs(self) -> None:
        context = {
            "workflowSources": [
                {
                    "filename": ".github/workflows/build.yml",
                    "before": "jobs: {}",
                    "after": (
                        "jobs:\n  build:\n    steps:\n      - uses: owner/repo@v1\n"
                        "      - uses: docker://example/image:latest\n      - uses: ./local/action\n"
                        "      - uses: owner/repo@../../bad\n"
                    ),
                }
            ]
        }
        actions, warnings, _ = safety.action_scan_inputs(context)
        self.assertEqual(actions, [{"ecosystem": "github_action", "name": "owner/repo", "version": "v1"}])
        self.assertTrue(any("mutable ref" in warning for warning in warnings))
        self.assertEqual(sum("not scanned" in warning for warning in warnings), 3)

    def lockfile_inputs(self) -> list[dict[str, str]]:
        documents = {
            "Pipfile.lock": json.dumps(
                {
                    "_meta": {"sources": [{"name": "pypi", "url": "https://pypi.org/simple", "verify_ssl": True}]},
                    "default": {"example": {"version": "==1.0"}},
                    "develop": {},
                }
            ),
            "copi.owasp.org/assets/package-lock.json": json.dumps(
                {
                    "lockfileVersion": 3,
                    "packages": {
                        "": {"devDependencies": {"vite": "7.3.8"}, "dependencies": {"phoenix": "file:../deps/phoenix"}},
                        "node_modules/vite": {
                            "version": "7.3.8",
                            "resolved": "https://registry.npmjs.org/vite/-/vite-7.3.8.tgz",
                        },
                        "node_modules/phoenix": {"resolved": "../deps/phoenix", "link": True},
                    },
                }
            ),
            "cornucopia.owasp.org/pnpm-lock.yaml": (
                "lockfileVersion: '9.0'\n"
                "importers:\n  .:\n    dependencies:\n      vite:\n        specifier: ^7.3.0\n        version: 7.3.8\n"
                "packages:\n  vite@7.3.8:\n    resolution:\n      integrity: sha512-example\n"
            ),
            "requirements.txt": "example==1.0\n",
            "install_cornucopia_deps.txt": "other==1.0\n",
            "scripts/ci/guarddog-requirements.in": "guarddog==3.2.0\n",
            "scripts/ci/guarddog-requirements.txt": "guarddog==3.2.0\n",
            "Pipfile": (
                '[[source]]\nname="pypi"\nurl="https://pypi.org/simple"\nverify_ssl=true\n'
                '[packages]\nexample="==1.0"\n[dev-packages]\n'
            ),
            ".clusterfuzzlite/Pipfile": (
                '[[source]]\nname="pypi"\nurl="https://pypi.org/simple"\nverify_ssl=true\n[packages]\n[dev-packages]\n'
            ),
            "copi.owasp.org/assets/package.json": json.dumps(
                {"devDependencies": {"vite": "7.3.8"}, "dependencies": {"phoenix": "file:../deps/phoenix"}}
            ),
            "cornucopia.owasp.org/package.json": '{"dependencies":{"vite":"^7.3.0"}}',
        }
        return [{"filename": name, "content": value, "before": value} for name, value in documents.items()]

    def added_lockfile_inputs(self) -> list[dict[str, str]]:
        inputs = self.lockfile_inputs()
        sources = {source["filename"]: source for source in inputs}
        previous = json.loads(sources["Pipfile.lock"]["content"])
        previous["default"] = {}
        sources["Pipfile.lock"]["before"] = json.dumps(previous)
        sources["requirements.txt"]["before"] = ""
        sources["Pipfile"]["before"] = sources["Pipfile"]["content"].replace('example="==1.0"\n', "")
        previous = json.loads(sources["copi.owasp.org/assets/package-lock.json"]["content"])
        del previous["packages"]["node_modules/vite"]
        previous["packages"][""]["devDependencies"] = {}
        sources["copi.owasp.org/assets/package-lock.json"]["before"] = json.dumps(previous)
        previous = json.loads(sources["copi.owasp.org/assets/package.json"]["content"])
        previous["devDependencies"] = {}
        sources["copi.owasp.org/assets/package.json"]["before"] = json.dumps(previous)
        sources["cornucopia.owasp.org/pnpm-lock.yaml"][
            "before"
        ] = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies: {}\npackages: {}\n"
        sources["cornucopia.owasp.org/package.json"]["before"] = '{"dependencies":{}}'
        return inputs

    @patch.object(safety, "run_guarddog")
    def test_scans_only_added_or_updated_versions_across_each_project(self, run: Mock) -> None:
        inputs = self.lockfile_inputs()
        lock = inputs[0]
        data = json.loads(lock["content"])
        data["default"]["example"]["version"] = "==2.0"
        data["default"]["transitive"] = {"version": "==1.0"}
        lock["content"] = json.dumps(data)
        run.side_effect = lambda args, directory: subprocess.CompletedProcess(
            args,
            0,
            json.dumps({"package": args[3], "issues": 0, "results": {}, "errors": {}}),
            "",
        )
        report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 2)
        self.assertEqual(
            {(call.args[0][3], call.args[0][5]) for call in run.call_args_list},
            {
                ("example", "2.0"),
                ("transitive", "1.0"),
            },
        )
        self.assertEqual(report["projects"]["copi.owasp.org"]["scanned"], 0)
        self.assertEqual(report["projects"]["cornucopia.owasp.org"]["scanned"], 0)

    @patch.object(safety, "run_guarddog")
    def test_unknown_lockfile_baseline_warns_without_scanning_unchanged_packages(self, run: Mock) -> None:
        inputs = self.lockfile_inputs()
        inputs[0]["before"] = "invalid"
        report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 0)
        self.assertTrue(any("input scan incomplete" in warning for warning in report["warnings"]))
        run.assert_not_called()

    @patch.object(safety, "run_guarddog")
    def test_existing_version_added_to_another_file_in_same_project_is_not_rescanned(self, run: Mock) -> None:
        inputs = self.lockfile_inputs()
        requirement = next(source for source in inputs if source["filename"] == "requirements.txt")
        requirement["content"] += "EXAMPLE==1.0\n"
        report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 0)
        run.assert_not_called()

    @patch.object(safety, "run_guarddog")
    def test_install_dependencies_file_updates_are_scanned(self, run: Mock) -> None:
        inputs = self.lockfile_inputs()
        source = next(item for item in inputs if item["filename"] == "install_cornucopia_deps.txt")
        source["content"] = "example==2.0\n"
        run.side_effect = lambda args, directory: subprocess.CompletedProcess(
            args, 0, json.dumps({"package": args[3], "issues": 0, "results": {}, "errors": {}}), ""
        )
        report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 1)
        self.assertEqual((run.call_args.args[0][3], run.call_args.args[0][5]), ("example", "2.0"))

    @patch.object(safety, "run_guarddog")
    def test_scanner_requirements_updates_are_scanned(self, run: Mock) -> None:
        for filename in ("scripts/ci/guarddog-requirements.in", "scripts/ci/guarddog-requirements.txt"):
            with self.subTest(filename=filename):
                inputs = self.lockfile_inputs()
                source = next(item for item in inputs if item["filename"] == filename)
                source["content"] = "guarddog==3.3.0\n"
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess(
                    [], 0, json.dumps({"package": "guarddog", "issues": 0, "results": {}, "errors": {}}), ""
                )
                report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
                self.assertEqual(report["scanned"], 1)
                self.assertEqual((run.call_args.args[0][3], run.call_args.args[0][5]), ("guarddog", "3.3.0"))

    @patch.object(safety, "run_guarddog")
    def test_complete_lockfiles_are_scanned_from_isolated_project_directories(self, run: Mock) -> None:
        calls = []

        def scan(args: list[str], directory: str) -> subprocess.CompletedProcess[str]:
            cwd = Path(directory)
            calls.append((cwd, args[2], args[3], args[5]))
            if cwd.name == "copi.owasp.org":
                self.assertTrue((cwd / "assets" / "package-lock.json").is_file())
            elif cwd.name == "cornucopia.owasp.org":
                self.assertTrue((cwd / "pnpm-lock.yaml").is_file())
            else:
                self.assertTrue((cwd / "Pipfile.lock").is_file())
            return subprocess.CompletedProcess(
                args, 0, json.dumps({"package": args[3], "issues": 0, "results": {}, "errors": {}}), ""
            )

        run.side_effect = scan
        inputs = self.added_lockfile_inputs()
        report = safety.scan_guarddog([], {"lockFiles": inputs, "manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 3)
        self.assertEqual(
            {entry[0].name for entry in calls if entry[2] == "vite"}, {"copi.owasp.org", "cornucopia.owasp.org"}
        )
        self.assertFalse(report["manualReview"])
        self.assertEqual(len(report["projects"]["copi.owasp.org"]["excludedSources"]), 2)
        self.assertTrue(all(not cwd.exists() for cwd, _, _, _ in calls))
        body = safety.comment_body(report, NO_HEX, "sha", "https://example.test", True)
        self.assertIn("#### copi\\.owasp\\.org", body)
        self.assertIn("#### cornucopia\\.owasp\\.org", body)

        changed = copy.deepcopy(inputs)
        assets_lock = next(
            source for source in changed if source["filename"] == "copi.owasp.org/assets/package-lock.json"
        )
        assets_lock["before"] = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {"devDependencies": {"vite": "7.3.8"}, "dependencies": {"phoenix": "file:../deps/phoenix"}}
                },
            }
        )
        report = safety.scan_guarddog([], {"lockFiles": changed, "manualReview": [], "sources": []})
        self.assertTrue(any("changed non-registry" in reason for reason in report["manualReview"]))
        run.side_effect = scan
        incomplete = safety.scan_guarddog([], {"lockFiles": inputs[:-1], "manualReview": [], "sources": []})
        self.assertTrue(any("inventory" in warning for warning in incomplete["warnings"]))
        self.assertGreater(incomplete["scanned"], 0)
        self.assertFalse(safety.flagged(incomplete, NO_HEX))

    @patch.object(safety, "run_guarddog")
    def test_locked_project_risk_assessments_reach_the_gate(self, run: Mock) -> None:
        def scan(args: list[str], directory: str) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {
                        "package": args[3],
                        "issues": 1,
                        "results": {"threat-runtime-environment-read": ["match"]},
                        "errors": {},
                        "risk_score": {"score": 7.0, "label": "high_risk"},
                        "risks": [{"severity": "high"}],
                    }
                ),
                "",
            )

        run.side_effect = scan
        report = safety.scan_guarddog(
            [], {"lockFiles": self.added_lockfile_inputs(), "manualReview": [], "sources": []}
        )
        self.assertEqual(report["scanned"], 3)
        self.assertEqual(len(report["findings"]), 3)
        self.assertTrue(all(finding["risk_score"]["score"] == 7.0 for finding in report["findings"]))
        self.assertTrue(safety.flagged(report, NO_HEX))
        self.assertEqual(safety.comment_body(report, NO_HEX, "sha", "https://example.test", True).count("7.0/10;"), 3)

    def test_lockfile_adapter_rejects_unsupported_or_malformed_inputs(self) -> None:
        for filename, content in [
            ("other/package-lock.json", "{}"),
            ("copi.owasp.org/assets/package-lock.json", '{"lockfileVersion":1,"packages":{}}'),
            ("cornucopia.owasp.org/pnpm-lock.yaml", "lockfileVersion: '8.0'\npackages: {}"),
            ("Pipfile.lock", '{"_meta":{"sources":[]},"default":{},"develop":{}}'),
        ]:
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                safety.locked_packages(filename, content)
        for manifest in ("../outside/package.json", ".git/config", "/etc/package.json"):
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                safety.dependency_project(manifest)

    def test_lockfile_adapter_keeps_untrusted_sources_out_of_registry_scans(self) -> None:
        packages, skipped = safety.requirement_packages(
            "--index-url https://evil.test/simple\n-r other.txt\n"
            "example>=1\nother @ https://evil.test/package.whl\nvalid==1.0\n"
        )
        self.assertEqual(packages, [("pip", "valid", "1.0")])
        self.assertEqual(len(skipped), 4)
        packages, skipped = safety.requirement_packages(
            "--index-url https://pypi.org/simple # default index\r\n"
            "--index-url https://pypi.org/simple --extra-index-url https://attacker.example/simple\r\n"
            "--index-url https://pypi.org/simple -r evil.txt\r\n"
            "--index-url https://pypi.org/simple --find-links https://attacker.example/wheels\r\n"
            "--index-url https://pypi.org/simple --trusted-host attacker.example\r\n"
            "--index-url https://pypi.org/simple evilpkg==1.0\r\n"
            "--index-url https://pypi.org/simple \\\r\n --extra-index-url https://attacker.example/simple\r\n"
            "# comment \\\n--index-url https://attacker.example/lf\n"
            "# comment \\\r\n--index-url https://attacker.example/crlf\r\n"
            "split-lf==1.\\\n2\n"
            "split-crlf==3.\\\r\n4\r\n"
            "valid==1.0 \\\r\n --hash=sha256:" + "a" * 64 + "\r\n"
        )
        self.assertEqual(
            packages,
            [("pip", "split-lf", "1.2"), ("pip", "split-crlf", "3.4"), ("pip", "valid", "1.0")],
        )
        self.assertEqual(len(skipped), 8)
        npm = {
            "lockfileVersion": 3,
            "packages": {
                "node_modules/vite": {
                    "version": "7.3.8",
                    "resolved": "https://registry.npmjs.org/other/-/other-7.3.8.tgz",
                }
            },
        }
        selected, excluded = safety.locked_packages("copi.owasp.org/assets/package-lock.json", json.dumps(npm))
        self.assertEqual(selected, [])
        self.assertIn("node_modules/vite", excluded)
        selected, excluded = safety.locked_packages(
            "cornucopia.owasp.org/pnpm-lock.yaml",
            "lockfileVersion: '9.0'\npackages:\n  vite@7.3.8:\n    resolution:\n      tarball: https://evil.test/x\n",
        )
        self.assertEqual(selected, [])
        self.assertIn("vite@7.3.8", excluded)

    def test_manifests_resolve_only_against_their_companion_locks(self) -> None:
        inputs = {source["filename"]: source["content"] for source in self.lockfile_inputs()}
        for manifest, lock in safety.SETTINGS.manifest_locks.items():
            selected, skipped, problems = safety.manifest_packages(
                manifest, inputs[manifest], inputs[lock] if lock else None
            )
            self.assertFalse(problems)
            if manifest == ".clusterfuzzlite/Pipfile":
                self.assertEqual(selected, [])
            else:
                self.assertEqual(len(selected), 1)
            if manifest == "copi.owasp.org/assets/package.json":
                self.assertIn("phoenix", skipped)

        selected, _, problems = safety.manifest_packages(
            "Pipfile", inputs["Pipfile"].replace("==1.0", "==2.0"), inputs["Pipfile.lock"]
        )
        self.assertEqual(selected, [])
        self.assertTrue(problems)
        selected, _, problems = safety.manifest_packages(
            ".clusterfuzzlite/Pipfile",
            inputs[".clusterfuzzlite/Pipfile"].replace("[packages]", '[packages]\nexample="==1.0"'),
            None,
        )
        self.assertEqual(selected, [])
        self.assertTrue(problems)
        selected, _, problems = safety.manifest_packages(
            "cornucopia.owasp.org/package.json",
            inputs["cornucopia.owasp.org/package.json"].replace("^7.3.0", "^8.0.0"),
            inputs["cornucopia.owasp.org/pnpm-lock.yaml"],
        )
        self.assertEqual(selected, [])
        self.assertTrue(problems)
        with self.assertRaises(ValueError):
            safety.manifest_packages(
                "Pipfile", inputs["Pipfile"].replace("pypi.org", "evil.test"), inputs["Pipfile.lock"]
            )

    def test_hex_manifest_findings_cover_every_current_and_previous_name(self) -> None:
        files = [
            {"filename": "copi.owasp.org/mix.exs"},
            {"filename": "renamed.txt", "previous_filename": "other/mix.exs"},
            {"filename": "copi.owasp.org/mix.lock"},
        ]
        findings = safety.hex_manifest_findings(files)
        self.assertEqual([finding.split(":")[0] for finding in findings], ["copi.owasp.org/mix.exs", "other/mix.exs"])

    def test_npm_lock_root_requires_a_root_entry(self) -> None:
        root: dict[str, Any] = {"dependencies": {}}
        for pnpm, field, key in [(True, "importers", "."), (False, "packages", "")]:
            with self.subTest(field=field):
                self.assertEqual(safety.npm_lock_root("package.json", {field: {key: root}}, pnpm), root)
                with self.assertRaisesRegex(ValueError, "package.json: invalid companion lockfile"):
                    safety.npm_lock_root("package.json", {}, pnpm)
                with self.assertRaisesRegex(ValueError, "package.json: missing companion lockfile root"):
                    safety.npm_lock_root("package.json", {field: {}}, pnpm)

    @patch.object(safety, "run_guarddog")
    def test_locked_scan_preserves_extra_versions_and_warns_on_errors(self, run: Mock) -> None:
        def result(args: list[str], directory: str) -> subprocess.CompletedProcess[str]:
            output = json.dumps({"package": args[3], "issues": 0, "results": {}, "errors": {}})
            return subprocess.CompletedProcess(args, 0, output, "network warning" if args[3] == "example" else "")

        run.side_effect = result
        context = {
            "lockFiles": self.added_lockfile_inputs(),
            "manualReview": [],
            "sources": [],
            "dependencyReviewChanges": [
                {**PACKAGE, "change_type": "added", "manifest": "copi.owasp.org/assets/package.json"}
            ],
        }
        report = safety.scan_guarddog([PACKAGE], context)
        self.assertEqual(report["scanned"], 4)
        self.assertEqual(report["projects"]["copi.owasp.org"]["scanned"], 2)
        self.assertTrue(any("network warning" in reason for reason in report["warnings"]))
        self.assertFalse(safety.flagged(report, NO_HEX))
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 1, "", "")
        report = safety.scan_guarddog([], context)
        self.assertEqual(report["scanned"], 0)
        self.assertTrue(report["warnings"])
        self.assertFalse(safety.flagged(report, NO_HEX))

    @patch("scripts.ci.dependency_safety.time")
    @patch.object(safety, "run_bounded")
    def test_guarddog_retries_only_complete_rate_limit_diagnostics(self, run: Mock, clock: Mock) -> None:
        url = "https://packages.ecosyste.ms/api/v1/registries/rubygems.org/package_names?critical=true"
        diagnostic = f"Network error: 429 Client Error: Too Many Requests for url: {url}\n"
        diagnostic += f"Failed to download new cache data from {url}\n"
        limited = subprocess.CompletedProcess([], 0, "{}", diagnostic)
        clean = subprocess.CompletedProcess([], 0, "{}", "")
        run.side_effect = [limited, limited, clean]
        self.assertIs(safety.run_guarddog(["guarddog"], "work"), clean)
        self.assertEqual([call.args[0] for call in clock.sleep.call_args_list], [5, 15])
        self.assertEqual(run.call_count, 3)

        run.reset_mock()
        clock.sleep.reset_mock()
        run.side_effect = [limited, limited, limited]
        self.assertIs(safety.run_guarddog(["guarddog"], "work"), limited)
        self.assertEqual(run.call_count, 3)
        self.assertEqual([call.args[0] for call in clock.sleep.call_args_list], [5, 15])

        run.reset_mock()
        clock.sleep.reset_mock()
        mixed = subprocess.CompletedProcess([], 0, "{}", diagnostic + "Other scanner warning\n")
        run.side_effect = [mixed]
        self.assertIs(safety.run_guarddog(["guarddog"], "work"), mixed)
        self.assertEqual(run.call_count, 1)
        clock.sleep.assert_not_called()

        run.reset_mock()
        clock.sleep.reset_mock()
        finding = subprocess.CompletedProcess(
            [], 0, json.dumps({"results": {"malicious-code": ["suspicious"]}}), diagnostic
        )
        run.side_effect = [finding]
        self.assertIs(safety.run_guarddog(["guarddog"], "work"), finding)
        self.assertEqual(run.call_count, 1)
        clock.sleep.assert_not_called()

    @patch("scripts.ci.dependency_safety.time")
    @patch.object(safety, "run_bounded")
    def test_exhausted_rate_limit_warns_without_flagging(self, run: Mock, clock: Mock) -> None:
        url = "https://packages.ecosyste.ms/api/v1/example"
        diagnostic = f"Network error: 429 Client Error: Too Many Requests for url: {url}\n"
        diagnostic += f"Failed to download new cache data from {url}\n"
        data = {"package": PACKAGE["name"], "issues": 0, "results": {}, "errors": {}}
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), diagnostic)
        report = safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []})
        self.assertFalse(safety.flagged(report, NO_HEX))
        self.assertTrue(report["warnings"])
        self.assertEqual(run.call_count, 3)
        self.assertEqual([call.args[0] for call in clock.sleep.call_args_list], [5, 15])

    @patch("scripts.ci.dependency_safety.importlib.util.find_spec")
    def test_cache_seeding_copies_only_bundled_feeds_and_exports_utc_date(self, find_spec: Mock) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resources = root / "guarddog" / "analyzer" / "metadata" / "resources"
            resources.mkdir(parents=True)
            (resources / "top_npm_packages.json").write_text('["npm"]', encoding="utf-8")
            (resources / "top_pypi_packages.json").write_text('["pypi"]', encoding="utf-8")
            (resources / "other.json").write_text("[]", encoding="utf-8")
            find_spec.return_value = Mock(origin=str(root / "guarddog" / "__init__.py"))
            cache = root / "guarddog-top-packages"
            cache.mkdir()
            (cache / "top_npm_packages.json").write_text("stale", encoding="utf-8")
            now = datetime(2026, 12, 18, 23, 59, tzinfo=timezone.utc)
            with patch.dict(
                os.environ,
                {"RUNNER_TEMP": directory, "GITHUB_ENV": str(root / "env"), "GITHUB_OUTPUT": str(root / "outputs")},
            ), patch.object(safety, "datetime") as clock, patch.object(
                sys, "argv", ["dependency_safety", "seed-guarddog-cache"]
            ):
                clock.now.return_value = now
                safety.main()
            clock.now.assert_called_once_with(timezone.utc)
            self.assertEqual((cache / "top_npm_packages.json").read_text(encoding="utf-8"), '["npm"]')
            self.assertEqual((cache / "top_pypi_packages.json").read_text(encoding="utf-8"), '["pypi"]')
            self.assertFalse((cache / "other.json").exists())
            self.assertEqual(
                (root / "env").read_text(encoding="utf-8"), f"GUARDDOG_TOP_PACKAGES_CACHE_LOCATION={cache}\n"
            )
            self.assertEqual((root / "outputs").read_text(encoding="utf-8"), "date=2026-12-18\n")

    @patch("scripts.ci.dependency_safety.importlib.util.find_spec")
    def test_cache_seeding_rejects_missing_guarddog_or_bundled_feeds(self, find_spec: Mock) -> None:
        for spec in [None, Mock(origin=None)]:
            find_spec.return_value = spec
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, "GuardDog must be installed"):
                safety.seed_guarddog_cache()
        with tempfile.TemporaryDirectory() as directory:
            find_spec.return_value = Mock(origin=str(Path(directory) / "__init__.py"))
            with self.assertRaisesRegex(ValueError, "bundled feed data is missing"):
                safety.seed_guarddog_cache()

    @patch.object(safety, "run_guarddog")
    def test_cache_warming_fails_on_scanner_errors_or_diagnostics(self, run: Mock) -> None:
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        safety.warm_guarddog_cache()
        self.assertEqual(run.call_args.args[0], [sys.executable, "-c", "import guarddog.analyzer.metadata"])
        for status, diagnostic in [(1, ""), (0, "feed unavailable"), (1, None)]:
            run.return_value = subprocess.CompletedProcess([], status, "", diagnostic)
            with self.subTest(status=status, diagnostic=diagnostic), self.assertRaisesRegex(
                ValueError, "cache refresh failed"
            ):
                safety.warm_guarddog_cache()

    def test_cache_is_written_only_by_trusted_master_workflow(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8")
        )
        steps = workflow["jobs"]["guarddog"]["steps"]
        warm = next(index for index, step in enumerate(steps) if step.get("id") == "warm_cache")
        download = next(
            index
            for index, step in enumerate(steps)
            if step.get("name") == "Download this run's prepared source-review inputs"
        )
        scan = next(index for index, step in enumerate(steps) if step.get("id") == "scan")
        self.assertLess(warm, download)
        self.assertLess(download, scan)
        self.assertEqual(steps[warm].get("continue-on-error"), True)
        self.assertFalse(any("actions/cache/save@" in step.get("uses", "") for step in steps))
        for job in ("prepare", "guarddog", "hex"):
            self.assertTrue(workflow["jobs"][job]["continue-on-error"])
            self.assertIn("steps.job_result.outputs.result", workflow["jobs"][job]["outputs"]["job_result"])
        self.assertNotIn("report", workflow["jobs"]["guarddog"]["outputs"])
        report_steps = workflow["jobs"]["report"]["steps"]
        evidence = next(
            step for step in report_steps if step.get("name") == "Download this run's GuardDog risk evidence"
        )
        self.assertEqual(evidence["with"]["name"], "dependency-audit-guarddog-${{ github.run_attempt }}")
        reporting = next(step for step in report_steps if step.get("name") == "Report dependency safety results")
        self.assertEqual(reporting["with"]["guarddog-report-path"], "dependency-results/dependency-audit-guarddog.json")
        self.assertNotIn("GUARDDOG_REPORT_PATH", reporting["env"])
        self.assertNotIn("GUARDDOG_REPORT", reporting["env"])

        writer = yaml.safe_load((root / ".github" / "workflows" / "guarddog-cache.yml").read_text(encoding="utf-8"))
        triggers = writer[True]
        self.assertEqual(triggers["push"]["branches"], ["master"])
        self.assertNotIn("pull_request_target", triggers)
        job = writer["jobs"]["refresh"]
        self.assertEqual(job["if"], "github.ref == 'refs/heads/master'")
        cache_steps = job["steps"]
        restore = next(step for step in cache_steps if step.get("id") == "cache")
        for workflow_steps in [steps, cache_steps]:
            seed = next(index for index, step in enumerate(workflow_steps) if step.get("id") == "cache_date")
            self.assertEqual(workflow_steps[seed]["with"]["command"], "seed-guarddog-cache")
            self.assertEqual(workflow_steps[seed + 1]["id"], "cache")
        save = next(index for index, step in enumerate(cache_steps) if step.get("name") == "Save refreshed feed cache")
        self.assertEqual(steps[warm - 1]["with"]["key"], restore["with"]["key"])
        self.assertEqual(cache_steps[save - 1]["with"]["command"], "warm-guarddog-cache")
        self.assertTrue(cache_steps[save - 1]["continue-on-error"])
        self.assertEqual(
            cache_steps[save]["if"], "steps.refresh.outcome == 'success' && steps.cache.outputs.cache-hit != 'true'"
        )
        self.assertEqual(cache_steps[save + 1]["if"], "steps.refresh.outcome == 'success'")
        self.assertEqual(cache_steps[save + 1]["with"]["fail-on-cache-miss"], True)
        warning = next(step for step in cache_steps if step.get("name") == "Warn about unsuccessful feed refresh")
        self.assertEqual(warning["if"], "steps.refresh.outcome == 'failure'")
        self.assertIn("::warning::", warning["run"])

    def test_hex_job_uses_supported_runner_and_reports_missing_artifacts_as_warnings(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8")
        )
        job = workflow["jobs"]["hex"]
        self.assertEqual(job["if"], "needs.prepare.outputs.needs_hex == 'true'")
        report_step = next(
            step
            for step in workflow["jobs"]["report"]["steps"]
            if step.get("name") == "Report dependency safety results"
        )
        report_steps = workflow["jobs"]["report"]["steps"]
        not_required = next(step for step in report_steps if step.get("id") == "hex_not_required")
        self.assertIn("needs.prepare.outputs.job_result == 'success'", not_required["if"])
        self.assertIn("needs.prepare.outputs.needs_hex == 'false'", not_required["if"])
        self.assertIn("steps.hex_not_required.outputs.result", report_step["with"]["hex-result"])
        self.assertIn("steps.hex_not_required.outputs.report", report_step["with"]["hex-report"])
        self.assertIn("needs.hex.outputs.report", report_step["with"]["hex-report"])
        self.assertNotIn("HEX_RESULT", report_step["env"])
        self.assertEqual(job["runs-on"], "ubuntu-24.04")
        preserve = next(step for step in job["steps"] if step.get("name") == "Preserve Hex result")
        self.assertEqual(preserve["with"]["if-no-files-found"], "warn")

    def test_outcome_steps_preserve_scan_statuses_and_validate_input(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute workflow outcome steps")
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.safe_load(
            (root / ".github" / "workflows" / "dependency-safety.yml").read_text(encoding="utf-8")
        )
        steps = {step["id"]: step for step in workflow["jobs"]["report"]["steps"] if "id" in step}
        cases = {
            "prepare_completed": ("success", "result=success\n"),
            "guarddog_completed": ("success", "result=success\n"),
            "guarddog_not_required": ("success", "result=success\n"),
            "vet_completed": ("success", "result=success\n"),
            "vet_not_required": (
                "success",
                'result=success\nreport={"scanned":0,"findings":[],"manualReview":[]}\n',
            ),
            "hex_completed": ("success", "result=success\n"),
            "hex_not_required": (
                "success",
                'result=success\nreport={"scanned":false,"findings":[],"manualReview":[]}\n',
            ),
        }
        cases.update(
            (f"{name}_incomplete", (result, f"result={result}\n"))
            for name in ("prepare", "guarddog", "vet", "hex")
            for result in ("failure",)
        )
        for step_id, (result, expected) in cases.items():
            with self.subTest(step=step_id), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "output"
                subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", steps[step_id]["run"]],
                    env={**os.environ, "RESULT": result, "GITHUB_OUTPUT": str(output)},
                    cwd=directory,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(output.read_text(), expected)
        for result in ("cancelled", "skipped", "failure\n::error::forged"):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "output"
                process = subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", steps["hex_incomplete"]["run"]],
                    env={**os.environ, "RESULT": result, "GITHUB_OUTPUT": str(output)},
                    cwd=directory,
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(process.returncode == 0, result in {"cancelled", "skipped"})
                if process.returncode:
                    self.assertFalse(output.exists())
                    self.assertNotIn("::error::forged", process.stdout)
                else:
                    self.assertEqual(output.read_text(), f"result={result}\n")

    def test_action_rejects_invalid_report_statuses(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute the composite Action script")
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        script = "python() { touch invoked; }\n" + action["runs"]["steps"][0]["run"]
        statuses = {
            "INPUT_PREPARE_RESULT": "success",
            "INPUT_GUARDDOG_RESULT": "success",
            "INPUT_VET_RESULT": "success",
            "INPUT_HEX_RESULT": "success",
            "INPUT_GUARDDOG_CACHE_RESULT": "",
        }
        for key in statuses:
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                process = subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                    cwd=directory,
                    env={
                        **os.environ,
                        **statuses,
                        "DEPENDENCY_SAFETY_COMMAND": "report",
                        key: "failure\n::error::forged",
                    },
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertNotEqual(process.returncode, 0)
                self.assertNotIn("::error::forged", process.stdout)
                self.assertFalse((Path(directory) / "invoked").exists())

    def test_action_validates_report_path_input(self) -> None:
        bash = (
            str(Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe")
            if os.name == "nt"
            else shutil.which("bash")
        )
        if bash is None or not Path(bash).is_file():
            self.skipTest("Bash is required to execute the composite Action script")
        root = Path(__file__).resolve().parents[3]
        action = yaml.safe_load(
            (root / ".github" / "actions" / "dependency-safety" / "action.yml").read_text(encoding="utf-8")
        )
        script = (
            'python() { printf "%s" "$INPUT_GUARDDOG_REPORT_PATH" > invoked; }\n' + action["runs"]["steps"][0]["run"]
        )
        paths = {
            "dependency-results/dependency-audit-guarddog.json": True,
            "": True,
            "../report.json": False,
            "/report.json": False,
            "dir//report.json": False,
            ".git/report.json": False,
            "dir/./report.json": False,
            "dir/report.json\n::error::forged": False,
            "a" * 501: False,
        }
        for path, valid in paths.items():
            with self.subTest(path=path), tempfile.TemporaryDirectory() as directory:
                process = subprocess.run(
                    [bash, "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
                    cwd=directory,
                    env={
                        **os.environ,
                        "DEPENDENCY_SAFETY_COMMAND": "report",
                        "INPUT_PREPARE_RESULT": "success",
                        "INPUT_GUARDDOG_RESULT": "success",
                        "INPUT_VET_RESULT": "success",
                        "INPUT_HEX_RESULT": "success",
                        "INPUT_GUARDDOG_CACHE_RESULT": "",
                        "INPUT_GUARDDOG_REPORT_PATH": path,
                    },
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(process.returncode == 0, valid)
                self.assertNotIn("::error::forged", process.stdout)
                marker = Path(directory) / "invoked"
                if valid:
                    self.assertEqual(marker.read_text(), path)
                else:
                    self.assertFalse(marker.exists())

    @patch.object(safety, "run_bounded")
    def test_guarddog_isolated_arguments_metadata_findings_and_source_review(self, run: Mock) -> None:
        directories = []

        def scan(args: list[str], directory: str, timeout: int) -> subprocess.CompletedProcess[str]:
            directories.append(directory)
            self.assertEqual(
                args, ["guarddog", "npm", "scan", "@example/package", "--version", "1.2.3", "--output-format", "json"]
            )
            self.assertEqual(timeout, 300)
            self.assertEqual(list(Path(directory).iterdir()), [])
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {
                        "package": PACKAGE["name"],
                        "issues": 1,
                        "errors": {},
                        "results": {"typosquatting": "finding", "source": {}},
                        "risk_score": {"score": 7.0, "label": "high_risk"},
                        "risks": [],
                    }
                ),
            )

        run.side_effect = scan
        result = safety.scan_guarddog(
            [PACKAGE],
            {
                "manualReview": ["coverage"],
                "sources": [
                    {
                        "filename": "package.json",
                        "before": "{}",
                        "after": '{"dependencies":{"example":"git+https://example.test/repo"}}',
                    }
                ],
            },
        )
        self.assertEqual(result["findings"], FLAGGED["findings"])
        self.assertGreater(len(result["manualReview"]), 1)
        self.assertFalse(Path(directories[0]).exists())

    def test_guarddog_failures_never_look_clean(self) -> None:
        valid = {"package": PACKAGE["name"], "issues": 0, "results": {}, "errors": {}}
        invalid_results: list[dict[str, Any]] = [
            {"package": "other"},
            {"issues": True},
            {"issues": -1},
            {"results": []},
            {"errors": {"download": "failed"}},
            {"issues": 1},
        ]
        for invalid in invalid_results:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                safety.guarddog_result(PACKAGE, {**valid, **invalid})
        self.assertEqual(safety.guarddog_result(PACKAGE, valid)["rules"], [])
        for status, content in [(1, "{}"), (0, "not json")]:
            with patch.object(safety, "run_bounded", return_value=subprocess.CompletedProcess([], status, content)):
                report = safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []})
                self.assertTrue(report["warnings"])
                self.assertFalse(safety.flagged(report, NO_HEX))
        with self.assertRaises(ValueError):
            safety.scan_guarddog([{**PACKAGE, "ecosystem": "other"}], {"manualReview": [], "sources": []})
        with patch.object(
            safety,
            "run_bounded",
            return_value=subprocess.CompletedProcess(
                [],
                0,
                json.dumps(valid),
                "Network error: 429\nFailed to refresh cache",
            ),
        ):
            report = safety.scan_guarddog([PACKAGE], {"manualReview": [], "sources": []})
        self.assertTrue(report["warnings"])
        self.assertFalse(safety.flagged(report, NO_HEX))

    def test_findings_survive_guarddog_errors_and_other_packages_continue(self) -> None:
        finding = {
            "package": PACKAGE["name"],
            "issues": 1,
            "results": {"malicious-code": ["suspicious"]},
            "errors": {"download": "failed"},
            "risk_score": {"score": 7.0, "label": "high_risk"},
            "risks": [],
        }
        other = {**PACKAGE, "name": "other"}
        responses = [
            subprocess.CompletedProcess([], 1, json.dumps(finding), "network error"),
            subprocess.CompletedProcess(
                [], 0, json.dumps({"package": "other", "issues": 0, "results": {}, "errors": {}}), ""
            ),
        ]
        with patch.object(safety, "run_guarddog", side_effect=responses):
            report = safety.scan_guarddog([PACKAGE, other], {"manualReview": [], "sources": []})
        self.assertEqual(report["scanned"], 1)
        self.assertEqual(report["findings"][0]["rules"], ["malicious-code"])
        self.assertTrue(report["warnings"])
        self.assertTrue(safety.flagged(report, NO_HEX))

    def test_source_parse_error_is_warning_but_detected_source_risk_blocks(self) -> None:
        context = {
            "manualReview": [],
            "sources": [
                {"filename": "package.json", "before": "{}", "after": "not json"},
                {
                    "filename": ".npmrc",
                    "before": "",
                    "after": "registry=https://other.example",
                },
            ],
        }
        report = safety.scan_guarddog([], context)
        self.assertTrue(any("cannot safely inspect" in warning for warning in report["warnings"]))
        self.assertTrue(report["manualReview"])
        self.assertTrue(safety.flagged(report, NO_HEX))
        report = safety.scan_guarddog([], {**context, "sources": context["sources"][:1]})
        self.assertTrue(report["warnings"])
        self.assertFalse(safety.flagged(report, NO_HEX))

    def test_hex_sarif_distinguishes_findings_from_failures(self) -> None:
        sarif = {"runs": [{"results": [{"ruleId": "HEX0003", "message": {"text": "retired"}}]}]}
        self.assertEqual(len(safety.hex_result(sarif, 1)["findings"]), 1)
        inconsistent_reports: list[tuple[dict[str, Any], int]] = [
            (sarif, 0),
            ({"runs": [{"results": []}]}, 1),
            ({"runs": [{"results": [{}]}]}, 1),
        ]
        for report, status in inconsistent_reports:
            self.assertTrue(safety.hex_result(report, status)["warnings"])
        self.assertTrue(safety.hex_result(sarif, 0)["findings"])
        with self.assertRaises(ValueError):
            safety.hex_result({}, 0)
        self.assertEqual(safety.scan_hex(""), NO_HEX)

    def test_hex_advisories_use_sarif_rule_scores_not_result_levels(self) -> None:
        rules = [
            {"id": "low", "properties": {"security-severity": "3.0"}},
            {"id": "medium", "properties": {"security-severity": "5.5"}},
            {"id": "high", "properties": {"security-severity": "8.0"}},
            {"id": "boundary-low", "properties": {"security-severity": "8.9"}},
            {"id": "critical", "properties": {"security-severity": "9.0"}},
            {"id": "maximum", "properties": {"security-severity": "10.0"}},
            {"id": "missing", "properties": {}},
            {"id": "invalid", "properties": {"security-severity": "NaN"}},
        ]
        results = [{"ruleId": rule["id"], "level": "error", "message": {"text": rule["id"]}} for rule in rules]
        sarif = {"runs": [{"tool": {"driver": {"rules": rules}}, "results": results}]}
        report = safety.hex_result(sarif, 1)
        self.assertTrue(report["scanned"])
        self.assertEqual(
            [finding["severity"] for finding in report["findings"]],
            ["low", "medium", "high", "high", "critical", "critical", "unknown", "unknown"],
        )
        self.assertEqual(len(report["warnings"]), 2)
        self.assertTrue(safety.flagged(CLEAN, report))
        report["findings"] = [item for item in report["findings"] if item["severity"] != "critical"]
        self.assertFalse(safety.flagged(CLEAN, report))
        body = safety.comment_body(CLEAN, report, "sha", "https://example.test", True)
        self.assertIn("Hex audit (high): high", body)
        self.assertIn("Hex audit (unknown): missing", body)
        self.assertIn("no blocking findings", body)
        self.assertIn("severity unavailable or invalid", body)
        self.assertNotIn("Merging is blocked", body)

    def test_hex_retirements_remain_blocking_and_incomplete_sarif_warns(self) -> None:
        sarif = {"runs": [{"results": [{"ruleId": "HEX0003", "message": {"text": "retired"}}]}]}
        report = safety.hex_result(sarif, 1)
        self.assertTrue(safety.flagged(CLEAN, report))
        sarif["runs"][0]["results"][0]["ruleId"] = "GHSA-example"
        report = safety.hex_result(sarif, 1)
        self.assertTrue(report["scanned"])
        self.assertEqual(report["findings"][0]["severity"], "unknown")
        self.assertTrue(report["warnings"])
        self.assertFalse(safety.flagged(CLEAN, report))

    def test_hex_and_vet_combine_results_for_each_changed_lockfile(self) -> None:
        locks = [
            {"filename": "copi.owasp.org/mix.lock", "lock": "copi", "baseline": "old-copi"},
            {"filename": "scripts/ci/vet-scanner/mix.lock", "lock": "vet", "baseline": "old-vet"},
        ]
        hex_results = [
            {"scanned": True, "findings": [], "manualReview": [], "warnings": []},
            {
                "scanned": False,
                "findings": [{"kind": "retirement_or_policy", "message": "retired"}],
                "manualReview": ["source"],
                "warnings": ["incomplete"],
            },
        ]
        with patch.object(safety, "scan_hex", side_effect=hex_results) as scan:
            report = safety.scan_hex_locks("hex", locks)
        self.assertEqual(scan.call_args_list[0].args, ("copi", "old-copi"))
        self.assertEqual(scan.call_args_list[1].args, ("vet", "old-vet"))
        self.assertFalse(report["scanned"])
        self.assertEqual(report["findings"][0]["lockfile"], locks[1]["filename"])
        self.assertIn(locks[1]["filename"], report["warnings"][0])
        self.assertIn(locks[1]["filename"], report["manualReview"][0])
        self.assertTrue(safety.flagged(CLEAN, report))
        vet_results = [
            {"scanned": 2, "findings": [], "manualReview": [], "warnings": []},
            {
                "scanned": 1,
                "findings": [{"name": "risk", "version": "1.0", "risk_score": 50, "risk_level": "high"}],
                "manualReview": [],
                "warnings": [],
            },
        ]
        with patch.object(safety, "scan_vet", side_effect=vet_results) as scan:
            vet_report = safety.scan_hex_locks("vet", locks)
        self.assertEqual([call.args[0] for call in scan.call_args_list], ["copi", "vet"])
        self.assertEqual(vet_report["scanned"], 3)
        self.assertEqual(vet_report["findings"][0]["lockfile"], locks[1]["filename"])
        self.assertTrue(safety.flagged(CLEAN, NO_HEX, vet_report))
        self.assertIn("vet\\-scanner", safety.vet_finding_line(vet_report["findings"][0]))
        with patch.object(safety, "scan_hex", side_effect=[hex_results[1], ValueError("unavailable")]):
            partial = safety.scan_hex_locks("hex", locks)
        self.assertTrue(safety.flagged(CLEAN, partial))
        self.assertIn(locks[1]["filename"], partial["warnings"][-1])
        with self.assertRaisesRegex(ValueError, "No Hex lockfiles"):
            safety.scan_hex_locks("hex", [])

    @patch.object(safety, "run_bounded")
    def test_hex_scans_only_a_validated_lock_in_a_fixed_project(self, run: Mock) -> None:
        directories = []

        def scan(args: list[str], directory: str, timeout: int) -> subprocess.CompletedProcess[str]:
            root = Path(directory)
            directories.append(directory)
            if args[0] == "elixir":
                self.assertEqual((root / "input.lock").read_text(), "%{}")
                self.assertFalse((root / "mix.exs").exists())
                (root / "mix.lock").write_text("%{}")
                (root / "source-review.json").write_text('{"git_dep":"git source"}')
            else:
                self.assertEqual(args[:2], ["mix", "hex.audit"])
                self.assertEqual(root.name, "copi.owasp.org")
                self.assertIn("deps: []", (root / "mix.exs").read_text())
                (root / "audit.sarif").write_text('{"runs":[{"results":[]}]}')
            return subprocess.CompletedProcess(args, 0, "")

        run.side_effect = scan
        result = safety.scan_hex(base64.b64encode(b"%{}").decode())
        self.assertTrue(result["manualReview"])
        self.assertFalse(Path(directories[0]).exists())
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 1, "")
        with self.assertRaisesRegex(ValueError, "validation failed"):
            safety.scan_hex("JXt9")

    def test_vet_threshold_controls_blocking_and_preserves_source_findings(self) -> None:
        raw = {
            "dependencies": [
                {
                    "name": "risky",
                    "version": "1.0.0",
                    "risk_score": 50,
                    "risk_level": "high",
                    "findings": [
                        {
                            "check_id": "system_exec",
                            "description": "compile-time command execution",
                            "severity": "critical",
                        }
                    ],
                },
                {
                    "name": "review",
                    "version": "2.0.0",
                    "risk_score": 49.9,
                    "risk_level": "medium",
                    "findings": [],
                },
            ]
        }
        report = safety.vet_result(raw, 0, [])
        self.assertEqual(report["scanned"], 2)
        self.assertTrue(safety.flagged(CLEAN, NO_HEX, report))
        self.assertFalse(safety.flagged(CLEAN, NO_HEX, {**report, "findings": report["findings"][1:]}))
        body = safety.comment_body(CLEAN, NO_HEX, "sha", "https://example.test", True, report)
        self.assertIn("Vet: risky 1\\.0\\.0", body)
        self.assertIn("risk score 50.0/100", body)
        self.assertIn("1 source finding(s)", body)

    def test_vet_project_and_dependency_inventory_are_validated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {"VET_SCANNER_PROJECT": str(root)}):
                with self.assertRaisesRegex(ValueError, "project is unavailable"):
                    safety.vet_scanner_project()
                (root / "mix.exs").write_text("", encoding="utf-8")
                (root / "mix.lock").write_text("%{}", encoding="utf-8")
                self.assertEqual(safety.vet_scanner_project(), root.resolve())

            inventory = [{"name": "jason", "package": "jason", "version": "1.4.5"}]
            (root / "dependencies.json").write_text(json.dumps(inventory), encoding="utf-8")
            self.assertEqual(safety.vet_dependencies(root), inventory)

            invalid_inventories: tuple[Any, ...] = (
                {},
                [None],
                [{"name": "Bad Name", "package": "jason", "version": "1.4.5"}],
            )
            for invalid in invalid_inventories:
                with self.subTest(invalid=invalid):
                    (root / "dependencies.json").write_text(json.dumps(invalid), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "dependency inventory"):
                        safety.vet_dependencies(root)

    @patch.object(safety, "vet_scanner_project", return_value=Path("scanner"))
    @patch.object(safety, "fetch_vet_dependency", return_value=None)
    @patch.object(safety, "vet_dependencies")
    @patch.object(safety, "validate_hex_lock")
    @patch.object(safety, "run_bounded")
    def test_vet_scans_fetched_lock_sources_without_loading_project_code(
        self, run: Mock, validate: Mock, dependencies: Mock, fetch: Mock, scanner_project: Mock
    ) -> None:
        validate.return_value = {"heroicons": "git source"}
        dependencies.return_value = [{"name": "jason", "package": "jason", "version": "1.4.5"}]
        scanned_roots = []

        def scan(args: list[str], directory: str, timeout: int) -> subprocess.CompletedProcess[str]:
            scanned_roots.append((Path(directory) / "mix.exs").exists())
            return subprocess.CompletedProcess(
                args,
                0,
                '{"dependencies":[{"name":"jason","version":"1.4.5",'
                '"risk_score":0,"risk_level":"low","findings":[]}]}',
                "",
            )

        run.side_effect = scan
        report = safety.scan_vet(base64.b64encode(b"%{}").decode())
        validate.assert_called_once()
        fetch.assert_called_once()
        scanner_project.assert_called_once()
        self.assertEqual(report["scanned"], 1)
        self.assertIn("heroicons", report["manualReview"][0])
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["mix", "vet"])
        self.assertEqual(run.call_args.args[1], "scanner")
        self.assertIn("--skip-hex", command)
        self.assertEqual(scanned_roots, [False])

    def test_process_output_and_runtime_are_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = safety.run_bounded(
                [sys.executable, "-c", "import sys; print('ok'); print('diagnostic', file=sys.stderr)"],
                directory,
                5,
            )
            self.assertEqual(result.stdout.strip(), "ok")
            self.assertEqual(result.stderr.strip(), "diagnostic")
            with self.assertRaises(TimeoutError):
                safety.run_bounded([sys.executable, "-c", "import time; time.sleep(2)"], directory, 0)
            with self.assertRaisesRegex(ValueError, "output exceeds"):
                safety.run_bounded([sys.executable, "-c", "print('x' * (9 * 1024 * 1024))"], directory, 5)


class ReleaseAgeTest(unittest.TestCase):
    @patch.object(safety, "registry_metadata")
    def test_exact_version_boundary_and_latest_pypi_upload(self, metadata: Mock) -> None:
        now = datetime(2026, 1, 3, tzinfo=timezone.utc)
        metadata.return_value = {"time": {"1.2.3": "2026-01-02T00:00:00Z"}}
        self.assertTrue(safety.check_release_ages([PACKAGE], now)[0]["ready"])
        metadata.assert_called_with("https://registry.npmjs.org/%40example%2Fpackage")
        metadata.return_value = {
            "urls": [
                {"upload_time_iso_8601": "2026-01-01T00:00:00Z"},
                {"upload_time_iso_8601": "2026-01-02T00:00:00.001Z"},
            ]
        }
        self.assertFalse(
            safety.check_release_ages([{**PACKAGE, "ecosystem": "pypi", "name": "example"}], now)[0]["ready"]
        )
        metadata.assert_called_with("https://pypi.org/pypi/example/1.2.3/json")

    @patch.object(safety, "registry_metadata")
    def test_missing_invalid_or_future_dates_and_network_failures_fail_closed(self, metadata: Mock) -> None:
        for document in [
            {},
            {"time": {"1.2.3": "bad"}},
            {"time": {"1.2.3": "2099-01-01T00:00:00Z"}},
            {"time": {"1.2.3": "2020-01-01"}},
        ]:
            metadata.return_value = document
            with self.assertRaises(ValueError):
                safety.check_release_ages([PACKAGE])
        metadata.side_effect = OSError("network")
        with self.assertRaises(OSError):
            safety.check_release_ages([PACKAGE])
        with self.assertRaises(ValueError):
            safety.check_release_ages([{**PACKAGE, "ecosystem": "other"}])


class PreparationTest(unittest.TestCase):
    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "prepare_lockfiles", return_value=[])
    @patch.object(safety, "read_content", return_value="%{}")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_both_hex_lockfiles_are_prepared_for_scanning(
        self, output: Mock, audit: Mock, read_content: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.event["pull_request"]["changed_files"] = 2
        github.pages.return_value = [
            {"filename": "copi.owasp.org/mix.lock", "status": "modified"},
            {"filename": "scripts/ci/vet-scanner/mix.lock", "status": "modified"},
        ]
        github.repo.return_value = []
        safety.prepare(github)
        output.assert_any_call("needs_hex", True)
        details = audit.call_args.kwargs
        self.assertEqual(
            {item["filename"] for item in details["hexLocks"]},
            {"copi.owasp.org/mix.lock", "scripts/ci/vet-scanner/mix.lock"},
        )
        self.assertFalse(details["manualReview"])
        for item in details["hexLocks"]:
            self.assertEqual(base64.b64decode(item["lock"]), b"%{}")
            self.assertEqual(base64.b64decode(item["baseline"]), b"%{}")

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target", "NEEDS_HEX": "true"})
    @patch.object(safety, "prepare_lockfiles", return_value=[])
    @patch.object(safety, "read_content", return_value="%{}")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_prepared_lockfiles_reach_both_scanners(
        self, output: Mock, audit: Mock, read_content: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.event["pull_request"]["changed_files"] = 2
        github.pages.return_value = [
            {"filename": "copi.owasp.org/mix.lock", "status": "modified"},
            {"filename": "scripts/ci/vet-scanner/mix.lock", "status": "modified"},
        ]
        github.repo.return_value = []
        safety.prepare(github)
        with tempfile.TemporaryDirectory() as directory:
            context = Path(directory) / "context.json"
            context.write_text(json.dumps(audit.call_args.kwargs), encoding="utf-8")
            with patch.dict(os.environ, {"DEPENDENCY_CONTEXT": str(context)}), patch.object(
                safety, "scan_hex", return_value={"scanned": True, "findings": [], "manualReview": []}
            ) as hex_scan, patch.object(
                safety, "scan_vet", return_value={"scanned": 1, "findings": [], "manualReview": []}
            ) as vet_scan:
                safety.run_scanner("hex")
                safety.run_scanner("vet")
        self.assertEqual(hex_scan.call_count, 2)
        self.assertEqual(vet_scan.call_count, 2)
        self.assertEqual(audit.call_args.kwargs["result"]["scanned"], 2)

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "prepare_lockfiles", return_value=[])
    @patch.object(safety, "read_content", return_value="example==1.0")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_install_dependencies_file_triggers_source_and_registry_scan(
        self, output: Mock, audit: Mock, read_content: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.pages.return_value = [{"filename": "install_cornucopia_deps.txt", "status": "modified"}]
        github.repo.return_value = []
        safety.prepare(github)
        output.assert_any_call("needs_scan", True)
        self.assertEqual(audit.call_args.kwargs["sources"][0]["filename"], "install_cornucopia_deps.txt")
        prepare_lockfiles.assert_called_once()

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "prepare_lockfiles", return_value=[])
    @patch.object(safety, "read_content", return_value="{}")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_hex_runs_only_when_supported_lockfile_changes(
        self, output: Mock, audit: Mock, read_content: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.repo.return_value = []
        for filename, status, expected in [
            ("Pipfile.lock", "modified", False),
            ("copi.owasp.org/assets/package-lock.json", "modified", False),
            ("copi.owasp.org/mix.exs", "modified", False),
            ("copi.owasp.org/mix.lock", "modified", True),
            ("copi.owasp.org/mix.lock", "added", True),
            ("scripts/ci/vet-scanner/mix.lock", "modified", True),
            ("scripts/ci/vet-scanner/mix.lock", "added", True),
        ]:
            with self.subTest(filename=filename, status=status):
                output.reset_mock()
                read_content.reset_mock()
                github.pages.return_value = [{"filename": filename, "status": status}]
                safety.prepare(github)
                output.assert_any_call("needs_hex", expected)
                details = audit.call_args.kwargs
                self.assertEqual("hexLocks" in details, expected)
                if expected:
                    lock_reads = [call for call in read_content.call_args_list if call.args[1] == filename]
                    self.assertEqual(len(lock_reads), 1 if status == "added" else 2)

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "prepare_lockfiles", return_value=[])
    @patch.object(safety, "read_content", return_value="{}")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_removed_or_renamed_hex_lock_requires_review_without_audit(
        self, output: Mock, audit: Mock, read_content: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.repo.return_value = []
        for file in [
            {"filename": "copi.owasp.org/mix.lock", "status": "removed"},
            {"filename": "old.lock", "previous_filename": "copi.owasp.org/mix.lock", "status": "renamed"},
            {"filename": "scripts/ci/vet-scanner/mix.lock", "status": "removed"},
            {"filename": "old.lock", "previous_filename": "scripts/ci/vet-scanner/mix.lock", "status": "renamed"},
        ]:
            with self.subTest(file=file):
                output.reset_mock()
                github.pages.return_value = [file]
                safety.prepare(github)
                output.assert_any_call("needs_hex", False)
                self.assertTrue(audit.call_args.kwargs["manualReview"])
                self.assertNotIn("hexLocks", audit.call_args.kwargs)

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "prepare_lockfiles")
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_action_only_change_prepares_workflow_without_registry_or_hex(
        self, output: Mock, audit: Mock, prepare_lockfiles: Mock
    ) -> None:
        github = github_fixture()
        github.pages.return_value = [{"filename": ".github/workflows/build.yml", "status": "modified"}]
        content = "jobs:\n  build:\n    steps:\n      - uses: owner/repo@v1\n"
        github.repo.side_effect = lambda endpoint: (
            []
            if endpoint.startswith("dependency-graph")
            else {
                "type": "file",
                "encoding": "base64",
                "size": len(content),
                "content": base64.b64encode(content.encode()).decode(),
            }
        )
        safety.prepare(github)
        output.assert_any_call("needs_scan", True)
        self.assertNotIn(("needs_hex", True), [call.args for call in output.call_args_list])
        prepare_lockfiles.assert_not_called()
        self.assertEqual(audit.call_args.kwargs["workflowSources"][0]["after"], content)
        self.assertEqual(audit.call_args.kwargs["lockFiles"], [])

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "audit")
    @patch.object(safety, "output")
    def test_prepared_inputs_bind_sources_and_hex_baseline_to_the_revisions(self, output: Mock, audit: Mock) -> None:
        github = github_fixture()
        github.event["pull_request"]["changed_files"] = 2
        github.pages.return_value = [
            {"filename": "package.json", "status": "modified"},
            {"filename": "copi.owasp.org/mix.lock", "status": "modified"},
        ]
        diff = [{**PACKAGE, "change_type": "added", "manifest": "package.json"}]

        def request(endpoint: str) -> Any:
            if endpoint.startswith("dependency-graph"):
                return diff
            content = "%{}" if "mix.lock" in endpoint else '{"dependencies":{}}'
            return {
                "type": "file",
                "encoding": "base64",
                "size": len(content),
                "content": base64.b64encode(content.encode()).decode(),
            }

        github.repo.side_effect = request
        safety.prepare(github)
        details = audit.call_args.kwargs
        self.assertEqual((details["head"], details["base"]), ("head", "base"))
        self.assertEqual(details["packages"], [PACKAGE])
        self.assertEqual(len(details["sources"]), 1)
        self.assertEqual(base64.b64decode(details["hexLocks"][0]["baseline"]), b"%{}")
        output.assert_any_call("needs_scan", True)
        output.assert_any_call("needs_hex", True)
        github.pages.return_value[0] = {"filename": "package.json", "status": "added"}
        github.pages.return_value[1]["status"] = "added"
        safety.prepare(github)
        self.assertIsNone(audit.call_args.kwargs["sources"][0]["before"])
        github.pages.return_value = []
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            safety.prepare(github)

    @patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_target"})
    @patch.object(safety, "audit")
    def test_oversized_missing_and_excessive_inputs_require_review(self, audit: Mock) -> None:
        github = github_fixture()
        for data in [
            {"type": "dir", "encoding": "base64", "size": 1},
            {"type": "file", "encoding": "none", "size": 1},
            {"type": "file", "encoding": "base64", "size": 500001},
        ]:
            github.repo.return_value = data
            with self.assertRaises(ValueError):
                safety.read_content(github, "package.json", "head")
        github.event["pull_request"]["changed_files"] = 51
        github.pages.return_value = [
            {"filename": f"dir{number}/package.json", "status": "added"} for number in range(51)
        ]
        github.repo.side_effect = lambda endpoint: (
            []
            if endpoint.startswith("dependency-graph")
            else {
                "type": "file",
                "encoding": "base64",
                "size": 2,
                "content": "e30=",
            }
        )
        with self.assertRaisesRegex(ValueError, "Too many"):
            safety.prepare(github)

    @patch.object(safety, "build_opener")
    def test_registry_metadata_is_unauthenticated_bounded_json(self, opener: Mock) -> None:
        response = opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = b'{"time":{}}'
        self.assertEqual(safety.registry_metadata("https://registry.npmjs.org/example"), {"time": {}})
        self.assertIsNone(opener.return_value.open.call_args.args[0].get_header("Authorization"))
        response.read.return_value = b"[]"
        with self.assertRaises(ValueError):
            safety.registry_metadata("https://registry.npmjs.org/example")
        response.read.return_value = b"x" * (16 * 1024 * 1024 + 1)
        with self.assertRaises(ValueError):
            safety.registry_metadata("https://registry.npmjs.org/example")


class ReportingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        previous = Path.cwd()
        os.chdir(self.directory.name)
        self.addCleanup(os.chdir, previous)
        self.inputs = {
            "prepare_result": "success",
            "guarddog_result": "success",
            "vet_result": "success",
            "hex_result": "success",
            "guarddog_report": json.dumps(CLEAN),
            "vet_report": json.dumps(NO_VET),
            "hex_report": json.dumps(NO_HEX),
        }
        environment = patch.dict(os.environ, {})
        environment.start()
        self.addCleanup(environment.stop)
        self.github = github_fixture()

    def test_intentionally_skipped_hex_has_no_missing_scan_warning(self) -> None:
        report = safety.job_report("hex", "success", self.inputs)
        self.assertFalse(report["scanned"])
        self.assertEqual(report["warnings"], [])
        safety.report(self.github, self.inputs)
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")

    def test_medium_guarddog_risk_does_not_block_but_remains_in_evidence(self) -> None:
        finding = {**FLAGGED["findings"][0], "risk_score": {"score": 6.9, "label": "suspicious"}}
        self.inputs["guarddog_report"] = json.dumps({**CLEAN, "findings": [finding]})
        safety.report(self.github, self.inputs)
        self.assertIn("1 informational package matches", self.github.repo.call_args.args[2]["body"])
        self.assertEqual(
            safety.job_report("guarddog", "success", self.inputs)["findings"][0]["risk_score"]["score"], 6.9
        )
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")

    def test_inconsistent_reporting_settings_block_the_gate(self) -> None:
        self.inputs["guarddog_report"] = json.dumps({**CLEAN, "settingsDigest": "different"})
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.assertIn("settings differ", self.github.repo.call_args.args[2]["body"])
        self.github.status.assert_called_with(
            "head", safety.STATUS, "failure", "Dependency safety findings or reporting failure; merging blocked"
        )

    def test_hex_advisory_threshold_controls_final_status(self) -> None:
        for score, blocks in [("8.9", False), ("9.0", True)]:
            with self.subTest(score=score):
                sarif = {
                    "runs": [
                        {
                            "tool": {
                                "driver": {
                                    "rules": [{"id": "GHSA-example", "properties": {"security-severity": score}}]
                                }
                            },
                            "results": [{"ruleId": "GHSA-example", "message": {"text": "advisory"}}],
                        }
                    ]
                }
                self.inputs["hex_report"] = json.dumps(safety.hex_result(sarif, 1))
                if blocks:
                    with self.assertRaisesRegex(ValueError, "findings require review"):
                        safety.report(self.github, self.inputs)
                    self.github.status.assert_called_with(
                        "head",
                        safety.STATUS,
                        "failure",
                        "Dependency safety findings or reporting failure; merging blocked",
                    )
                else:
                    safety.report(self.github, self.inputs)
                    safety.complete(self.github)
                    self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")

    @patch.object(safety, "job_report")
    def test_informational_matches_allow_successful_approval_evidence_without_oversized_comments(
        self, job_report: Mock
    ) -> None:
        findings = [
            {
                **PACKAGE,
                "name": f"benign-{index}",
                "rules": ["capability-network-outbound"],
                "risk_score": {"score": 4.9, "label": "low"},
                "risks": [{"severity": "low"}],
            }
            for index in range(1000)
        ]
        job_report.side_effect = [
            {**CLEAN, "scanned": 1000, "findings": findings},
            NO_VET,
            NO_HEX,
            {**CLEAN, "findings": findings + FLAGGED["findings"]},
            NO_VET,
            NO_HEX,
        ]
        safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("1000 informational package matches do not block", body)
        self.assertNotIn("benign-0", body)
        self.assertLess(len(body), 60000)
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.assertIn("risk score 7.0/10", self.github.repo.call_args.args[2]["body"])

    @patch.object(safety, "job_report")
    def test_large_blocking_reports_are_summarized_but_still_block(self, job_report: Mock) -> None:
        findings = [{**FLAGGED["findings"][0], "name": f"suspicious-{index}"} for index in range(1000)]
        job_report.side_effect = [{**CLEAN, "findings": findings}, NO_VET, NO_HEX]
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("950 additional blocking packages", body)
        alert = body.split("> [!WARNING]\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(alert.count("**7.0/10**"), 50)
        self.assertIn("950 additional blocking packages", alert)
        self.assertEqual(body.count("risk score 7.0/10"), 50)
        self.assertLess(len(body), 60000)

    def test_guarddog_artifact_preserves_large_native_risk_evidence_for_the_gate(self) -> None:
        assessment = {**FLAGGED["findings"][0], "risks": [{"severity": "high", "threat_code": "x" * 100000}]}
        safety.audit("guarddog", result={**CLEAN, "findings": [assessment]})
        self.inputs["guarddog_report_path"] = "dependency-audit-guarddog.json"
        self.assertEqual(
            safety.job_report("guarddog", "success", self.inputs)["findings"][0]["risks"], assessment["risks"]
        )
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.assertIn("risk score 7.0/10", self.github.repo.call_args.args[2]["body"])
        for content in ['{"error":"scan failed"}', "[]", "not json"]:
            Path("dependency-audit-guarddog.json").write_text(content, encoding="utf-8")
            report = safety.job_report("guarddog", "failure", self.inputs)
            self.assertTrue(report["warnings"])
            self.assertFalse(safety.flagged(report, NO_HEX))
        self.inputs["guarddog_report_path"] = "missing.json"
        self.assertIn("unavailable or invalid", safety.job_report("guarddog", "success", self.inputs)["warnings"][0])

    def test_clean_suspicious_resolved_transitions_deduplicate_only_latest_identical_results(self) -> None:
        clean = bot(safety.comment_body(CLEAN, NO_HEX, "old", "https://example.test", True))
        flagged = bot(safety.comment_body(FLAGGED, NO_HEX, "old", "https://example.test", True))
        self.assertTrue(safety.should_comment([], safety.result_id(CLEAN, NO_HEX)))
        self.assertTrue(safety.should_comment([clean], safety.result_id(FLAGGED, NO_HEX)))
        self.assertFalse(safety.should_comment([flagged], safety.result_id(FLAGGED, NO_HEX)))
        self.assertTrue(safety.should_comment([clean, flagged], safety.result_id(CLEAN, NO_HEX)))
        self.assertTrue(
            safety.should_comment([{**flagged, "user": {"login": "someone-else"}}], safety.result_id(FLAGGED, NO_HEX))
        )
        safety.report(self.github, self.inputs)
        self.github.status.assert_not_called()
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")
        self.github.pages.return_value = [clean]
        self.inputs["guarddog_report"] = json.dumps(FLAGGED)
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.github.status.assert_called_with(
            "head", safety.STATUS, "failure", "Dependency safety findings or reporting failure; merging blocked"
        )
        self.github.repo.reset_mock()
        self.github.pages.return_value = [flagged]
        self.inputs["guarddog_report"] = json.dumps({**CLEAN, "scanned": 0})
        safety.report(self.github, self.inputs)
        self.assertIn("no blocking findings detected", self.github.repo.call_args.args[2]["body"])
        self.assertEqual(json.loads(Path("dependency-audit-decision.json").read_text())["commentId"], 123)

    def test_incomplete_scans_warn_but_findings_and_stale_results_block(self) -> None:
        self.inputs["hex_result"] = "failure"
        self.inputs["hex_report"] = ""
        safety.report(self.github, self.inputs)
        self.assertIn("coverage may be incomplete", self.github.repo.call_args.args[2]["body"])
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")
        self.inputs["guarddog_report"] = json.dumps(FLAGGED)
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.inputs["hex_result"] = "success"
        self.inputs["hex_report"] = json.dumps(NO_HEX)
        self.inputs["guarddog_report"] = json.dumps({**CLEAN, "scanned": 0, "manualReview": ["unsafe source"]})
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        self.assertIn("Separate manual source/coverage", self.github.repo.call_args.args[2]["body"])
        self.github.pull_request.return_value["head"] = {"sha": "changed"}
        with self.assertRaisesRegex(ValueError, "changed during"):
            safety.report(self.github, self.inputs)
        with self.assertRaisesRegex(ValueError, "changed before"):
            safety.complete(self.github)

    def test_unscannable_actions_warn_without_blocking_the_gate(self) -> None:
        context = {
            "manualReview": [],
            "sources": [],
            "workflowSources": [
                {
                    "filename": ".github/workflows/build.yml",
                    "before": "jobs: {}",
                    "after": "jobs:\n  x:\n    uses: ./local",
                }
            ],
        }
        self.inputs["guarddog_report"] = json.dumps(safety.scan_guarddog([], context))
        safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("not scanned", body)
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")

    def test_failed_jobs_preserve_reported_findings_and_cache_warnings(self) -> None:
        self.inputs.update(
            {
                "prepare_result": "failure",
                "guarddog_result": "failure",
                "guarddog_report": json.dumps(FLAGGED),
                "guarddog_cache_result": "failure",
                "hex_result": "failure",
                "hex_report": "not json",
            }
        )
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("typosquatting", body)
        self.assertIn("feed refresh failed", body)
        self.assertIn("scan report unavailable", body)
        self.assertIn("preparation failure", body)

    def test_partial_report_keeps_findings_when_coverage_metadata_is_missing(self) -> None:
        self.inputs["guarddog_report"] = json.dumps({"findings": FLAGGED["findings"]})
        with self.assertRaisesRegex(ValueError, "findings require review"):
            safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("typosquatting", body)
        self.assertIn("missing scanned", body)

    def test_failed_preparation_and_cache_warn_without_findings(self) -> None:
        self.inputs.update({"prepare_result": "failure", "guarddog_cache_result": "failure"})
        safety.report(self.github, self.inputs)
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("preparation failure", body)
        self.assertIn("feed refresh failed", body)
        safety.complete(self.github)
        self.github.status.assert_called_with("head", safety.STATUS, "success", "base:base")

    @patch.object(safety, "GitHub")
    def test_report_cli_passes_explicit_outcomes_and_evidence(self, constructor: Mock) -> None:
        constructor.return_value = self.github
        Path("guarddog.json").write_text(json.dumps({"result": FLAGGED}), encoding="utf-8")
        os.environ["GUARDDOG_REPORT_PATH"] = "previous.json"
        arguments = [
            "dependency_safety",
            "report",
            *settings_args(),
            "--prepare-result=failure",
            "--guarddog-result=failure",
            "--guarddog-report-path=guarddog.json",
            "--vet-result=success",
            f"--vet-report={json.dumps(NO_VET)}",
            "--hex-result=skipped",
            f"--hex-report={json.dumps(NO_HEX)}",
            "--guarddog-cache-result=failure",
        ]
        with patch.object(sys, "argv", arguments), self.assertRaisesRegex(ValueError, "findings require review"):
            safety.main()
        body = self.github.repo.call_args.args[2]["body"]
        self.assertIn("typosquatting", body)
        self.assertIn("preparation failure", body)
        self.assertIn("feed refresh failed", body)
        self.assertEqual(os.environ["GUARDDOG_REPORT_PATH"], "previous.json")

    @patch.object(safety, "GitHub")
    def test_report_cli_ignores_legacy_environment_outcomes_and_path(self, constructor: Mock) -> None:
        constructor.return_value = self.github
        path = Path("guarddog.json").resolve()
        path.write_text(json.dumps({"result": FLAGGED}), encoding="utf-8")
        os.environ.update(
            {
                "GUARDDOG_REPORT_PATH": str(path),
                "GUARDDOG_REPORT": json.dumps(FLAGGED),
                "PREPARE_RESULT": "failure",
                "GUARDDOG_RESULT": "failure",
                "HEX_RESULT": "failure",
                "HEX_REPORT": "invalid",
                "GUARDDOG_CACHE_RESULT": "failure",
            }
        )
        arguments = [
            "dependency_safety",
            "report",
            *settings_args(),
            "--prepare-result=success",
            "--guarddog-result=success",
            "--vet-result=success",
            f"--vet-report={json.dumps(NO_VET)}",
            "--hex-result=success",
            f"--hex-report={json.dumps(NO_HEX)}",
        ]
        with patch.object(sys, "argv", arguments):
            safety.main()
        body = self.github.repo.call_args.args[2]["body"]
        self.assertNotIn("typosquatting", body)
        self.assertNotIn("feed refresh failed", body)
        self.assertNotIn("preparation failure", body)
        with patch.object(sys, "argv", ["dependency_safety", "report", *settings_args()]), patch("sys.stderr"):
            with self.assertRaises(SystemExit) as error:
                safety.main()
        self.assertEqual(error.exception.code, 2)

    def test_report_cli_rejects_invalid_explicit_values(self) -> None:
        for argument in (
            "--guarddog-report-path=../outside.json",
            "--guarddog-report-path=/absolute.json",
            "--prepare-result=unknown",
            "--guarddog-cache-result=unknown",
        ):
            with self.subTest(argument=argument), patch.object(sys, "argv", ["dependency_safety", "report", argument]):
                with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
                    safety.main()
                self.assertEqual(error.exception.code, 2)

    def test_comments_escape_untrusted_content_and_fingerprints_ignore_finding_order(self) -> None:
        hex_report = {
            "scanned": True,
            "findings": [{"message": "<img> @everyone [link](https://bad.test)", "rule": "HEX"}],
        }
        body = safety.comment_body(FLAGGED, hex_report, "sha", "https://example.test", False)
        self.assertNotIn("<img>", body)
        self.assertNotIn("@everyone", body)
        self.assertNotIn("[link](", body)
        first: dict[str, Any] = {**FLAGGED, "findings": [{**PACKAGE, "rules": ["a", "b"]}]}
        second = copy.deepcopy(first)
        second["findings"][0]["rules"].reverse()
        self.assertEqual(safety.result_id(first, NO_HEX), safety.result_id(second, NO_HEX))
        with self.assertRaisesRegex(ValueError, "Too many findings"):
            safety.comment_body({**CLEAN, "manualReview": ["x" * 60000]}, NO_HEX, "sha", "https://example.test", True)

    @patch.object(safety, "GitHub")
    def test_cli_dispatch_scanner_audits_and_errors(self, constructor: Mock) -> None:
        Path("context.json").write_text(
            json.dumps(
                {
                    "manualReview": [],
                    "sources": [],
                    "settingsDigest": safety.SETTINGS.digest("common"),
                }
            )
        )
        for command in ["guarddog", "vet", "hex"]:
            with (
                patch.dict(
                    os.environ,
                    {
                        "DEPENDENCY_CONTEXT": "context.json",
                        "GITHUB_OUTPUT": "github-output.txt",
                        "PACKAGES": "[]",
                    },
                ),
                patch.object(sys, "argv", ["dependency_safety", command, *settings_args()]),
                patch.object(importlib.metadata, "version", return_value="3.3.0"),
            ):
                safety.main()
            report = json.loads(Path(f"dependency-audit-{command}.json").read_text())
            self.assertIn("result", report)
            expected_version = {"guarddog": "3.3.0", "vet": "0.1.0", "hex": "2.8.0"}[command]
            self.assertEqual(report["scannerVersion"], expected_version)
        for command in ["prepare", "report", "complete"]:
            arguments = ["dependency_safety", command, *settings_args()]
            if command == "report":
                arguments += [
                    "--prepare-result=success",
                    "--guarddog-result=success",
                    "--vet-result=success",
                    "--hex-result=success",
                ]
            with patch.object(sys, "argv", arguments), patch.object(safety, command) as target:
                safety.main()
                self.assertEqual(target.call_count, 1)
                self.assertIs(target.call_args.args[0], constructor.return_value)
                if command == "report":
                    self.assertEqual(target.call_args.args[1]["prepare_result"], "success")
        with patch.object(sys, "argv", ["dependency_safety", "warm-guarddog-cache"]), patch.object(
            safety, "warm_guarddog_cache"
        ) as warm:
            safety.main()
            warm.assert_called_once_with()
        os.environ.update({"DEPENDENCY_CONTEXT": "context.json", "PACKAGES": "invalid"})
        with patch.object(sys, "argv", ["dependency_safety", "guarddog", *settings_args()]), self.assertRaises(
            ValueError
        ):
            safety.main()
        self.assertIn("error", json.loads(Path("dependency-audit-guarddog.json").read_text()))

    def test_mismatched_scanner_settings_require_manual_review(self) -> None:
        Path("context.json").write_text(json.dumps({"settingsDigest": "different"}))
        with patch.object(safety, "SETTINGS", safety.SETTINGS), patch.dict(
            os.environ, {"PACKAGES": "[]", "DEPENDENCY_CONTEXT": "context.json"}
        ), patch.object(sys, "argv", ["dependency_safety", "guarddog", *settings_args()]), patch.object(
            safety, "scan_guarddog"
        ) as scan:
            safety.main()
            scan.assert_not_called()
        report = json.loads(Path("dependency-audit-guarddog.json").read_text())["result"]
        self.assertTrue(safety.flagged(report, NO_HEX))
