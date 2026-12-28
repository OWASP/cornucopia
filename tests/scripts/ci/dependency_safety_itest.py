import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.ci.dependency_safety import validate_hex_lock


@unittest.skipUnless(shutil.which("elixir"), "Elixir is required for native lockfile validation")
class HexValidationIntegrationTest(unittest.TestCase):
    def test_supported_repository_lockfiles_validate_without_loading_project_code(self) -> None:
        repository = Path(__file__).resolve().parents[3]
        for filename in ("copi.owasp.org/mix.lock", "scripts/ci/vet-scanner/mix.lock"):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                lock = (repository / filename).read_bytes()
                validate_hex_lock(base64.b64encode(lock).decode(), root)
                self.assertEqual((root / "mix.lock").read_bytes(), lock)
                self.assertTrue(json.loads((root / "dependencies.json").read_text(encoding="utf-8")))
                self.assertFalse((root / "mix.exs").exists())

    def test_registry_and_git_sources_are_distinguished_without_loading_project_code(self) -> None:
        for lock, sources in [
            ('%{"registry": {:hex, :registry, "1.0", "checksum", [:mix], [], "hexpm", "checksum"}}', set()),
            ('%{"git_dep": {:git, "https://example.test/repo", "sha", []}}', {"git_dep"}),
            ('%{"private": {:hex, :private, "1.0", "checksum", [:mix], [], "private", "checksum"}}', {"private"}),
        ]:
            with self.subTest(lock=lock), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                result = validate_hex_lock(base64.b64encode(lock.encode()).decode(), root)
                self.assertEqual(set(result), sources)
                self.assertEqual((root / "mix.lock").read_text(encoding="utf-8"), lock)
                dependencies = json.loads((root / "dependencies.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    dependencies,
                    [{"name": "registry", "package": "registry", "version": "1.0"}] if not sources else [],
                )
                self.assertFalse((root / "mix.exs").exists())

    def test_calls_interpolation_and_non_map_inputs_never_execute(self) -> None:
        payloads = [
            '%{example: File.write!("executed", "bad")}',
            '%{example: "#{File.write!("executed", "bad")}"}',
            "%{example: (fn -> :ok end).()}",
            '%{}; File.write!("executed", "bad")',
            "[]",
        ]
        for lock in payloads:
            with self.subTest(lock=lock), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with self.assertRaisesRegex(ValueError, "validation failed"):
                    validate_hex_lock(base64.b64encode(lock.encode()).decode(), root)
                self.assertFalse((root / "executed").exists())
                self.assertFalse((root / "mix.lock").exists())
