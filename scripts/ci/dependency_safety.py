import argparse
import base64
import hashlib
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote
from urllib.request import Request, build_opener

from scripts.ci.github import GitHub, NoRedirect, output

STATUS = "Dependency safety"
MARKER = "<!-- dependency-safety:first:"
FOLLOW_UP = "<!-- dependency-safety:follow-up -->"
SCANNER_VERSIONS = {"guarddog": "3.2.0", "hex": "2.8.0"}
GUARDDOG_RATE_LIMIT = re.compile(
    r"(?:Network error: 429 Client Error: Too Many Requests for url: (?P<url>https://\S+)\r?\n"
    r"Failed to download new cache data from (?P=url)\r?\n?)+"
)

# ASVS V1.5: Mix evaluates locks. Its own parser must reject all non-literal AST nodes first.
HEX_VALIDATOR = """
defmodule LiteralLock do
  def literal?({:%{}, _, entries}), do: Enum.all?(entries, &literal?/1)
  def literal?({:{}, _, entries}), do: Enum.all?(entries, &literal?/1)
  def literal?({left, right}), do: literal?(left) and literal?(right)
  def literal?(entries) when is_list(entries), do: Enum.all?(entries, &literal?/1)
  def literal?(value) when is_atom(value) or is_binary(value) or is_number(value), do: true
  def literal?(_), do: false
end
[directory] = System.argv()
lock = File.read!(Path.join(directory, "input.lock"))
ast = Code.string_to_quoted!(lock)
unless match?({:%{}, _, _}, ast) and LiteralLock.literal?(ast) do
  raise "Hex lockfile contains executable expressions instead of literal data"
end
{:%{}, _, entries} = ast
sources = Enum.flat_map(entries, fn
  {_, {:{}, _, [:hex, _, _, _, _, _, "hexpm", _]}} -> []
  {name, value} -> [{to_string(name), Macro.to_string(value)}]
end) |> Map.new()
File.write!(Path.join(directory, "source-review.json"), JSON.encode!(sources))
File.write!(Path.join(directory, "mix.lock"), lock)
"""


def audit(name: str, **details: Any) -> None:
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **details}
    Path(f"dependency-audit-{name}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def packages_from_diff(diff: list[dict[str, Any]]) -> list[dict[str, str]]:
    if not isinstance(diff, list):
        raise ValueError("Invalid dependency review response")
    packages: dict[tuple[str, str, str], dict[str, str]] = {}
    for entry in diff:
        if entry["change_type"] != "added" or entry["ecosystem"] not in {"npm", "pip"}:
            continue
        ecosystem = "pypi" if entry["ecosystem"] == "pip" else "npm"
        name, version = entry["name"], entry["version"]
        name_pattern = (
            r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*" if ecosystem == "npm" else r"[a-zA-Z0-9][a-zA-Z0-9._-]*"
        )
        version_pattern = (
            r"\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?(?:\+[a-zA-Z0-9.-]+)?" if ecosystem == "npm" else r"\d[a-zA-Z0-9.!+_-]*"
        )
        if (
            not isinstance(name, str)
            or len(name) > 214
            or not re.fullmatch(name_pattern, name)
            or not isinstance(version, str)
            or len(version) > 128
            or not re.fullmatch(version_pattern, version)
        ):
            raise ValueError("Dependency review did not supply a registry package with an exact version")
        packages[(ecosystem, name, version)] = {"ecosystem": ecosystem, "name": name, "version": version}
    if len(packages) > 200:
        raise ValueError("More than 200 package versions need scanning; manual review required")
    return list(packages.values())


def dependency_kind(filename: str) -> str | None:
    name = PurePosixPath(filename).name
    if name in {"package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", ".npmrc"}:
        return "npm"
    if name in {
        "Pipfile",
        "Pipfile.lock",
        "pyproject.toml",
        "poetry.lock",
        "uv.lock",
        ".pypirc",
        "pip.conf",
    } or re.search(r"(?:^|[-_])requirements[^/]*\.(txt|in)$", name):
        return "pip"
    if name in {"mix.exs", "mix.lock"}:
        return "hex"
    if name in {
        "Gemfile",
        "Gemfile.lock",
        "go.mod",
        "go.sum",
        "Cargo.toml",
        "Cargo.lock",
        "composer.json",
        "composer.lock",
    } or re.match(r"Dockerfile(?:\.|$)", name):
        return "unsupported"
    return None


def dependency_policy(files: list[dict[str, Any]], diff: list[dict[str, Any]]) -> dict[str, Any]:
    packages, manual_review, usable = [], [], set()
    for entry in diff:
        if entry["change_type"] != "added":
            continue
        if entry["ecosystem"] == "hex" and entry["manifest"] == "copi.owasp.org/mix.lock":
            continue
        if entry["ecosystem"] not in {"npm", "pip"}:
            manual_review.append(f"{entry['manifest']}: unsupported dependency ecosystem {entry['ecosystem']}.")
            continue
        try:
            if re.search(r"[?#]", entry.get("package_url") or ""):
                raise ValueError("Non-default package source")
            packages.extend(packages_from_diff([entry]))
            usable.add(entry["manifest"])
        except ValueError:
            manual_review.append(
                f"{entry['manifest']}: {entry['name']}@{entry['version']} is not an unambiguous "
                "default-registry version; review its source separately."
            )
    manual_review.extend(coverage_findings(files, diff, usable))
    selected = packages_from_diff(
        [
            {**item, "ecosystem": "pip" if item["ecosystem"] == "pypi" else "npm", "change_type": "added"}
            for item in packages
        ]
    )
    return {"packages": selected, "manualReview": sorted(set(manual_review))}


def coverage_findings(files: list[dict[str, Any]], diff: list[dict[str, Any]], usable: set[str]) -> list[str]:
    manual_review = []
    companions = {
        "package.json": ["package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml"],
        "Pipfile": ["Pipfile.lock"],
        "pyproject.toml": ["poetry.lock", "uv.lock"],
    }
    for file in files:
        for name in filter(None, [file["filename"], file.get("previous_filename")]):
            kind = dependency_kind(name)
            if not kind and not any(entry["manifest"] == name for entry in diff):
                continue
            if name == "copi.owasp.org/mix.lock" and file["status"] != "removed":
                continue
            if kind == "hex":
                manual_review.append(
                    f"{name}: executable Mix manifest or unsupported Mix project requires manual source review."
                )
                continue
            covered = name in usable or any(
                str(PurePosixPath(name).parent / lock) in usable
                for lock in companions.get(PurePosixPath(name).name, [])
            )
            if not covered or file["status"] == "removed" or name == file.get("previous_filename"):
                manual_review.append(
                    f"{name}: changed dependency file has no usable added-version scan coverage; "
                    "manual review required."
                )
    return manual_review


def read_content(github: GitHub, filename: str, ref: str) -> str:
    data = github.repo(f"contents/{quote(filename, safe='/')}?ref={quote(ref, safe='')}")
    if data["type"] != "file" or data["encoding"] != "base64" or data["size"] > 500000:
        raise ValueError("Missing or oversized dependency input; manual review required")
    return base64.b64decode(re.sub(r"\s", "", data["content"]), validate=True).decode("utf-8")


def prepare(github: GitHub) -> None:
    pr = github.event["pull_request"]
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    details = {
        "repository": github.repository,
        "pr": pr["number"],
        "head": head,
        "base": base,
        "actor": os.environ.get("GITHUB_ACTOR"),
        "run": github.run_id,
        "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "event": os.environ["GITHUB_EVENT_NAME"],
    }
    audit("context", **details)
    github.status(head, STATUS, "pending", "Checking npm, PyPI and Hex dependencies")
    files = github.pages(f"pulls/{pr['number']}/files")
    if len(files) != pr["changed_files"]:
        raise ValueError("Incomplete pull request file list")
    diff = github.repo(f"dependency-graph/compare/{base}...{head}")
    policy = dependency_policy(files, diff)
    sources: list[dict[str, str | None]] = []
    for file in files:
        if dependency_kind(file["filename"]) not in {"npm", "pip"} or file["status"] == "removed":
            continue
        if len(sources) >= 50:
            raise ValueError("Too many dependency files; manual review required")
        sources.append(
            {
                "filename": file["filename"],
                "before": (
                    None
                    if file["status"] == "added"
                    else read_content(github, file.get("previous_filename") or file["filename"], base)
                ),
                "after": read_content(github, file["filename"], head),
            }
        )
    details.update(policy, dependencyReviewChanges=diff, sources=sources)
    output("packages", policy["packages"])
    output("needs_scan", bool(policy["packages"] or sources))
    if any(
        name in {"copi.owasp.org/mix.exs", "copi.owasp.org/mix.lock"}
        for file in files
        for name in [file["filename"], file.get("previous_filename")]
    ):
        lock_path = "copi.owasp.org/mix.lock"
        lock = read_content(github, lock_path, head).encode()
        added = any(file["filename"] == lock_path and file["status"] == "added" for file in files)
        baseline = "%{}" if added else read_content(github, lock_path, base)
        details["hexLockSha256"] = hashlib.sha256(lock).hexdigest()
        details["hexLock"] = base64.b64encode(lock).decode()
        details["hexBaseline"] = base64.b64encode(baseline.encode()).decode()
        output("needs_hex", True)
    audit("context", **details)


def registry_metadata(url: str) -> dict[str, Any]:
    request = Request(url, headers={"Accept": "application/json"})
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        content = response.read(16 * 1024 * 1024 + 1)
        if len(content) > 16 * 1024 * 1024:
            raise ValueError("Registry metadata exceeds the safety limit")
        metadata = json.loads(content)
        if not isinstance(metadata, dict):
            raise ValueError("Invalid registry metadata")
        return metadata


def check_release_ages(packages: list[dict[str, str]], now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    ages = []
    for item in packages:
        ecosystem, name, version = item["ecosystem"], item["name"], item["version"]
        if (
            len(
                packages_from_diff(
                    [{**item, "ecosystem": "pip" if ecosystem == "pypi" else ecosystem, "change_type": "added"}]
                )
            )
            != 1
        ):
            raise ValueError("Unsupported release-age ecosystem")
        url = (
            f"https://registry.npmjs.org/{quote(name, safe='')}"
            if ecosystem == "npm"
            else f"https://pypi.org/pypi/{quote(name, safe='')}/{quote(version, safe='')}/json"
        )
        metadata = registry_metadata(url)
        timestamps = (
            [metadata.get("time", {}).get(version)]
            if ecosystem == "npm"
            else [file.get("upload_time_iso_8601") for file in metadata.get("urls", [])]
        )
        if not timestamps or any(not isinstance(value, str) for value in timestamps):
            raise ValueError(f"Missing registry publication timestamps for {name}@{version}")
        dates = [datetime.fromisoformat(value.replace("Z", "+00:00")) for value in timestamps]
        if any(value.tzinfo is None for value in dates) or max(dates) > now:
            raise ValueError(f"Invalid registry publication timestamps for {name}@{version}")
        published = max(dates)
        ages.append({**item, "publishedAt": published.isoformat(), "ready": (now - published).total_seconds() >= 86400})
    return ages


def run_bounded(args: list[str], directory: str, timeout: int) -> subprocess.CompletedProcess[str]:
    executable = shutil.which(args[0])
    if executable is None:
        raise FileNotFoundError(f"Required scanner command is not installed: {args[0]}")
    with tempfile.TemporaryFile() as capture, tempfile.TemporaryFile() as errors:
        with subprocess.Popen([executable, *args[1:]], cwd=directory, stdout=capture, stderr=errors) as process:
            deadline = time.monotonic() + timeout
            try:
                while True:
                    if os.fstat(capture.fileno()).st_size + os.fstat(errors.fileno()).st_size > 8 * 1024 * 1024:
                        raise ValueError("Scanner output exceeds the safety limit")
                    try:
                        status = process.wait(timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("Dependency scanner timed out")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        capture.seek(0)
        errors.seek(0)
        data = capture.read(8 * 1024 * 1024 + 1)
        diagnostics = errors.read(8 * 1024 * 1024 + 1)
        if len(data) + len(diagnostics) > 8 * 1024 * 1024:
            raise ValueError("Scanner output exceeds the safety limit")
        return subprocess.CompletedProcess(args, status, data.decode("utf-8"), diagnostics.decode("utf-8"))


def guarddog_result(item: dict[str, str], result: dict[str, Any]) -> dict[str, Any]:
    issues, results = result.get("issues"), result.get("results")
    if (
        result.get("package") != item["name"]
        or type(issues) is not int
        or issues < 0
        or not isinstance(results, dict)
        or result.get("errors")
    ):
        raise ValueError(f"Incomplete GuardDog scan for {item['name']}@{item['version']}")
    rules = [rule for rule, findings in results.items() if isinstance(findings, (list, str)) and findings]
    if (issues > 0) != bool(rules):
        raise ValueError("GuardDog findings have an unexpected format")
    return {**item, "rules": rules}


def run_guarddog(args: list[str], directory: str) -> subprocess.CompletedProcess[str]:
    for delay in (5, 15, 0):
        result = run_bounded(args, directory, 300)
        if not result.stderr or not GUARDDOG_RATE_LIMIT.fullmatch(result.stderr) or not delay:
            return result
        logging.warning("GuardDog feed rate limited; retrying in %s seconds", delay)
        time.sleep(delay)
    raise AssertionError("Unreachable GuardDog retry state")


def warm_guarddog_cache() -> None:
    with tempfile.TemporaryDirectory(prefix="guarddog-cache-") as directory:
        result = run_guarddog([sys.executable, "-c", "import guarddog.analyzer.metadata"], directory)
    if result.returncode != 0 or result.stderr:
        raise ValueError(f"GuardDog cache refresh failed: {(result.stderr or '')[:1000]}")


def scan_guarddog(packages: list[dict[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    findings = []
    manual = list(context["manualReview"])
    for item in packages:
        validated = packages_from_diff(
            [{**item, "ecosystem": "pip" if item["ecosystem"] == "pypi" else item["ecosystem"], "change_type": "added"}]
        )
        if len(validated) != 1:
            raise ValueError("Unsupported GuardDog ecosystem")
        with tempfile.TemporaryDirectory(prefix="guarddog-") as directory:
            result = run_guarddog(
                [
                    "guarddog",
                    item["ecosystem"],
                    "scan",
                    item["name"],
                    "--version",
                    item["version"],
                    "--output-format",
                    "json",
                ],
                directory,
            )
            if result.returncode != 0:
                raise ValueError(f"GuardDog failed for {item['name']}@{item['version']}")
            if result.stderr:
                logging.warning("GuardDog diagnostics: %s", json.dumps(result.stderr[:1000]))
                manual.append(
                    f"GuardDog {item['name']}@{item['version']}: diagnostic output requires manual review: "
                    f"{result.stderr[:500]}"
                )
            finding = guarddog_result(item, json.loads(result.stdout))
            if finding["rules"]:
                findings.append(finding)
    if context["sources"]:
        from scripts.ci.dependency_sources import inspect_source

        manual = sorted(set(manual + [reason for source in context["sources"] for reason in inspect_source(source)]))
    return {"scanned": len(packages), "findings": findings, "manualReview": manual}


def hex_result(sarif: dict[str, Any], status: int) -> dict[str, Any]:
    runs = sarif.get("runs")
    if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0].get("results"), list):
        raise ValueError("Hex audit did not produce a complete SARIF report")
    findings = []
    for finding in runs[0]["results"]:
        message, rule = finding.get("message", {}).get("text"), finding.get("ruleId")
        if not isinstance(message, str) or not isinstance(rule, str):
            raise ValueError("Invalid Hex audit finding")
        findings.append({"message": message, "rule": rule})
    if status != (1 if findings else 0):
        raise ValueError("Hex audit failed or returned inconsistent results")
    return {"scanned": True, "findings": findings}


def validate_hex_lock(lock: str, root: Path) -> dict[str, str]:
    (root / "input.lock").write_bytes(base64.b64decode(lock, validate=True))
    validator = root / "validate.exs"
    validator.write_text(HEX_VALIDATOR, encoding="utf-8")
    result = run_bounded(["elixir", str(validator), str(root)], str(root), 30)
    if result.returncode != 0:
        raise ValueError("Hex lockfile validation failed; manual review required")
    sources = json.loads((root / "source-review.json").read_text(encoding="utf-8"))
    if not isinstance(sources, dict) or any(
        not isinstance(name, str) or not isinstance(value, str) for name, value in sources.items()
    ):
        raise ValueError("Invalid Hex source review")
    return sources


def scan_hex(lock: str, baseline: str = "") -> dict[str, Any]:
    if not lock:
        return {"scanned": False, "findings": [], "manualReview": []}
    with tempfile.TemporaryDirectory(prefix="hex-audit-") as directory:
        root = Path(directory)
        sources = validate_hex_lock(lock, root)
        previous = {}
        if baseline:
            baseline_root = root / "baseline"
            baseline_root.mkdir()
            previous = validate_hex_lock(baseline, baseline_root)
        (root / "mix.exs").write_text(
            "defmodule DependencyAudit.MixProject do\n  use Mix.Project\n"
            '  def project, do: [app: :dependency_audit, version: "0.0.0", deps: []]\nend\n',
            encoding="utf-8",
        )
        result = run_bounded(["mix", "hex.audit", "--format", "sarif", "--output", "audit.sarif"], directory, 600)
        report = hex_result(json.loads((root / "audit.sarif").read_text(encoding="utf-8")), result.returncode)
        report["manualReview"] = [
            f"Hex {name}: changed non-default registry or Git source requires separate manual review."
            for name, value in sources.items()
            if previous.get(name) != value
        ]
        return report


def flagged(guarddog: dict[str, Any], hex_report: dict[str, Any]) -> bool:
    return any(report["findings"] or report.get("manualReview") for report in [guarddog, hex_report])


def result_id(guarddog: dict[str, Any], hex_report: dict[str, Any]) -> str:
    normalized = json.loads(json.dumps({"guarddog": guarddog, "hex": hex_report}))
    for report in normalized.values():
        report["manualReview"] = sorted(report.get("manualReview", []))
        for finding in report["findings"]:
            if "rules" in finding:
                finding["rules"].sort()
        report["findings"].sort(key=lambda item: json.dumps(item, sort_keys=True))
    return hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bot_comments(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        comment
        for comment in comments
        if comment["user"]["login"] == "github-actions[bot]"
        and (comment.get("body", "").startswith(MARKER) or comment.get("body", "").startswith(FOLLOW_UP))
    ]


def should_comment(comments: list[dict[str, Any]], fingerprint: str) -> bool:
    ours = bot_comments(comments)
    return not ours or f"<!-- dependency-safety:result:{fingerprint} -->" not in ours[-1]["body"]


def escape_markdown(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+.!|~-])", r"\\\1", html.escape(value)).replace("@", "&#64;")


def comment_body(guarddog: dict[str, Any], hex_report: dict[str, Any], sha: str, url: str, first: bool) -> str:
    suspicious = flagged(guarddog, hex_report)
    marker = f"{MARKER}{'flagged' if suspicious else 'clean'} -->" if first else FOLLOW_UP
    lines = [
        marker,
        f"<!-- dependency-safety:result:{result_id(guarddog, hex_report)} -->",
        f"### Dependency safety: {'findings detected' if suspicious else 'no findings detected'}",
        f"Revision: {sha}",
        f"GuardDog scanned {guarddog['scanned']} added/updated npm/PyPI package versions "
        "reported by GitHub dependency review.",
        (
            "Hex audit checked the complete Copi lockfile for advisories and retired packages."
            if hex_report["scanned"]
            else "No Copi Mix dependency files changed; Hex audit was not needed."
        ),
    ]
    for item in guarddog["findings"]:
        lines.append(
            f"- GuardDog: {escape_markdown(item['ecosystem'])} {escape_markdown(item['name'])} "
            f"{escape_markdown(item['version'])}: {', '.join(map(escape_markdown, item['rules']))}"
        )
    lines.extend(f"- Hex audit: {escape_markdown(item['message'])}" for item in hex_report["findings"])
    manual = guarddog.get("manualReview", []) + hex_report.get("manualReview", [])
    if manual:
        lines.extend(
            [
                "**Separate manual source/coverage review required:**",
                *(f"- {escape_markdown(reason)}" for reason in manual),
            ]
        )
    lines.extend(
        [
            (
                "**Merging is blocked by this check. Findings require review; they are not proof of malware.**"
                if suspicious
                else "No findings does not guarantee that dependencies are safe."
            ),
            f"[Full workflow logs]({url})",
        ]
    )
    body = "\n\n".join(lines)
    if len(body) > 60000:
        raise ValueError("Too many findings for a PR comment; review the workflow logs")
    return body


def current_pr(github: GitHub) -> bool:
    expected = github.event["pull_request"]
    current = github.pull_request(expected["number"])
    return current["state"] == "open" and all(current[key]["sha"] == expected[key]["sha"] for key in ["head", "base"])


def report(github: GitHub) -> None:
    pr = github.event["pull_request"]
    details = {"pr": pr["number"], "head": pr["head"]["sha"], "base": pr["base"]["sha"], "url": github.run_url}
    if not current_pr(github):
        audit("decision", **details, decision="stale")
        raise ValueError("Pull request changed during scanning; the current revision needs a new scan")
    state, comment_id = "failure", None
    jobs = {job: os.environ[f"{job.upper()}_RESULT"] for job in ["prepare", "guarddog", "hex"]}
    try:
        if any(result != "success" for result in jobs.values()):
            raise ValueError("A dependency scan failed or did not complete; see the failed job logs")
        guarddog, hex_report = json.loads(os.environ["GUARDDOG_REPORT"]), json.loads(os.environ["HEX_REPORT"])
        comments = github.pages(f"issues/{pr['number']}/comments")
        if (
            guarddog["scanned"] or hex_report["scanned"] or flagged(guarddog, hex_report) or bot_comments(comments)
        ) and should_comment(comments, result_id(guarddog, hex_report)):
            comment = github.repo(
                f"issues/{pr['number']}/comments",
                "POST",
                {
                    "body": comment_body(
                        guarddog, hex_report, pr["head"]["sha"], github.run_url, not bot_comments(comments)
                    )
                },
            )
            comment_id = comment["id"]
        if flagged(guarddog, hex_report):
            raise ValueError("Dependency safety findings require review")
        state = "success"
    finally:
        audit("decision", **details, state=state, commentId=comment_id, jobs=jobs)
        if state != "success":
            github.status(
                pr["head"]["sha"], STATUS, "failure", "Dependency findings or incomplete scan; merging blocked"
            )


def complete(github: GitHub) -> None:
    if not current_pr(github):
        raise ValueError("Pull request changed before audit evidence was preserved")
    pr = github.event["pull_request"]
    github.status(pr["head"]["sha"], STATUS, "success", f"base:{pr['base']['sha']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["prepare", "guarddog", "warm-guarddog-cache", "hex", "report", "complete"])
    command = parser.parse_args().command
    if command == "warm-guarddog-cache":
        warm_guarddog_cache()
        return
    if command in {"prepare", "report", "complete"}:
        {"prepare": prepare, "report": report, "complete": complete}[command](GitHub())
        return
    try:
        if command == "guarddog" or os.environ.get("NEEDS_HEX") == "true":
            context = json.loads(Path(os.environ["DEPENDENCY_CONTEXT"]).read_text(encoding="utf-8"))
            result = (
                scan_guarddog(json.loads(os.environ["PACKAGES"]), context)
                if command == "guarddog"
                else scan_hex(context["hexLock"], context["hexBaseline"])
            )
        else:
            result = scan_hex("")
        audit(command, scanner=command, scannerVersion=SCANNER_VERSIONS[command], result=result)
        output("report", json.dumps(result, separators=(",", ":")))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        audit(command, scanner=command, scannerVersion=SCANNER_VERSIONS[command], error=str(error))
        raise


if __name__ == "__main__":
    main()
