import json
import re
import tomllib
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import yaml
from packaging.requirements import InvalidRequirement, Requirement


def registry_url(value: str, ecosystem: str) -> bool:
    parsed = urlsplit(value)
    hosts = {"registry.npmjs.org"} if ecosystem == "npm" else {"pypi.org", "files.pythonhosted.org"}
    return (
        parsed.scheme == "https"
        and parsed.hostname in hosts
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
    )


def leaves(value: object, prefix: tuple[str, ...] = (), seen: set[int] | None = None) -> dict[tuple[str, ...], object]:
    seen = set() if seen is None else seen
    if len(prefix) > 50 or len(seen) > 100000:
        raise ValueError("Dependency document is too deeply nested or too large")
    if isinstance(value, (dict, list)):
        if id(value) in seen:
            raise ValueError("YAML aliases are not supported for automated source review")
        seen.add(id(value))
        entries = value.items() if isinstance(value, dict) else enumerate(value)
        result: dict[tuple[str, ...], object] = {}
        for key, item in entries:
            result.update(leaves(item, (*prefix, str(key)), seen))
        return result
    return {prefix: value}


def parse_document(filename: str, content: str) -> Any:
    name = PurePosixPath(filename).name
    if name.endswith(".json") or name == "Pipfile.lock":
        return json.loads(content)
    if name == "pnpm-lock.yaml":
        # ASVS V1.5: PR-controlled YAML is data; never construct Python objects from tags.
        return yaml.safe_load(content)
    if name == "Pipfile" or name.endswith(".toml") or name in {"poetry.lock", "uv.lock"}:
        return tomllib.loads(content)
    raise ValueError("Unsupported dependency document; source review is required")


def requirement_risks(content: str) -> bool:
    for line in content.replace("\\\n", " ").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("--index-url "):
            if not registry_url(line.split(maxsplit=1)[1], "pip"):
                return True
            continue
        if line == "--require-hashes":
            continue
        line = re.sub(r"\s+--hash=sha256:[a-fA-F0-9]{64}", "", line)
        line = re.split(r"\s+#", line, maxsplit=1)[0]
        try:
            if Requirement(line).url:
                return True
        except InvalidRequirement:
            return True
    return False


def source_risk(location: tuple[str, ...], value: object, ecosystem: str) -> bool:
    key = location[-1] if location else ""
    risky = any(
        part in {"git", "github", "path", "file", "directory", "repo", "editable", "workspace", "patchedDependencies"}
        for part in location
    )
    risky |= key in {"verify_ssl", "verify-ssl"} and value is not True
    risky |= key in {"index", "index-url"} and value != "pypi"
    if isinstance(value, str):
        if key in {"url", "resolved", "tarball", "registry"} or re.match(r"(?:https?|git|git\+[^:]+):", value):
            risky |= not registry_url(value, ecosystem) or key == "specifier" or "dependencies" in location
        risky |= bool(re.match(r"(?:file|link|workspace|patch|npm|github|gitlab|bitbucket|ssh):|git@", value))
        risky |= bool(re.fullmatch(r"[\w.-]+/[\w.-]+(?:#[^\s]*)?", value))
        risky |= ecosystem == "pip" and " @ " in value
    return risky


def inspect_source(source: dict[str, str | None]) -> list[str]:
    filename = source["filename"]
    if not isinstance(filename, str) or not isinstance(source["after"], str):
        raise ValueError("Invalid source-review input")
    before, after = source["before"], source["after"]
    name = PurePosixPath(filename).name
    if re.search(r"(?:^|[-_])requirements[^/]*\.(txt|in)$", name):
        return (
            [f"{filename}: direct URLs, include files or unsupported pip options require manual review."]
            if requirement_risks(after)
            else []
        )
    try:
        old = parse_document(filename, before) if before is not None else {}
        new = parse_document(filename, after)
        old_leaves, new_leaves = leaves(old), leaves(new)
        changed = {location for location, value in new_leaves.items() if old_leaves.get(location) != value}
        reasons = []
        if name == "package.json":
            dependency_keys = {"dependencies", "devDependencies", "optionalDependencies", "peerDependencies"}
            old_metadata = {key: value for key, value in old.items() if key not in dependency_keys}
            new_metadata = {key: value for key, value in new.items() if key not in dependency_keys}
            if old_metadata != new_metadata:
                reasons.append(
                    f"{filename}: non-dependency metadata or executable scripts changed; manual review required."
                )
        ecosystem = (
            "npm" if name in {"package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml"} else "pip"
        )
        for location, value in new_leaves.items():
            if not source_risk(location, value, ecosystem):
                continue
            owner = next(
                (
                    location[: index + 2]
                    for index, part in enumerate(location[:-1])
                    if part
                    in {
                        "packages",
                        "dev-packages",
                        "default",
                        "develop",
                        "dependencies",
                        "devDependencies",
                        "optionalDependencies",
                        "peerDependencies",
                        "patchedDependencies",
                    }
                ),
                (),
            )
            if not any(candidate[: len(owner)] == owner for candidate in changed):
                continue
            reasons.append(
                f"{filename}: {'.'.join(location)} uses a non-registry/alias/patch source "
                "or insecure registry setting for changed input; review separately."
            )
        return reasons
    except (ValueError, TypeError, AttributeError, RecursionError, yaml.YAMLError) as error:
        return [
            f"{filename}: cannot safely inspect dependency sources ({type(error).__name__}); manual review required."
        ]
