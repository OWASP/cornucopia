import unittest
from unittest.mock import patch
import argparse
import os
import logging
import re
import zipfile

import scripts.convert as c

c.convert_vars = c.ConvertVars()


if "unittest.util" in __import__("sys").modules:
    # Show full diff in self.assertEqual.
    __import__("sys").modules["unittest.util"]._MAX_LENGTH = 999999999


class TestMain(unittest.TestCase):
    def setUp(self) -> None:
        self.b = c.convert_vars.BASE_PATH
        c.convert_vars.BASE_PATH = os.sep.join([self.b, "tests", "test_files"])
        self.template_docx_file = os.sep.join(
            [
                c.convert_vars.BASE_PATH,
                "resources",
                "templates",
                "owasp_cornucopia_webapp_ver_guide_bridge_lang.odt",
            ]
        )
        self.args = ["-t", "bridge", "-lt", "guide", "-l", "en", "-v", "3.0", "-i", self.template_docx_file]
        self.argp = {
            "debug": False,
            "pdf": False,
            "edition": "webapp",
            "template": "bridge",
            "layout": "guide",
            "language": "en",
            "version": "3.0",
            "inputfile": self.template_docx_file,
            "outputfile": "",
        }
        self.mapping_file = os.sep.join(
            [
                c.convert_vars.BASE_PATH,
                "source",
                "webapp-mappings-3.0.yaml",
            ]
        )

        self.outputfile = os.sep.join(
            [
                c.convert_vars.BASE_PATH,
                "output",
                "owasp_cornucopia_webapp_3.0_guide_bridge_en.odt",
            ]
        )

    def tearDown(self) -> None:
        c.convert_vars.BASE_PATH = self.b

    def test_main(self):

        with patch.object(argparse, "ArgumentParser") as mock_parser:
            mock_parser.return_value.parse_args.return_value = argparse.Namespace(**self.argp)
            with self.assertLogs(logging.getLogger(), logging.INFO) as l6:
                with patch("sys.argv", self.args):
                    c.main()
            self.assertIn(
                f"INFO:root:New file saved: {self.outputfile}",
                l6.output,
            )


class TestWebappLeafletTemplates(unittest.TestCase):
    def test_every_text_token_exists_in_the_english_source(self) -> None:
        """A token without text in the source file is printed as it is on the leaflet."""
        yaml_files = c.get_files_from_of_type(os.path.join(c.convert_vars.BASE_PATH, "source"), "yaml")
        language_data = c.get_language_data(yaml_files, "en", "3.0", "webapp")
        source_ids = {s["id"] for p in language_data["paragraphs"] for s in p["sentences"]}

        for template in ("bridge", "tarot"):
            with self.subTest(template=template):
                file_name = f"owasp_cornucopia_webapp_ver_leaflet_{template}_lang.idml"
                tokens: set[str] = set()
                with zipfile.ZipFile(
                    os.path.join(c.convert_vars.BASE_PATH, "resources", "templates", file_name)
                ) as idml:
                    for name in idml.namelist():
                        if name.startswith("Stories/"):
                            tokens.update(re.findall(r"\$\{Common_(T\d+)}", idml.read(name).decode("utf-8")))

                self.assertTrue(tokens)
                self.assertEqual(set(), tokens - source_ids)


if __name__ == "__main__":
    unittest.main()
