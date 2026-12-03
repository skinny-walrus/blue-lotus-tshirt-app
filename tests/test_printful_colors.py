from copy import deepcopy

import pytest

from app import COLORS, SIZES, _catalog_variant_ids, _variant_id_for, _variant_map, create_app
from printful_layout import load_layout


def test_every_storefront_selection_has_one_exact_printful_variant():
    layout = load_layout()
    index = _catalog_variant_ids(layout)
    assert len(index) == len(COLORS) * len(SIZES) == 30
    assert len(set(index.values())) == 30
    for details in COLORS.values():
        for size in SIZES:
            color = details["printful_color"]
            (variant,) = [
                row for row in layout["variants"]
                if (row["color"], row["size"]) == (color, size)
            ]
            assert index[(color, size)] == variant["id"]
            assert details["hex"] == variant["color_code"]


def test_duplicate_catalog_selection_fails():
    layout = load_layout()
    duplicate = deepcopy(next(
        row for row in layout["variants"] if row["color"] == "Grey" and row["size"] == "M"
    ))
    duplicate["id"] = 1
    layout["variants"].append(duplicate)
    with pytest.raises(ValueError, match="Multiple Printful variants for Grey M"):
        _catalog_variant_ids(layout)


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ('{"Gray|M": 123, "Grey|M": 456}', 123),
        ('{"Grey|M": "456"}', 456),
        ('{"Gray|M": "invalid", "Grey|M": 456}', 456),
        ('{"Gray|M": 0}', None),
        ('[]', None),
    ],
)
def test_variant_override_prefers_storefront_key_and_preserves_catalog_defaults(
    tmp_path, configured, expected,
):
    app = create_app({"ORDER_DATABASE": tmp_path / "orders.db", "PRINTFUL_VARIANT_IDS": configured})
    index = app.config["PRINTFUL_CATALOG_VARIANTS"]
    overrides = _variant_map(app)
    assert _variant_id_for(app, "Gray", "M", overrides) == (expected or index["Grey", "M"])
    assert _variant_id_for(app, "Gray", "L", overrides) == index["Grey", "L"]


def test_ice_blue_front_and_back_use_own_template_images():
    from app import app

    with app.test_client() as client:
        gray = client.get("/api/config?color=Gray").json["layout"]["designs"]["Beagle"]
        ice = client.get("/api/config?color=Ice+Blue").json["layout"]["designs"]["Beagle"]
        for side in ("front", "back"):
            assert ice[side]["background_color"] == "#7a9096"
            assert ice[side]["image_path"] == f"/static/garment-ice-blue-{side}.webp"
            assert ice[side]["image_path"] != gray[side]["image_path"]
            response = client.get(ice[side]["image_path"])
            assert response.status_code == 200
            assert response.mimetype == "image/webp"
