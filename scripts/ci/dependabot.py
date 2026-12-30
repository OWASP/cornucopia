import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.ci.dependency_safety import escape_markdown
from scripts.ci.github import GitHub, output

POLICY_COMMENT = "<!-- dependabot-approval:major-version -->"


def files_digest(files: list[dict[str, Any]], expected_count: int) -> str:
    if not files or len(files) != expected_count:
        raise ValueError("Pull request file list is incomplete")
    paths = sorted((file["filename"], file.get("previous_filename") or "") for file in files)
    return hashlib.sha256(json.dumps(paths, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def files_allowed(files: list[dict[str, Any]], allowed_paths: set[str]) -> bool:
    return bool(files) and all(
        file["filename"] in allowed_paths
        and (not file.get("previous_filename") or file["previous_filename"] in allowed_paths)
        for file in files
    )


def eligible(pr: dict[str, Any], repository: str) -> bool:
    return (
        pr["state"] == "open"
        and not pr["draft"]
        and pr["user"]["login"] == "dependabot[bot]"
        and pr["base"]["ref"] == "master"
        and (pr["head"]["repo"] or {}).get("full_name", "").lower() == repository.lower()
    )


def revision(pr: dict[str, Any]) -> tuple[str, str, str | None]:
    return pr["head"]["sha"], pr["base"]["sha"], pr["merge_commit_sha"]


def current_event_pr(github: GitHub) -> dict[str, Any]:
    expected = github.event["pull_request"]
    current = github.pull_request(expected["number"])
    if current["head"]["sha"] != expected["head"]["sha"] or current["base"]["sha"] != expected["base"]["sha"]:
        raise ValueError("Pull request revision changed")
    return current


def start_policy(github: GitHub) -> None:
    pr = current_event_pr(github)
    github.status(
        pr["head"]["sha"],
        f"dependabot-patch-policy/pr-{pr['number']}",
        "pending",
        "Checking Dependabot approval eligibility",
    )


def file_policy(github: GitHub) -> None:
    allowed_paths = os.environ.get("ALLOWED_DEPENDENCY_FILES", "").splitlines()
    if not allowed_paths or any(
        not re.fullmatch(r"[a-zA-Z0-9._/-]+", path) or any(part in {"", ".", ".."} for part in path.split("/"))
        for path in allowed_paths
    ):
        raise ValueError("Invalid dependency-file allowlist")
    before = current_event_pr(github)
    files = github.pages(f"pulls/{before['number']}/files")
    digest = files_digest(files, before["changed_files"])
    after = current_event_pr(github)
    if revision(before) != revision(after) or before["changed_files"] != after["changed_files"]:
        raise ValueError("Pull request changed while checking its files")
    output("files_allowed", files_allowed(files, set(allowed_paths)))
    output("files_sha", digest)


def leading_version_number(version: object) -> int:
    if not isinstance(version, str) or len(version) > 128:
        raise ValueError("Missing or invalid dependency version")
    match = re.fullmatch(r"[vV]?([0-9]+)(?:[._+-][0-9A-Za-z._+-]+)?", version)
    if match is None:
        raise ValueError("Dependency version has no recognizable leftmost number")
    return int(match[1])


def version_changes(metadata: str) -> list[tuple[str, str, str]] | None:
    try:
        dependencies = json.loads(metadata)
        if not isinstance(dependencies, list) or not dependencies:
            raise ValueError("Missing updated dependency metadata")
        changes: list[tuple[str, str, str]] = []
        for dependency in dependencies:
            if not isinstance(dependency, dict):
                raise ValueError("Invalid updated dependency metadata")
            previous, current = dependency.get("prevVersion"), dependency.get("newVersion")
            if not isinstance(previous, str) or not isinstance(current, str):
                raise ValueError("Missing or invalid dependency version")
            if leading_version_number(previous) != leading_version_number(current):
                name = dependency.get("dependencyName")
                name = re.sub(r"[\x00-\x1f\x7f]", " ", name[:200]) if isinstance(name, str) and name else "Dependency"
                changes.append((name, previous, current))
    except ValueError as error:
        logging.warning("Cannot confirm dependency version eligibility: %s", error)
        return None
    if changes:
        logging.info("A dependency's leftmost version number changed; manual approval required")
    return changes


def comment_version_changes(github: GitHub, pr: dict[str, Any], changes: list[tuple[str, str, str]]) -> None:
    lines = [
        POLICY_COMMENT,
        "### Dependabot automatic approval: manual review required",
        f"Revision: {pr['head']['sha']}",
        "",
        "The leftmost version number changed; this update is not eligible for automatic approval:",
    ]
    unique_changes = sorted(set(changes))
    for name, previous, current in unique_changes[:50]:
        lines.append(f"- {escape_markdown(name)}: `{previous}` to `{current}`")
    if len(unique_changes) > 50:
        lines.append("Additional changes are omitted; see the Dependabot metadata in the workflow logs.")
    body = "\n".join(lines)
    comments = github.pages(f"issues/{pr['number']}/comments")
    if any(
        comment.get("user", {}).get("login") == "github-actions[bot]" and comment.get("body") == body
        for comment in comments
    ):
        return
    current_event_pr(github)
    github.repo(f"issues/{pr['number']}/comments", "POST", {"body": body})


def record_policy(github: GitHub) -> None:
    pr = current_event_pr(github)
    digest = os.environ["FILES_SHA"]
    changes = (
        version_changes(os.environ.get("UPDATED_DEPENDENCIES", ""))
        if os.environ["METADATA_RESULT"] == "success"
        else None
    )
    allowed = (
        os.environ["METADATA_RESULT"] == "success"
        and changes == []
        and os.environ["FILES_ALLOWED"] == "true"
        and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    )
    github.status(
        pr["head"]["sha"],
        f"dependabot-patch-policy/pr-{pr['number']}",
        "success",
        f"files-sha256:{digest}" if allowed else "Not eligible for automatic approval",
    )
    if changes:
        comment_version_changes(github, pr, changes)


def discover(github: GitHub) -> None:
    event_run = github.event.get("workflow_run")
    if event_run is not None and (
        not isinstance(event_run, dict)
        or event_run.get("event") not in {"pull_request", "pull_request_target"}
        or not isinstance(event_run.get("head_sha"), str)
        or not isinstance(event_run.get("head_branch"), str)
        or (event_run.get("head_repository") or {}).get("full_name", "").lower() != github.repository.lower()
    ):
        logging.info("Completed workflow is not associated with a same-repository pull request")
        output("pull_requests", [])
        output("has_candidates", False)
        return
    candidates = [
        pr["number"]
        for pr in github.pages("pulls?state=open&base=master")
        if eligible(pr, github.repository)
        and (
            event_run is None
            or (pr["head"]["sha"] == event_run["head_sha"] and pr["head"]["ref"] == event_run["head_branch"])
        )
    ]
    if len(candidates) > 256:
        raise ValueError("Too many pull requests for a single matrix; no approvals attempted")
    output("pull_requests", candidates)
    output("has_candidates", bool(candidates))


def rebase_conflicts(github: GitHub) -> None:
    event_pr = github.event.get("pull_request")
    candidates = [event_pr] if event_pr is not None else github.pages("pulls?state=open&base=master")
    for candidate in candidates:
        if not eligible(candidate, github.repository):
            continue
        number = candidate["number"]
        pr = github.pull_request(number)
        if (
            not eligible(pr, github.repository)
            or pr.get("mergeable") is not False
            or pr.get("mergeable_state") != "dirty"
        ):
            logging.info("PR %s: merge conflicts are not confirmed; no rebase requested", number)
            continue
        head, base, _ = revision(pr)
        comparison = github.repo(f"compare/{base}...{head}")
        behind = comparison.get("behind_by") if isinstance(comparison, dict) else None
        if not isinstance(behind, int) or isinstance(behind, bool) or behind < 0:
            raise ValueError(f"PR {number}: invalid branch comparison")
        if behind == 0:
            logging.info("PR %s: branch is not behind master; no rebase requested", number)
            continue
        current = github.pull_request(number)
        if (
            not eligible(current, github.repository)
            or current.get("mergeable") is not False
            or current.get("mergeable_state") != "dirty"
            or revision(current)[:2] != (head, base)
        ):
            logging.info("PR %s: revision or conflict state changed; no rebase requested", number)
            continue
        github.repo(f"issues/{number}/comments", "POST", {"body": "@dependabot rebase"})
        logging.info("PR %s: requested Dependabot rebase for confirmed merge conflicts", number)


def latest_status(statuses: list[dict[str, Any]], context: str) -> dict[str, Any] | None:
    matching = [status for status in statuses if status["context"] == context]
    return max(matching, key=lambda status: status["id"]) if matching else None


def evidence_run(github: GitHub, status: dict[str, Any]) -> dict[str, Any]:
    prefix = f"{github.server}/{github.repository}/actions/runs/"
    url = status["target_url"]
    if not isinstance(url, str) or not url.startswith(prefix) or not re.fullmatch(r"[0-9]+", url[len(prefix) :]):
        raise ValueError("Commit status points to an unexpected workflow run")
    run = github.repo(f"actions/runs/{url[len(prefix):]}")
    if not isinstance(run, dict):
        raise ValueError("Invalid workflow-run response")
    return run


def matching_build(runs: dict[str, Any], pr: dict[str, Any], repository: str) -> bool:
    if runs["total_count"] > 100:
        raise ValueError("Too many matching build runs to select safely")
    matching = [
        run
        for run in runs["workflow_runs"]
        if run["head_branch"] == pr["head"]["ref"]
        and (run["head_repository"] or {}).get("full_name", "").lower() == repository.lower()
        and any(
            workflow["ref"] == f"refs/pull/{pr['number']}/merge" and workflow["sha"] == pr["merge_commit_sha"]
            for workflow in run.get("referenced_workflows", [])
        )
    ]
    latest = max(matching, key=lambda run: run["id"]) if matching else None
    return latest is not None and latest["status"] == "completed" and latest["conclusion"] == "success"


def matching_dependency_review(runs: dict[str, Any], pr: dict[str, Any], repository: str) -> bool:
    if runs["total_count"] > 100:
        raise ValueError("Too many matching dependency review runs to select safely")
    matching = [
        run
        for run in runs["workflow_runs"]
        if run["head_sha"] == pr["head"]["sha"]
        and run["head_branch"] == pr["head"]["ref"]
        and (run["head_repository"] or {}).get("full_name", "").lower() == repository.lower()
        and run["event"] == "pull_request"
        and run["path"] == ".github/workflows/dependency-review.yml"
    ]
    latest = max(matching, key=lambda run: run["id"]) if matching else None
    return latest is not None and latest["status"] == "completed" and latest["conclusion"] == "success"


def patch_evidence(github: GitHub, pr: dict[str, Any], statuses: list[dict[str, Any]]) -> bool:
    head, number = pr["head"]["sha"], pr["number"]
    policy = latest_status(statuses, f"dependabot-patch-policy/pr-{number}")
    if (
        not policy
        or policy["state"] != "success"
        or policy["creator"]["login"] != "github-actions[bot]"
        or not re.fullmatch(r"files-sha256:[0-9a-f]{64}", policy["description"] or "")
    ):
        logging.info("Approval eligibility is not confirmed; waiting for a later evaluation")
        return False
    run = evidence_run(github, policy)
    if not (
        run["path"] == ".github/workflows/dependabot-auto-merge.yml"
        and run["event"] == "pull_request_target"
        and run["status"] == "completed"
        and run["conclusion"] == "success"
        and run["head_sha"] == head
        and run["head_branch"] == pr["head"]["ref"]
        and (run["head_repository"] or {}).get("full_name", "").lower() == github.repository.lower()
    ):
        logging.info("Approval eligibility workflow has not succeeded for this revision")
        return False
    digest = files_digest(github.pages(f"pulls/{number}/files"), pr["changed_files"])
    if policy["description"] != f"files-sha256:{digest}":
        logging.info("Pull request files changed since eligibility was checked")
        return False
    return True


def build_evidence(github: GitHub, pr: dict[str, Any]) -> bool:
    head = pr["head"]["sha"]
    runs = github.repo(
        f"actions/workflows/run-tests-for-patches.yaml/runs?event=pull_request&head_sha={head}&per_page=100"
    )
    if not matching_build(runs, pr, github.repository):
        logging.info("The latest matching build is not successful; waiting for a later evaluation")
        return False
    dependency_reviews = github.repo(
        f"actions/workflows/dependency-review.yml/runs?event=pull_request&head_sha={head}&per_page=100"
    )
    if not matching_dependency_review(dependency_reviews, pr, github.repository):
        logging.info("The latest matching dependency review is not successful; waiting for a later evaluation")
        return False
    return True


def safety_evidence(github: GitHub, pr: dict[str, Any], statuses: list[dict[str, Any]]) -> bool:
    head, base, number = pr["head"]["sha"], pr["base"]["sha"], pr["number"]
    safety = latest_status(statuses, "Dependency safety")
    if (
        not safety
        or safety["state"] != "success"
        or safety["creator"]["login"] != "github-actions[bot]"
        or safety["description"] != f"base:{base}"
    ):
        logging.info("Dependency safety has findings, has not reported success, or is stale")
        return False
    run = evidence_run(github, safety)
    if not (
        run["path"] == ".github/workflows/dependency-safety.yml"
        and run["event"] == "pull_request_target"
        and run["display_title"] == f"Dependency safety PR {number} {head} {base}"
        and run["status"] == "completed"
        and run["conclusion"] == "success"
    ):
        logging.info("Dependency safety workflow has not succeeded for this revision")
        return False
    return True


def approve(github: GitHub, number: int, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    logging.info("UTC=%s repository=%s pr=%s run=%s", now.isoformat(), github.repository, number, github.run_id)
    pr = github.pull_request(number)
    if not eligible(pr, github.repository):
        logging.info("Pull request is no longer eligible")
        return
    if pr["mergeable"] is not True:
        logging.info("Mergeability is not confirmed; waiting for a later evaluation")
        return
    head, base, merge = revision(pr)
    logging.info(
        "head=%s base=%s merge=%s attempt=%s actor=%s",
        head,
        base,
        merge,
        os.environ.get("GITHUB_RUN_ATTEMPT"),
        os.environ.get("GITHUB_ACTOR"),
    )
    statuses = github.pages(f"commits/{head}/statuses")
    if not patch_evidence(github, pr, statuses):
        return
    if not build_evidence(github, pr):
        return
    if not safety_evidence(github, pr, statuses):
        return
    review = github.review_state(number)
    if review["reviewDecision"] == "CHANGES_REQUESTED":
        logging.info("A reviewer requested changes")
        return
    reviews = [
        item
        for item in github.pages(f"pulls/{number}/reviews")
        if item["user"]["login"] == "github-actions[bot]"
        and item["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
    ]
    latest = max(reviews, key=lambda item: item["submitted_at"]) if reviews else None
    already_approved = (
        review["reviewDecision"] == "APPROVED"
        and latest is not None
        and latest["state"] == "APPROVED"
        and latest["commit_id"] == head
    )
    current = github.pull_request(number)
    if (
        not eligible(current, github.repository)
        or current["mergeable"] is not True
        or revision(current) != (head, base, merge)
    ):
        logging.info("Pull request changed or is not mergeable; waiting for a later evaluation")
        return
    if not already_approved:
        github.repo(f"pulls/{number}/reviews", "POST", {"commit_id": head, "event": "APPROVE"})
        logging.info("Approved the checked revision")
    if review["autoMergeRequest"] is None:
        subprocess.run(
            ["gh", "pr", "merge", "--auto", "--merge", f"{github.server}/{github.repository}/pull/{number}"], check=True
        )
    logging.info("Approval and auto-merge evaluation completed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["start-policy", "file-policy", "record-policy", "discover", "rebase-conflicts", "approve"]
    )
    args = parser.parse_args()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.command == "approve":
        handlers.append(
            logging.FileHandler(Path(os.environ["RUNNER_TEMP"]) / "dependabot-approval.log", encoding="utf-8")
        )
    logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=handlers, force=True)
    try:
        github = GitHub()
        if args.command == "approve":
            approve(github, int(os.environ["PR_NUMBER"]))
        else:
            {
                "start-policy": start_policy,
                "file-policy": file_policy,
                "record-policy": record_policy,
                "discover": discover,
                "rebase-conflicts": rebase_conflicts,
            }[args.command](github)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        logging.exception("Dependabot policy evaluation failed; no further approval attempted")
        raise
    finally:
        for handler in handlers:
            logging.getLogger().removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    main()
