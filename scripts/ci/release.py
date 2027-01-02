import argparse
import json
import os
import re
import subprocess
from typing import Any
from urllib.parse import quote

from scripts.ci.github import GitHub, output

_NUMERIC_IDENTIFIER = r"(?:0|[1-9][0-9]*)"
_PRERELEASE_IDENTIFIER = rf"(?:{_NUMERIC_IDENTIFIER}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_SEMVER_TAG = re.compile(
    rf"v{_NUMERIC_IDENTIFIER}\.{_NUMERIC_IDENTIFIER}\.{_NUMERIC_IDENTIFIER}"
    rf"(?:-{_PRERELEASE_IDENTIFIER}(?:\.{_PRERELEASE_IDENTIFIER})*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
_PRERELEASE_TAG = re.compile(r"pre-release(?:-[1-9][0-9]*)?")


def validate_tag() -> str:
    if os.environ["EVENT_NAME"] != "push":
        raise ValueError("Releases require a tag push")
    tag = os.environ["PUSH_TAG"]
    if not _SEMVER_TAG.fullmatch(tag):
        raise ValueError("Release tag must be v-prefixed SemVer 2.0, for example v1.2.3 or v1.2.3-rc.1")
    if os.environ["EVENT_REF"] != f"refs/tags/{tag}":
        raise ValueError("Releases require a matching tag push")
    try:
        subprocess.run(["git", "check-ref-format", f"refs/tags/{tag}"], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        raise ValueError("Release tag must also be a valid Git tag") from None
    output("tag_name", tag)
    return tag


def tag_commit(github: GitHub, tag: str) -> str | None:
    refs = github.repo(f"git/matching-refs/tags/{quote(tag, safe='')}")
    if not isinstance(refs, list):
        raise ValueError("Invalid Git tag response")
    matches = [ref for ref in refs if ref["ref"] == f"refs/tags/{tag}"]
    if len(matches) > 1:
        raise ValueError("Ambiguous Git tag")
    if not matches:
        return None
    obj = matches[0]["object"]
    for _ in range(10):
        sha = obj["sha"]
        if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("Invalid Git object SHA")
        if obj["type"] == "commit":
            return sha
        if obj["type"] != "tag":
            raise ValueError("Release tag must resolve to a commit")
        obj = github.repo(f"git/tags/{sha}")["object"]
    raise ValueError("Annotated tag nesting exceeds the safety limit")


def draft_id(release: dict[str, Any], tag: str) -> int:
    identifier = release["id"]
    if (
        release["tag_name"] != tag
        or type(identifier) is not int
        or identifier < 1
        or release["draft"] is not True
        or release.get("immutable", False)
    ):
        raise ValueError("Expected the matching unpublished, mutable draft release")
    return identifier


def require_master_ancestor(github: GitHub, sha: str) -> None:
    master = github.repo("git/ref/heads/master")["object"]
    master_sha = master["sha"]
    if master["type"] != "commit" or not isinstance(master_sha, str) or not re.fullmatch(r"[a-f0-9]{40}", master_sha):
        raise ValueError("Invalid master branch commit")
    # ASVS V2.3: compare fixed commits against the explicit branch, not an ambiguous tag named master.
    comparison = github.repo(f"compare/{sha}...{master_sha}")
    if comparison["status"] not in {"ahead", "identical"} or comparison["merge_base_commit"]["sha"] != sha:
        raise ValueError("Release tag commit must be an ancestor of master")


def verify(github: GitHub, tag: str, sha: str, release_id: int) -> None:
    if tag_commit(github, tag) != sha:
        raise ValueError("Release tag no longer identifies the prepared commit")
    require_master_ancestor(github, sha)
    release = github.repo(f"releases/{release_id}")
    if draft_id(release, tag) != release_id:
        raise ValueError("Release identity changed")
    matches = [item for item in github.pages("releases") if item["tag_name"] == tag]
    if len(matches) != 1 or draft_id(matches[0], tag) != release_id:
        raise ValueError("Release tag does not identify a unique matching draft")


def prepare(github: GitHub) -> None:
    tag = validate_tag()
    matches = [item for item in github.pages("releases") if item["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError("Multiple releases use the requested tag")
    release = matches[0] if matches else None
    if release is not None:
        draft_id(release, tag)
    sha = tag_commit(github, tag)
    if sha is None:
        raise ValueError("Pushed release tag no longer exists")
    require_master_ancestor(github, sha)
    if release is None:
        release = github.repo(
            "releases", "POST", {"tag_name": tag, "target_commitish": sha, "name": tag, "draft": True}
        )
    identifier = draft_id(release, tag)
    verify(github, tag, sha, identifier)
    output("commit_sha", sha)
    output("release_id", str(identifier))


def prepare_prerelease(github: GitHub) -> None:
    if os.environ["EVENT_NAME"] != "push" or os.environ["EVENT_REF"] != "refs/heads/master":
        raise ValueError("Pre-releases require a push to master")
    run_id, sha = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"]
    if not re.fullmatch(r"[1-9][0-9]*", run_id) or not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("Invalid pre-release run ID or commit SHA")
    tag = f"pre-release-{run_id}"
    matches = [item for item in github.pages("releases") if item["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError("Multiple releases use the requested tag")
    release = matches[0] if matches else None
    if release is not None:
        draft_id(release, tag)
        if release.get("prerelease") is not True:
            raise ValueError("Expected a pre-release draft")
        if release["target_commitish"] not in {"master", sha}:
            raise ValueError("Pre-release draft targets a different commit")
    existing_sha = tag_commit(github, tag)
    if existing_sha is not None and existing_sha != sha:
        raise ValueError("Pre-release tag targets a different commit")
    require_master_ancestor(github, sha)
    if existing_sha is None:
        # ASVS V15.4: atomic creation prevents moving or overwriting a concurrent tag.
        github.repo("git/refs", "POST", {"ref": f"refs/tags/{tag}", "sha": sha})
    if release is None:
        release = github.repo(
            "releases",
            "POST",
            {"tag_name": tag, "target_commitish": sha, "name": tag, "draft": True, "prerelease": True},
        )
    identifier = draft_id(release, tag)
    verify(github, tag, sha, identifier)
    output("tag_name", tag)
    output("commit_sha", sha)
    output("release_id", str(identifier))


def publish(github: GitHub, tag: str, sha: str, release_id: int, expected_assets: list[str]) -> None:
    if not expected_assets:
        raise ValueError("Expected release assets must not be empty")
    verify(github, tag, sha, release_id)
    assets = github.pages(f"releases/{release_id}/assets")
    uploaded = {asset["name"] for asset in assets if asset["state"] == "uploaded" and asset["size"] > 0}
    if set(expected_assets) - uploaded:
        raise ValueError("Required release assets are missing, empty or not fully uploaded")
    github.repo(f"releases/{release_id}", "PATCH", {"draft": False})


def cleanup_prereleases(github: GitHub) -> int:
    releases = [
        item
        for item in github.pages("releases")
        if item.get("prerelease") is True
        and isinstance(item.get("tag_name"), str)
        and _PRERELEASE_TAG.fullmatch(item["tag_name"])
    ]
    if not releases:
        return 0
    published = sorted(
        (item for item in releases if item.get("draft") is False),
        key=lambda item: (item.get("published_at") or "", item.get("created_at") or "", item["id"]),
        reverse=True,
    )
    drafts = sorted(
        (item for item in releases if item.get("draft") is True),
        key=lambda item: (item.get("created_at") or "", item["id"]),
        reverse=True,
    )
    keep = published[0] if published else drafts[0]
    keep_created = keep.get("created_at") or ""
    kept_ids = {keep["id"]}
    for draft in drafts:
        if (draft.get("created_at") or "") > keep_created:
            kept_ids.add(draft["id"])
    kept_tags = {item["tag_name"] for item in releases if item["id"] in kept_ids}
    deleted = 0
    for item in releases:
        if item["id"] in kept_ids or item.get("immutable", False):
            continue
        identifier = item["id"]
        tag = item["tag_name"]
        if type(identifier) is not int or identifier < 1:
            raise ValueError("Invalid pre-release ID")
        github.repo(f"releases/{identifier}", "DELETE")
        if tag not in kept_tags and tag_commit(github, tag) is not None:
            github.repo(f"git/refs/tags/{quote(tag, safe='')}", "DELETE")
        deleted += 1
    return deleted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=["validate-tag", "prepare", "prepare-prerelease", "verify", "publish", "cleanup-prereleases"],
    )
    command = parser.parse_args().command
    if command == "validate-tag":
        validate_tag()
    elif command == "prepare":
        prepare(GitHub())
    elif command == "prepare-prerelease":
        prepare_prerelease(GitHub())
    elif command == "cleanup-prereleases":
        deleted = cleanup_prereleases(GitHub())
        print(f"Deleted {deleted} old pre-release(s).")
    else:
        tag, sha, identifier = os.environ["TAG_NAME"], os.environ["COMMIT_SHA"], int(os.environ["RELEASE_ID"])
        if os.environ.get("UPLOADED_RELEASE_ID", str(identifier)) != str(identifier):
            raise ValueError("Assets were uploaded to a different release")
        if command == "verify":
            verify(GitHub(), tag, sha, identifier)
        else:
            assets = json.loads(os.environ["UPLOADED_ASSETS"])
            if not isinstance(assets, list) or not assets:
                raise ValueError("Missing uploaded release asset inventory")
            names = [asset["name"] for asset in assets] + ["bom-card.json", "bom-website.json", "bom-engine.json"]
            publish(GitHub(), tag, sha, identifier, names)


if __name__ == "__main__":
    main()
