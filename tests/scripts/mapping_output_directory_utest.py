"""Regression tests for the mapping converter's output directory handling."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml


class TestMappingOutputDirectory(unittest.TestCase):
    def test_new_output_directories_receive_both_mappings(self):
        script = Path(__file__).resolve().parents[2] / "scripts/convert_capec_map_to_asvs_map.py"
        for output in ("generated", "nested/generated", "existing", "legacy.yaml", "absolute"):
            with self.subTest(output=output), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                if output == "existing":
                    (root / output).mkdir()
                output_argument = str(root / output) if output == "absolute" else output
                expected_directory = root if output == "legacy.yaml" else root / output
                source = root / "input.yaml"
                source.write_text(
                    "suits:\n- cards:\n  - capec_map:\n      54:\n        owasp_asvs: ['1.1.1']\n",
                    encoding="utf-8",
                )
                result = subprocess.run(
                    [
                        sys.executable,
                        str(script),
                        "-i",
                        str(source),
                        "-o",
                        output_argument,
                        "-e",
                        "webapp",
                        "-v",
                        "3.0",
                        "--asvs-json",
                        str(root / "missing.json"),
                    ],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                capec = expected_directory / "webapp-capec-3.0.yaml"
                asvs = expected_directory / "webapp-asvs-3.0.yaml"
                self.assertTrue(capec.is_file(), result.stderr)
                self.assertTrue(asvs.is_file(), result.stderr)
                self.assertEqual(yaml.safe_load(capec.read_text()), {54: {"owasp_asvs": ["1.1.1"]}})
                self.assertEqual(yaml.safe_load(asvs.read_text()), {"1.1.1": {"capec_codes": ["54"]}})
                if output != "legacy.yaml":
                    self.assertFalse((root / "webapp-capec-3.0.yaml").exists())
                    self.assertFalse((root / "webapp-asvs-3.0.yaml").exists())
