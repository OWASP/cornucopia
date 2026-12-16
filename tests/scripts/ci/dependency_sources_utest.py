import json
import unittest

from scripts.ci.dependency_sources import inspect_source, leaves


class DependencySourcesTest(unittest.TestCase):
    def test_registry_lock_and_pipfile(self) -> None:
        for filename, after in [
            (
                "package-lock.json",
                '{"packages":{"node_modules/pkg":{"resolved":"https://registry.npmjs.org/pkg/-/pkg-1.tgz",'
                '"integrity":"sha512-example"}}}',
            ),
            (
                "Pipfile",
                '[[source]]\nname="pypi"\nurl="https://pypi.org/simple"\nverify_ssl=true\n[packages]\nexample="==1.0"',
            ),
            ("requirements.txt", "example==1.0 \\\n --hash=sha256:" + "a" * 64),
        ]:
            with self.subTest(filename=filename):
                self.assertEqual(inspect_source({"filename": filename, "before": None, "after": after}), [])

    def test_non_registry_sources_and_registry_credentials_require_review(self) -> None:
        for value in [
            "git+https://github.com/x/y",
            "file:../local",
            "workspace:*",
            "npm:other@1",
            "x/y",
            "https://token@registry.npmjs.org/x",
        ]:
            with self.subTest(value=value):
                self.assertTrue(
                    inspect_source(
                        {
                            "filename": "package.json",
                            "before": '{"dependencies":{}}',
                            "after": json.dumps({"dependencies": {"example": value}}),
                        }
                    )
                )
        self.assertTrue(
            inspect_source(
                {"filename": "requirements.txt", "before": "", "after": "example @ https://evil.test/pkg.whl"}
            )
        )
        self.assertTrue(inspect_source({"filename": "requirements.txt", "before": "", "after": "-r other.txt"}))

    def test_metadata_changes_require_review_but_unchanged_sources_do_not_repeat(self) -> None:
        old = {"scripts": {"install": "old"}, "dependencies": {"local": "file:../local", "public": "1.0"}}
        new = {**old, "dependencies": {**old["dependencies"], "public": "1.1"}}
        self.assertEqual(
            inspect_source({"filename": "package.json", "before": json.dumps(old), "after": json.dumps(new)}), []
        )
        new["scripts"] = {"install": "changed"}
        self.assertTrue(
            inspect_source({"filename": "package.json", "before": json.dumps(old), "after": json.dumps(new)})
        )

    def test_yaml_tags_aliases_and_unsupported_formats_fail_closed(self) -> None:
        for filename, after in [
            ("pnpm-lock.yaml", "x: !!python/object/apply:os.system ['bad']"),
            ("pnpm-lock.yaml", "x: &x [*x]"),
            ("yarn.lock", "anything"),
            (".npmrc", "registry=https://evil.test"),
            ("Pipfile", "not valid toml"),
        ]:
            with self.subTest(filename=filename, after=after):
                self.assertTrue(inspect_source({"filename": filename, "before": None, "after": after}))

    def test_pnpm_and_python_sources_are_reviewed_separately(self) -> None:
        for filename, after in [
            (
                "pnpm-lock.yaml",
                "importers:\n  .:\n    dependencies:\n      example:\n        specifier: link:../other\n",
            ),
            ("uv.lock", '[[package]]\nname="example"\nsource={git="https://github.com/x/y"}'),
            ("Pipfile.lock", '{"default":{"example":{"path":"../other"}}}'),
        ]:
            self.assertTrue(inspect_source({"filename": filename, "before": None, "after": after}))

    def test_pip_index_options_and_limits_fail_closed(self) -> None:
        self.assertEqual(
            inspect_source(
                {
                    "filename": "requirements.txt",
                    "before": None,
                    "after": "# comment\n\n--index-url https://pypi.org/simple\n--require-hashes\nexample==1.0",
                }
            ),
            [],
        )
        self.assertTrue(
            inspect_source(
                {
                    "filename": "requirements.txt",
                    "before": None,
                    "after": "--index-url https://evil.test/simple",
                }
            )
        )
        with self.assertRaises(ValueError):
            leaves(None, tuple("deep" for _ in range(51)))
        with self.assertRaises(ValueError):
            inspect_source({"filename": None, "before": None, "after": ""})

    def test_updating_a_private_dependency_requires_review_even_when_its_source_is_unchanged(self) -> None:
        before = {"default": {"example": {"version": "==1.0", "index": "private"}}}
        after = {"default": {"example": {"version": "==1.1", "index": "private"}}}
        self.assertTrue(
            inspect_source(
                {
                    "filename": "Pipfile.lock",
                    "before": json.dumps(before),
                    "after": json.dumps(after),
                }
            )
        )


if __name__ == "__main__":
    unittest.main()
