"""Names and storefront lookup for locally saved Printful photos."""

import json
import re
import unicodedata


def _slug(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def mockup_filename(design, color, side):
    return f"{_slug(design)}-{_slug(color)}-{side}.jpg"


def placement_side(placement):
    return {"label_outside": "back", "embroidery_chest_left": "front"}.get(placement, placement)


def available_mockups(directory, static_url, designs, colors, design_placements):
    """Expose manifest JPEGs that still exist under the local mockup directory."""
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        records = manifest.get("images", [])
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(records, list):
        return {}
    expected = {
        (design, placement_side(art["placement"])): art["placement"]
        for design in designs for art in design_placements[design]
    }
    photos = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        design, color, side = (record.get(key) for key in ("design", "color", "side"))
        if (not all(isinstance(value, str) for value in (design, color, side))
                or design not in designs or color not in colors or side not in ("front", "back")):
            continue
        placement = expected.get((design, side))
        # Existing photos predate the placement field and all use DTG.
        if (not placement or (record.get("placement") or placement) != placement
                or (placement == "embroidery_chest_left" and "placement" not in record)):
            continue
        name = mockup_filename(design, color, side)
        width, height = record.get("width"), record.get("height")
        if (record.get("image") != name or not (directory / name).is_file()
                or any(type(value) is not int or value < 1 for value in (width, height))):
            continue
        photos.setdefault(color, {}).setdefault(design, {})[side] = {
            "image_path": f"{static_url}/mockups/{name}",
            "aspect_ratio": width / height,
        }
    return photos
