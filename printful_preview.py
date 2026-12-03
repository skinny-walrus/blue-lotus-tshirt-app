"""Build the storefront's local garment previews from the verified Printful snapshot."""

from pathlib import Path

from printful_layout import PlacementError, placements_for, to_preview_box
from printful_mockups import placement_side


def build_preview_layout(layout, colors, sizes, static_path, static_dir):
    """Return views by storefront color, exact design name, and shirt side."""
    if not layout.get("templates"):
        return {}

    views = {}
    designs = {
        design: placements_for(design, layout)
        for design in layout["design_placements"]
    }
    faces = {placement["placement"] for records in designs.values() for placement in records}
    for color, details in colors.items():
        variant_ids = {
            row["id"] for row in layout["variants"]
            if row["color"] == details["printful_color"] and row["size"] in sizes
        }
        templates = {}
        # Resolve full-shirt views first so detail placements use the same canvas.
        for face in ("front", "back", *sorted(faces - {"front", "back"})):
            matching = [
                row for row in layout["templates"]
                if row["placement"] == face and variant_ids.intersection(row["variant_ids"])
            ]
            if face in ("label_outside", "embroidery_chest_left"):
                full_view = templates[placement_side(face)]
                matching = [
                    row for row in matching
                    if all(row.get(key) == full_view.get(key) for key in (
                        "local_path", "template_width", "template_height", "background_color",
                    ))
                ]
            if len(matching) != 1 or not variant_ids <= set(matching[0]["variant_ids"]):
                raise PlacementError(f"Expected one {face} preview template covering all sizes of {color}")
            templates[face] = matching[0]

        views[color] = {}
        for design, records in designs.items():
            views[color][design] = {}
            for placement in records:
                face = placement["placement"]
                side = placement_side(face)
                if side in views[color][design]:
                    raise PlacementError(f"{design!r} has more than one preview placement for {side}")
                template = templates[face]
                local_path = template.get("local_path", "")
                relative_path = Path(local_path)
                if (relative_path.parent != Path("static/printful-templates")
                        or not (static_dir / "printful-templates" / relative_path.name).is_file()):
                    raise PlacementError(f"Missing cached {face} preview template for {color}")
                image_path = f"printful-templates/{relative_path.name}"
                if details.get("colorized_templates"):
                    image_path = details["image" if side == "front" else "back_image"]
                    if not (static_dir / image_path).is_file():
                        raise PlacementError(f"Missing {side} colorized template for {color}")
                artwork = Path(placement["file"])
                webp = Path("previews") / artwork.with_suffix(".webp")
                if (static_dir / webp).is_file():
                    artwork = webp
                views[color][design][side] = {
                    "image_path": f"{static_path}/{image_path}",
                    "background_color": template["background_color"],
                    "aspect_ratio": template["template_width"] / template["template_height"],
                    "placement": face,
                    "artwork_path": f"{static_path}/{artwork.as_posix()}",
                    "box": to_preview_box(placement, layout, template),
                }
    return views
