import argparse
import base64
import concurrent.futures
import hashlib
import html
import importlib.metadata
import importlib.util
import json
import logging
import math
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, TypeGuard
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, build_opener

from scripts.ci.github import GitHub, NoRedirect, output

STATUS = "Dependency safety"
MARKER = "<!-- dependency-safety:first:"
FOLLOW_UP = "<!-- dependency-safety:follow-up -->"
HEX_LOCKFILES = ("copi.owasp.org/mix.lock", "scripts/ci/vet-scanner/mix.lock")
DEFAULT_GUARDDOG_RATE_LIMIT = (
    r"(?:Network error: 429 Client Error: Too Many Requests for url: (?P<url>https://\S+)\r?\n"
    r"Failed to download new cache data from (?P=url)\r?\n?)+"
)


@dataclass(frozen=True)
class SafetySettings:
    hex_scanner_version: str
    vet_scanner_version: str
    vet_blocking_score: float
    guarddog_blocking_score: float
    guarddog_rate_limit: str
    manifest_locks: dict[str, str | None]
    requirement_files: tuple[str, ...]

    @property
    def lockfiles(self) -> tuple[str, ...]:
        return tuple(lock for lock in self.manifest_locks.values() if lock is not None)

    @property
    def scan_inputs(self) -> tuple[str, ...]:
        return (*self.lockfiles, *self.requirement_files, *self.manifest_locks)

    def digest(self, command: str | None = None) -> str:
        data = self.__dict__.copy()
        if command == "common":
            data = {key: value for key, value in data.items() if key in {"manifest_locks", "requirement_files"}}
        elif command == "guarddog":
            data = {
                key: value for key, value in data.items() if not key.startswith("vet_") and key != "hex_scanner_version"
            }
        elif command == "vet":
            data = {
                key: value
                for key, value in data.items()
                if key.startswith("vet_") or key in {"manifest_locks", "requirement_files"}
            }
        elif command == "hex":
            data = {
                key: value
                for key, value in data.items()
                if key in {"hex_scanner_version", "manifest_locks", "requirement_files"}
            }
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_config_path(path: object) -> TypeGuard[str]:
    return (
        isinstance(path, str)
        and len(path) <= 500
        and bool(re.fullmatch(r"[a-zA-Z0-9._/-]+", path))
        and all(part not in {"", ".", "..", ".git"} for part in path.split("/"))
    )


def parse_config_json(value: str) -> Any:
    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate dependency safety configuration key")
            result[key] = item
        return result

    return json.loads(value, object_pairs_hook=unique_keys)


def is_config_object(value: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def is_config_list(value: object) -> TypeGuard[list[Any]]:
    return isinstance(value, list)


def validate_hex_version(version: object) -> str:
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
        raise ValueError("Invalid Hex scanner version")
    return version


def validate_report_path(value: str) -> str:
    if not valid_config_path(value):
        raise argparse.ArgumentTypeError("Invalid GuardDog report path")
    return value


def validate_job_result(value: str) -> str:
    if value not in {"success", "failure", "cancelled", "skipped"}:
        raise argparse.ArgumentTypeError("Invalid dependency safety job result")
    return value


def parse_requirement_files(raw_requirements: object) -> tuple[str, ...]:
    if not is_config_list(raw_requirements):
        raise ValueError("Invalid configured requirements paths")
    requirements: list[str] = []
    for path in raw_requirements:
        if not valid_config_path(path):
            raise ValueError("Invalid configured requirements path")
        if PurePosixPath(path).suffix not in {".in", ".txt"}:
            raise ValueError("Unsupported configured requirements file type")
        requirements.append(path)
    return tuple(requirements)


def parse_manifest_locks(raw_manifests: object) -> dict[str, str | None]:
    if not is_config_object(raw_manifests):
        raise ValueError("Invalid manifest-to-lockfile mapping")
    manifests: dict[str, str | None] = {}
    for manifest, lock in raw_manifests.items():
        if not valid_config_path(manifest) or (lock is not None and not valid_config_path(lock)):
            raise ValueError("Invalid manifest-to-lockfile path")
        name = PurePosixPath(manifest).name
        if name not in {"Pipfile", "package.json"} or (name == "package.json" and lock is None):
            raise ValueError("Unsupported manifest-to-lockfile mapping")
        if lock is not None and (
            PurePosixPath(lock).parent != PurePosixPath(manifest).parent
            or PurePosixPath(lock).name
            not in ({"Pipfile.lock"} if name == "Pipfile" else {"package-lock.json", "pnpm-lock.yaml"})
        ):
            raise ValueError("Manifest companion must be a matching lockfile in the same directory")
        manifests[manifest] = lock
    return manifests


def parse_scanner_settings(data: Mapping[str, Any]) -> tuple[str, str, float, float, str]:
    hex_version = validate_hex_version(data["hex_scanner_version"])
    vet_version = validate_hex_version(data["vet_scanner_version"])
    pattern = data["guarddog_rate_limit"]
    allowed_pattern_chars = set(string.ascii_letters + string.digits + r" ()[]{}?*+.^$\|:,/_<>=!%@-")
    if (
        not isinstance(pattern, str)
        or not pattern
        or len(pattern) > 2048
        or any(char not in allowed_pattern_chars for char in pattern)
    ):
        raise ValueError("Invalid GuardDog rate-limit pattern")
    try:
        re.compile(pattern)
        guarddog_score_text = str(data["guarddog_blocking_score"])
        vet_score_text = str(data["vet_blocking_score"])
        if not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,4})?", guarddog_score_text) or not re.fullmatch(
            r"[0-9]{1,3}(?:\.[0-9]{1,4})?", vet_score_text
        ):
            raise ValueError("Invalid GuardDog blocking score")
        guarddog_score = float(guarddog_score_text)
        vet_score = float(vet_score_text)
    except (KeyError, TypeError, ValueError, re.error) as error:
        raise ValueError("Invalid dependency safety threshold or rate-limit pattern") from error
    if (
        not math.isfinite(guarddog_score)
        or not 0 <= guarddog_score <= 10
        or isinstance(data["guarddog_blocking_score"], bool)
    ):
        raise ValueError("GuardDog blocking score must be between 0 and 10")
    if not math.isfinite(vet_score) or not 0 <= vet_score <= 100 or isinstance(data["vet_blocking_score"], bool):
        raise ValueError("Vet blocking score must be between 0 and 100")
    return hex_version, vet_version, vet_score, guarddog_score, pattern


def load_settings(values: Mapping[str, str | None]) -> SafetySettings:
    required = {
        "hex_scanner_version",
        "vet_scanner_version",
        "vet_blocking_score",
        "guarddog_blocking_score",
        "guarddog_rate_limit",
        "manifest_locks",
        "requirement_files",
    }
    if set(values) != required:
        raise ValueError("Missing or unknown dependency safety configuration inputs")
    data: dict[str, Any] = {}
    for key, value in values.items():
        if key == "guarddog_rate_limit" and value is None:
            value = DEFAULT_GUARDDOG_RATE_LIMIT
        if value is None:
            raise ValueError(f"Missing dependency safety configuration input: {key}")
        if len(value) > 50000:
            raise ValueError("Dependency safety configuration input is too large")
        data[key] = parse_config_json(value) if key in {"manifest_locks", "requirement_files"} else value
    hex_version, vet_version, vet_score, guarddog_score, pattern = parse_scanner_settings(data)
    requirements = parse_requirement_files(data.get("requirement_files"))
    manifests = parse_manifest_locks(data.get("manifest_locks"))
    settings = SafetySettings(hex_version, vet_version, vet_score, guarddog_score, pattern, manifests, requirements)
    if len(settings.scan_inputs) != len(set(settings.scan_inputs)):
        raise ValueError("Duplicate dependency safety input paths")
    return settings


SETTINGS: SafetySettings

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
dependencies = Enum.flat_map(entries, fn
  {name, {:{}, _, [:hex, package, version, _, _, _, "hexpm", _]}}
      when is_atom(package) and is_binary(version) ->
    [%{"name" => to_string(name), "package" => to_string(package), "version" => version}]
  {name, {:{}, _, [:hex, package, version, _, _, _, "hexpm"]}}
      when is_atom(package) and is_binary(version) ->
    [%{"name" => to_string(name), "package" => to_string(package), "version" => version}]
  _ -> []
end)
File.write!(Path.join(directory, "dependencies.json"), JSON.encode!(dependencies))
File.write!(Path.join(directory, "mix.lock"), lock)
"""


def audit(name: str, **details: Any) -> None:
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **details}
    Path(f"dependency-audit-{name}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def scanner_version(command: str) -> str:
    if command == "hex":
        return SETTINGS.hex_scanner_version
    if command == "vet":
        return SETTINGS.vet_scanner_version
    try:
        return importlib.metadata.version("guarddog")
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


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
    if (
        filename in SETTINGS.requirement_files
        or name
        in {
            "Pipfile",
            "Pipfile.lock",
            "pyproject.toml",
            "poetry.lock",
            "uv.lock",
            ".pypirc",
            "pip.conf",
            "install_cornucopia_deps.txt",
        }
        or re.search(r"(?:^|[-_])requirements[^/]*\.(txt|in)$", name)
    ):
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


def added_action_manifests(diff: list[dict[str, Any]]) -> set[str]:
    return {entry["manifest"] for entry in diff if entry["change_type"] == "added" and entry["ecosystem"] == "actions"}


def hex_manifest_findings(files: list[dict[str, Any]]) -> list[str]:
    manual_review = []
    for file in files:
        for name in filter(None, [file["filename"], file.get("previous_filename")]):
            if dependency_kind(name) == "hex" and name not in HEX_LOCKFILES:
                manual_review.append(
                    f"{name}: executable Mix manifest or unsupported Mix project requires manual source review."
                )
    return manual_review


def dependency_policy(files: list[dict[str, Any]], diff: list[dict[str, Any]]) -> dict[str, Any]:
    packages, usable = [], added_action_manifests(diff)
    manual_review: list[str] = []
    warnings: list[str] = []
    for entry in diff:
        if entry["change_type"] != "added" or entry["ecosystem"] == "actions":
            continue
        if entry["ecosystem"] == "hex" and entry["manifest"] in HEX_LOCKFILES:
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
    manual_review.extend(hex_manifest_findings(files))
    warnings.extend(coverage_findings(files, diff, usable))
    selected = packages_from_diff(
        [
            {**item, "ecosystem": "pip" if item["ecosystem"] == "pypi" else "npm", "change_type": "added"}
            for item in packages
        ]
    )
    return {"packages": selected, "manualReview": sorted(set(manual_review)), "warnings": sorted(set(warnings))}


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
            if name in HEX_LOCKFILES and file["status"] != "removed":
                continue
            if kind == "hex":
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


def requirement_packages(content: str) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    from packaging.requirements import InvalidRequirement, Requirement
    from scripts.ci.dependency_sources import registry_url

    candidates: list[tuple[str, str, str]] = []
    skipped: dict[str, str] = {}
    for line in content.replace("\\\n", " ").splitlines():
        line = re.split(r"\s+#", line.strip(), maxsplit=1)[0]
        if not line or line.startswith("#") or line == "--require-hashes":
            continue
        if line.startswith("--index-url "):
            if not registry_url(line.split(maxsplit=1)[1], "pip"):
                skipped[line] = line
            continue
        cleaned = re.sub(r"\s+--hash=sha256:[a-fA-F0-9]{64}", "", line)
        try:
            requirement = Requirement(cleaned)
        except InvalidRequirement:
            skipped[line] = line
            continue
        versions = list(requirement.specifier)
        if requirement.url or len(versions) != 1 or versions[0].operator != "==" or "*" in versions[0].version:
            skipped[line] = line
            continue
        candidates.append(("pip", requirement.name, versions[0].version))
    return candidates, skipped


def pipfile_packages(filename: str, data: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    from scripts.ci.dependency_sources import registry_url

    meta = data.get("_meta")
    sources = meta.get("sources") if isinstance(meta, dict) else None
    if (
        not isinstance(sources, list)
        or len(sources) != 1
        or not isinstance(sources[0], dict)
        or sources[0].get("name") != "pypi"
        or sources[0].get("verify_ssl") is not True
        or not isinstance(sources[0].get("url"), str)
        or not registry_url(sources[0]["url"], "pip")
    ):
        raise ValueError(f"{filename}: unsupported Python registry configuration")
    candidates: list[tuple[str, str, str]] = []
    skipped: dict[str, str] = {}
    for group in ("default", "develop"):
        entries = data.get(group)
        if not isinstance(entries, dict):
            raise ValueError(f"{filename}: invalid {group} dependencies")
        for name, info in entries.items():
            if not isinstance(name, str) or not isinstance(info, dict):
                raise ValueError(f"{filename}: invalid dependency entry")
            version = info.get("version")
            if (
                not isinstance(version, str)
                or not version.startswith("==")
                or info.get("index", "pypi") != "pypi"
                or any(key in info for key in ("git", "path", "file", "url", "editable"))
            ):
                skipped[name] = json.dumps(info, sort_keys=True)
                continue
            candidates.append(("pip", name, version[2:]))
    return candidates, skipped


def npm_lock_packages(filename: str, data: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    from scripts.ci.dependency_sources import registry_url

    entries = data.get("packages")
    if data.get("lockfileVersion") not in (2, 3) or not isinstance(entries, dict):
        raise ValueError(f"{filename}: unsupported npm lockfile")
    candidates: list[tuple[str, str, str]] = []
    skipped: dict[str, str] = {}
    for path, info in entries.items():
        if not isinstance(path, str) or not isinstance(info, dict):
            raise ValueError(f"{filename}: invalid package entry")
        if not path:
            continue
        resolved, version = info.get("resolved"), info.get("version")
        name = info.get("name", path.rsplit("node_modules/", 1)[-1])
        if not isinstance(name, str):
            raise ValueError(f"{filename}: invalid package name")
        if (
            "node_modules/" not in path
            or not isinstance(resolved, str)
            or not registry_url(resolved, "npm")
            or not isinstance(version, str)
            or info.get("link")
            or unquote(urlsplit(resolved).path) != f"/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
        ):
            skipped[path] = json.dumps(info, sort_keys=True)
            continue
        candidates.append(("npm", name, version))
    return candidates, skipped


def pnpm_lock_packages(filename: str, data: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    entries = data.get("packages")
    if str(data.get("lockfileVersion")) != "9.0" or not isinstance(entries, dict):
        raise ValueError(f"{filename}: unsupported pnpm lockfile")
    candidates: list[tuple[str, str, str]] = []
    skipped: dict[str, str] = {}
    for identifier, info in entries.items():
        if not isinstance(identifier, str) or not isinstance(info, dict):
            raise ValueError(f"{filename}: invalid package entry")
        name, separator, version = identifier.rpartition("@")
        resolution = info.get("resolution", {})
        if not separator or not isinstance(resolution, dict):
            raise ValueError(f"{filename}: invalid package resolution")
        if set(resolution) != {"integrity"} or not isinstance(resolution["integrity"], str):
            skipped[identifier] = json.dumps(info, sort_keys=True)
            continue
        candidates.append(("npm", name, version))
    return candidates, skipped


def locked_packages(filename: str, content: str) -> tuple[list[dict[str, str]], dict[str, str]]:
    from scripts.ci.dependency_sources import leaves

    if filename not in (*SETTINGS.lockfiles, *SETTINGS.requirement_files):
        raise ValueError("Unsupported lockfile")
    if filename in SETTINGS.requirement_files:
        candidates, skipped = requirement_packages(content)
    else:
        if filename.endswith("pnpm-lock.yaml"):
            import yaml

            data = yaml.safe_load(content)
            leaves(data)
        else:
            data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError(f"{filename}: invalid lockfile")
        parser = (
            pipfile_packages
            if PurePosixPath(filename).name == "Pipfile.lock"
            else npm_lock_packages if filename.endswith("package-lock.json") else pnpm_lock_packages
        )
        candidates, skipped = parser(filename, data)
    diff = [
        {"ecosystem": ecosystem, "name": name, "version": version, "change_type": "added"}
        for ecosystem, name, version in candidates
    ]
    # Validate each entry without imposing the changed-dependency API's 200-package limit.
    packages = [packages_from_diff([entry])[0] for entry in diff]
    return list({(item["ecosystem"], item["name"], item["version"]): item for item in packages}.values()), skipped


def pip_manifest_lock(filename: str, content: str | None) -> dict[str, Any]:
    if content is None:
        return {}
    lock = json.loads(content)
    if not isinstance(lock, dict):
        raise ValueError(f"{filename}: invalid companion lockfile")
    pipfile_packages(filename, lock)
    return lock


def pip_manifest_packages(
    filename: str, content: str, lock_content: str | None
) -> tuple[list[dict[str, str]], dict[str, str], list[str]]:
    from packaging.specifiers import InvalidSpecifier, SpecifierSet
    from scripts.ci.dependency_sources import registry_url

    data = tomllib.loads(content)
    sources = data.get("source")
    if (
        not isinstance(sources, list)
        or len(sources) != 1
        or not isinstance(sources[0], dict)
        or sources[0].get("name") != "pypi"
        or sources[0].get("verify_ssl") is not True
        or not isinstance(sources[0].get("url"), str)
        or not registry_url(sources[0]["url"], "pip")
    ):
        raise ValueError(f"{filename}: unsupported Python registry configuration")
    lock = pip_manifest_lock(filename, lock_content)
    selected: list[dict[str, str]] = []
    skipped: dict[str, str] = {}
    problems = []
    for group, lock_group in (("packages", "default"), ("dev-packages", "develop")):
        entries, locked = data.get(group, {}), lock.get(lock_group, {})
        if not isinstance(entries, dict) or not isinstance(locked, dict):
            raise ValueError(f"{filename}: invalid dependency group")
        for name, declaration in entries.items():
            spec = declaration.get("version", "*") if isinstance(declaration, dict) else declaration
            if (
                not isinstance(spec, str)
                or isinstance(declaration, dict)
                and (
                    declaration.get("index", "pypi") != "pypi"
                    or any(key in declaration for key in ("git", "path", "file", "url", "editable"))
                )
            ):
                skipped[name] = json.dumps(declaration, sort_keys=True)
                continue
            try:
                selector = SpecifierSet("" if spec == "*" else spec)
            except InvalidSpecifier:
                skipped[name] = json.dumps(declaration, sort_keys=True)
                continue
            normalized = re.sub(r"[-_.]+", "-", name).lower()
            matches = [
                (key, value)
                for key, value in locked.items()
                if isinstance(key, str) and re.sub(r"[-_.]+", "-", key).lower() == normalized
            ]
            if len(matches) != 1 or not isinstance(matches[0][1], dict):
                problems.append(f"{filename}: {name} has no unambiguous companion lock entry.")
                continue
            key, info = matches[0]
            version = info.get("version")
            if (
                not isinstance(version, str)
                or not version.startswith("==")
                or not selector.contains(version[2:], prereleases=True)
                or info.get("index", "pypi") != "pypi"
                or any(field in info for field in ("git", "path", "file", "url", "editable"))
            ):
                problems.append(f"{filename}: {name} does not have a matching default-registry locked version.")
                continue
            selected.extend(
                packages_from_diff([{"ecosystem": "pip", "name": key, "version": version[2:], "change_type": "added"}])
            )
    return selected, skipped, problems


def npm_lock_root(filename: str, lock: dict[str, Any], pnpm: bool) -> dict[str, Any]:
    roots = lock.get("importers") if pnpm else lock.get("packages")
    if not isinstance(roots, dict):
        raise ValueError(f"{filename}: invalid companion lockfile")
    groups = roots.get(".") if pnpm else roots.get("")
    if not isinstance(groups, dict):
        raise ValueError(f"{filename}: missing companion lockfile root")
    return groups


def npm_manifest_packages(
    filename: str, content: str, lock_name: str, lock_content: str
) -> tuple[list[dict[str, str]], dict[str, str], list[str]]:
    from scripts.ci.dependency_sources import parse_document, source_risk

    data, lock = json.loads(content), parse_document(lock_name, lock_content)
    if not isinstance(data, dict) or not isinstance(lock, dict):
        raise ValueError(f"{filename}: invalid manifest or lockfile")
    locked, _ = locked_packages(lock_name, lock_content)
    available = {(item["name"], item["version"]): item for item in locked}
    pnpm = lock_name.endswith("pnpm-lock.yaml")
    groups = npm_lock_root(filename, lock, pnpm)
    selected: list[dict[str, str]] = []
    skipped: dict[str, str] = {}
    problems = []
    for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        entries, locked_entries = data.get(group, {}), groups.get(group, {})
        if not isinstance(entries, dict) or not isinstance(locked_entries, dict):
            raise ValueError(f"{filename}: invalid dependency group")
        for name, selector in entries.items():
            if not isinstance(name, str) or not isinstance(selector, str):
                raise ValueError(f"{filename}: invalid dependency declaration")
            if source_risk((group, name), selector, "npm"):
                skipped[name] = selector
                continue
            entry = locked_entries.get(name)
            specifier = entry.get("specifier") if pnpm and isinstance(entry, dict) else entry
            if specifier != selector:
                problems.append(f"{filename}: {name} does not match its companion lock declaration.")
                continue
            package = entry if pnpm else lock["packages"].get(f"node_modules/{name}")
            version = package.get("version") if isinstance(package, dict) else None
            version = version.split("(", 1)[0] if isinstance(version, str) else None
            item = available.get((name, version)) if version is not None else None
            if item is None:
                problems.append(f"{filename}: {name} has no default-registry locked version.")
                continue
            selected.append(item)
    return selected, skipped, problems


def manifest_packages(
    filename: str, content: str, lock_content: str | None
) -> tuple[list[dict[str, str]], dict[str, str], list[str]]:
    lock_name = SETTINGS.manifest_locks[filename]
    if filename.endswith("Pipfile"):
        return pip_manifest_packages(filename, content, lock_content)
    if lock_name is None or lock_content is None:
        raise ValueError(f"{filename}: companion lockfile is missing")
    return npm_manifest_packages(filename, content, lock_name, lock_content)


def discover_lockfiles() -> list[str]:
    result = run_bounded(["git", "ls-files", "-z"], str(Path.cwd()), 30)
    if result.returncode:
        raise ValueError("Unable to inventory tracked lockfiles")
    names = {
        "Pipfile.lock",
        "package-lock.json",
        "npm-shrinkwrap.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "poetry.lock",
        "uv.lock",
        "mix.lock",
        "Gemfile.lock",
        "go.sum",
        "Cargo.lock",
        "composer.lock",
    }
    return sorted(filename for filename in result.stdout.split("\0") if PurePosixPath(filename).name in names)


def prepare_lockfiles(
    github: GitHub, head: str, files: list[dict[str, Any]], sources: list[dict[str, str | None]], policy: dict[str, Any]
) -> list[dict[str, str | None]]:
    inventory = discover_lockfiles()
    missing = set(SETTINGS.lockfiles) - set(inventory)
    if missing:
        raise ValueError(f"Expected lockfiles are missing from the trusted checkout: {sorted(missing)}")
    for filename in inventory:
        if filename not in SETTINGS.lockfiles and filename not in HEX_LOCKFILES:
            policy["warnings"].append(f"{filename}: lockfile is not included in the diff scan inventory.")
    lock_files = []
    for filename in SETTINGS.scan_inputs:
        changed = next((source for source in sources if source["filename"] == filename), None)
        content = changed["after"] if changed else read_content(github, filename, head)
        lock_files.append(
            {"filename": filename, "content": content, "before": changed["before"] if changed else content}
        )
    for file in files:
        filename = file["filename"]
        if (
            PurePosixPath(filename).name
            in {"Pipfile.lock", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml"}
            and filename not in SETTINGS.lockfiles
        ):
            policy["warnings"].append(f"{filename}: lockfile is not included in the diff scan inventory.")
    return lock_files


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
        "settingsDigest": SETTINGS.digest("common"),
    }
    audit("context", **details)
    github.status(head, STATUS, "pending", "Checking npm, PyPI, Hex and Actions dependencies")
    files = github.pages(f"pulls/{pr['number']}/files")
    if len(files) != pr["changed_files"]:
        raise ValueError("Incomplete pull request file list")
    diff = github.repo(f"dependency-graph/compare/{base}...{head}")
    policy = dependency_policy(files, diff)
    hex_locks = [file for file in files if file["filename"] in HEX_LOCKFILES and file["status"] != "removed"]
    for lock_path in HEX_LOCKFILES:
        if any(
            (file["filename"] == lock_path and file["status"] == "removed")
            or (file.get("previous_filename") == lock_path and file["filename"] != lock_path)
            for file in files
        ):
            policy["manualReview"].append(f"{lock_path}: removed or moved lockfile requires manual review.")
    sources: list[dict[str, str | None]] = []
    workflows: list[dict[str, str | None]] = []
    for file in files:
        name = PurePosixPath(file["filename"])
        is_workflow = (
            len(name.parts) == 3
            and name.parts[:2] == (".github", "workflows")
            and name.suffix
            in {
                ".yml",
                ".yaml",
            }
        )
        if (dependency_kind(file["filename"]) not in {"npm", "pip"} and not is_workflow) or file["status"] == "removed":
            continue
        target = workflows if is_workflow else sources
        if len(target) >= 50:
            raise ValueError("Too many dependency files; manual review required")
        target.append(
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
    dependency_changed = any(
        name and dependency_kind(name) in {"npm", "pip", "hex"}
        for file in files
        for name in [file["filename"], file.get("previous_filename")]
    )
    needs_registry_scan = bool(policy["packages"] or sources or dependency_changed)
    needs_scan = (
        needs_registry_scan
        or bool(workflows)
        or any(entry.get("ecosystem") == "actions" and entry.get("change_type") == "added" for entry in diff)
    )
    lock_files = prepare_lockfiles(github, head, files, sources, policy) if needs_registry_scan else []
    details.update(
        policy, dependencyReviewChanges=diff, sources=sources, workflowSources=workflows, lockFiles=lock_files
    )
    output("packages", policy["packages"])
    output("needs_scan", needs_scan)
    output("needs_hex", bool(hex_locks))
    if hex_locks:
        details["hexLocks"] = []
    for hex_lock in hex_locks:
        lock_path = hex_lock["filename"]
        lock = read_content(github, lock_path, head).encode()
        baseline = (
            "%{}"
            if hex_lock["status"] == "added"
            else read_content(github, hex_lock.get("previous_filename") or lock_path, base)
        )
        details["hexLocks"].append(
            {
                "filename": lock_path,
                "sha256": hashlib.sha256(lock).hexdigest(),
                "lock": base64.b64encode(lock).decode(),
                "baseline": base64.b64encode(baseline.encode()).decode(),
            }
        )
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


def guarddog_risk_result(result: dict[str, Any]) -> dict[str, Any]:
    risk_score, risks = result.get("risk_score"), result.get("risks")
    score = risk_score.get("score") if isinstance(risk_score, dict) else None
    if (
        not isinstance(score, (int, float))
        or isinstance(score, bool)
        or not math.isfinite(score)
        or not 0 <= score <= 10
        or not isinstance(risks, list)
        or not all(isinstance(risk, dict) for risk in risks)
    ):
        raise ValueError("GuardDog risk assessment missing or invalid; raw rule matches are informational only")
    return {"risk_score": risk_score, "risks": risks}


def blocking_guarddog_finding(finding: dict[str, Any]) -> bool:
    risk_score = finding.get("risk_score")
    score = risk_score.get("score") if isinstance(risk_score, dict) else None
    return (
        isinstance(score, (int, float))
        and not isinstance(score, bool)
        and math.isfinite(score)
        and SETTINGS.guarddog_blocking_score <= score <= 10
    )


def is_guarddog_rate_limit(diagnostic: str) -> bool:
    # ASVS V1.3.8: Bound execution of a configurable regex against scanner output.
    program = "import json,re,sys; p,s=json.load(sys.stdin); sys.exit(0 if re.fullmatch(p,s) else 1)"
    try:
        result = subprocess.run(
            [sys.executable, "-c", program],
            input=json.dumps([SETTINGS.guarddog_rate_limit, diagnostic]),
            text=True,
            capture_output=True,
            timeout=2,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("GuardDog rate-limit pattern timed out") from error
    if result.returncode not in {0, 1}:
        raise ValueError("GuardDog rate-limit pattern could not be evaluated")
    return result.returncode == 0


def run_guarddog(args: list[str], directory: str) -> subprocess.CompletedProcess[str]:
    for delay in (5, 15, 0):
        result = run_bounded(args, directory, 300)
        if not result.stderr or not delay or not is_guarddog_rate_limit(result.stderr):
            return result
        try:
            data = json.loads(result.stdout)
        except ValueError:
            data = None
        results = data.get("results") if isinstance(data, dict) else None
        if isinstance(results, dict) and any(isinstance(value, (list, str)) and value for value in results.values()):
            return result
        logging.warning("GuardDog feed rate limited; retrying in %s seconds", delay)
        time.sleep(delay)
    raise AssertionError("Unreachable GuardDog retry state")


def seed_guarddog_cache() -> None:
    spec = importlib.util.find_spec("guarddog")
    if spec is None or spec.origin is None:
        raise ValueError("GuardDog must be installed before seeding its feed cache")
    source = Path(spec.origin).parent / "analyzer" / "metadata" / "resources"
    feeds = sorted(source.glob("top_*_packages.json"))
    if not feeds:
        raise ValueError("GuardDog bundled feed data is missing")
    cache = Path(os.environ["RUNNER_TEMP"]) / "guarddog-top-packages"
    cache.mkdir(parents=True, exist_ok=True)
    for feed in feeds:
        shutil.copyfile(feed, cache / feed.name)
    with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as handle:
        handle.write(f"GUARDDOG_TOP_PACKAGES_CACHE_LOCATION={cache}\n")
    output("date", datetime.now(timezone.utc).date().isoformat())


def warm_guarddog_cache() -> None:
    with tempfile.TemporaryDirectory(prefix="guarddog-cache-") as directory:
        result = run_guarddog([sys.executable, "-c", "import guarddog.analyzer.metadata"], directory)
    if result.returncode != 0 or result.stderr:
        raise ValueError(f"GuardDog cache refresh failed: {(result.stderr or '')[:1000]}")


def parse_guarddog_output(item: dict[str, str], content: str, finding: dict[str, Any], warnings: list[str]) -> bool:
    label = f"GuardDog {item['name']}@{item['version']}"
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("Invalid GuardDog output")
    results = data.get("results")
    if isinstance(results, dict):
        finding["rules"] = [rule for rule, value in results.items() if isinstance(value, (list, str)) and value]
    try:
        finding.update(guarddog_risk_result(data))
    except ValueError as error:
        warnings.append(f"{label}: {error}")
    try:
        guarddog_result(item, data)
    except ValueError as error:
        warnings.append(f"{label}: {error}")
        return False
    return True


def scan_guarddog_item(item: dict[str, str], directory: str) -> tuple[dict[str, Any], list[str], bool]:
    label = f"GuardDog {item['name']}@{item['version']}"
    finding: dict[str, Any] = {**item, "rules": []}
    warnings = []
    complete = True
    try:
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
        if result.returncode:
            warnings.append(f"{label}: scanner exited with status {result.returncode}.")
            complete = False
        if result.stderr:
            logging.warning("%s diagnostics: %s", label, json.dumps(result.stderr[:1000]))
            warnings.append(f"{label}: diagnostic output: {result.stderr[:500]}")
        complete = parse_guarddog_output(item, result.stdout, finding, warnings) and complete
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        warnings.append(f"{label}: scan incomplete: {error}")
        complete = False
    for warning in warnings:
        logging.warning("%s", json.dumps(warning))
    return finding, warnings, complete


def compact_warnings(warnings: list[str]) -> list[str]:
    unique = sorted(set(warnings))
    if len(unique) > 20:
        return unique[:20] + [f"{len(unique) - 20} additional warnings; see workflow logs."]
    return unique


def workflow_action_refs(content: str) -> set[str]:
    import yaml

    data = yaml.safe_load(content)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
        raise ValueError("Invalid workflow jobs")
    refs: set[str] = set()
    for job in data["jobs"].values():
        if not isinstance(job, dict) or not isinstance(job.get("steps", []), list):
            raise ValueError("Invalid workflow job")
        for item in [job, *job.get("steps", [])]:
            if not isinstance(item, dict):
                raise ValueError("Invalid workflow step")
            value = item.get("uses")
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError("Invalid action reference")
                refs.add(value)
    return refs


def action_target(reference: str) -> dict[str, str]:
    name, separator, version = reference.rpartition("@")
    parts = name.split("/")
    if (
        not separator
        or len(name) > 214
        or len(parts) < 2
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", parts[0])
        or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) or part in {".", ".."} for part in parts[1:])
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", version)
        or ".." in version
        or "//" in version
        or version.endswith(("/", ".", ".lock"))
    ):
        raise ValueError("not a supported GitHub action reference")
    return {"ecosystem": "github_action", "name": "/".join(parts[:2]), "version": version}


def changed_workflow_action_refs(sources: list[dict[str, Any]]) -> tuple[set[str], list[str], list[str]]:
    if not sources:
        return set(), [], []
    import yaml

    references: set[str] = set()
    warnings: list[str] = []
    filenames: list[str] = []
    for source in sources:
        filename, before, after = source["filename"], source["before"], source["after"]
        filenames.append(filename)
        try:
            if not isinstance(after, str) or (before is not None and not isinstance(before, str)):
                raise ValueError("Missing workflow content")
            previous: set[str] = workflow_action_refs(before) if before is not None else set()
            references.update(workflow_action_refs(after) - previous)
        except (ValueError, TypeError, yaml.YAMLError) as error:
            warnings.append(f"{filename}: GitHub Actions scan inputs are incomplete: {str(error)[:500]}")
    return references, warnings, filenames


def action_scan_inputs(context: dict[str, Any]) -> tuple[list[dict[str, str]], list[str], list[str]]:
    references, warnings, filenames = changed_workflow_action_refs(context.get("workflowSources", []))
    for entry in context.get("dependencyReviewChanges", []):
        if entry.get("ecosystem") == "actions" and entry.get("change_type") == "added":
            name, version = entry.get("name"), entry.get("version")
            if isinstance(entry.get("manifest"), str):
                filenames.append(entry["manifest"])
            if isinstance(name, str) and isinstance(version, str):
                references.add(f"{name}@{version}")
            else:
                warnings.append("GitHub Actions dependency review returned an invalid name or version.")
    actions: dict[tuple[str, str], dict[str, str]] = {}
    for reference in sorted(references):
        try:
            item = action_target(reference)
        except ValueError as error:
            warnings.append(f"GitHub Action {reference[:214]}: {error}; not scanned.")
            continue
        if not re.fullmatch(r"[0-9a-fA-F]{40}", item["version"]):
            warnings.append(f"GitHub Action {reference[:214]} uses a mutable ref; its scan may not match execution.")
        actions[(item["name"].lower(), item["version"])] = item
    if len(actions) > 200:
        warnings.append(f"Only 200 of {len(actions)} changed GitHub Actions can be scanned.")
    return list(actions.values())[:200], warnings, sorted(set(filenames))


def scan_guarddog_actions(report: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    actions, warnings, filenames = action_scan_inputs(context)
    for warning in warnings:
        logging.warning("%s", json.dumps(warning))
    report["warnings"] = compact_warnings(report.get("warnings", []) + warnings)
    if not actions:
        return report

    def scan(item: dict[str, str]) -> tuple[dict[str, Any], list[str], bool]:
        with tempfile.TemporaryDirectory(prefix="guarddog-action-") as directory:
            return scan_guarddog_item(item, directory)

    project = None
    if "projects" in report:
        project = report["projects"].setdefault(".github", {"files": [], "excludedSources": [], "scanned": 0})
        project["files"] = sorted(set(project["files"] + filenames))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(scan, item) for item in actions]
        for future in concurrent.futures.as_completed(futures):
            finding, item_warnings, complete = future.result()
            report["scanned"] += int(complete)
            if project is not None:
                project["scanned"] += int(complete)
            if finding["rules"] or blocking_guarddog_finding(finding):
                report["findings"].append({**finding, "project": ".github"} if project is not None else finding)
            warnings.extend(item_warnings)
    report["warnings"] = compact_warnings(report["warnings"] + warnings)
    return report


def scan_guarddog(packages: list[dict[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    if "lockFiles" in context:
        if context["lockFiles"]:
            return scan_guarddog_actions(scan_locked_guarddog(packages, context), context)
        if packages or context["sources"]:
            raise ValueError("Lockfile inventory is missing")
    findings = []
    warnings = list(context.get("warnings", []))
    scanned = 0
    manual = list(context["manualReview"])
    for item in packages:
        validated = packages_from_diff(
            [{**item, "ecosystem": "pip" if item["ecosystem"] == "pypi" else item["ecosystem"], "change_type": "added"}]
        )
        if len(validated) != 1:
            raise ValueError("Unsupported GuardDog ecosystem")
        with tempfile.TemporaryDirectory(prefix="guarddog-") as directory:
            finding, item_warnings, complete = scan_guarddog_item(item, directory)
            warnings.extend(item_warnings)
            scanned += int(complete)
            if finding["rules"] or blocking_guarddog_finding(finding):
                findings.append(finding)
    if context["sources"]:
        from scripts.ci.dependency_sources import inspect_source_report

        for source in context["sources"]:
            reasons, source_warnings = inspect_source_report(source, SETTINGS.requirement_files)
            manual.extend(reasons)
            warnings.extend(source_warnings)
        manual = sorted(set(manual))
    return scan_guarddog_actions(
        {"scanned": scanned, "findings": findings, "manualReview": manual, "warnings": compact_warnings(warnings)},
        context,
    )


def dependency_project(manifest: str) -> str:
    parts = PurePosixPath(manifest).parts
    project = parts[0] if len(parts) > 1 else "."
    if project != "." and not re.fullmatch(r"[a-zA-Z0-9_.-]+", project):
        raise ValueError("Invalid project directory in dependency review")
    if project in {"..", ".git"}:
        raise ValueError("Invalid project directory in dependency review")
    return project


def prepare_locked_source(
    source: dict[str, Any], sources: dict[str, dict[str, Any]], root: Path, warnings: list[str]
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, str], dict[str, str]]:
    filename, content = source["filename"], source["content"]
    if not isinstance(content, str):
        raise ValueError("missing lockfile content")
    target = root.joinpath(*PurePosixPath(filename).parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    before = source["before"]
    if before is not None and not isinstance(before, str):
        raise ValueError("invalid baseline")
    if filename not in SETTINGS.manifest_locks:
        selected, skipped = locked_packages(filename, content)
        previous, previous_skipped = locked_packages(filename, before) if before is not None else ([], {})
        return selected, previous, skipped, previous_skipped
    companion = SETTINGS.manifest_locks[filename]
    lock_source = sources.get(companion) if companion is not None else None
    lock_content = lock_source["content"] if lock_source else None
    selected, skipped, problems = manifest_packages(filename, content, lock_content)
    warnings.extend(problems)
    lock_before = lock_source["before"] if lock_source else None
    previous, previous_skipped, previous_problems = (
        manifest_packages(filename, before, lock_before)
        if before is not None and (companion is None or lock_before is not None)
        else ([], {}, [])
    )
    if previous_problems:
        raise ValueError(f"{filename}: baseline dependencies cannot be resolved for diff scanning")
    return selected, previous, skipped, previous_skipped


def project_package_key(project: str, item: dict[str, str]) -> tuple[str, str, str, str]:
    name = re.sub(r"[-_.]+", "-", item["name"]).lower() if item["ecosystem"] == "pypi" else item["name"]
    return project, item["ecosystem"], name, item["version"]


def prepare_locked_jobs(
    inputs: list[dict[str, Any]],
    packages: list[dict[str, str]],
    diff: list[dict[str, Any]],
    root: Path,
    manual: list[str],
    warnings: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str, str, str], dict[str, str]]]:
    from yaml import YAMLError

    sources_by_name = {
        source["filename"]: source for source in inputs if source.get("filename") in SETTINGS.scan_inputs
    }
    unknown_projects = {dependency_project(filename) for filename in set(SETTINGS.scan_inputs) - set(sources_by_name)}
    if len(inputs) != len(SETTINGS.scan_inputs) or set(sources_by_name) != set(SETTINGS.scan_inputs):
        warnings.append("Lockfile inventory is incomplete or contains unexpected entries.")
    projects: dict[str, dict[str, Any]] = {}
    jobs: dict[tuple[str, str, str, str], dict[str, str]] = {}
    previous_jobs: set[tuple[str, str, str, str]] = set()
    for source in sources_by_name.values():
        filename = source["filename"]
        path = PurePosixPath(filename)
        project = path.parts[0] if len(path.parts) > 1 else "."
        try:
            selected, previous, skipped, previous_skipped = prepare_locked_source(
                source, sources_by_name, root, warnings
            )
        except (ValueError, TypeError, KeyError, RecursionError, OSError, YAMLError) as error:
            warning = f"{filename}: input scan incomplete: {error}"
            logging.warning("%s", json.dumps(warning))
            warnings.append(warning)
            unknown_projects.add(project)
            continue
        project_report = projects.setdefault(project, {"files": [], "excludedSources": [], "scanned": 0})
        project_report["files"].append(filename)
        project_report["excludedSources"].extend(f"{filename}: {entry}" for entry in skipped)
        manual.extend(
            f"{filename}: changed non-registry or unsupported source {entry} requires manual review."
            for entry, details in skipped.items()
            if previous_skipped.get(entry) != details
        )
        for item in selected:
            jobs[project_package_key(project, item)] = item
        previous_jobs.update(project_package_key(project, item) for item in previous)
    jobs = {key: item for key, item in jobs.items() if key not in previous_jobs and key[0] not in unknown_projects}
    for item in packages:
        validated = packages_from_diff(
            [
                {
                    **item,
                    "ecosystem": "pip" if item["ecosystem"] == "pypi" else item["ecosystem"],
                    "change_type": "added",
                }
            ]
        )
        if len(validated) != 1:
            raise ValueError("Unsupported GuardDog ecosystem")
        matching = [
            entry["manifest"]
            for entry in diff
            if entry.get("change_type") == "added"
            and entry.get("ecosystem") == ("pip" if item["ecosystem"] == "pypi" else item["ecosystem"])
            and entry.get("name") == item["name"]
            and entry.get("version") == item["version"]
        ]
        for manifest in matching or [""]:
            project = dependency_project(manifest)
            (root / project).mkdir(parents=True, exist_ok=True)
            projects.setdefault(project, {"files": [], "excludedSources": [], "scanned": 0})
            jobs[project_package_key(project, item)] = item
    if len(jobs) > 2000:
        warnings.append(f"Only 2000 of {len(jobs)} added or updated package versions can be scanned.")
        jobs = dict(sorted(jobs.items())[:2000])
    return projects, jobs


def scan_locked_item(
    root: Path, job: tuple[tuple[str, str, str, str], dict[str, str]]
) -> tuple[str, dict[str, Any], list[str], bool]:
    (project, _, _, _), item = job
    workdir = root if project == "." else root / project
    if (workdir / item["name"]).exists():
        return project, {**item, "rules": []}, [f"Package identifier conflicts with a lockfile: {item['name']}"], False
    finding, warnings, complete = scan_guarddog_item(item, str(workdir))
    return project, finding, warnings, complete


def scan_locked_guarddog(packages: list[dict[str, str]], context: dict[str, Any]) -> dict[str, Any]:
    from scripts.ci.dependency_sources import inspect_source_report

    manual = list(context["manualReview"])
    warnings = list(context.get("warnings", []))
    for source in context["sources"]:
        reasons, source_warnings = inspect_source_report(source, SETTINGS.requirement_files)
        manual.extend(reasons)
        warnings.extend(source_warnings)
    findings: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="guarddog-projects-") as directory:
        root = Path(directory)
        try:
            projects, jobs = prepare_locked_jobs(
                context["lockFiles"], packages, context.get("dependencyReviewChanges", []), root, manual, warnings
            )
        except (ValueError, OSError) as error:
            warnings.append(f"GuardDog input preparation incomplete: {error}")
            return {"scanned": 0, "findings": findings, "manualReview": manual, "warnings": warnings}
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(scan_locked_item, root, job) for job in sorted(jobs.items())]
            try:
                for future in concurrent.futures.as_completed(futures):
                    project, finding, item_warnings, complete = future.result()
                    projects[project]["scanned"] += int(complete)
                    if finding["rules"] or blocking_guarddog_finding(finding):
                        findings.append({**finding, "project": project})
                    warnings.extend(f"{project}: {warning}" for warning in item_warnings)
            finally:
                for future in futures:
                    future.cancel()
    for project_report in projects.values():
        project_report["files"].sort()
        project_report["excludedSources"].sort()
    return {
        "scanned": sum(project["scanned"] for project in projects.values()),
        "findings": findings,
        "manualReview": sorted(set(manual)),
        "warnings": compact_warnings(warnings),
        "projects": projects,
    }


def hex_rule_severities(run: dict[str, Any]) -> dict[str, str]:
    tool = run.get("tool")
    driver = tool.get("driver") if isinstance(tool, dict) else None
    rules = driver.get("rules") if isinstance(driver, dict) else None
    severities: dict[str, str] = {}
    if not isinstance(rules, list):
        return severities
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
            continue
        properties = rule.get("properties")
        score = properties.get("security-severity") if isinstance(properties, dict) else None
        if not isinstance(score, str) or not re.fullmatch(r"(?:10(?:\.0+)?|[0-9](?:\.[0-9]+)?)", score):
            continue
        value = float(score)
        severity = "critical" if value >= 9 else "high" if value >= 7 else "medium" if value >= 4 else "low"
        rule_id = rule["id"]
        if severities.get(rule_id) != "critical":
            severities[rule_id] = severity
    return severities


def hex_result(sarif: dict[str, Any], status: int) -> dict[str, Any]:
    runs = sarif.get("runs")
    if (
        not isinstance(runs, list)
        or len(runs) != 1
        or not isinstance(runs[0], dict)
        or not isinstance(runs[0].get("results"), list)
    ):
        raise ValueError("Hex audit did not produce a complete SARIF report")
    severities = hex_rule_severities(runs[0])
    findings = []
    warnings = []
    severity_warnings = []
    for finding in runs[0]["results"]:
        message = finding.get("message") if isinstance(finding, dict) else None
        rule = finding.get("ruleId") if isinstance(finding, dict) else None
        message = message.get("text") if isinstance(message, dict) else None
        if not isinstance(message, str) or not isinstance(rule, str):
            warnings.append("Hex audit returned an invalid finding.")
            continue
        if rule in {f"HEX000{number}" for number in range(1, 7)}:
            findings.append({"message": message, "rule": rule, "kind": "retirement_or_policy"})
        else:
            severity = severities.get(rule, "unknown")
            findings.append({"message": message, "rule": rule, "kind": "advisory", "severity": severity})
            if severity == "unknown":
                severity_warnings.append(f"Hex advisory {rule}: severity unavailable or invalid; review manually.")
    if status != (1 if findings else 0):
        warnings.append("Hex audit failed or returned inconsistent results.")
    return {"scanned": not warnings, "findings": findings, "warnings": compact_warnings(warnings + severity_warnings)}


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
        root = Path(directory) / "copi.owasp.org"
        root.mkdir()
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
        result = run_bounded(["mix", "hex.audit", "--format", "sarif", "--output", "audit.sarif"], str(root), 600)
        report = hex_result(json.loads((root / "audit.sarif").read_text(encoding="utf-8")), result.returncode)
        report["manualReview"] = [
            f"Hex {name}: changed non-default registry or Git source requires separate manual review."
            for name, value in sources.items()
            if previous.get(name) != value
        ]
        return report


def vet_scanner_project() -> Path:
    project = Path(os.environ.get("VET_SCANNER_PROJECT", "scripts/ci/vet-scanner")).resolve()
    if not (project / "mix.exs").is_file() or not (project / "mix.lock").is_file():
        raise ValueError("Vet scanner project is unavailable")
    return project


def vet_dependencies(root: Path) -> list[dict[str, str]]:
    raw = json.loads((root / "dependencies.json").read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Invalid validated Hex dependency inventory")
    dependencies: list[dict[str, str]] = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not isinstance(item.get("package"), str)
            or not isinstance(item.get("version"), str)
            or not re.fullmatch(r"[a-z][a-z0-9_]*", item["name"])
            or not re.fullmatch(r"[a-z][a-z0-9_]*", item["package"])
            or not re.fullmatch(r"[0-9][0-9A-Za-z.!+_-]*", item["version"])
        ):
            raise ValueError("Invalid Hex dependency inventory entry")
        dependencies.append(item)
    return dependencies


def vet_result(report: dict[str, Any], status: int, download_warnings: list[str]) -> dict[str, Any]:
    dependencies = report.get("dependencies")
    if not isinstance(dependencies, list):
        raise ValueError("Vet scan did not produce a complete JSON report")
    warnings = list(download_warnings)
    findings: list[dict[str, Any]] = []
    scanned = 0
    for dependency in dependencies:
        if not isinstance(dependency, dict):
            warnings.append("Vet audit returned an invalid dependency result.")
            continue
        name, version = dependency.get("name"), dependency.get("version")
        score, items = dependency.get("risk_score"), dependency.get("findings")
        level = dependency.get("risk_level")
        if (
            not isinstance(name, str)
            or not isinstance(version, str)
            or not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not math.isfinite(score)
            or not 0 <= score <= 100
            or not isinstance(level, str)
            or not isinstance(items, list)
        ):
            warnings.append("Vet audit returned an invalid dependency result.")
            continue
        scanned += 1
        normalized_items = [item for item in items if isinstance(item, dict)]
        if len(normalized_items) != len(items):
            warnings.append(f"Vet {name}: invalid finding omitted.")
        findings.append(
            {
                "name": name,
                "version": version,
                "risk_score": float(score),
                "risk_level": level,
                "findings": normalized_items,
            }
        )
    if status != 0:
        warnings.append("Vet audit failed or returned inconsistent results.")
    return {
        "scanned": scanned,
        "findings": findings,
        "manualReview": [],
        "warnings": compact_warnings(warnings),
    }


def fetch_vet_dependency(root: Path, dependency: dict[str, str]) -> str | None:
    # ASVS V5.3: validated identifiers and exact locked versions prevent path and package substitution.
    target = root / "deps" / dependency["name"]
    result = run_bounded(
        [
            "mix",
            "hex.package",
            "fetch",
            dependency["package"],
            dependency["version"],
            "--unpack",
            "--output",
            str(target),
        ],
        str(root),
        180,
    )
    if result.returncode != 0:
        return f"Vet could not fetch {dependency['package']} {dependency['version']}: {result.stderr.strip()}"
    return None


def scan_vet(lock: str) -> dict[str, Any]:
    if not lock:
        return {"scanned": 0, "findings": [], "manualReview": []}
    with tempfile.TemporaryDirectory(prefix="vet-audit-") as directory:
        root = Path(directory) / "copi.owasp.org"
        root.mkdir()
        sources = validate_hex_lock(lock, root)
        dependencies = vet_dependencies(root)
        (root / "deps").mkdir()
        warnings: list[str] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(fetch_vet_dependency, root, item) for item in dependencies]
            for future in concurrent.futures.as_completed(futures):
                warning = future.result()
                if warning:
                    warnings.append(warning)
        result = run_bounded(
            [
                "mix",
                "vet",
                "--path",
                str(root),
                "--format",
                "json",
                "--threshold",
                "101",
                "--skip-hex",
            ],
            str(vet_scanner_project()),
            600,
        )
        report = vet_result(json.loads(result.stdout), result.returncode, warnings)
        report["manualReview"] = [
            f"Vet {name}: non-default registry or Git source was not fetched and requires manual review."
            for name in sources
        ]
        return report


def blocking_vet_finding(finding: dict[str, Any]) -> bool:
    score = finding.get("risk_score")
    return (
        isinstance(score, (int, float))
        and not isinstance(score, bool)
        and math.isfinite(score)
        and score >= SETTINGS.vet_blocking_score
    )


def flagged(guarddog: dict[str, Any], hex_report: dict[str, Any], vet_report: dict[str, Any] | None = None) -> bool:
    vet_report = vet_report or {"findings": []}
    return bool(
        any(blocking_guarddog_finding(finding) for finding in guarddog["findings"])
        or guarddog.get("manualReview")
        or any(blocking_vet_finding(finding) for finding in vet_report["findings"])
        or vet_report.get("manualReview")
        or any(item.get("kind") != "advisory" or item.get("severity") == "critical" for item in hex_report["findings"])
        or hex_report.get("manualReview")
    )


def result_id(guarddog: dict[str, Any], hex_report: dict[str, Any], vet_report: dict[str, Any] | None = None) -> str:
    reports = {"guarddog": guarddog, "hex": hex_report}
    if vet_report and any(vet_report.get(field) for field in ("scanned", "findings", "manualReview", "warnings")):
        reports["vet"] = vet_report
    normalized = json.loads(json.dumps(reports))
    for report in normalized.values():
        report.setdefault("findings", [])
        report["manualReview"] = sorted(report.get("manualReview", []))
        report["warnings"] = sorted(report.get("warnings", []))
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


def hex_finding_line(item: dict[str, Any]) -> str:
    severity = f" ({escape_markdown(item['severity'])})" if item.get("severity") else ""
    lockfile = f" [{escape_markdown(item['lockfile'])}]" if item.get("lockfile") else ""
    return f"- Hex audit{severity}{lockfile}: {escape_markdown(item['message'])}"


def guarddog_score_alert(displayed: list[dict[str, Any]], total: int) -> list[str]:
    if not displayed:
        return []
    alert = [
        "> [!WARNING]",
        f"> **GuardDog blocking risk scores** (threshold: {SETTINGS.guarddog_blocking_score:.1f}/10):",
        ">",
    ]
    for item in displayed:
        project = f" ({escape_markdown(item['project'])})" if item.get("project") else ""
        alert.append(
            f"> - {escape_markdown(item['ecosystem'])} {escape_markdown(item['name'])} "
            f"{escape_markdown(item['version'])}{project}: **{item['risk_score']['score']}/10**"
        )
    if total > len(displayed):
        alert.append(f"> - {total - len(displayed)} additional blocking packages are in the audit artifact.")
    return ["\n".join(alert)]


def vet_finding_line(item: dict[str, Any]) -> str:
    findings = item.get("findings", [])
    detail = f"; {len(findings)} source finding(s)" if findings else ""
    lockfile = f" [{escape_markdown(item['lockfile'])}]" if item.get("lockfile") else ""
    return (
        f"- Vet{lockfile}: {escape_markdown(item['name'])} {escape_markdown(item['version'])}: "
        f"risk score {item['risk_score']}/100 ({escape_markdown(item['risk_level'])}){detail}"
    )


def guarddog_comment_lines(guarddog: dict[str, Any], displayed: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    if "projects" not in guarddog:
        return [
            f"- GuardDog: {escape_markdown(item['ecosystem'])} {escape_markdown(item['name'])} "
            f"{escape_markdown(item['version'])}: risk score {item['risk_score']['score']}/10; "
            f"{', '.join(map(escape_markdown, item['rules']))}"
            for item in displayed
        ]
    for project, project_report in sorted(guarddog["projects"].items()):
        lines.append(f"#### {escape_markdown(project)}")
        lines.append(
            f"Scanned {project_report['scanned']} package versions or Actions references from: "
            + ", ".join(escape_markdown(filename) for filename in project_report["files"])
        )
        lines.extend(
            f"- Non-registry source not scanned by GuardDog: {escape_markdown(entry)}"
            for entry in project_report["excludedSources"]
        )
        lines.extend(
            f"- GuardDog: {escape_markdown(item['ecosystem'])} {escape_markdown(item['name'])} "
            f"{escape_markdown(item['version'])}: risk score {item['risk_score']['score']}/10; "
            f"{', '.join(map(escape_markdown, item['rules']))}"
            for item in displayed
            if item["project"] == project
        )
    return lines


def comment_review_lines(guarddog: dict[str, Any], vet_report: dict[str, Any], hex_report: dict[str, Any]) -> list[str]:
    manual = guarddog.get("manualReview", []) + vet_report.get("manualReview", []) + hex_report.get("manualReview", [])
    warnings = guarddog.get("warnings", []) + vet_report.get("warnings", []) + hex_report.get("warnings", [])
    lines: list[str] = []
    if manual:
        lines.extend(
            [
                "**Separate manual source/coverage review required:**",
                *(f"- {escape_markdown(reason)}" for reason in manual),
            ]
        )
    if warnings:
        lines.extend(
            [
                "**Scan warnings: coverage may be incomplete; passing does not establish dependency safety.**",
                *(f"- {escape_markdown(reason)}" for reason in compact_warnings(warnings)),
            ]
        )
    return lines


def comment_body(
    guarddog: dict[str, Any],
    hex_report: dict[str, Any],
    sha: str,
    url: str,
    first: bool,
    vet_report: dict[str, Any] | None = None,
) -> str:
    vet_report = vet_report or {"scanned": 0, "findings": [], "manualReview": [], "warnings": []}
    suspicious = flagged(guarddog, hex_report, vet_report)
    blocking = [finding for finding in guarddog["findings"] if blocking_guarddog_finding(finding)]
    vet_blocking = [finding for finding in vet_report["findings"] if blocking_vet_finding(finding)]
    displayed = blocking[:50]
    displayed_vet = vet_blocking[:50]
    warnings = guarddog.get("warnings", []) + vet_report.get("warnings", []) + hex_report.get("warnings", [])
    marker = f"{MARKER}{'flagged' if suspicious else 'warning' if warnings else 'clean'} -->" if first else FOLLOW_UP
    lines = [
        marker,
        f"<!-- dependency-safety:result:{result_id(guarddog, hex_report, vet_report)} -->",
        f"### Dependency safety: {'findings detected' if suspicious else 'no blocking findings detected'}"
        + (" (scan warnings)" if warnings else ""),
        f"Revision: {sha}",
        (
            f"GuardDog scanned {guarddog['scanned']} added/updated npm/PyPI versions and GitHub Actions references "
            "from the base-to-PR diff, inventoried lockfiles and GitHub dependency review."
            if "projects" in guarddog
            else f"GuardDog scanned {guarddog['scanned']} added/updated npm/PyPI versions "
            "and GitHub Actions references."
        ),
        (
            "Hex audit checked the changed Hex lockfiles for advisories and retired packages."
            if hex_report["scanned"]
            else "Hex audit was not completed or was not needed."
        ),
        (
            f"Vet scanned {vet_report['scanned']} locked Hex dependencies for supply-chain indicators."
            if vet_report["scanned"]
            else "Vet did not complete a dependency scan or was not needed."
        ),
        (
            f"GuardDog blocks at a package risk score >= {SETTINGS.guarddog_blocking_score:.1f}/10. "
            f"{len(guarddog['findings']) - len(blocking)} informational package matches do not block merging. "
            "All rule matches and available risk assessments are retained in the GuardDog audit artifact."
        ),
        f"Vet blocks at a package risk score >= {SETTINGS.vet_blocking_score:.1f}/100.",
        "Hex critical advisories and retired packages block merging; other advisories are reported for review.",
    ]
    lines[4:4] = guarddog_score_alert(displayed, len(blocking))
    lines.extend(guarddog_comment_lines(guarddog, displayed))
    lines.extend(hex_finding_line(item) for item in hex_report["findings"])
    lines.extend(vet_finding_line(item) for item in displayed_vet)
    if len(blocking) > len(displayed):
        lines.append(f"{len(blocking) - len(displayed)} additional blocking packages; see the GuardDog audit artifact.")
    if len(vet_blocking) > len(displayed_vet):
        lines.append(
            f"{len(vet_blocking) - len(displayed_vet)} additional blocking Vet packages; see its audit artifact."
        )
    lines.extend(comment_review_lines(guarddog, vet_report, hex_report))
    lines.extend(
        [
            (
                "**Risky dependencies detected. This pull-request require a manual review. "
                "If the dependencies stated has been updated, ensure they are not malicious.**"
                if suspicious
                else "No blocking findings does not guarantee that dependencies are safe."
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


def read_job_report(name: str, inputs: Mapping[str, str]) -> dict[str, Any]:
    report_path = inputs.get(f"{name}_report_path")
    inline = inputs.get(f"{name}_report", "")
    if report_path and (Path(report_path).is_file() or name != "vet" or not inline):
        evidence = json.loads(Path(report_path).read_text(encoding="utf-8"))
        if not isinstance(evidence, dict):
            raise ValueError("Invalid audit evidence shape")
        data = evidence.get("result")
    else:
        data = json.loads(inline)
    if not isinstance(data, dict):
        raise ValueError("Invalid report shape")
    return data


def job_report(name: str, job_status: str, inputs: Mapping[str, str]) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "scanned": False if name == "hex" else 0,
        "findings": [],
        "manualReview": [],
        "warnings": [],
    }
    try:
        report = read_job_report(name, inputs)
    except (ValueError, OSError) as error:
        report = empty
        report["warnings"].append(f"{name}: scan report unavailable or invalid: {error}")
    warnings = report.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(value, str) for value in warnings):
        warnings = [f"{name}: invalid warnings in scan report."]
    report["warnings"] = warnings
    for field in ("scanned", "findings", "manualReview"):
        expected = bool if name == "hex" and field == "scanned" else type(empty[field])
        value = report.get(field, empty[field])
        if not isinstance(value, expected):
            report[field] = empty[field]
            report["warnings"].append(f"{name}: invalid {field} in scan report.")
        elif field not in report:
            report[field] = value
            if field in {"scanned", "findings"}:
                report["warnings"].append(f"{name}: missing {field} in scan report.")
    if job_status != "success":
        report.setdefault("warnings", []).append(f"{name}: job {job_status}; scan coverage may be incomplete.")
    return report


def report(github: GitHub, inputs: Mapping[str, str]) -> None:
    pr = github.event["pull_request"]
    details = {"pr": pr["number"], "head": pr["head"]["sha"], "base": pr["base"]["sha"], "url": github.run_url}
    if not current_pr(github):
        audit("decision", **details, decision="stale")
        raise ValueError("Pull request changed during scanning; the current revision needs a new scan")
    state, comment_id = "failure", None
    jobs = {job: inputs[f"{job}_result"] for job in ["prepare", "guarddog", "hex"]}
    if "vet_result" in inputs:
        jobs["vet"] = inputs["vet_result"]
    try:
        guarddog = job_report("guarddog", jobs["guarddog"], inputs)
        vet_report: dict[str, Any] = (
            job_report("vet", jobs["vet"], inputs)
            if "vet" in jobs
            else {"scanned": 0, "findings": [], "manualReview": [], "warnings": []}
        )
        hex_report = job_report("hex", jobs["hex"], inputs)
        expected_guarddog_digest = SETTINGS.digest("guarddog")
        if guarddog.get("settingsDigest") is not None and guarddog["settingsDigest"] not in {
            expected_guarddog_digest,
            SETTINGS.digest(),
        }:
            guarddog["manualReview"].append("Dependency safety settings differ between scanning and reporting.")
        if vet_report.get("settingsDigest") is not None and vet_report["settingsDigest"] not in {
            SETTINGS.digest("vet"),
            SETTINGS.digest(),
        }:
            vet_report["manualReview"].append("Dependency safety settings differ between scanning and reporting.")
        if jobs["prepare"] != "success":
            guarddog.setdefault("warnings", []).append(
                f"Dependency scan preparation {jobs['prepare']}; scan coverage may be incomplete."
            )
        if inputs.get("guarddog_cache_result") == "failure":
            guarddog.setdefault("warnings", []).append("GuardDog feed refresh failed; feed data may be stale.")
        comments = github.pages(f"issues/{pr['number']}/comments")
        if (
            guarddog["scanned"]
            or hex_report["scanned"]
            or vet_report["scanned"]
            or flagged(guarddog, hex_report, vet_report)
            or guarddog.get("warnings")
            or vet_report.get("warnings")
            or hex_report.get("warnings")
            or bot_comments(comments)
        ) and should_comment(comments, result_id(guarddog, hex_report, vet_report)):
            comment = github.repo(
                f"issues/{pr['number']}/comments",
                "POST",
                {
                    "body": comment_body(
                        guarddog,
                        hex_report,
                        pr["head"]["sha"],
                        github.run_url,
                        not bot_comments(comments),
                        vet_report,
                    )
                },
            )
            comment_id = comment["id"]
        if flagged(guarddog, hex_report, vet_report):
            raise ValueError("Dependency safety findings require review")
        state = "success"
    finally:
        audit("decision", **details, state=state, commentId=comment_id, jobs=jobs)
        if state != "success":
            github.status(
                pr["head"]["sha"], STATUS, "failure", "Dependency safety findings or reporting failure; merging blocked"
            )


def complete(github: GitHub) -> None:
    if not current_pr(github):
        raise ValueError("Pull request changed before audit evidence was preserved")
    pr = github.event["pull_request"]
    github.status(pr["head"]["sha"], STATUS, "success", f"base:{pr['base']['sha']}")


def scan_hex_locks(command: str, locks: list[dict[str, str]]) -> dict[str, Any]:
    if not locks:
        raise ValueError("No Hex lockfiles were prepared for scanning")
    combined: dict[str, Any] = {
        "scanned": True if command == "hex" else 0,
        "findings": [],
        "manualReview": [],
        "warnings": [],
    }
    for item in locks:
        filename = item["filename"]
        if filename not in HEX_LOCKFILES:
            raise ValueError("Unexpected Hex lockfile in scan inputs")
        try:
            result = scan_vet(item["lock"]) if command == "vet" else scan_hex(item["lock"], item["baseline"])
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            if command == "hex":
                combined["scanned"] = False
            warning = f"{filename}: {command} scan incomplete: {error}"
            logging.warning("%s", json.dumps(warning))
            combined["warnings"].append(warning)
            continue
        if command == "hex":
            combined["scanned"] = combined["scanned"] and result["scanned"]
        else:
            combined["scanned"] += result["scanned"]
        combined["findings"].extend({**finding, "lockfile": filename} for finding in result["findings"])
        for field in ("manualReview", "warnings"):
            combined[field].extend(f"{filename}: {message}" for message in result.get(field, []))
    return combined


def run_scanner(command: str) -> None:
    try:
        result: dict[str, Any]
        if command == "guarddog" or os.environ.get("NEEDS_HEX") == "true":
            context = json.loads(Path(os.environ["DEPENDENCY_CONTEXT"]).read_text(encoding="utf-8"))
            expected_digest = context.get("settingsDigest")
            if expected_digest != SETTINGS.digest("common"):
                result = {
                    "scanned": False if command == "hex" else 0,
                    "findings": [],
                    "manualReview": ["Dependency safety settings differ between preparation and scanning."],
                }
            else:
                result = (
                    scan_guarddog(json.loads(os.environ["PACKAGES"]), context)
                    if command == "guarddog"
                    else scan_hex_locks(command, context["hexLocks"])
                )
        else:
            result = scan_vet("") if command == "vet" else scan_hex("")
        if command == "guarddog":
            result["settingsDigest"] = SETTINGS.digest(command)
        elif command == "vet":
            result["settingsDigest"] = SETTINGS.digest(command)
        audit(command, scanner=command, scannerVersion=scanner_version(command), result=result)
        if command == "hex":
            output("report", json.dumps(result, separators=(",", ":")))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        audit(command, scanner=command, scannerVersion=scanner_version(command), error=str(error))
        raise


SETTINGS_OPTIONS = (
    "manifest_locks",
    "requirement_files",
    "hex_scanner_version",
    "vet_scanner_version",
    "vet_blocking_score",
    "guarddog_blocking_score",
    "guarddog_rate_limit",
)
REPORT_OPTIONS = (
    "prepare_result",
    "guarddog_result",
    "guarddog_report_path",
    "vet_result",
    "vet_report_path",
    "vet_report",
    "hex_result",
    "hex_report",
    "guarddog_cache_result",
)


def command_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=[
            "prepare",
            "guarddog",
            "vet",
            "seed-guarddog-cache",
            "warm-guarddog-cache",
            "hex-version",
            "hex",
            "report",
            "complete",
        ],
    )
    for name in SETTINGS_OPTIONS:
        parser.add_argument(f"--{name.replace('_', '-')}")
    parser.set_defaults(guarddog_blocking_score=os.environ.get("DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE") or None)
    parser.add_argument("--prepare-result", type=validate_job_result)
    parser.add_argument("--guarddog-result", type=validate_job_result)
    parser.add_argument("--guarddog-report-path", type=validate_report_path)
    parser.add_argument("--vet-result", type=validate_job_result)
    parser.add_argument("--vet-report-path", type=validate_report_path)
    parser.add_argument("--vet-report")
    parser.add_argument("--hex-result", type=validate_job_result)
    parser.add_argument("--hex-report")
    parser.add_argument("--guarddog-cache-result", type=lambda value: validate_job_result(value) if value else "")
    return parser


def scanner_settings(command: str, args: argparse.Namespace) -> SafetySettings:
    values = {name: getattr(args, name) for name in SETTINGS_OPTIONS}
    defaults: dict[str, dict[str, str]] = {
        "prepare": {
            "hex_scanner_version": "0.0.0",
            "vet_scanner_version": "0.0.0",
            "vet_blocking_score": "0",
            "guarddog_blocking_score": "0",
            "guarddog_rate_limit": DEFAULT_GUARDDOG_RATE_LIMIT,
        },
        "guarddog": {
            "hex_scanner_version": "0.0.0",
            "vet_scanner_version": "0.0.0",
            "vet_blocking_score": "0",
        },
        "vet": {
            "hex_scanner_version": "0.0.0",
            "guarddog_blocking_score": "0",
            "guarddog_rate_limit": DEFAULT_GUARDDOG_RATE_LIMIT,
        },
        "hex": {
            "vet_scanner_version": "0.0.0",
            "vet_blocking_score": "0",
            "guarddog_blocking_score": "0",
            "guarddog_rate_limit": DEFAULT_GUARDDOG_RATE_LIMIT,
        },
        "report": {},
    }
    values.update({key: values[key] or value for key, value in defaults[command].items()})
    return load_settings(values)


def run_command(command: str, args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if command == "report":
        for name in ("prepare_result", "guarddog_result", "vet_result", "hex_result"):
            if getattr(args, name) is None:
                parser.error(f"--{name.replace('_', '-')} is required for report")
        values = {name: value for name in REPORT_OPTIONS if (value := getattr(args, name)) is not None}
        report(GitHub(), values)
        return
    if command in {"prepare", "complete"}:
        {"prepare": prepare, "complete": complete}[command](GitHub())
        return
    run_scanner(command)


def main() -> None:
    global SETTINGS
    parser = command_parser()
    args = parser.parse_args()
    command = args.command
    if command == "hex-version":
        output("hex_version", validate_hex_version(args.hex_scanner_version))
        return
    if command in {"seed-guarddog-cache", "warm-guarddog-cache"}:
        {"seed-guarddog-cache": seed_guarddog_cache, "warm-guarddog-cache": warm_guarddog_cache}[command]()
        return
    if command != "complete":
        SETTINGS = scanner_settings(command, args)
    run_command(command, args, parser)


if __name__ == "__main__":
    main()
