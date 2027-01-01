"""Generate an OWASP Cornucopia IDML card template from a card YAML file.

The converter already substitutes text inside hand-made IDML templates
(``save_idml_file`` in ``convert.py``). This module builds the template itself,
so a new edition, language or deck size no longer needs a designer to lay out
every card by hand.

The deck is described by the card YAML files in ``source/``: a ``meta`` block,
a list of ``suits`` with their ``cards``, and the two optional Jokers that live
in the ``WC`` (wild card) suit. Everything that varies between editions comes
from that file. The module knows how a card looks, not how many cards exist.

Text frames hold the same ``${...}`` placeholders the converter replaces, so a
generated template can be passed straight back to ``convert.py``:

    scripts/convert.py template --yaml source/webapp-cards-3.0-en.yaml \\
        --layout tarot --output output/cards-template.idml

Run ``--preview`` as well to render the same geometry to a PDF. The preview
fills the placeholders with the real card text from the YAML, which is how the
text fitting is checked without InDesign.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

BASE_PATH = os.path.split(os.path.dirname(os.path.realpath(__file__)))[0]

MM_TO_PT = 2.8346456692913385

# Card sizes in millimetres, width by height.
CARD_SIZES: Dict[str, Tuple[float, float]] = {
    "bridge": (57.15, 88.9),
    "tarot": (70.0, 120.0),
}

# Card values that get the 50 percent suit colour overlay behind the text.
FACE_VALUES = {"J", "Q", "K", "11", "12", "13"}

# Suit colours in CMYK, assigned in deck order. A deck can have at most six
# playing suits, so six distinct colours are enough and the same deck always
# comes out the same colour. The wild card suit keeps a neutral grey.
SUIT_COLOURS: List[Tuple[str, Tuple[float, float, float, float]]] = [
    ("suit-red", (0.0, 90.0, 75.0, 0.0)),
    ("suit-purple", (55.0, 80.0, 0.0, 0.0)),
    ("suit-teal", (75.0, 10.0, 35.0, 5.0)),
    ("suit-blue", (90.0, 55.0, 0.0, 0.0)),
    ("suit-orange", (0.0, 55.0, 90.0, 0.0)),
    ("suit-green", (60.0, 0.0, 85.0, 10.0)),
]
WILD_CARD_COLOUR = ("suit-grey", (0.0, 0.0, 0.0, 45.0))

MAX_SUITS = 6
CARDS_PER_SUIT = 12
MAX_JOKERS = 2

FONT_FAMILY = "Noto Sans"
FONT_POSTSCRIPT = "NotoSans-Regular"
FONT_BOLD_POSTSCRIPT = "NotoSans-Bold"


class TemplateError(Exception):
    """Raised when the YAML cannot describe a deck, or the deck is out of range."""


@dataclass
class Card:
    """One card in the deck."""

    id: str
    value: str
    desc: str = ""
    url: str = ""
    misc: str = ""
    card_type: str = ""

    @property
    def is_face(self) -> bool:
        """True for the Jack, Queen and King, which carry the suit overlay."""
        return self.value.strip().upper() in FACE_VALUES


@dataclass
class Suit:
    """A playing suit and its cards."""

    id: str
    name: str
    cards: List[Card] = field(default_factory=list)
    colour_name: str = ""
    colour_cmyk: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 45.0)

    @property
    def is_wild(self) -> bool:
        """True when the suit holds the Jokers rather than a playing suit."""
        return self.id.upper() == "WC" or all(c.card_type.lower() == "joker" for c in self.cards)


@dataclass
class DeckSpec:
    """A whole deck, as described by one card YAML file."""

    edition: str
    component: str
    language: str
    version: str
    suits: List[Suit]
    jokers: List[Card]
    common: Dict[str, str]

    @property
    def card_count(self) -> int:
        """Pages of cards, excluding the back."""
        return sum(len(s.cards) for s in self.suits)


@dataclass
class FrameSpec:
    """A text frame on a page, in points, measured from the page's top left."""

    name: str
    bounds: Tuple[float, float, float, float]
    story: str
    style: str
    font_size: float
    story_title: str = ""


@dataclass
class RectSpec:
    """A filled rectangle on a page, in points, measured from the top left."""

    name: str
    bounds: Tuple[float, float, float, float]
    colour: str
    tint: float = 100.0


@dataclass
class ImageSpec:
    """A linked image on a page, in points, measured from the page's top left."""

    name: str
    bounds: Tuple[float, float, float, float]
    path: str


@dataclass
class PageSpec:
    """One page: its background rectangles, its images and its text frames."""

    name: str
    rects: List[RectSpec] = field(default_factory=list)
    frames: List[FrameSpec] = field(default_factory=list)
    images: List[ImageSpec] = field(default_factory=list)


# ---------------------------------------------------------------------------
# YAML
# ---------------------------------------------------------------------------


def _text(value: object) -> str:
    """Return a YAML value as a stripped string, with None as an empty string."""
    if value is None:
        return ""
    return str(value).strip()


def _read_yaml(yaml_path: str) -> Any:
    """Read a YAML file, so PyYAML is only needed when the command runs."""
    try:
        yaml_module = importlib.import_module("yaml")
    except ImportError as error:  # pragma: no cover - the converter already requires PyYAML
        raise TemplateError("PyYAML is required to read the card YAML files") from error

    with open(yaml_path, "r", encoding="utf-8") as handle:
        return yaml_module.safe_load(handle)


def _deck_meta(data: Dict[str, Any], yaml_path: str) -> Tuple[str, str, str, str]:
    """Read and check the meta block: edition, component, language and version."""
    meta = data.get("meta") or {}
    if not isinstance(meta, dict):
        raise TemplateError(f"{yaml_path} has no usable meta block")

    edition = _text(meta.get("edition"))
    component = _text(meta.get("component"))
    language = _text(meta.get("language")) or "en"
    version = _text(meta.get("version"))
    if not edition or not component:
        raise TemplateError(f"{yaml_path} needs meta.edition and meta.component")
    if component != "cards":
        raise TemplateError(f"{yaml_path} describes the {component} component; a card template needs component: cards")
    return edition, component, language, version


def _deck_suits(raw_suits: List[Any], yaml_path: str) -> Tuple[List[Suit], List[Card]]:
    """Split the YAML suits into playing suits and Jokers, and colour the suits."""
    suits: List[Suit] = []
    jokers: List[Card] = []
    colour_index = 0
    for raw_suit in raw_suits:
        if not isinstance(raw_suit, dict):
            continue
        suit_id = _text(raw_suit.get("id"))
        if not suit_id:
            continue
        suit = Suit(id=suit_id, name=_text(raw_suit.get("name")))
        for raw_card in raw_suit.get("cards") or []:
            if not isinstance(raw_card, dict):
                continue
            card = Card(
                id=_text(raw_card.get("id")),
                value=_text(raw_card.get("value")),
                desc=_text(raw_card.get("desc")),
                url=_text(raw_card.get("url")),
                misc=_text(raw_card.get("misc")),
                card_type=_text(raw_card.get("card")),
            )
            if card.card_type.lower() == "joker":
                jokers.append(card)
            else:
                suit.cards.append(card)

        # A suit whose cards are all Jokers is the wild card suit, not a suit.
        if not suit.cards:
            continue
        if colour_index < len(SUIT_COLOURS):
            suit.colour_name, suit.colour_cmyk = SUIT_COLOURS[colour_index]
        else:
            suit.colour_name, suit.colour_cmyk = WILD_CARD_COLOUR
        colour_index += 1
        suits.append(suit)

    if not suits:
        raise TemplateError(f"{yaml_path} has no suits with cards in them")
    return suits, jokers


def _deck_common(data: Dict[str, Any]) -> Dict[str, str]:
    """Read the shared sentences, which hold the card back title."""
    common: Dict[str, str] = {}
    for block in data.get("paragraphs") or []:
        if not isinstance(block, dict) or _text(block.get("id")) != "Common":
            continue
        for sentence in block.get("sentences") or []:
            if isinstance(sentence, dict):
                common[_text(sentence.get("id"))] = _text(sentence.get("text"))
    return common


def load_deck(yaml_path: str, max_suits: int = MAX_SUITS) -> DeckSpec:
    """Read a card YAML file and return the deck it describes.

    Raises TemplateError when the file has no usable meta block, no suits, more
    suits than a deck can hold, or more than two Jokers.
    """
    data = _read_yaml(yaml_path)
    if not isinstance(data, dict):
        raise TemplateError(f"{yaml_path} is not a card YAML file")

    edition, component, language, version = _deck_meta(data, yaml_path)

    raw_suits = data.get("suits")
    if not isinstance(raw_suits, list) or not raw_suits:
        raise TemplateError(f"{yaml_path} has no suits")

    suits, jokers = _deck_suits(raw_suits, yaml_path)
    if len(suits) > max_suits:
        raise TemplateError(f"{yaml_path} has {len(suits)} suits; a deck holds at most {max_suits}")
    if len(jokers) > MAX_JOKERS:
        raise TemplateError(f"{yaml_path} has {len(jokers)} jokers; a deck holds at most {MAX_JOKERS}")

    return DeckSpec(
        edition=edition,
        component=component,
        language=language,
        version=version,
        suits=suits,
        jokers=jokers,
        common=_deck_common(data),
    )


def placeholder(suit_id: str, card_id: str, tag: str) -> str:
    """Build the placeholder the converter replaces, e.g. ${VE_VE2_desc}."""
    return "${" + "_".join([suit_id, card_id, tag]) + "}"


def suit_placeholder(suit_id: str) -> str:
    """Build the suit name placeholder the converter replaces, e.g. ${VE_suit}."""
    return "${" + suit_id + "_suit}"


# ---------------------------------------------------------------------------
# Text fitting
# ---------------------------------------------------------------------------


_FONT_CACHE: Dict[str, str] = {}


def _measure_font() -> str:
    """Return the font used to measure and draw text.

    The IDML names Noto Sans, so the layout is measured with the same font when
    the repository's copy of it can be registered. Helvetica is the fallback,
    and its widths are close enough to keep the frames from overflowing.
    """
    if "name" in _FONT_CACHE:
        return _FONT_CACHE["name"]

    name = "Helvetica"
    font_path = os.path.join(BASE_PATH, "resources", "templates", "Fonts", "NotoSans", "NotoSans-Regular.ttf")
    if os.path.exists(font_path):
        try:
            pdfmetrics = importlib.import_module("reportlab.pdfbase.pdfmetrics")
            ttfonts = importlib.import_module("reportlab.pdfbase.ttfonts")
            pdfmetrics.registerFont(ttfonts.TTFont("NotoSans", font_path))
            name = "NotoSans"
        except Exception:  # pragma: no cover - only when reportlab is missing or the font is unusable
            name = "Helvetica"
    _FONT_CACHE["name"] = name
    return name


def _string_width(text: str, font_size: float, font_name: str) -> float:
    """Width of a string in points, using the real font when it is available."""
    try:
        pdfmetrics = importlib.import_module("reportlab.pdfbase.pdfmetrics")

        return float(pdfmetrics.stringWidth(text, font_name, font_size))
    except Exception:
        # Helvetica widths are within a few percent of Noto Sans, and this path
        # only runs when reportlab is not installed.
        return len(text) * font_size * 0.5


def wrap_text(text: str, font_size: float, width: float, font_name: str = "Helvetica") -> List[str]:
    """Wrap text to a width in points, breaking on spaces and on words too long to fit."""
    lines: List[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = word if not current else current + " " + word
            if _string_width(candidate, font_size, font_name) <= width:
                current = candidate
            elif not current:
                # A single word wider than the frame: break it by character.
                piece = ""
                for char in word:
                    if _string_width(piece + char, font_size, font_name) > width and piece:
                        lines.append(piece)
                        piece = char
                    else:
                        piece += char
                current = piece
            elif _string_width(word, font_size, font_name) > width:
                # The word fits on no line on its own: start a new line and
                # break it there, so it can never overflow the frame.
                lines.append(current)
                piece = ""
                for char in word:
                    if _string_width(piece + char, font_size, font_name) > width and piece:
                        lines.append(piece)
                        piece = char
                    else:
                        piece += char
                current = piece
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def text_height(lines: Sequence[str], font_size: float, leading_factor: float = 1.25) -> float:
    """Height a set of lines needs, counting the leading between them only."""
    if not lines:
        return 0.0
    return font_size + (len(lines) - 1) * font_size * leading_factor


def fit_font_size(
    text: str,
    width: float,
    height: float,
    max_size: float,
    min_size: float = 4.0,
    leading_factor: float = 1.25,
    font_name: str = "Helvetica",
) -> Tuple[float, List[str]]:
    """Find the largest font size at which text fits the frame without overset.

    Returns the size and the wrapped lines. When the text does not fit even at
    min_size the smallest size and its lines come back, so the caller can report
    the card instead of silently shipping an overset frame.
    """
    size = max_size
    while size > min_size:
        lines = wrap_text(text, size, width, font_name)
        if text_height(lines, size, leading_factor) <= height:
            return size, lines
        size = round(size - 0.25, 2)
    return min_size, wrap_text(text, min_size, width, font_name)


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------


def _card_page(card: Card, suit: Suit, width: float, height: float) -> PageSpec:
    """Lay out one card: suit band, value, id, description and url."""
    margin = 4.0
    band_height = 20.0
    inner_width = width - 2 * margin
    page = PageSpec(name=f"{suit.id}-{card.id}")

    page.rects.append(RectSpec(name="suit-band", bounds=(0.0, 0.0, width, band_height), colour=suit.colour_name))
    page.frames.append(
        FrameSpec(
            name="suit-name",
            bounds=(margin, 3.0, width - margin, band_height - 2.0),
            story=suit_placeholder(suit.id),
            style="card-suit",
            font_size=7.0,
            story_title=f"{suit.id} suit name",
        )
    )

    value_size = 26.0
    page.frames.append(
        FrameSpec(
            name="value",
            bounds=(margin, band_height + 3.0, width - margin, band_height + 3.0 + value_size),
            story=placeholder(suit.id, card.id, "value"),
            style="card-value",
            font_size=value_size,
            story_title=f"{card.id} value",
        )
    )

    id_size = 7.0
    id_top = band_height + value_size + 6.0
    page.frames.append(
        FrameSpec(
            name="card-id",
            bounds=(margin, id_top, width - margin, id_top + id_size + 2.0),
            story=placeholder(suit.id, card.id, "id"),
            style="card-id",
            font_size=id_size,
            story_title=f"{card.id} id",
        )
    )

    # The face cards carry the suit colour as a 50 percent overlay behind the
    # text, so the card reads as a court card without changing the text.
    url_height = 6.0
    url_top = height - margin - url_height
    misc_height = 22.0 if card.misc else 0.0
    body_top = id_top + id_size + 8.0
    body_bottom = url_top - 4.0 - misc_height
    if card.is_face:
        page.rects.append(
            RectSpec(
                name="face-overlay",
                bounds=(margin, band_height, width - margin, url_top - 2.0),
                colour=suit.colour_name,
                tint=50.0,
            )
        )

    body_height = body_bottom - body_top
    page.frames.append(
        FrameSpec(
            name="description",
            bounds=(margin, body_top, width - margin, body_bottom),
            story=placeholder(suit.id, card.id, "desc"),
            style="card-desc",
            font_size=fit_font_size(card.desc or "x" * 40, inner_width, body_height, 7.5, font_name=_measure_font())[0],
            story_title=f"{card.id} description",
        )
    )

    if card.misc:
        page.frames.append(
            FrameSpec(
                name="misc",
                bounds=(margin, body_bottom + 2.0, width - margin, url_top - 2.0),
                story=placeholder(suit.id, card.id, "misc"),
                style="card-misc",
                font_size=fit_font_size(
                    card.misc, inner_width, misc_height - 4.0, 5.0, min_size=3.5, font_name=_measure_font()
                )[0],
                story_title=f"{card.id} misc",
            )
        )

    page.frames.append(
        FrameSpec(
            name="url",
            bounds=(margin, url_top, width - margin, height - margin),
            story=placeholder(suit.id, card.id, "url"),
            style="card-url",
            font_size=4.5,
            story_title=f"{card.id} url",
        )
    )
    return page


def back_artwork(spec: DeckSpec, layout: str) -> Optional[str]:
    """Return the path of the standard card back artwork, or None.

    The artwork ships per edition and per card size. An edition without its own
    artwork uses the webapp one, which is the same back.
    """
    size = "big" if layout == "tarot" else "small"
    filename = f"back_of_card_{size}_expanded_outlined_6mmbleed.png"
    for edition in (spec.edition, "webapp"):
        path = os.path.join(BASE_PATH, "resources", "card_artwork", edition, filename)
        if os.path.exists(path):
            return path
    return None


def _back_page(spec: DeckSpec, width: float, height: float, layout: str = "tarot") -> PageSpec:
    """Lay out the standard card back."""
    margin = 6.0
    page = PageSpec(name="card-back")
    artwork = back_artwork(spec, layout)
    if artwork:
        page.images.append(ImageSpec(name="card-back-artwork", bounds=(0.0, 0.0, width, height), path=artwork))
        return page
    page.rects.append(RectSpec(name="back-panel", bounds=(0.0, 0.0, width, height), colour="back-panel"))
    page.rects.append(
        RectSpec(name="back-inner", bounds=(margin, margin, width - margin, height - margin), colour="back-rule")
    )
    title = "${Common_Title}" if "Title" in spec.common else "OWASP Cornucopia"
    page.frames.append(
        FrameSpec(
            name="back-title",
            bounds=(margin + 4.0, height / 2 - 20.0, width - margin - 4.0, height / 2 + 20.0),
            story=title,
            style="card-back",
            font_size=12.0,
            story_title="card back",
        )
    )
    return page


def build_pages(spec: DeckSpec, layout: str = "tarot") -> List[PageSpec]:
    """Build every page of the deck: the cards, the Jokers and the back."""
    if layout not in CARD_SIZES:
        raise TemplateError(f"unknown layout {layout}; pick one of {sorted(CARD_SIZES)}")
    width, height = (value * MM_TO_PT for value in CARD_SIZES[layout])

    pages: List[PageSpec] = []
    for suit in spec.suits:
        for card in suit.cards:
            pages.append(_card_page(card, suit, width, height))

    if spec.jokers:
        wild = Suit(id="WC", name="WILD CARD", colour_name=WILD_CARD_COLOUR[0], colour_cmyk=WILD_CARD_COLOUR[1])
        for joker in spec.jokers:
            pages.append(_card_page(joker, wild, width, height))

    pages.append(_back_page(spec, width, height, layout))
    return pages


# ---------------------------------------------------------------------------
# IDML writing
# ---------------------------------------------------------------------------


class _Ids:
    """InDesign object ids, numbered in the order they are handed out."""

    def __init__(self) -> None:
        self._next = 0

    def take(self, prefix: str = "u") -> str:
        """Return a fresh id such as u12."""
        self._next += 1
        return f"{prefix}{self._next}"


def _escape(text: str) -> str:
    """Escape text for XML content."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _xml(body: str) -> str:
    """Add the XML declaration InDesign writes at the top of every part."""
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + body


def _path_geometry(bounds: Tuple[float, float, float, float]) -> str:
    """Build the PathGeometry element for a rectangle given in top-left points."""
    left, top, right, bottom = bounds
    points = [
        (left, top),
        (left, bottom),
        (right, bottom),
        (right, top),
    ]
    parts = []
    for x, y in points:
        parts.append(
            f'<PathPointType Anchor="{x:.4f} {y:.4f}" '
            f'LeftDirection="{x:.4f} {y:.4f}" RightDirection="{x:.4f} {y:.4f}"/>'
        )
    return (
        '<PathGeometry><GeometryPathType PathOpen="false"><PathPointArray>'
        + "".join(parts)
        + "</PathPointArray></GeometryPathType></PathGeometry>"
    )


def _story_xml(story_id: str, text: str, style: str, font_size: float, title: str) -> str:
    """Build one Story part holding a single styled paragraph."""
    body = (
        f'<Story Self="{story_id}" StoryTitle="{_escape(title)}" AppliedTOCStyle="n" '
        f'TrackChanges="false">'
        '<StoryPreference OpticalMarginAlignment="false" OpticalMarginSize="12" '
        'FrameType="TextFrameType" StoryOrientation="Horizontal" '
        'StoryDirection="LeftToRightDirection"/>'
        f'<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/{style}" '
        f'PointSize="{font_size:.2f}" Leading="{font_size * 1.25:.2f}">'
        '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]">'
        f"<Content>{_escape(text)}</Content>"
        "</CharacterStyleRange></ParagraphStyleRange></Story>"
    )
    return _xml(f'<idPkg:Story xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Story>')


def _frame_xml(frame_id: str, story_id: str, frame: FrameSpec) -> str:
    """Build one TextFrame element."""
    return (
        f'<TextFrame Self="{frame_id}" ParentStory="{story_id}" ContentType="TextType" '
        f'StoryTitle="$ID/" StrokeWeight="0" StrokeColor="Swatch/None" FillColor="Swatch/None" '
        f'ItemTransform="1 0 0 1 0 0" Visible="true" Locked="false" Name="{_escape(frame.name)}">'
        f"<Properties>{_path_geometry(frame.bounds)}</Properties>"
        '<TextFramePreference TextColumnCount="1" TextColumnGutter="0" TextColumnFixedWidth="0" '
        'VerticalJustification="TopAlign" FirstBaselineOffset="CapHeight" AutoSizingType="Off"/>'
        "</TextFrame>"
    )


def _image_xml(frame_id: str, image: ImageSpec, ids: "_Ids") -> str:
    """Build one linked image frame, which is how the card back artwork is placed."""
    image_id = ids.take()
    link_id = ids.take()
    link_uri = "file:Links/" + os.path.basename(image.path)
    return (
        f'<Rectangle Self="{frame_id}" ContentType="GraphicType" StoryTitle="$ID/" '
        f'StrokeWeight="0" StrokeColor="Swatch/None" FillColor="Swatch/None" '
        f'ItemTransform="1 0 0 1 0 0" Visible="true" Locked="false" Name="{_escape(image.name)}">'
        f"<Properties>{_path_geometry(image.bounds)}</Properties>"
        f'<Image Self="{image_id}" ItemTransform="1 0 0 1 0 0">'
        f'<Link Self="{link_id}" LinkResourceURI="{_escape(link_uri)}" StoredState="normal"/>'
        "</Image></Rectangle>"
    )


def _rect_xml(rect_id: str, rect: RectSpec) -> str:
    """Build one filled Rectangle element."""
    return (
        f'<Rectangle Self="{rect_id}" ContentType="Unassigned" StoryTitle="$ID/" '
        f'StrokeWeight="0" StrokeColor="Swatch/None" FillColor="Color/{rect.colour}" '
        f'FillTint="{rect.tint:.0f}" ItemTransform="1 0 0 1 0 0" Visible="true" Locked="false" '
        f'Name="{_escape(rect.name)}">'
        f"<Properties>{_path_geometry(rect.bounds)}</Properties>"
        "</Rectangle>"
    )


def _spread_xml(
    spread_id: str,
    page_id: str,
    page: PageSpec,
    width: float,
    height: float,
    ids: _Ids,
) -> Tuple[str, List[Tuple[str, str, FrameSpec]]]:
    """Build one Spread part. Returns the XML and the stories its frames need."""
    items = []
    stories: List[Tuple[str, str, FrameSpec]] = []
    for image in page.images:
        items.append(_image_xml(ids.take(), image, ids))
    for rect in page.rects:
        items.append(_rect_xml(ids.take(), rect))
    for frame in page.frames:
        story_id = ids.take()
        stories.append((story_id, ids.take(), frame))
        items.append(_frame_xml(stories[-1][1], story_id, frame))

    body = (
        f'<Spread Self="{spread_id}" FlattenerOverride="Default" SpreadHidden="false" '
        f'AllowPageShuffle="true" ItemTransform="1 0 0 1 0 0" ShowMasterItems="true" '
        f'PageCount="1" BindingLocation="0" PageTransitionType="None" '
        f'PageTransitionDirection="NotApplicable" PageTransitionDuration="Medium">'
        '<FlattenerPreference LineArtAndTextResolution="300" GradientAndMeshResolution="150" '
        'ClipComplexRegions="false" ConvertAllStrokesToOutlines="false" '
        'ConvertAllTextToOutlines="false"><Properties>'
        '<RasterVectorBalance type="double">50</RasterVectorBalance></Properties></FlattenerPreference>'
        f'<Page Self="{page_id}" AppliedAlternateLayout="n" LayoutRule="Off" '
        f'SnapshotBlendingMode="IgnoreLayoutSnapshots" OptionalPage="false" '
        f'GeometricBounds="0 0 {height:.4f} {width:.4f}" ItemTransform="1 0 0 1 0 0" '
        f'Name="{_escape(page.name)}" AppliedTrapPreset="TrapPreset/$ID/kDefaultTrapStyleName" '
        f'OverrideList="" AppliedMaster="n" TabOrder="" GridStartingPoint="TopOutside" '
        f'UseMasterGrid="false">'
        '<MarginPreference ColumnCount="1" ColumnGutter="12" Top="0" Bottom="0" Left="0" '
        'Right="0" ColumnDirection="Horizontal" ColumnsPositions="0"/>'
        "</Page>" + "".join(items) + "</Spread>"
    )
    return (
        _xml(f'<idPkg:Spread xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Spread>'),
        stories,
    )


def _styles_xml() -> str:
    """Build the paragraph styles the card frames use."""
    styles = [
        ("card-suit", 7.0, "Bold"),
        ("card-value", 26.0, "Bold"),
        ("card-id", 7.0, "Regular"),
        ("card-desc", 7.5, "Regular"),
        ("card-misc", 5.0, "Regular"),
        ("card-url", 4.5, "Regular"),
        ("card-back", 12.0, "Bold"),
    ]
    parts = []
    for name, size, weight in styles:
        fill = ' FillColor="Color/white"' if name == "card-suit" else ""
        parts.append(
            f'<ParagraphStyle Self="ParagraphStyle/{name}" Name="{name}" '
            f'PointSize="{size:.2f}" AppliedFont="{FONT_FAMILY}" FontStyle="{weight}" '
            f'Leading="{size * 1.25:.2f}" Justification="LeftAlign" '
            f'Hyphenation="false" Composer="HL Composer"{fill}/>'
        )
    body = (
        '<RootCharacterStyleGroup Self="uchargroup" Name="$ID/">'
        '<CharacterStyle Self="CharacterStyle/$ID/[No character style]" '
        'Name="$ID/[No character style]"/></RootCharacterStyleGroup>'
        '<RootParagraphStyleGroup Self="upargroup" Name="$ID/">' + "".join(parts) + "</RootParagraphStyleGroup>"
        '<RootObjectStyleGroup Self="uobjgroup" Name="$ID/"/>'
        '<RootTableStyleGroup Self="utblgroup" Name="$ID/"/>'
        '<RootCellStyleGroup Self="ucellgroup" Name="$ID/"/>'
    )
    return _xml(
        f'<idPkg:Styles xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Styles>'
    )


def _graphic_xml(spec: DeckSpec) -> str:
    """Build the colour swatches: one per suit plus the back panel colours."""
    colours = []
    for suit in spec.suits:
        values = " ".join(f"{v:g}" for v in suit.colour_cmyk)
        colours.append(
            f'<Color Self="Color/{suit.colour_name}" Model="Process" Space="CMYK" '
            f'ColorValue="{values}" ColorEditable="true" Name="{suit.colour_name}"/>'
        )
    if spec.jokers:
        wild_values = " ".join(f"{v:g}" for v in WILD_CARD_COLOUR[1])
        colours.append(
            f'<Color Self="Color/{WILD_CARD_COLOUR[0]}" Model="Process" Space="CMYK" '
            f'ColorValue="{wild_values}" ColorEditable="true" Name="{WILD_CARD_COLOUR[0]}"/>'
        )
    colours.append(
        '<Color Self="Color/back-panel" Model="Process" Space="CMYK" ColorValue="100 85 30 20" '
        'ColorEditable="true" Name="back-panel"/>'
    )
    colours.append(
        '<Color Self="Color/back-rule" Model="Process" Space="CMYK" ColorValue="0 0 0 0" '
        'ColorEditable="true" Name="back-rule"/>'
    )
    colours.append(
        '<Color Self="Color/white" Model="Process" Space="CMYK" ColorValue="0 0 0 0" '
        'ColorEditable="true" Name="white"/>'
    )
    colours.append(
        '<Color Self="Color/None" Model="Process" Space="CMYK" ColorValue="0 0 0 0" '
        'ColorEditable="false" ColorRemovable="false" Name="$ID/None"/>'
    )
    body = (
        "".join(colours) + '<Swatch Self="Swatch/None" Name="$ID/None" ColorEditable="false" SwatchType="NoneColor"/>'
        '<StrokeStyle Self="StrokeStyle/$ID/Solid" Name="$ID/Solid" StrokeStyleType="Solid"/>'
    )
    return _xml(
        f'<idPkg:Graphic xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Graphic>'
    )


def _fonts_xml() -> str:
    """Build the font list. Only the Noto Sans family the repo ships is used."""
    body = (
        f'<FontFamily Self="ufontfamily1" Name="{FONT_FAMILY}">'
        f'<Font Self="ufont1" FontFamily="{FONT_FAMILY}" StyleName="Regular" '
        f'PostScriptName="{FONT_POSTSCRIPT}" FontType="OpenTypeCFF" '
        'Status="Installed" WritingScript="0" PreferredSubstitute=""/></FontFamily>'
        f'<FontFamily Self="ufontfamily2" Name="{FONT_FAMILY}">'
        f'<Font Self="ufont2" FontFamily="{FONT_FAMILY}" StyleName="Bold" '
        f'PostScriptName="{FONT_BOLD_POSTSCRIPT}" FontType="OpenTypeCFF" '
        'Status="Installed" WritingScript="0" PreferredSubstitute=""/></FontFamily>'
    )
    return _xml(f'<idPkg:Fonts xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Fonts>')


def _master_spread_xml(width: float, height: float) -> str:
    """Build the single empty master spread every page is based on."""
    body = (
        '<MasterSpread Self="n" PageCount="1" ItemTransform="1 0 0 1 0 0" '
        'ShowMasterItems="true" PageTransitionType="None" Name="None">'
        f'<Page Self="npage" GeometricBounds="0 0 {height:.4f} {width:.4f}" '
        'ItemTransform="1 0 0 1 0 0" Name="None" AppliedTrapPreset="TrapPreset/$ID/kDefaultTrapStyleName" '
        'OverrideList="" TabOrder="" GridStartingPoint="TopOutside" UseMasterGrid="false">'
        '<MarginPreference ColumnCount="1" ColumnGutter="12" Top="0" Bottom="0" Left="0" '
        'Right="0" ColumnDirection="Horizontal" ColumnsPositions="0"/>'
        "</Page></MasterSpread>"
    )
    return _xml(
        '<idPkg:MasterSpread xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">'
        + body
        + "</idPkg:MasterSpread>"
    )


def _preferences_xml(width: float, height: float) -> str:
    """Build the document preferences: one page, no facing pages."""
    body = (
        '<DocumentPreference PageHeight="{h:.4f}" PageWidth="{w:.4f}" PagesPerDocument="1" '
        'FacingPages="false" DocumentBleedTopOffset="0" DocumentBleedBottomOffset="0" '
        'DocumentBleedInsideOrLeftOffset="0" DocumentBleedOutsideOrRightOffset="0" '
        'SlugTopOffset="0" SlugBottomOffset="0" SlugInsideOrLeftOffset="0" '
        'SlugRightOffset="0" DocumentBleedUniformSize="true" ColumnGuideLocked="false"/>'
        '<TextDefault AppliedFont="{font}" FontStyle="Regular" PointSize="12" Leading="14.4" '
        'HorizontalScale="100" VerticalScale="100" Tracking="0" KerningMethod="$ID/Metrics" '
        'Ligatures="true" NoBreak="false" FillColor="Color/None" StrokeColor="Color/None" '
        'StrokeWeight="1" StrokeAlignment="OutsideAlignment"/>'
    ).format(h=height, w=width, font=FONT_FAMILY)
    return _xml(
        '<idPkg:Preferences xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">'
        f"{body}</idPkg:Preferences>"
    )


def _designmap_xml(
    spec: DeckSpec, pages: List[PageSpec], spread_ids: List[str], page_ids: List[str], story_ids: List[str]
) -> str:
    """Build designmap.xml, which lists every other part in the package."""
    name = f"owasp_cornucopia_{spec.edition}_{spec.version}_{spec.language}_cards_template".lower()
    parts = [
        '<idPkg:Graphic src="Resources/Graphic.xml"/>',
        '<idPkg:Fonts src="Resources/Fonts.xml"/>',
        '<idPkg:Styles src="Resources/Styles.xml"/>',
        '<idPkg:Preferences src="Resources/Preferences.xml"/>',
        '<idPkg:MasterSpread src="MasterSpreads/MasterSpread_un.xml"/>',
    ]
    for spread_id in spread_ids:
        parts.append(f'<idPkg:Spread src="Spreads/Spread_{spread_id}.xml"/>')
    for story_id in story_ids:
        parts.append(f'<idPkg:Story src="Stories/Story_{story_id}.xml"/>')
    parts.append(
        f'<Section Self="usection1" Name="Cards" PageStart="{page_ids[0]}" '
        f'PageCount="{len(page_ids)}" ContinueNumbering="true" MarkerStart="None" '
        'MarkerEnd="None" SlipPerPageLimit="1" AlternateLayoutLength="0"/>'
    )
    parts.append('<idPkg:BackingStory src="XML/BackingStory.xml"/>')
    parts.append('<idPkg:Tags src="XML/Tags.xml"/>')
    body = (
        f'<Document xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging" '
        f'DOMVersion="17.0" Self="d" StoryList="{" ".join(story_ids)}" Name="{_escape(name)}" '
        'ZeroPoint="0 0" ActiveLayer="ulayer1" PageItemUIDToLocationDataMap="[]" '
        'TransparencyDefaultContainerObject="n">'
        '<idPkg:Layer src="Resources/Layers.xml"/>' + "".join(parts) + "</Document>"
    )
    return _xml('<?aid style="50" type="document" readerVersion="6.0" featureSet="257" product="17.0(0)" ?>\n' + body)


def _layers_xml() -> str:
    """Build the single layer every page item sits on."""
    body = (
        '<Layer Self="ulayer1" Name="Layer 1" Visible="true" Locked="false" Printable="true" '
        'IgnoreWrap="false" ShowGuides="true" LockGuides="false" UI="true" '
        'Expendable="false"/>'
    )
    return _xml(f'<idPkg:Layer xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Layer>')


def _backing_story_xml() -> str:
    """Build the backing story InDesign requires in every document."""
    body = (
        '<Story Self="ubacking" StoryTitle="$ID/" AppliedTOCStyle="n" TrackChanges="false">'
        '<StoryPreference OpticalMarginAlignment="false" OpticalMarginSize="12" '
        'FrameType="TextFrameType" StoryOrientation="Horizontal" '
        'StoryDirection="LeftToRightDirection"/></Story>'
    )
    return _xml(f'<idPkg:Story xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Story>')


def _tags_xml() -> str:
    """Build the empty tag set."""
    body = '<XMLTag Self="XMLTag/$ID/Root" Name="$ID/Root" TagColor="Light Blue"/>'
    return _xml(f'<idPkg:Tags xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging">{body}</idPkg:Tags>')


def _container_xml() -> str:
    """Build META-INF/container.xml."""
    return _xml(
        '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
        '<rootfiles><rootfile full-path="designmap.xml" '
        'media-type="text/xml"/></rootfiles></container>'
    )


def _metadata_xml(spec: DeckSpec) -> str:
    """Build META-INF/metadata.xml."""
    title = f"OWASP Cornucopia {spec.edition} {spec.version} {spec.language} cards template"
    return _xml(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{_escape(title)}</rdf:li></rdf:Alt></dc:title>'
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
    )


def write_idml(spec: DeckSpec, output_path: str, layout: str = "tarot") -> str:
    """Write the IDML package for a deck and return the path written."""
    pages = build_pages(spec, layout)
    width, height = (value * MM_TO_PT for value in CARD_SIZES[layout])
    ids = _Ids()

    spread_parts: List[Tuple[str, str]] = []
    story_parts: List[Tuple[str, str]] = []
    spread_ids: List[str] = []
    page_ids: List[str] = []
    story_ids: List[str] = []

    for page in pages:
        spread_id = ids.take()
        page_id = ids.take()
        xml, stories = _spread_xml(spread_id, page_id, page, width, height, ids)
        spread_parts.append((spread_id, xml))
        spread_ids.append(spread_id)
        page_ids.append(page_id)
        for story_id, _, frame in stories:
            story_ids.append(story_id)
            story_parts.append(
                (
                    story_id,
                    _story_xml(story_id, frame.story, frame.style, frame.font_size, frame.story_title),
                )
            )

    folder = os.path.dirname(os.path.abspath(output_path))
    if folder:
        os.makedirs(folder, exist_ok=True)

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
        # The mimetype entry must come first and must not be compressed.
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.adobe.indesign-idml-package")
        archive.writestr("META-INF/container.xml", _container_xml())
        archive.writestr("META-INF/metadata.xml", _metadata_xml(spec))
        archive.writestr("designmap.xml", _designmap_xml(spec, pages, spread_ids, page_ids, story_ids))
        archive.writestr("Resources/Graphic.xml", _graphic_xml(spec))
        archive.writestr("Resources/Fonts.xml", _fonts_xml())
        archive.writestr("Resources/Styles.xml", _styles_xml())
        archive.writestr("Resources/Preferences.xml", _preferences_xml(width, height))
        archive.writestr("Resources/Layers.xml", _layers_xml())
        archive.writestr("MasterSpreads/MasterSpread_un.xml", _master_spread_xml(width, height))
        for spread_id, xml in spread_parts:
            archive.writestr(f"Spreads/Spread_{spread_id}.xml", xml)
        for story_id, xml in story_parts:
            archive.writestr(f"Stories/Story_{story_id}.xml", xml)
        written: Set[str] = set()
        for page in pages:
            for image in page.images:
                name = os.path.basename(image.path)
                if name in written:
                    continue
                archive.write(image.path, f"Links/{name}")
                written.add(name)
        archive.writestr("XML/BackingStory.xml", _backing_story_xml())
        archive.writestr("XML/Tags.xml", _tags_xml())
    return output_path


# ---------------------------------------------------------------------------
# PDF preview
# ---------------------------------------------------------------------------


def _card_lookup(spec: DeckSpec) -> Dict[Tuple[str, str], Card]:
    """Index every card by its suit id and card id, Jokers under WC."""
    cards: Dict[Tuple[str, str], Card] = {}
    for suit in spec.suits:
        for card in suit.cards:
            cards[(suit.id, card.id)] = card
    for card in spec.jokers:
        cards[("WC", card.id)] = card
    return cards


def _sample_text(spec: DeckSpec, story: str, cards: Optional[Dict[Tuple[str, str], Card]] = None) -> str:
    """Replace a placeholder with the card text it stands for, for the preview."""
    if not story.startswith("${"):
        return story
    key = story[2:-1]
    if key.startswith("Common_"):
        return spec.common.get(key[len("Common_") :], key)
    if key.endswith("_suit"):
        suit_id = key[: -len("_suit")]
        for suit in spec.suits:
            if suit.id == suit_id:
                return suit.name
        return "WILD CARD" if suit_id == "WC" else key

    # Card placeholders are ${<suit>_<card>_<tag>}, and the Jokers sit in the
    # wild card suit, which is not one of the playing suits in the spec.
    cards = cards or _card_lookup(spec)
    suit_id, _, rest = key.partition("_")
    if suit_id not in {suit.id for suit in spec.suits} and suit_id != "WC":
        return key
    for (card_suit, card_id), card in cards.items():
        if card_suit == suit_id and rest.startswith(card_id + "_"):
            return getattr(card, rest[len(card_id) + 1 :], "") or ""
    return key


def render_preview(spec: DeckSpec, output_path: str, layout: str = "tarot") -> str:
    """Render the generated layout to a PDF so the pages can be looked at.

    The frames, sizes and text are the ones that go into the IDML, with the
    placeholders filled from the YAML. This is a check of the layout, not a
    substitute for opening the template in InDesign.
    """
    colours_module = importlib.import_module("reportlab.lib.colors")
    canvas_module = importlib.import_module("reportlab.pdfgen.canvas")
    CMYKColor = colours_module.CMYKColor

    pages = build_pages(spec, layout)
    width, height = (value * MM_TO_PT for value in CARD_SIZES[layout])
    colours = {suit.colour_name: suit.colour_cmyk for suit in spec.suits}
    colours.update(
        {
            "back-panel": (100.0, 85.0, 30.0, 20.0),
            "back-rule": (0.0, 0.0, 0.0, 0.0),
        }
    )

    folder = os.path.dirname(os.path.abspath(output_path))
    if folder:
        os.makedirs(folder, exist_ok=True)

    font_name = _measure_font()
    pdf = canvas_module.Canvas(output_path, pagesize=(width, height))
    overflowed: List[str] = []
    for page in pages:
        for image in page.images:
            left, top, right, bottom = image.bounds
            pdf.drawImage(image.path, left, height - bottom, right - left, bottom - top, mask="auto")
        for rect in page.rects:
            cmyk = colours.get(rect.colour, (0.0, 0.0, 0.0, 0.45))
            pdf.setFillColor(
                CMYKColor(cmyk[0] / 100.0, cmyk[1] / 100.0, cmyk[2] / 100.0, cmyk[3] / 100.0, alpha=rect.tint / 100.0)
            )
            left, top, right, bottom = rect.bounds
            pdf.rect(left, height - bottom, right - left, bottom - top, stroke=0, fill=1)
        for frame in page.frames:
            text = _sample_text(spec, frame.story)
            left, top, right, bottom = frame.bounds
            frame_width = right - left
            frame_height = bottom - top
            # The size was chosen when the page was built, so the preview draws
            # exactly what the IDML asks for instead of fitting a second time.
            size = frame.font_size
            lines = wrap_text(text, size, frame_width, font_name)
            if text_height(lines, size) > frame_height + 0.01:
                overflowed.append(f"{page.name}/{frame.name}")
            pdf.setFillColor(CMYKColor(0, 0, 0, 1))
            pdf.setFont(font_name, size)
            line_height = size * 1.25
            y = height - top - size
            for line in lines:
                pdf.drawString(left, y, line)
                y -= line_height
        pdf.showPage()
    pdf.save()
    if overflowed:
        sys.stderr.write(f"{len(overflowed)} frames overflow their text frame: {', '.join(overflowed[:10])}\n")
    return output_path


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------


def build_argument_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the template command."""
    parser = argparse.ArgumentParser(
        prog="convert.py template",
        description="Generate an IDML card template from a Cornucopia card YAML file.",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "-y", "--yaml", required=True, help="Card YAML file to read, e.g. source/webapp-cards-3.0-en.yaml"
    )
    parser.add_argument(
        "-l",
        "--layout",
        default="tarot",
        choices=sorted(CARD_SIZES),
        help=f"Card size to lay out. Default=tarot. Choices={sorted(CARD_SIZES)}",
    )
    parser.add_argument(
        "-o", "--output", default="", help="IDML file to write. Defaults to output/<deck>_cards_template.idml"
    )
    parser.add_argument("--preview", default="", help="Also render the layout to this PDF path for a visual check")
    parser.add_argument("--max-suits", type=int, default=MAX_SUITS, help=f"Most suits to accept. Default={MAX_SUITS}")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the template command. Returns a process exit code."""
    parser = build_argument_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        spec = load_deck(args.yaml, max_suits=args.max_suits)
    except (TemplateError, OSError) as error:
        sys.stderr.write(f"{error}\n")
        return 1

    output = args.output
    if not output:
        stem = f"owasp_cornucopia_{spec.edition}_{spec.version}_{spec.language}_cards_template".lower()
        output = os.path.join("output", f"{stem}.idml")

    try:
        write_idml(spec, output, args.layout)
    except TemplateError as error:
        sys.stderr.write(f"{error}\n")
        return 1

    print(f"Wrote {output}: {spec.card_count} cards, {len(spec.jokers)} jokers, {len(spec.suits)} suits")

    if args.preview:
        try:
            render_preview(spec, args.preview, args.layout)
        except ImportError:
            sys.stderr.write("Cannot render the preview: reportlab is not installed\n")
            return 1
        print(f"Wrote {args.preview}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
