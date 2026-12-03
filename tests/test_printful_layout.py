import json

import pytest

from app import ARTWORKS, VIRTUE_ARTWORKS, create_app
import printful_layout as printing


@pytest.fixture
def layout():
    return printing.load_layout()


def test_every_shirt_has_a_named_record_and_its_original_art(layout):
    assert set(layout["design_placements"]) == ARTWORKS.keys() | VIRTUE_ARTWORKS.keys()
    for design, artwork in ARTWORKS.items():
        front, back = printing.placements_for(design, layout)
        assert (front["placement"], front["file"]) == ("front", artwork)
        assert (back["placement"], back["file"]) == ("label_outside", "bhante-sujatha-logo.png")
        assert front["status"] == back["status"] == "CONFIRM"
    for design, artwork in VIRTUE_ARTWORKS.items():
        front, back = printing.placements_for(design, layout)
        assert front["align"] == "wearer_left_chest"
        assert (front["placement"], front["file"]) == ("front", "bhante-sujatha-logo.png")
        assert (back["placement"], back["file"]) == ("back", artwork)
        assert front["status"] == back["status"] == "CONFIRM"


def test_centered_breed_position_matches_hand_calculation(layout):
    front, _ = printing.placements_for("Beagle", layout)
    # A 9 × 11.5 in image centered in a 12 × 16 in area at 150 DPI.
    assert printing.to_printful_position(front, layout) == {
        "area_width": 1800,
        "area_height": 2400,
        "width": 1350,
        "height": 1725,
        "top": 150,
        "left": 225,
        "limit_to_print_area": True,
    }


def test_left_chest_uses_viewers_right_and_one_inch_right_margin(layout):
    front, _ = printing.placements_for("Mettā Loving-kindness", layout)
    position = printing.to_printful_position(front, layout)
    # 12 - 3.5 - 1 = 7.5 inches from the viewer's left.
    assert (position["left"], position["top"], position["width"], position["height"]) == (
        1125, 150, 525, 525,
    )
    assert position["area_width"] - position["left"] - position["width"] == 150


def test_preview_position_scales_against_the_template_print_area(layout):
    front, _ = printing.placements_for("Beagle", layout)
    template = {
        "placement": "front",
        "template_width": 1200,
        "template_height": 1600,
        "print_area_left": 200,
        "print_area_top": 100,
        "print_area_width": 600,
        "print_area_height": 800,
    }
    # At one third the printfile scale, x = 200 + 75, y = 100 + 50, width = 450.
    assert printing.to_preview_box(front, layout, template) == pytest.approx({
        "left": 22.9166666667,
        "top": 9.375,
        "width": 37.5,
    })


def test_embroidery_uses_its_own_print_resolution(layout):
    logo, _ = printing.placements_for("Mettā Loving-kindness", layout)
    logo.update(placement="embroidery_chest_left", align="center", width_in=2.0)
    position = printing.to_printful_position(logo, layout)
    assert (position["area_width"], position["area_height"]) == (1200, 1200)
    assert (position["left"], position["top"], position["width"], position["height"]) == (
        300, 300, 600, 600,
    )


@pytest.fixture
def placement_file(tmp_path, monkeypatch):
    path = tmp_path / "placements.json"
    path.write_bytes(printing.PLACEMENTS_FILE.read_bytes())
    monkeypatch.setattr(printing, "PLACEMENTS_FILE", path)
    return path


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"file": "not-a-file.png"}, "cannot open artwork file"),
        ({"file": "../app.py"}, "must be under static/"),
        ({"width_in": 13}, "does not fit inside the print area"),
        ({"top_in": 5}, "does not fit inside the print area"),
        ({"align": "wearer_left_chest", "edge_margin_in": 4}, "does not fit inside the print area"),
        ({"width_in": 0}, "width_in must be a finite positive number"),
        ({"placement": "sleeve"}, "unsupported placement"),
    ],
)
def test_invalid_design_fails_on_load(placement_file, changes, message):
    records = json.loads(placement_file.read_text())
    records["Beagle"][0].update(changes)
    placement_file.write_text(json.dumps(records))

    with pytest.raises(printing.PlacementError, match=f"Beagle.*{message}"):
        printing.load_layout()


def test_missing_design_fails_at_flask_startup(placement_file):
    records = json.loads(placement_file.read_text())
    del records["Beagle"]
    placement_file.write_text(json.dumps(records))

    with pytest.raises(printing.PlacementError, match="Missing:.*Beagle"):
        create_app()


def test_design_placement_can_override_the_starting_size(placement_file):
    records = json.loads(placement_file.read_text())
    records["Beagle"][0]["width_in"] = 8.0
    placement_file.write_text(json.dumps(records))

    layout = printing.load_layout()
    beagle, _ = printing.placements_for("Beagle", layout)
    other, _ = printing.placements_for("Dachshund", layout)
    assert printing.to_printful_position(beagle, layout)["width"] == 1200
    assert printing.to_printful_position(other, layout)["width"] == 1350



def test_outside_label_uses_its_own_three_inch_print_area(layout):
    _, label = printing.placements_for("Beagle", layout)
    assert printing.to_printful_position(label, layout) == {
        "area_width": 450,
        "area_height": 450,
        "width": 450,
        "height": 450,
        "top": 0,
        "left": 0,
        "limit_to_print_area": True,
    }
