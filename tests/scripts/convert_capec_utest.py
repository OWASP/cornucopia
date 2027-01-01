#!/usr/bin/env python3
import unittest
from unittest.mock import patch, mock_open, MagicMock
import argparse
import json
import logging
from pathlib import Path
import yaml

import scripts.convert_capec as capec

capec.convert_vars = capec.ConvertVars()


if "unittest.util" in __import__("sys").modules:
    # Show full diff in self.assertEqual.
    __import__("sys").modules["unittest.util"]._MAX_LENGTH = 999999999


class TestFileHandleClosure(unittest.TestCase):
    """Ensure CAPEC page generators close file handles on errors"""

    def setUp(self):
        self.mock_output_path = Path("/fake/output")
        capec.convert_vars.args = argparse.Namespace(output_path=self.mock_output_path)

    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_close_on_error(self, mock_create_folder, mock_file):
        handle = mock_file()
        # first write succeeds, second write throws
        handle.write.side_effect = [None, ValueError("oops")]

        # Minimal data causing one pattern entry
        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {"Attack_Pattern": [{"_ID": "1", "_Name": "foo", "Description": "bar"}]},
                "Categories": {"Category": []},
            }
        }
        capec_to_asvs_map = {}
        asvs_map = {"Requirements": []}
        with self.assertRaises(ValueError):
            capec.create_capec_pages(test_data, capec_to_asvs_map, asvs_map, "5.0")

        self.assertTrue(handle.close.called)


class TestParseDescription(unittest.TestCase):
    def test_parse_description_with_dict_and_text(self):
        """Test parsing description with __text field in dict"""
        description = {"Description": {"p": {"__text": "This is a test description"}}}
        result = capec.parse_description(description)
        self.assertEqual(result, "This is a test description")

    def test_parse_description_with_list_of_paragraphs(self):
        """Test parsing description with list of paragraphs"""
        description = {
            "Description": {
                "p": [{"__text": "First paragraph"}, {"__text": "Second paragraph"}, {"__text": "Third paragraph"}]
            }
        }
        result = capec.parse_description(description)
        self.assertEqual(result, "First paragraph Second paragraph Third paragraph")

    def test_parse_description_with_mixed_list(self):
        """Test parsing description with mixed list content"""
        description = {
            "Description": {"p": [{"__text": "First paragraph"}, "Plain string", {"__text": "Third paragraph"}]}
        }
        result = capec.parse_description(description)
        self.assertEqual(result, "First paragraph Plain string Third paragraph")

    def test_parse_description_simple_string(self):
        """Test parsing simple string description"""
        description = "Simple description text"
        result = capec.parse_description(description)
        self.assertEqual(result, "Simple description text")

    def test_parse_description_empty_dict(self):
        """Test parsing empty dict"""
        description = {}
        result = capec.parse_description(description)
        self.assertEqual(result, "{}")

    def test_parse_description_with_direct_paragraph_dict(self):
        """Test parsing the CAPEC JSON shape where the paragraph sits directly under p"""
        description = {"p": {"__prefix": "xhtml", "__text": "Single paragraph description"}}
        result = capec.parse_description(description)
        self.assertEqual(result, "Single paragraph description")

    def test_parse_description_with_direct_paragraph_list(self):
        """Test parsing the CAPEC JSON shape where a list of paragraphs sits directly under p"""
        description = {
            "p": [
                {"__prefix": "xhtml", "__text": "First paragraph"},
                {"__prefix": "xhtml", "__text": "Second paragraph"},
            ]
        }
        result = capec.parse_description(description)
        self.assertEqual(result, "First paragraph Second paragraph")

    def test_parse_description_with_bold_paragraph(self):
        """Test parsing a paragraph whose text is nested inside bold markup"""
        description = {
            "p": [
                {"__prefix": "xhtml", "__text": "First paragraph"},
                {"b": {"__prefix": "xhtml", "__text": "Bold paragraph"}, "__prefix": "xhtml"},
            ]
        }
        result = capec.parse_description(description)
        self.assertEqual(result, "First paragraph Bold paragraph")

    def test_parse_description_none_value(self):
        """Test parsing None value"""
        description = None
        result = capec.parse_description(description)
        self.assertEqual(result, "None")


class TestValidateJsonData(unittest.TestCase):
    def test_validate_json_data_valid(self):
        """Test validation with valid data structure"""
        data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {"Attack_Pattern": [{"_ID": "1", "_Name": "Test Pattern"}]},
                "Categories": {
                    "Category": [
                        {
                            "_ID": "152",
                            "_Name": "Inject Unexpected Items",
                            "Summary": "Attack patterns within this category focus on the ability to control or "
                            "disrupt the behavior of a target either through crafted data submitted via an interface"
                            " for data input, or the installation and execution of malicious code on the target"
                            " system. The former happens when an adversary adds material to their input that is"
                            " interpreted by the application causing the targeted application to perform steps"
                            " unintended by the application manager or causing the application to enter an "
                            "unstable state. Attacks of this type differ from Data Structure Attacks in that the"
                            " latter attacks subvert the underlying structures that hold user-provided data, either"
                            " pre-empting interpretation of the input (in the case of Buffer Overflows) or resulting"
                            " in values that the targeted application is unable to handle correctly (in the case of "
                            "Integer Overflows). In Injection attacks, the input is interpreted by the application, "
                            "but the attacker has included instructions to the interpreting functions that the target"
                            " application then follows.",
                        }
                    ]
                },
            }
        }
        result = capec.validate_json_data(data)
        self.assertTrue(result)

    def test_validate_json_data_no_data(self):
        """Test validation with no data"""
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(None)
        self.assertFalse(result)
        self.assertIn("No data provided", log.output[0])

    def test_validate_json_data_missing_catalog(self):
        """Test validation missing Attack_Pattern_Catalog"""
        data = {"some_other_key": {}}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("Missing 'Attack_Pattern_Catalog' key", log.output[0])

    def test_validate_json_data_catalog_not_dict(self):
        """Test validation when Attack_Pattern_Catalog is not a dict"""
        data = {"Attack_Pattern_Catalog": "not a dict"}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("'Attack_Pattern_Catalog' is not a dictionary", log.output[0])

    def test_validate_json_data_missing_attack_patterns(self):
        """Test validation missing Attack_Patterns"""
        data = {"Attack_Pattern_Catalog": {"some_other_key": {}}}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("Missing 'Attack_Patterns' key", log.output[0])

    def test_validate_json_data_attack_patterns_not_dict(self):
        """Test validation when Attack_Patterns is not a dict"""
        data = {"Attack_Pattern_Catalog": {"Attack_Patterns": "not a dict"}}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("'Attack_Patterns' is not a dictionary", log.output[0])

    def test_validate_json_data_missing_attack_pattern(self):
        """Test validation missing Attack_Pattern"""
        data = {"Attack_Pattern_Catalog": {"Attack_Patterns": {"some_other_key": []}}}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("Missing 'Attack_Pattern' key", log.output[0])

    def test_validate_json_data_attack_pattern_not_list(self):
        """Test validation when Attack_Pattern is not a list"""
        data = {"Attack_Pattern_Catalog": {"Attack_Patterns": {"Attack_Pattern": "not a list"}}}
        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.validate_json_data(data)
        self.assertFalse(result)
        self.assertIn("'Attack_Pattern' is not a list", log.output[0])


class TestLoadJsonFile(unittest.TestCase):
    def test_load_json_file_valid(self):
        """Test loading valid JSON file"""
        test_data = {"test": "data"}
        mock_file = mock_open(read_data=json.dumps(test_data))

        with patch("builtins.open", mock_file):
            with patch("json.load", return_value=test_data):
                result = capec.load_json_file(Path("/test/file.json"))

        self.assertEqual(result, test_data)

    def test_load_json_file_not_found(self):
        """Test loading non-existent file"""
        with patch("builtins.open", side_effect=FileNotFoundError("File not found")):
            with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
                result = capec.load_json_file(Path("/nonexistent/file.json"))

        self.assertEqual(result, {})
        self.assertIn("Error while loading JSON file", log.output[0])

    def test_load_json_file_invalid_json(self):
        """Test loading invalid JSON file"""
        mock_file = mock_open(read_data="invalid json content {")

        with patch("builtins.open", mock_file):
            with patch("json.load", side_effect=json.JSONDecodeError("Invalid", "doc", 0)):
                with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
                    result = capec.load_json_file(Path("/test/file.json"))

        self.assertEqual(result, {})
        self.assertIn("Error while loading JSON file", log.output[0])


class TestParseArguments(unittest.TestCase):
    def test_parse_arguments_defaults(self):
        """Test parsing arguments with defaults"""
        args = capec.parse_arguments([])
        self.assertEqual(args.output_path, capec.ConvertVars.DEFAULT_OUTPUT_PATH)
        self.assertEqual(args.input_path, capec.ConvertVars.DEFAULT_INPUT_PATH)
        self.assertFalse(args.debug)

    def test_parse_arguments_custom_output(self):
        """Test parsing arguments with custom output path"""
        args = capec.parse_arguments(["-o", "custom/output"])
        self.assertEqual(args.output_path, "custom/output")

    def test_parse_arguments_custom_input(self):
        """Test parsing arguments with custom input path"""
        args = capec.parse_arguments(["-i", "custom/input.json"])
        self.assertEqual(args.input_path, "custom/input.json")

    def test_parse_arguments_debug_flag(self):
        """Test parsing arguments with debug flag"""
        args = capec.parse_arguments(["-d"])
        self.assertTrue(args.debug)

    def test_parse_arguments_all_options(self):
        """Test parsing arguments with all options"""
        args = capec.parse_arguments(
            [
                "-o",
                "custom/output",
                "-i",
                "custom/input.json",
                "-am",
                "custom/asvs.json",
                "-ca",
                "custom/capec.yaml",
                "-av",
                "5.0",
                "-d",
            ]
        )
        self.assertEqual(args.output_path, "custom/output")
        self.assertEqual(args.input_path, "custom/input.json")
        self.assertEqual(args.asvs_mapping, "custom/asvs.json")
        self.assertEqual(args.capec_to_asvs, "custom/capec.yaml")
        self.assertEqual(args.asvs_version, "5.0")
        self.assertTrue(args.debug)


class TestCreateFolder(unittest.TestCase):
    @patch("os.makedirs")
    def test_create_folder_new(self, mock_makedirs):
        """Test creating a new folder"""
        test_path = Path("/test/folder")
        capec.create_folder(test_path)
        mock_makedirs.assert_called_once_with(test_path, exist_ok=True)

    @patch("os.makedirs")
    def test_create_folder_exists(self, mock_makedirs):
        """Test creating a folder that already exists"""
        test_path = Path("/existing/folder")
        capec.create_folder(test_path)
        mock_makedirs.assert_called_once_with(test_path, exist_ok=True)

    @patch("os.makedirs")
    def test_create_folder_nested(self, mock_makedirs):
        """Test creating nested folders"""
        test_path = Path("/level1/level2/level3")
        capec.create_folder(test_path)
        mock_makedirs.assert_called_once_with(test_path, exist_ok=True)

    @patch("os.makedirs")
    def test_create_folder_error(self, mock_makedirs):
        """Test error handling when creating folder fails"""
        test_path = Path("/test/folder")
        mock_makedirs.side_effect = OSError("Permission denied")

        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            capec.create_folder(test_path)

        self.assertIn("Error while creating folder", log.output[0])


class TestEmptyFolder(unittest.TestCase):
    @patch("shutil.rmtree")
    def test_empty_folder_with_files(self, mock_rmtree):
        """Test emptying a folder with files"""
        test_path = Path("/test/folder")
        capec.empty_folder(test_path)
        mock_rmtree.assert_called_once_with(test_path)

    @patch("shutil.rmtree")
    def test_empty_folder_with_subfolders(self, mock_rmtree):
        """Test emptying a folder with subfolders"""
        test_path = Path("/test/folder")
        capec.empty_folder(test_path)
        mock_rmtree.assert_called_once_with(test_path)

    @patch("shutil.rmtree")
    def test_empty_folder_nonexistent(self, mock_rmtree):
        """Test emptying a non-existent folder"""
        test_path = Path("/nonexistent/folder")
        mock_rmtree.side_effect = FileNotFoundError("Folder not found")

        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            capec.empty_folder(test_path)

        self.assertIn("Error while emptying folder", log.output[0])

    @patch("shutil.rmtree")
    def test_empty_folder_permission_error(self, mock_rmtree):
        """Test emptying a folder with permission error"""
        test_path = Path("/test/folder")
        mock_rmtree.side_effect = PermissionError("Permission denied")

        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            capec.empty_folder(test_path)

        self.assertIn("Error while emptying folder", log.output[0])


class TestCreateCapecPages(unittest.TestCase):
    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_single_pattern(self, mock_create_folder, mock_file):
        """Test creating CAPEC pages for a single attack pattern"""
        # Setup
        test_output_path = Path("/test/output")
        capec.convert_vars.args = argparse.Namespace(
            output_path=test_output_path, input_path=Path("dummy.json"), debug=False
        )

        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {
                    "Attack_Pattern": [
                        {"_ID": "123", "_Name": "Test Attack Pattern", "Description": "This is a test description"}
                    ]
                },
                "Categories": {
                    "Category": [
                        {
                            "_ID": "152",
                            "_Name": "Inject Unexpected Items",
                            "Summary": "Attack patterns within this category focus on the ability to control or "
                            "disrupt the behavior of a target either through crafted data submitted via an interface"
                            " for data input, or the installation and execution of malicious code on the target"
                            " system. The former happens when an adversary adds material to their input that is"
                            " interpreted by the application causing the targeted application to perform steps"
                            " unintended by the application manager or causing the application to enter an "
                            "unstable state. Attacks of this type differ from Data Structure Attacks in that the"
                            " latter attacks subvert the underlying structures that hold user-provided data, either"
                            " pre-empting interpretation of the input (in the case of Buffer Overflows) or resulting"
                            " in values that the targeted application is unable to handle correctly (in the case of "
                            "Integer Overflows). In Injection attacks, the input is interpreted by the application, "
                            "but the attacker has included instructions to the interpreting functions that the target"
                            " application then follows.",
                        }
                    ]
                },
            }
        }

        test_asvs_map = {"Requirements": []}
        test_capec_to_asvs_map = {}

        with patch.object(Path, "parent") as mock_parent:
            mock_parent.resolve.return_value = Path("/mock/directory")
            capec.create_capec_pages(test_data, test_capec_to_asvs_map, test_asvs_map, "5.0")

        # Verify create_folder was called
        mock_create_folder.assert_called()

        # Verify file was opened for writing
        mock_file.assert_called()

        # Get the written content
        handle = mock_file()
        written_content = "".join(call.args[0] for call in handle.write.call_args_list)

        # Verify content
        self.assertIn("CAPEC™ 123: Test Attack Pattern", written_content)
        self.assertIn("## Description", written_content)
        self.assertIn("This is a test description", written_content)
        self.assertIn("Source: [CAPEC™ 123](https://capec.mitre.org/data/definitions/123.html)", written_content)
        # ensure file closed
        self.assertTrue(handle.close.called)

    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_multiple_patterns(self, mock_create_folder, mock_file):
        """Test creating CAPEC pages for multiple attack patterns"""
        # Setup
        test_output_path = Path("/test/output")
        capec.convert_vars.args = argparse.Namespace(
            output_path=test_output_path, input_path=Path("dummy.json"), debug=False
        )

        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {
                    "Attack_Pattern": [
                        {"_ID": "1", "_Name": "First Pattern", "Description": "First description"},
                        {"_ID": "2", "_Name": "Second Pattern", "Description": "Second description"},
                    ]
                },
                "Categories": {
                    "Category": [
                        {
                            "_ID": "152",
                            "_Name": "Inject Unexpected Items",
                            "Summary": "Attack patterns within this category focus on the ability to control or "
                            "disrupt the behavior of a target either through crafted data submitted via an interface"
                            " for data input, or the installation and execution of malicious code on the target"
                            " system. The former happens when an adversary adds material to their input that is"
                            " interpreted by the application causing the targeted application to perform steps"
                            " unintended by the application manager or causing the application to enter an "
                            "unstable state. Attacks of this type differ from Data Structure Attacks in that the"
                            " latter attacks subvert the underlying structures that hold user-provided data, either"
                            " pre-empting interpretation of the input (in the case of Buffer Overflows) or resulting"
                            " in values that the targeted application is unable to handle correctly (in the case of "
                            "Integer Overflows). In Injection attacks, the input is interpreted by the application, "
                            "but the attacker has included instructions to the interpreting functions that the target"
                            " application then follows.",
                        }
                    ]
                },
            }
        }

        test_asvs_map = {"Requirements": []}
        test_capec_to_asvs_map = {}

        with patch.object(Path, "parent") as mock_parent:
            mock_parent.resolve.return_value = Path("/mock/directory")
            capec.create_capec_pages(test_data, test_capec_to_asvs_map, test_asvs_map, "5.0")

        # Verify create_folder was called twice (once for each pattern)
        self.assertEqual(mock_create_folder.call_count, 3)

        # Verify file was opened twice
        self.assertEqual(mock_file.call_count, 3)

    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_complex_description(self, mock_create_folder, mock_file):
        """Test creating CAPEC pages with complex description format"""
        # Setup
        test_output_path = Path("/test/output")
        capec.convert_vars.args = argparse.Namespace(
            output_path=test_output_path, input_path=Path("dummy.json"), debug=False
        )

        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {
                    "Attack_Pattern": [
                        {
                            "_ID": "456",
                            "_Name": "Complex Pattern",
                            "Description": {"Description": {"p": {"__text": "Complex description text"}}},
                        }
                    ]
                },
                "Categories": {
                    "Category": [
                        {
                            "_ID": "152",
                            "_Name": "Inject Unexpected Items",
                            "Summary": "Attack patterns within this category focus on the ability to control or "
                            "disrupt the behavior of a target either through crafted data submitted via an interface"
                            " for data input, or the installation and execution of malicious code on the target"
                            " system. The former happens when an adversary adds material to their input that is"
                            " interpreted by the application causing the targeted application to perform steps"
                            " unintended by the application manager or causing the application to enter an "
                            "unstable state. Attacks of this type differ from Data Structure Attacks in that the"
                            " latter attacks subvert the underlying structures that hold user-provided data, either"
                            " pre-empting interpretation of the input (in the case of Buffer Overflows) or resulting"
                            " in values that the targeted application is unable to handle correctly (in the case of "
                            "Integer Overflows). In Injection attacks, the input is interpreted by the application, "
                            "but the attacker has included instructions to the interpreting functions that the target"
                            " application then follows.",
                        }
                    ]
                },
            }
        }

        test_asvs_map = {"Requirements": []}
        test_capec_to_asvs_map = {}

        with patch.object(Path, "parent") as mock_parent:
            mock_parent.resolve.return_value = Path("/mock/directory")
            capec.create_capec_pages(test_data, test_capec_to_asvs_map, test_asvs_map, "5.0")

        # Get the written content
        handle = mock_file()
        written_content = "".join(call.args[0] for call in handle.write.call_args_list)

        # Verify complex description was parsed
        self.assertIn("Complex description text", written_content)

    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_resolves_relative_output_path_from_cwd(self, mock_create_folder, mock_file):
        """Relative output paths must be resolved from the current working directory, not the script directory"""
        relative_output_path = Path("relative/output")
        capec.convert_vars.args = argparse.Namespace(
            output_path=relative_output_path, input_path=Path("dummy.json"), debug=False
        )
        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {
                    "Attack_Pattern": [{"_ID": "123", "_Name": "Test Pattern", "Description": "Test description"}]
                },
                "Categories": {"Category": []},
            }
        }

        capec.create_capec_pages(test_data, {}, {"Requirements": []}, "5.0")

        mock_create_folder.assert_called_once_with(relative_output_path / "123")
        mock_file.assert_called_once_with(relative_output_path / "123" / "index.md", "w", encoding="utf-8")


class TestSetLogging(unittest.TestCase):
    @patch("logging.basicConfig")
    @patch("logging.getLogger")
    def test_set_logging_debug(self, mock_get_logger, mock_basic_config):
        """Test setting logging to debug level"""
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger

        capec.convert_vars.args = argparse.Namespace(debug=True)
        capec.set_logging()

        mock_basic_config.assert_called_once()
        mock_logger.setLevel.assert_called_with(logging.DEBUG)

    @patch("logging.basicConfig")
    @patch("logging.getLogger")
    def test_set_logging_info(self, mock_get_logger, mock_basic_config):
        """Test setting logging to info level"""
        mock_logger = MagicMock()
        mock_get_logger.return_value = mock_logger

        capec.convert_vars.args = argparse.Namespace(debug=False)
        capec.set_logging()

        mock_basic_config.assert_called_once()
        mock_logger.setLevel.assert_called_with(logging.INFO)


class TestGetValidVersion(unittest.TestCase):
    def test_get_valid_version_valid(self):
        """Test get_valid_version with valid version"""
        result = capec.get_valid_version("5.0")
        self.assertEqual(result, "5.0")

    def test_get_valid_version_invalid(self):
        """Test get_valid_version with invalid version returns latest"""
        latest = capec.ConvertVars.LATEST_ASVS_VERSION_CHOICES[-1]
        result = capec.get_valid_version("invalid")
        self.assertEqual(result, latest)

    def test_get_valid_version_old_version(self):
        """Test get_valid_version with old version returns latest"""
        latest = capec.ConvertVars.LATEST_ASVS_VERSION_CHOICES[-1]
        result = capec.get_valid_version("4.0")
        self.assertEqual(result, latest)


class TestLoadCapecToAsvsMapping(unittest.TestCase):
    @patch("yaml.safe_load")
    @patch("builtins.open", new_callable=mock_open)
    def test_load_capec_to_asvs_mapping_valid(self, mock_file, mock_yaml_load):
        """Test loading valid CAPEC to ASVS mapping"""
        test_data = {1: {"owasp_asvs": ["V8.1.1", "V8.2.1"]}, 5: {"owasp_asvs": ["V1.2.9"]}}
        mock_yaml_load.return_value = test_data

        result = capec.load_capec_to_asvs_mapping(Path("test.yaml"))

        self.assertIsInstance(result, dict)
        self.assertIn(1, result)
        self.assertIn(5, result)
        self.assertEqual(result[1]["owasp_asvs"], ["V8.1.1", "V8.2.1"])
        self.assertEqual(result[5]["owasp_asvs"], ["V1.2.9"])

    def test_load_capec_to_asvs_mapping_file_not_found(self):
        """Test loading non-existent CAPEC to ASVS mapping"""
        with patch("builtins.open", side_effect=FileNotFoundError("File not found")):
            with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
                result = capec.load_capec_to_asvs_mapping(Path("nonexistent.yaml"))

        self.assertEqual(result, {})
        self.assertIn("Error loading YAML file", log.output[0])

    @patch("yaml.safe_load")
    @patch("builtins.open", new_callable=mock_open)
    def test_load_capec_to_asvs_mapping_invalid_yaml(self, mock_file, mock_yaml_load):
        """Test loading invalid YAML file"""
        mock_yaml_load.side_effect = yaml.YAMLError("Invalid YAML")

        with self.assertLogs(logging.getLogger(), logging.ERROR) as log:
            result = capec.load_capec_to_asvs_mapping(Path("invalid.yaml"))

        self.assertEqual(result, {})
        self.assertIn("Error loading YAML file", log.output[0])


class TestCreateLinkList(unittest.TestCase):
    def test_create_link_list_with_requirements(self):
        """Test creating link list with ASVS requirements"""
        requirements = {"owasp_asvs": ["V8.1.1", "V8.2.1"]}
        asvs_map = {
            "Requirements": [
                {
                    "Ordinal": 8,
                    "Name": "Authorization",
                    "Items": [
                        {
                            "Ordinal": 1,
                            "Name": "General Authorization Design",
                            "Items": [{"Shortcode": "V8.1.1", "Text": "Test"}],
                        },
                        {"Ordinal": 2, "Name": "Operation Level", "Items": [{"Shortcode": "V8.2.1", "Text": "Test"}]},
                    ],
                }
            ]
        }

        result = capec.create_link_list(requirements, asvs_map, "5.0")

        self.assertIsInstance(result, str)
        self.assertGreater(len(result), 0)
        self.assertIn("[", result)
        self.assertIn("]", result)
        self.assertIn("/taxonomy/asvs-5.0/", result)
        self.assertIn("V8.1.1", result)
        self.assertIn(", ", result)  # Should have comma separator

    def test_create_link_list_sorts_ids_by_number(self):
        """Test that each part of an ASVS ID is compared as a number"""
        requirements = {"owasp_asvs": ["16.3.3", "8.2.10", "13.2.2", "8.2.9", "8.1.1"]}

        result = capec.create_link_list(requirements, {"Requirements": []}, "5.0")

        self.assertEqual(result, "8.1.1, 8.2.9, 8.2.10, 13.2.2, 16.3.3")

    def test_create_link_list_puts_unexpected_ids_last(self):
        """Test that an ID that is not made of numbers does not stop the conversion"""
        requirements = {"owasp_asvs": ["draft", "10.1.x", "V9.1.1", "16.3.3", "10.1.2", "2.1.1"]}

        result = capec.create_link_list(requirements, {"Requirements": []}, "5.0")

        self.assertEqual(result, "2.1.1, V9.1.1, 10.1.2, 16.3.3, 10.1.x, draft")

    def test_create_link_list_empty(self):
        """Test creating link list with no requirements"""
        requirements = {}
        asvs_map = {"Requirements": []}

        result = capec.create_link_list(requirements, asvs_map, "5.0")

        self.assertEqual(result, "")

    def test_create_link_list_empty_owasp_asvs(self):
        """Test creating link list with empty owasp_asvs list"""
        requirements = {"owasp_asvs": []}
        asvs_map = {"Requirements": []}

        result = capec.create_link_list(requirements, asvs_map, "5.0")

        self.assertEqual(result, "")


class TestCreatelink(unittest.TestCase):
    def test_createlink_found(self):
        """Test creating link for found shortcode"""
        asvs_map = {
            "Requirements": [
                {
                    "Ordinal": 8,
                    "Name": "Authorization",
                    "Items": [
                        {
                            "Ordinal": 1,
                            "Name": "General Authorization Design",
                            "Items": [{"Shortcode": "V8.1.1", "Text": "Test requirement"}],
                        }
                    ],
                }
            ]
        }

        result = capec.createlink(asvs_map, "V8.1.1", "5.0")

        self.assertIn("V8.1.1", result)
        self.assertIn("/taxonomy/asvs-5.0/", result)
        self.assertIn("08-authorization", result)
        self.assertIn("01-general-authorization-design", result)

    def test_createlink_not_found(self):
        """Test creating link for not found shortcode"""
        asvs_map = {"Requirements": []}

        result = capec.createlink(asvs_map, "V99.99.99", "5.0")

        # Should return the shortcode itself
        self.assertEqual(result, "V99.99.99")

    def test_createlink_no_prefix_collision(self):
        """Exact equality check: V1.1.1 must not match V1.1.10 or V1.1.11."""
        asvs_map = {
            "Requirements": [
                {
                    "Ordinal": 1,
                    "Name": "Architecture",
                    "Items": [
                        {
                            "Ordinal": 1,
                            "Name": "Secure Design",
                            "Items": [
                                {"Shortcode": "V1.1.10", "Text": "Req ten"},
                                {"Shortcode": "V1.1.11", "Text": "Req eleven"},
                                {"Shortcode": "V1.1.1", "Text": "Req one"},
                            ],
                        }
                    ],
                }
            ]
        }

        # Looking up the shorter code must return a link anchored to V1.1.1, not V1.1.10
        result = capec.createlink(asvs_map, "V1.1.1", "5.0")

        self.assertIn("#V1.1.1)", result)
        self.assertNotIn("#V1.1.10)", result)
        self.assertNotIn("#V1.1.11)", result)

    def test_createlink_exact_match_multi_digit(self):
        """Looking up V1.1.10 must match V1.1.10 exactly, not V1.1.1."""
        asvs_map = {
            "Requirements": [
                {
                    "Ordinal": 1,
                    "Name": "Architecture",
                    "Items": [
                        {
                            "Ordinal": 1,
                            "Name": "Secure Design",
                            "Items": [
                                {"Shortcode": "V1.1.1", "Text": "Req one"},
                                {"Shortcode": "V1.1.10", "Text": "Req ten"},
                            ],
                        }
                    ],
                }
            ]
        }

        result = capec.createlink(asvs_map, "V1.1.10", "5.0")

        self.assertIn("#V1.1.10)", result)
        self.assertNotIn("#V1.1.1)", result.replace("#V1.1.10)", ""))

    def test_createlink_empty_shortcode(self):
        """Empty shortcode returns empty string."""
        asvs_map = {"Requirements": []}

        result = capec.createlink(asvs_map, "", "5.0")

        self.assertEqual(result, "")


class TestHasNoAsvsMapping(unittest.TestCase):
    def test_has_no_asvs_mapping_exists(self):
        """Test checking ASVS mapping when it exists"""
        capec_to_asvs_map = {1: {"owasp_asvs": ["V8.1.1", "V8.2.1"]}}

        result = capec.has_no_asvs_mapping(1, capec_to_asvs_map)

        self.assertFalse(result)

    def test_has_no_asvs_mapping_not_exists(self):
        """Test checking ASVS mapping when it doesn't exist"""
        capec_to_asvs_map = {}

        result = capec.has_no_asvs_mapping(999, capec_to_asvs_map)

        self.assertTrue(result)

    def test_has_no_asvs_mapping_empty_list(self):
        """Test checking ASVS mapping when list is empty"""
        capec_to_asvs_map = {1: {"owasp_asvs": []}}

        result = capec.has_no_asvs_mapping(1, capec_to_asvs_map)

        self.assertTrue(result)


class TestCapecPagesWithAsvsMapping(unittest.TestCase):
    @patch("builtins.open", new_callable=mock_open)
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_with_asvs_mapping(self, mock_create_folder, mock_file):
        """Test creating CAPEC pages with ASVS mappings"""
        test_output_path = Path("/test/output")
        capec.convert_vars.args = argparse.Namespace(
            output_path=test_output_path, input_path=Path("dummy.json"), debug=False
        )

        test_data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {
                    "Attack_Pattern": [{"_ID": "1", "_Name": "Test Pattern", "Description": "Test description"}]
                },
                "Categories": {
                    "Category": [
                        {
                            "_ID": "152",
                            "_Name": "Inject Unexpected Items",
                            "Summary": "Attack patterns within this category focus on the ability to control or "
                            "disrupt the behavior of a target either through crafted data submitted via an interface"
                            " for data input, or the installation and execution of malicious code on the target"
                            " system. The former happens when an adversary adds material to their input that is"
                            " interpreted by the application causing the targeted application to perform steps"
                            " unintended by the application manager or causing the application to enter an "
                            "unstable state. Attacks of this type differ from Data Structure Attacks in that the"
                            " latter attacks subvert the underlying structures that hold user-provided data, either"
                            " pre-empting interpretation of the input (in the case of Buffer Overflows) or resulting"
                            " in values that the targeted application is unable to handle correctly (in the case of "
                            "Integer Overflows). In Injection attacks, the input is interpreted by the application, "
                            "but the attacker has included instructions to the interpreting functions that the target"
                            " application then follows.",
                        }
                    ]
                },
            }
        }

        test_capec_to_asvs_map = {1: {"owasp_asvs": ["V8.1.1", "V8.2.1"]}}

        test_asvs_map = {
            "Requirements": [
                {
                    "Ordinal": 8,
                    "Name": "Authorization",
                    "Items": [
                        {"Ordinal": 1, "Name": "General Design", "Items": [{"Shortcode": "V8.1.1"}]},
                        {"Ordinal": 2, "Name": "Operation Level", "Items": [{"Shortcode": "V8.2.1"}]},
                    ],
                }
            ]
        }

        with patch.object(Path, "parent") as mock_parent:
            mock_parent.resolve.return_value = Path("/mock/directory")
            capec.create_capec_pages(test_data, test_capec_to_asvs_map, test_asvs_map, "5.0")

        handle = mock_file()
        written_content = "".join(call.args[0] for call in handle.write.call_args_list)

        # Verify ASVS section is included
        self.assertIn("## Related ASVS Requirements", written_content)
        self.assertIn("ASVS (5.0):", written_content)
        self.assertIn("V8.1.1", written_content)


class TestConvertCapecEdgeCases(unittest.TestCase):

    # -------- create_capec_pages --------

    @patch("scripts.convert_capec.has_no_asvs_mapping", return_value=False)
    @patch("scripts.convert_capec.create_link_list", return_value="link")
    @patch("scripts.convert_capec.parse_description", return_value="desc")
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_category_with_mapping(self, mock_folder, mock_desc, mock_link, mock_no_map):
        data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {"Attack_Pattern": []},
                "Categories": {"Category": [{"_ID": "1", "_Name": "Test", "Summary": "sum"}]},
            }
        }

        capec_to_asvs_map = {1: {"v": ["1"]}}
        asvs_map = {}

        with patch("scripts.convert_capec.open", mock_open()):
            with patch("scripts.convert_capec.convert_vars.args", type("x", (), {"output_path": "out"})):
                capec.create_capec_pages(data, capec_to_asvs_map, asvs_map, "5.0")

    @patch("scripts.convert_capec.has_no_asvs_mapping", return_value=True)
    @patch("scripts.convert_capec.parse_description", return_value="desc")
    @patch("scripts.convert_capec.create_folder")
    def test_create_capec_pages_no_mapping(self, mock_folder, mock_desc, mock_no_map):
        data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {"Attack_Pattern": [{"_ID": "1", "_Name": "Test", "Description": "d"}]},
                "Categories": {"Category": []},
            }
        }

        with patch("scripts.convert_capec.open", mock_open()):
            with patch("scripts.convert_capec.convert_vars.args", type("x", (), {"output_path": "out"})):
                capec.create_capec_pages(data, {}, {}, "5.0")

    # -------- main --------

    @patch("scripts.convert_capec.parse_arguments")
    @patch("scripts.convert_capec.load_json_file", return_value=None)
    @patch("scripts.convert_capec.set_logging")
    def test_main_invalid_data(self, mock_set_logging, mock_load, mock_parse):

        mock_parse.return_value = type(
            "x",
            (),
            {
                "input_path": "a",
                "asvs_mapping": "b",
                "capec_to_asvs": "c",
                "output_path": "out",
                "asvs_version": "5.0",
                "yes": False,
            },
        )

        capec.main()

    @patch("scripts.convert_capec.create_capec_pages")
    @patch("scripts.convert_capec.load_capec_to_asvs_mapping", return_value={1: {}})
    @patch("scripts.convert_capec.validate_json_data", return_value=True)
    @patch("scripts.convert_capec.load_json_file", side_effect=[{"a": 1}, {"b": 2}])
    @patch("scripts.convert_capec.parse_arguments")
    @patch("scripts.convert_capec.set_logging")
    def test_main_success(self, mock_log, mock_parse, mock_load, mock_validate, mock_map, mock_create):
        mock_parse.return_value = type(
            "x",
            (),
            {
                "input_path": "a",
                "asvs_mapping": "b",
                "capec_to_asvs": "c",
                "output_path": "out",
                "asvs_version": "5.0",
                "yes": False,
            },
        )

        capec.main()
        mock_create.assert_called()

    def test_main_prompts_and_proceeds_for_yes_answers(self) -> None:
        import tempfile
        from pathlib import Path

        for answer in ("y", "Y", "yes", "YES"):
            with self.subTest(answer=answer):
                with tempfile.TemporaryDirectory() as tmpdir:
                    output_dir = Path(tmpdir)
                    (output_dir / "existing.txt").write_text("keep")
                    mock_args = type(
                        "x",
                        (),
                        {
                            "input_path": "a",
                            "asvs_mapping": "b",
                            "capec_to_asvs": "c",
                            "output_path": str(output_dir),
                            "asvs_version": "5.0",
                            "yes": False,
                        },
                    )
                    with (
                        patch("scripts.convert_capec.parse_arguments", return_value=mock_args),
                        patch("scripts.convert_capec.set_logging"),
                        patch("scripts.convert_capec.shutil.rmtree") as mock_rmtree,
                        patch("scripts.convert_capec.create_folder") as mock_create_folder,
                        patch("scripts.convert_capec.load_json_file", side_effect=[{"a": 1}, {"b": 2}]),
                        patch("scripts.convert_capec.validate_json_data", return_value=True),
                        patch("scripts.convert_capec.load_capec_to_asvs_mapping", return_value={1: {}}),
                        patch("scripts.convert_capec.create_capec_pages") as mock_create_pages,
                        patch("builtins.input", return_value=answer) as mock_input,
                        patch("builtins.print") as mock_print,
                    ):
                        capec.main()

                    mock_print.assert_any_call(f"This will delete everything in: {output_dir.resolve()}")
                    mock_input.assert_called_once_with("Do you wish to proceed? [y/N]: ")
                    mock_rmtree.assert_called_once_with(output_dir)
                    mock_create_folder.assert_called_once_with(output_dir)
                    mock_create_pages.assert_called_once()

    def test_main_cancels_without_deleting_or_writing(self) -> None:
        import tempfile
        from pathlib import Path

        cases = [
            ("n", {"return_value": "n"}),
            ("no", {"return_value": "no"}),
            ("enter", {"return_value": ""}),
            ("invalid", {"return_value": "maybe"}),
            ("eof", {"side_effect": EOFError}),
        ]
        for label, input_kwargs in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    output_dir = Path(tmpdir)
                    (output_dir / "existing.txt").write_text("keep")
                    mock_args = type(
                        "x",
                        (),
                        {
                            "input_path": "a",
                            "asvs_mapping": "b",
                            "capec_to_asvs": "c",
                            "output_path": str(output_dir),
                            "asvs_version": "5.0",
                            "yes": False,
                        },
                    )
                    with (
                        patch("scripts.convert_capec.parse_arguments", return_value=mock_args),
                        patch("scripts.convert_capec.set_logging"),
                        patch("scripts.convert_capec.shutil.rmtree") as mock_rmtree,
                        patch("scripts.convert_capec.create_folder") as mock_create_folder,
                        patch("scripts.convert_capec.create_capec_pages") as mock_create_pages,
                        patch("builtins.input", **input_kwargs),
                        patch("builtins.print") as mock_print,
                    ):
                        with self.assertRaises(SystemExit) as cm:
                            capec.main()

                    self.assertEqual(cm.exception.code, 1)
                    mock_print.assert_any_call(f"This will delete everything in: {output_dir.resolve()}")
                    mock_print.assert_any_call("Cancelled. Nothing was deleted.")
                    mock_rmtree.assert_not_called()
                    mock_create_folder.assert_not_called()
                    mock_create_pages.assert_not_called()
                    self.assertTrue((output_dir / "existing.txt").exists())

    def test_main_skips_prompt_for_empty_or_new_folder(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            for output_dir in (Path(tmpdir), Path(tmpdir) / "missing"):
                with self.subTest(output_dir=str(output_dir)):
                    mock_args = type(
                        "x",
                        (),
                        {
                            "input_path": "a",
                            "asvs_mapping": "b",
                            "capec_to_asvs": "c",
                            "output_path": str(output_dir),
                            "asvs_version": "5.0",
                            "yes": False,
                        },
                    )
                    with (
                        patch("scripts.convert_capec.parse_arguments", return_value=mock_args),
                        patch("scripts.convert_capec.set_logging"),
                        patch("scripts.convert_capec.shutil.rmtree") as mock_rmtree,
                        patch("scripts.convert_capec.create_folder") as mock_create_folder,
                        patch("scripts.convert_capec.load_json_file", side_effect=[{"a": 1}, {"b": 2}]),
                        patch("scripts.convert_capec.validate_json_data", return_value=True),
                        patch("scripts.convert_capec.load_capec_to_asvs_mapping", return_value={1: {}}),
                        patch("scripts.convert_capec.create_capec_pages"),
                        patch("builtins.input") as mock_input,
                    ):
                        capec.main()

                    mock_input.assert_not_called()
                    mock_rmtree.assert_called_once_with(output_dir)
                    mock_create_folder.assert_called_once_with(output_dir)

    def test_main_skips_prompt_with_yes_flag(self) -> None:
        import tempfile
        from pathlib import Path

        for flag in ("-y", "--yes"):
            with self.subTest(flag=flag):
                with tempfile.TemporaryDirectory() as tmpdir:
                    output_dir = Path(tmpdir)
                    (output_dir / "existing.txt").write_text("keep")
                    with (
                        patch("sys.argv", ["convert_capec.py", "-o", str(output_dir), flag]),
                        patch("scripts.convert_capec.set_logging"),
                        patch("scripts.convert_capec.shutil.rmtree") as mock_rmtree,
                        patch("scripts.convert_capec.create_folder") as mock_create_folder,
                        patch("scripts.convert_capec.load_json_file", side_effect=[{"a": 1}, {"b": 2}]),
                        patch("scripts.convert_capec.validate_json_data", return_value=True),
                        patch("scripts.convert_capec.load_capec_to_asvs_mapping", return_value={1: {}}),
                        patch("scripts.convert_capec.create_capec_pages") as mock_create_pages,
                        patch("builtins.input") as mock_input,
                        patch("builtins.print") as mock_print,
                    ):
                        capec.main()

                    mock_input.assert_not_called()
                    mock_print.assert_not_called()
                    mock_rmtree.assert_called_once_with(output_dir)
                    mock_create_folder.assert_called_once_with(output_dir)
                    mock_create_pages.assert_called_once()

    def test_create_capec_pages_relative_output_path(self):
        import os
        import tempfile
        from pathlib import Path

        data = {
            "Attack_Pattern_Catalog": {
                "Attack_Patterns": {"Attack_Pattern": [{"_ID": "1", "_Name": "Pattern", "Description": "d"}]},
                "Categories": {"Category": [{"_ID": "2", "_Name": "Category", "Summary": "s"}]},
            }
        }
        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                os.chdir(tmpdir)
                with patch("scripts.convert_capec.convert_vars.args", type("x", (), {"output_path": "rel_out"})):
                    capec.create_capec_pages(data, {}, {}, "5.0")
                self.assertTrue((Path(tmpdir) / "rel_out" / "1" / "index.md").is_file())
                self.assertTrue((Path(tmpdir) / "rel_out" / "2" / "index.md").is_file())
            finally:
                os.chdir(orig_cwd)


if __name__ == "__main__":
    unittest.main()
