# Standard library
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET  # nosec B405  (test only, on our own output)
import zipfile

import scripts.idml_template as t

BASE_PATH = os.path.split(os.path.dirname(os.path.realpath(t.__file__)))[0]
WEBAPP_YAML = os.path.join(BASE_PATH, "source", "webapp-cards-3.0-en.yaml")


def write_yaml(path: str, suits: int, jokers: int = 0, component: str = "cards") -> str:
    """Write a small card YAML file with the given number of suits and jokers."""
    lines = [
        "meta:",
        '  edition: "test"',
        f'  component: "{component}"',
        '  language: "en"',
        '  version: "1.0"',
        "suits:",
    ]
    for suit_index in range(suits):
        lines.append("-")
        lines.append(f'  id: "S{suit_index}"')
        lines.append(f'  name: "SUIT {suit_index}"')
        lines.append("  cards:")
        for value in ("2", "3", "J"):
            lines.append("  -")
            lines.append(f'    id: "S{suit_index}{value}"')
            lines.append(f'    value: "{value}"')
            lines.append(f'    url: "https://example.test/S{suit_index}{value}"')
            lines.append(f'    desc: "Suit {suit_index} card {value} description"')
    if jokers:
        lines.append("-")
        lines.append('  id: "WC"')
        lines.append('  name: "WILD CARD"')
        lines.append("  cards:")
        for joker_index in range(jokers):
            lines.append("  -")
            lines.append(f'    id: "JO{joker_index}"')
            lines.append(f'    value: "{joker_index}"')
            lines.append('    card: "Joker"')
            lines.append(f'    desc: "Joker {joker_index}"')
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


class LoadDeck(unittest.TestCase):
    """The deck comes from the card YAML, not from anything hard coded."""

    def test_reads_the_webapp_deck(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)

        self.assertEqual("webapp", spec.edition)
        self.assertEqual("3.0", spec.version)
        self.assertEqual(["VE", "AT", "SM", "AZ", "CR", "C"], [suit.id for suit in spec.suits])
        self.assertEqual(78, spec.card_count)
        self.assertEqual(["JOA", "JOB"], [joker.id for joker in spec.jokers])
        self.assertEqual("DATA VALIDATION & ENCODING", spec.suits[0].name)
        self.assertIn("Title", spec.common)

    def test_suits_get_their_own_colour(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)

        colours = [suit.colour_name for suit in spec.suits]
        self.assertEqual(len(colours), len(set(colours)))
        self.assertEqual(6, len(colours))

    def test_face_cards_are_the_ones_with_the_overlay(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        values = {card.value for suit in spec.suits for card in suit.cards}

        self.assertIn("K", values)
        for suit in spec.suits:
            for card in suit.cards:
                self.assertEqual(card.value in ("J", "Q", "K"), card.is_face, card.id)

    def test_rejects_more_suits_than_a_deck_holds(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = write_yaml(os.path.join(folder, "seven.yaml"), suits=7)
            with self.assertRaises(t.TemplateError):
                t.load_deck(path)

    def test_rejects_more_jokers_than_a_deck_holds(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = write_yaml(os.path.join(folder, "three-jokers.yaml"), suits=2, jokers=3)
            with self.assertRaises(t.TemplateError):
                t.load_deck(path)

    def test_rejects_a_component_that_is_not_cards(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = write_yaml(os.path.join(folder, "guide.yaml"), suits=2, component="guide")
            with self.assertRaises(t.TemplateError):
                t.load_deck(path)

    def test_rejects_a_file_with_no_suits(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = write_yaml(os.path.join(folder, "empty.yaml"), suits=0)
            with self.assertRaises(t.TemplateError):
                t.load_deck(path)


class BuildPages(unittest.TestCase):
    """One page per card, one back page, and nothing left over."""

    def test_page_count_follows_the_deck(self) -> None:
        for suits in range(1, 7):
            with self.subTest(suits=suits), tempfile.TemporaryDirectory() as folder:
                spec = t.load_deck(write_yaml(os.path.join(folder, "deck.yaml"), suits=suits))
                pages = t.build_pages(spec, "tarot")

                # Three cards per suit in the fixture, plus the back page.
                self.assertEqual(suits * 3 + 1, len(pages))

    def test_jokers_add_their_own_pages(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            without = t.build_pages(t.load_deck(write_yaml(os.path.join(folder, "a.yaml"), suits=2)), "tarot")
            with_jokers = t.build_pages(
                t.load_deck(write_yaml(os.path.join(folder, "b.yaml"), suits=2, jokers=2)), "tarot"
            )

        self.assertEqual(len(without) + 2, len(with_jokers))

    def test_every_page_has_content(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        for page in t.build_pages(spec, "tarot"):
            self.assertTrue(page.frames or page.images, page.name)
            for frame in page.frames:
                self.assertTrue(frame.story, frame.name)

    def test_the_back_page_uses_the_standard_artwork(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        back = t.build_pages(spec, "tarot")[-1]

        artwork = t.back_artwork(spec, "tarot")
        if artwork is None:
            self.skipTest("the back of card artwork is not in this checkout")
        self.assertEqual("card-back-artwork", back.images[0].name)
        self.assertEqual(artwork, back.images[0].path)
        self.assertIn("back_of_card_big", artwork)
        self.assertIn("back_of_card_small", t.back_artwork(spec, "bridge") or "back_of_card_small")

    def test_the_back_page_falls_back_to_a_title_without_artwork(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        page = t._back_page(spec, 180.0, 252.0, "tarot")
        if page.images:
            self.skipTest("this checkout has the back of card artwork")

        self.assertTrue(any("${Common_Title}" in frame.story for frame in page.frames))

    def test_face_cards_carry_a_half_tint_overlay(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        overlays = {}
        for page in t.build_pages(spec, "tarot"):
            tinted = [rect for rect in page.rects if rect.tint == 50.0]
            overlays[page.name] = tinted

        self.assertTrue(overlays["VE-VEK"], "the king should carry the overlay")
        self.assertFalse(overlays["VE-VE2"], "a number card should not")
        self.assertEqual("face-overlay", overlays["VE-VEK"][0].name)

    def test_frames_stay_inside_the_card(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        width, height = (value * t.MM_TO_PT for value in t.CARD_SIZES["tarot"])
        for page in t.build_pages(spec, "tarot"):
            for frame in page.frames:
                left, top, right, bottom = frame.bounds
                self.assertGreaterEqual(left, 0.0, page.name)
                self.assertGreaterEqual(top, 0.0, page.name)
                self.assertLessEqual(right, width + 0.01, page.name)
                self.assertLessEqual(bottom, height + 0.01, page.name)
                self.assertLess(left, right, page.name)
                self.assertLess(top, bottom, page.name)

    def test_an_unknown_layout_is_refused(self) -> None:
        spec = t.load_deck(WEBAPP_YAML)
        with self.assertRaises(t.TemplateError):
            t.build_pages(spec, "a4")


class FitText(unittest.TestCase):
    """The description frame is sized so the card text does not overset."""

    def test_long_text_gets_a_smaller_size_than_short_text(self) -> None:
        short_size, short_lines = t.fit_font_size("A short line", 150.0, 120.0, 7.5)
        long_size, long_lines = t.fit_font_size("A much longer line " * 40, 150.0, 120.0, 7.5)

        self.assertEqual(7.5, short_size)
        self.assertLess(long_size, short_size)
        self.assertGreater(len(long_lines), len(short_lines))

    def test_the_chosen_size_fits_the_frame(self) -> None:
        text = (
            "Brian can gather information about the underlying configurations, schemas, logic, code, software, services"
        )
        size, lines = t.fit_font_size(text, 180.0, 100.0, 7.5)

        self.assertLessEqual(t.text_height(lines, size), 100.0)

    def test_a_word_wider_than_the_frame_is_broken_after_another_word(self) -> None:
        lines = t.wrap_text("prefix " + "W" * 200, 7.0, 40.0)

        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(t._string_width(line, 7.0, "Helvetica"), 40.0 + 0.01)

    def test_a_word_wider_than_the_frame_is_broken(self) -> None:
        lines = t.wrap_text("W" * 200, 7.0, 40.0)

        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(t._string_width(line, 7.0, "Helvetica"), 40.0 + 0.01)


class WriteIdml(unittest.TestCase):
    """The package the converter hands to InDesign is complete and well formed."""

    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.spec = t.load_deck(WEBAPP_YAML)
        self.path = os.path.join(self.folder.name, "cards.idml")
        t.write_idml(self.spec, self.path, "tarot")
        self.archive = zipfile.ZipFile(self.path)

    def tearDown(self) -> None:
        self.archive.close()
        self.folder.cleanup()

    def test_mimetype_comes_first_and_uncompressed(self) -> None:
        first = self.archive.infolist()[0]

        self.assertEqual("mimetype", first.filename)
        self.assertEqual(zipfile.ZIP_STORED, first.compress_type)
        self.assertEqual("application/vnd.adobe.indesign-idml-package", self.archive.read("mimetype").decode())

    def test_every_part_is_well_formed_xml(self) -> None:
        for name in self.archive.namelist():
            if not name.endswith(".xml"):
                continue
            with self.subTest(part=name):
                ET.fromstring(self.archive.read(name))

    def test_the_package_holds_every_required_part(self) -> None:
        names = set(self.archive.namelist())
        for required in (
            "designmap.xml",
            "META-INF/container.xml",
            "META-INF/metadata.xml",
            "Resources/Graphic.xml",
            "Resources/Fonts.xml",
            "Resources/Styles.xml",
            "Resources/Preferences.xml",
            "MasterSpreads/MasterSpread_un.xml",
            "XML/BackingStory.xml",
            "XML/Tags.xml",
        ):
            self.assertIn(required, names)

    def test_designmap_lists_every_spread_and_story(self) -> None:
        designmap = self.archive.read("designmap.xml").decode()
        spreads = [name for name in self.archive.namelist() if name.startswith("Spreads/")]
        stories = [name for name in self.archive.namelist() if name.startswith("Stories/")]

        for name in spreads:
            self.assertIn(f'src="{name}"', designmap)
        story_ids = [os.path.basename(name)[len("Story_") : -len(".xml")] for name in stories]
        story_list = designmap.split('StoryList="', 1)[1].split('"', 1)[0].split()
        self.assertEqual(sorted(story_ids), sorted(story_list))

    def test_there_is_one_spread_per_page(self) -> None:
        spreads = [name for name in self.archive.namelist() if name.startswith("Spreads/")]

        self.assertEqual(self.spec.card_count + len(self.spec.jokers) + 1, len(spreads))

    def test_stories_hold_the_placeholders_the_converter_replaces(self) -> None:
        contents = set()
        for name in self.archive.namelist():
            if name.startswith("Stories/"):
                root = ET.fromstring(self.archive.read(name))
                for element in root.iter("Content"):
                    contents.add(element.text or "")

        self.assertIn("${VE_suit}", contents)
        self.assertIn("${VE_VE2_desc}", contents)
        self.assertIn("${VE_VE2_value}", contents)
        self.assertIn("${VE_VE2_url}", contents)
        self.assertIn("${WC_JOA_desc}", contents)

    def test_the_back_artwork_is_linked_into_the_package(self) -> None:
        links = [name for name in self.archive.namelist() if name.startswith("Links/")]
        if t.back_artwork(self.spec, "tarot") is None:
            self.assertEqual([], links)
            self.skipTest("the back of card artwork is not in this checkout")

        self.assertEqual(1, len(links))
        self.assertIn(
            links[0],
            self.archive.read("designmap.xml").decode()
            + self.archive.read([n for n in self.archive.namelist() if n.startswith("Spreads/")][-1]).decode(),
        )

    def test_designmap_registers_every_story_part(self) -> None:
        designmap = self.archive.read("designmap.xml").decode()
        stories = [name for name in self.archive.namelist() if name.startswith("Stories/")]

        for name in stories:
            self.assertIn(f'<idPkg:Story src="{name}"/>', designmap)

    def test_story_leading_follows_the_fitted_size(self) -> None:
        for name in self.archive.namelist():
            if not name.startswith("Stories/"):
                continue
            root = ET.fromstring(self.archive.read(name))
            for element in root.iter("ParagraphStyleRange"):
                point_size = float(element.get("PointSize", "0"))
                leading = float(element.get("Leading", "0"))
                self.assertAlmostEqual(point_size * 1.25, leading, delta=0.01)

    def test_frames_are_transparent(self) -> None:
        spread = self.archive.read([n for n in self.archive.namelist() if n.startswith("Spreads/")][0]).decode()

        self.assertIn('FillColor="Swatch/None"', spread)
        self.assertNotIn('FillColor="Color/None"', spread)

    def test_the_wild_card_colour_is_defined_for_joker_decks(self) -> None:
        graphic = self.archive.read("Resources/Graphic.xml").decode()

        self.assertIn(f'Self="Color/{t.WILD_CARD_COLOUR[0]}"', graphic)

    def test_each_suit_colour_is_defined(self) -> None:
        graphic = self.archive.read("Resources/Graphic.xml").decode()

        for suit in self.spec.suits:
            self.assertIn(f'Self="Color/{suit.colour_name}"', graphic)

    def test_a_smaller_deck_writes_a_smaller_package(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            small = t.load_deck(write_yaml(os.path.join(folder, "small.yaml"), suits=1))
            small_path = os.path.join(folder, "small.idml")
            t.write_idml(small, small_path, "bridge")
            with zipfile.ZipFile(small_path) as archive:
                spreads = [name for name in archive.namelist() if name.startswith("Spreads/")]

        self.assertEqual(1 * 3 + 1, len(spreads))


class TemplateCommand(unittest.TestCase):
    """The command writes the package and the preview it promises."""

    def test_writes_an_idml_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            output = os.path.join(folder, "cards.idml")
            code = t.main(["-y", WEBAPP_YAML, "-l", "bridge", "-o", output])

            self.assertEqual(0, code)
            self.assertTrue(os.path.exists(output))
            with zipfile.ZipFile(output) as archive:
                self.assertIn("designmap.xml", archive.namelist())

    def test_a_bad_yaml_exits_with_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = write_yaml(os.path.join(folder, "seven.yaml"), suits=7)
            code = t.main(["-y", path, "-o", os.path.join(folder, "cards.idml")])

        self.assertEqual(1, code)

    def test_the_converter_dispatches_the_template_command(self) -> None:
        import scripts.convert as c

        with tempfile.TemporaryDirectory() as folder:
            output = os.path.join(folder, "cards.idml")
            code = c.run_template_command(["-y", WEBAPP_YAML, "-o", output])

            self.assertEqual(0, code)
            self.assertTrue(os.path.exists(output))


if __name__ == "__main__":
    unittest.main()
