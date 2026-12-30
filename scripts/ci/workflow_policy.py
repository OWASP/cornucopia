import re
from pathlib import Path

import yaml

APPROVED_ACTIONS = {
    "actions/cache",
    "actions/cache/restore",
    "actions/cache/save",
    "actions/checkout",
    "actions/dependency-review-action",
    "actions/download-artifact",
    "actions/github-script",
    "actions/setup-node",
    "actions/setup-python",
    "actions/upload-artifact",
    "cloudflare/wrangler-action",
    "cyclonedx/cdxgen-action",
    "dependabot/fetch-metadata",
    "erlef/setup-beam",
    "github/codeql-action/analyze",
    "github/codeql-action/autobuild",
    "github/codeql-action/init",
    "github/codeql-action/upload-sarif",
    "google/clusterfuzzlite/actions/build_fuzzers",
    "google/clusterfuzzlite/actions/run_fuzzers",
    "ossf/scorecard-action",
    "pnpm/action-setup",
    "qltysh/qlty-action/coverage",
    "softprops/action-gh-release",
    "step-security/harden-runner",
    "superfly/flyctl-actions/setup-flyctl",
}


def validate_use(value: str, root: Path) -> None:
    if value == "./.github/actions/dependency-safety":
        metadata = root / ".github/actions/dependency-safety/action.yml"
        if not metadata.is_file():
            raise ValueError(f"Missing local Action: {value}")
        action = yaml.safe_load(metadata.read_text(encoding="utf-8"))
        if action["runs"]["using"] != "composite":
            raise ValueError(f"Local Action must be composite: {value}")
        for step in action["runs"]["steps"]:
            if "uses" in step:
                if step["uses"].startswith("./"):
                    raise ValueError("Nested local Actions require explicit policy review")
                validate_use(step["uses"], root)
        return
    if value.startswith("./.github/workflows/"):
        target = (root / value).resolve()
        if not target.is_relative_to((root / ".github/workflows").resolve()) or not target.is_file():
            raise ValueError(f"Untrusted local workflow: {value}")
        return
    name, separator, revision = value.partition("@")
    if name.lower() not in APPROVED_ACTIONS or not separator or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError(f"Action must be approved and pinned to a full commit SHA: {value}")


def validate_workflows(root: Path) -> None:
    workflows = sorted(path for path in (root / ".github/workflows").iterdir() if path.suffix in {".yml", ".yaml"})
    if not workflows:
        raise ValueError("No workflows found")
    for path in workflows:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in workflow["jobs"].items():
            if "uses" in job:
                validate_use(job["uses"], root)
                continue
            runner = job["runs-on"]
            steps = job["steps"]
            if not isinstance(runner, str) or not runner.startswith("ubuntu-"):
                raise ValueError(f"{path.name}/{name}: runner platform needs a reviewed hardening policy")
            first = steps[0]
            if (
                first.get("uses", "").split("@")[0] != "step-security/harden-runner"
                or first.get("if") is not None
                or first.get("with", {}).get("egress-policy") not in {"audit", "block"}
            ):
                raise ValueError(f"{path.name}/{name}: harden the executing runner as its first step")
            for step in steps:
                if "uses" in step:
                    validate_use(step["uses"], root)


if __name__ == "__main__":
    validate_workflows(Path.cwd())
