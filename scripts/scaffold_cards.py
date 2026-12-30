"""
Scaffold card files from the source/<edition-name>-cards-<version>-<language>.yaml file.

This script takes the yaml file of cards under source directory (e.g. source/eop-cards-5.0-en.yaml) as an argument
and creates the card folders and files including explanation.md and technical-note.md,
inside cornucopia.owasp.org/data/cards/ (e.g. cornucopia.owasp.org/data/cards/eop-cards-5.0-en/)

This is done by reading the cards YAML and extracting the edition folder name from meta (edition/version/language),
and the suit/card folder names from each suit's name and each card's id, respectively.

Also, the explanation.md file is populated with the template provided in this script (EXPLANATION_TEMPLATE)

Example:
    python scripts/scaffold_cards.py source/eop-cards-5.0-en.yaml
"""

import sys
import re
import yaml
from pathlib import Path
from typing import Any

EXPLANATION_TEMPLATE = """\
## Scenario: <name>'s ... scenario

### Example

## Threat Modeling

### STRIDE

### What can go wrong?

### What are we going to do about it?
"""

ROOT = Path(__file__).parent.parent / "cornucopia.owasp.org" / "data" / "cards"
SOURCE_DIR = Path(__file__).parent.parent / "source"


def extract_suit_folder_name(name: str) -> str:
    return re.sub(r"\s+", "-", name.strip().lower())


def safe_component(value: str, field: str, pattern: str) -> str:
    if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
        raise ValueError(f"Invalid {field}: {value!r}")
    return value


def _validate_card_id(card: dict[str, Any]) -> str:
    if not isinstance(card, dict):
        raise ValueError("Invalid card: expected a mapping")
    if "id" not in card:
        raise ValueError("Missing required field: 'card.id'")
    return safe_component(card["id"], "card.id", r"[A-Z0-9]+")


def _write_card_files(card_dir: Path) -> None:
    card_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in [("explanation.md", EXPLANATION_TEMPLATE), ("technical-note.md", "")]:
        target = card_dir / filename
        if not target.exists():
            target.write_text(content, encoding="utf-8")


def _validate_meta(data: dict[str, Any]) -> None:
    if "meta" not in data:
        raise ValueError("Missing required section: 'meta'")
    meta = data["meta"]
    if not isinstance(meta, dict):
        raise ValueError("Invalid meta: expected a mapping")
    for field in ("edition", "version", "language"):
        if field not in meta:
            raise ValueError(f"Missing required field: 'meta.{field}'")


def _parse_meta_components(meta: dict[str, Any]) -> tuple[str, str, str]:
    edition = safe_component(meta["edition"], "meta.edition", r"[a-z0-9][a-z0-9_-]*")
    version = safe_component(str(meta["version"]), "meta.version", r"[0-9]+(?:\.[0-9]+)*")
    language = safe_component(str(meta["language"]).lower(), "meta.language", r"[a-z]{2}(?:_[a-z]{2})?")
    return edition, version, language


def _build_edition_dir(meta: dict[str, Any]) -> Path:
    edition, version, language = _parse_meta_components(meta)
    edition_dir = (ROOT / f"{edition}-cards-{version}-{language}").resolve()
    if not edition_dir.is_relative_to(ROOT.resolve()):
        raise ValueError("Resolved edition directory escapes output root")
    return edition_dir


def _extract_suit_entry(entry: Any) -> tuple[str | None, str]:
    if not isinstance(entry, dict):
        return None, ""
    name = entry.get("name")
    suit_name = name.strip() if isinstance(name, str) else ""
    raw_id = entry.get("id")
    suit_id = raw_id.strip() if suit_name and isinstance(raw_id, str) and raw_id.strip() else None
    return suit_id, suit_name


def _extract_canonical_suits(yaml_path: Path) -> tuple[dict[str, str], list[str]]:
    if not yaml_path.is_file():
        return {}, []
    try:
        loaded = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except Exception:
        return {}, []
    suits = loaded.get("suits") if isinstance(loaded, dict) else None
    if not isinstance(suits, list):
        return {}, []

    by_id: dict[str, str] = {}
    by_index: list[str] = []
    for entry in suits:
        suit_id, suit_name = _extract_suit_entry(entry)
        by_index.append(suit_name)
        if suit_id is not None:
            by_id[suit_id] = suit_name
    return by_id, by_index


def _candidate_version_key(path: Path) -> tuple[int, ...]:
    parts = [int(token) for token in re.findall(r"\d+", path.stem)]
    return tuple(parts)


def _build_canonical_candidates(edition: str, version: str, source_dir: Path) -> list[Path]:
    raw_candidates: list[Path] = [
        source_dir / f"{edition}-mappings-{version}.yaml",
        source_dir / f"{edition}-cards-{version}-en.yaml",
    ]
    if source_dir.is_dir():
        raw_candidates.extend(
            sorted(source_dir.glob(f"{edition}-mappings-*.yaml"), key=_candidate_version_key, reverse=True)
        )
        raw_candidates.extend(
            sorted(source_dir.glob(f"{edition}-cards-*-en.yaml"), key=_candidate_version_key, reverse=True)
        )
    deduped: list[Path] = []
    seen: set[Path] = set()
    for path in raw_candidates:
        if path not in seen:
            seen.add(path)
            deduped.append(path)
    return deduped


def _merge_positional_suits(merged: list[str], incoming: list[str]) -> None:
    for index, suit_name in enumerate(incoming):
        if index >= len(merged):
            merged.append(suit_name)
        elif not merged[index] and suit_name:
            merged[index] = suit_name


def _has_complete_lookup(
    merged_by_id: dict[str, str], merged_by_index: list[str], required_ids: set[str], required_count: int
) -> bool:
    return (
        required_ids.issubset(merged_by_id)
        and len(merged_by_index) >= required_count
        and all(merged_by_index[:required_count])
    )


def _load_canonical_suit_lookup(
    edition: str, version: str, source_dir: Path, required_ids: set[str], required_count: int
) -> tuple[dict[str, str], list[str]]:
    merged_by_id: dict[str, str] = {}
    merged_by_index: list[str] = []
    for candidate in _build_canonical_candidates(edition, version, source_dir):
        by_id, by_index = _extract_canonical_suits(candidate)
        _merge_positional_suits(merged_by_index, by_index)
        for suit_id, suit_name in by_id.items():
            merged_by_id.setdefault(suit_id, suit_name)
        if _has_complete_lookup(merged_by_id, merged_by_index, required_ids, required_count):
            break
    return merged_by_id, merged_by_index


def _resolve_suit_source_name(
    suit: dict[str, Any], index: int, language: str, by_id: dict[str, str], by_index: list[str]
) -> str:
    if language == "en":
        return str(suit["name"])
    raw_id = suit.get("id")
    if isinstance(raw_id, str) and raw_id.strip() in by_id:
        return by_id[raw_id.strip()]
    if index < len(by_index) and by_index[index]:
        return by_index[index]
    raise ValueError(f"Unable to resolve canonical English suit name for {suit['name']!r}")


def _validate_suit(suit: dict[str, Any]) -> None:
    if not isinstance(suit, dict):
        raise ValueError("Invalid suit: expected a mapping")
    if "name" not in suit:
        raise ValueError("Missing required field: 'suit.name'")
    if "cards" not in suit:
        raise ValueError("Missing required field: 'suit.cards'")
    if not isinstance(suit["name"], str):
        raise ValueError("Invalid suit.name: expected a string")
    if not isinstance(suit["cards"], list):
        raise ValueError("Invalid suit.cards: expected a list")


def _plan_suit_card_dirs(
    suit: dict[str, Any],
    index: int,
    edition_dir: Path,
    language: str,
    by_id: dict[str, str],
    by_index: list[str],
) -> list[Path]:
    _validate_suit(suit)
    source_name = _resolve_suit_source_name(suit, index, language, by_id, by_index)
    suit_name = safe_component(extract_suit_folder_name(source_name), "suit.name", r"[a-z0-9&_-]+")
    suit_dir = edition_dir / suit_name
    return [suit_dir / _validate_card_id(card) for card in suit["cards"]]


def scaffold_cards(data: dict[str, Any], source_dir: Path | None = None) -> None:
    _validate_meta(data)
    meta = data["meta"]
    edition, version, language = _parse_meta_components(meta)
    edition_dir = _build_edition_dir(meta)

    if "suits" not in data:
        raise ValueError("Missing required section: 'suits'")
    suits = data["suits"]
    if not isinstance(suits, list):
        raise ValueError("Invalid suits: expected a list")

    by_id: dict[str, str] = {}
    by_index: list[str] = []
    if language != "en":
        required_ids = {
            suit["id"].strip()
            for suit in suits
            if isinstance(suit, dict) and isinstance(suit.get("id"), str) and suit["id"].strip()
        }
        by_id, by_index = _load_canonical_suit_lookup(
            edition, version, source_dir or SOURCE_DIR, required_ids, len(suits)
        )

    planned_card_dirs: list[Path] = []
    for index, suit in enumerate(suits):
        planned_card_dirs.extend(_plan_suit_card_dirs(suit, index, edition_dir, language, by_id, by_index))

    for card_dir in planned_card_dirs:
        _write_card_files(card_dir)


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: scaffold_cards.py <path-to-cards-yaml>")
        sys.exit(1)

    try:
        cards_yaml_path = Path(sys.argv[1])
        data = yaml.safe_load(cards_yaml_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Invalid cards YAML: expected a mapping at the document root")
        scaffold_cards(data, source_dir=cards_yaml_path.resolve().parent)
        print("Done. The card folders have been created.")
    except FileNotFoundError:
        print(f"Error: file not found: {sys.argv[1]}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
