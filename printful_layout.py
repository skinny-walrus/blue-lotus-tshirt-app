"""Validate shirt print placements and map them into Printful and preview coordinates."""

from copy import deepcopy
import json
from math import isfinite
from pathlib import Path
import re

from PIL import Image

ROOT = Path(__file__).resolve().parent
LAYOUT_FILE = ROOT / "printful" / "layout_1717.json"
PLACEMENTS_FILE = ROOT / "printful" / "placements.json"
STATIC_DIR = ROOT / "static"
CHEST_EMBROIDERY_FILE = ROOT / "printful" / "chest_logo_embroidery.json"
CHEST_EMBROIDERY_ART = "bhante-sujatha-logo-embroidery.png"
# Printful v1 uses this placement-specific key for left-chest thread colors.
CHEST_THREAD_OPTION = "thread_colors_chest_left"
PLACEMENTS = {"front", "back", "embroidery_chest_left", "label_outside"}


class PlacementError(ValueError):
    """A shirt placement or its Printful geometry cannot be used."""


def _read_json(path):
    try:
        with path.open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, ValueError) as error:
        raise PlacementError(f"Cannot load {path}: {error}") from error


def _image_size(file):
    if not isinstance(file, str) or not file:
        raise PlacementError("file must be a path under static/")
    static = STATIC_DIR.resolve()
    relative = Path(file)
    path = (static / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(static):
        raise PlacementError(f"file {file!r} must be under static/")
    try:
        with Image.open(path) as image:
            return image.size
    except (OSError, ValueError) as error:
        raise PlacementError(f"cannot open artwork file {file!r}: {error}") from error


def _number(record, field, *, positive=False):
    value = record.get(field)
    if type(value) not in (int, float) or not isfinite(value) or value < 0 or (positive and value == 0):
        requirement = "positive" if positive else "nonnegative"
        raise PlacementError(f"{field} must be a finite {requirement} number")
    return value


def _area_dimensions(layout, face):
    try:
        groups = layout["placements"][face]
        dimensions = {(area["width"], area["height"], area["dpi"]) for area in groups}
    except (KeyError, TypeError) as error:
        raise PlacementError(f"missing or malformed Printful print area for {face!r}") from error
    if len(dimensions) != 1:
        raise PlacementError(f"{face!r} requires one print area size and DPI across variants")
    width, height, dpi = dimensions.pop()
    if any(type(value) is not int or value <= 0 for value in (width, height, dpi)):
        raise PlacementError(f"invalid Printful print area dimensions for {face!r}")
    return width, height, dpi


def to_printful_position(placement, layout):
    """Return a v1 position in whole pixels, with height taken from the original image."""
    face = placement.get("placement")
    if face not in PLACEMENTS:
        raise PlacementError(f"unsupported placement {face!r}")
    area_width, area_height, dpi = _area_dimensions(layout, face)
    file = placement["file"]
    try:
        image_width, image_height = layout["image_sizes"][file]
    except KeyError as error:
        raise PlacementError(f"no image dimensions loaded for {file!r}") from error

    width = _number(placement, "width_in", positive=True) * dpi
    height = width * image_height / image_width
    top = _number(placement, "top_in") * dpi
    align = placement.get("align")
    if align == "center":
        left = (area_width - width) / 2
    elif align == "wearer_left_chest" and face == "front":
        left = area_width - width - _number(placement, "edge_margin_in") * dpi
    else:
        raise PlacementError(f"unsupported alignment {align!r} for {face!r}")

    if left < 0 or left + width > area_width or top + height > area_height:
        raise PlacementError(f"{face} artwork box does not fit inside the print area")
    pixel_width, pixel_height = round(width), round(height)
    pixel_left, pixel_top = round(left), round(top)
    if (min(pixel_width, pixel_height) < 1 or pixel_left + pixel_width > area_width
            or pixel_top + pixel_height > area_height):
        raise PlacementError(f"{face} artwork box does not fit after rounding to print pixels")
    return {
        "area_width": area_width,
        "area_height": area_height,
        "width": pixel_width,
        "height": pixel_height,
        "top": pixel_top,
        "left": pixel_left,
        "limit_to_print_area": True,
    }


def to_preview_box(placement, layout, template):
    """Return left, top, and width as numbers on the template's percentage scale."""
    if template.get("placement") != placement.get("placement"):
        raise PlacementError("preview template and artwork placement must match")
    position = to_printful_position(placement, layout)
    width_scale = _number(template, "print_area_width", positive=True) / position["area_width"]
    height_scale = _number(template, "print_area_height", positive=True) / position["area_height"]
    image_width = _number(template, "template_width", positive=True)
    image_height = _number(template, "template_height", positive=True)
    return {
        "left": (_number(template, "print_area_left") + position["left"] * width_scale) / image_width * 100,
        "top": (_number(template, "print_area_top") + position["top"] * height_scale) / image_height * 100,
        "width": position["width"] * width_scale / image_width * 100,
    }


def _apply_chest_embroidery(records, virtue_designs):
    if not (STATIC_DIR / CHEST_EMBROIDERY_ART).is_file():
        raise PlacementError(
            f"CHEST_LOGO_METHOD=embroidery requires static/{CHEST_EMBROIDERY_ART}."
        )
    config = _read_json(CHEST_EMBROIDERY_FILE)
    try:
        embroidery = config["placement"]
        colors = config["thread_colors"]
        if (embroidery["placement"] != "embroidery_chest_left"
                or embroidery["file"] != CHEST_EMBROIDERY_ART):
            raise ValueError
        if (not isinstance(colors, list) or not colors
                or any(not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color)
                       for color in colors)):
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise PlacementError(f"Invalid chest embroidery placement or thread_colors in {CHEST_EMBROIDERY_FILE}.") from error
    for design in virtue_designs:
        placements = records[design]
        if not isinstance(placements, list):
            raise PlacementError(f"{design!r}: expected a list of placements")
        front = [i for i, row in enumerate(placements) if isinstance(row, dict) and row.get("placement") == "front"]
        if len(front) != 1:
            raise PlacementError(f"{design!r}: expected one front placement to replace with chest embroidery")
        placements[front[0]] = {**embroidery, "thread_colors": [color.upper() for color in colors]}


def load_layout(*, designs=None, virtue_designs=None, chest_logo_method="dtg"):
    """Load the catalog snapshot and all named placement records, and validate their boxes."""
    if chest_logo_method not in ("dtg", "embroidery"):
        raise PlacementError("CHEST_LOGO_METHOD must be dtg or embroidery.")
    if designs is None or (chest_logo_method == "embroidery" and virtue_designs is None):
        from app import ARTWORKS, VIRTUE_ARTWORKS

        if designs is None:
            designs = (*ARTWORKS, *VIRTUE_ARTWORKS)
        if virtue_designs is None:
            virtue_designs = VIRTUE_ARTWORKS
    layout = _read_json(LAYOUT_FILE)
    records = _read_json(PLACEMENTS_FILE)
    if not isinstance(layout, dict) or not isinstance(records, dict):
        raise PlacementError("Printful layout and placement files must contain JSON objects")
    missing = set(designs) - records.keys()
    unknown = records.keys() - set(designs)
    if missing or unknown:
        raise PlacementError(f"Placement design keys do not match the catalog. Missing: {sorted(missing)}; unknown: {sorted(unknown)}")
    if chest_logo_method == "embroidery":
        _apply_chest_embroidery(records, virtue_designs)
    layout["design_placements"] = records
    layout["image_sizes"] = {}
    for design, placements in records.items():
        if not isinstance(placements, list) or not placements:
            raise PlacementError(f"{design!r}: expected a nonempty list of placements")
        faces = set()
        for placement in placements:
            try:
                file = placement["file"]
                if file not in layout["image_sizes"]:
                    layout["image_sizes"][file] = _image_size(file)
                to_printful_position(placement, layout)
                face = placement["placement"]
                if face in faces:
                    raise PlacementError(f"duplicate {face!r} placement")
                faces.add(face)
            except (KeyError, TypeError, AttributeError, PlacementError) as error:
                raise PlacementError(f"{design!r}: invalid placement: {error}") from error
    return layout


def placements_for(design, layout=None):
    """Look up a design by its exact catalog name."""
    if layout is None:
        layout = load_layout()
    try:
        return deepcopy(layout["design_placements"][design])
    except KeyError as error:
        raise PlacementError(f"No placements for design {design!r}") from error
