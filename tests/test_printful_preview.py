from pathlib import Path

import pytest

import app as storefront
from printful_layout import PlacementError, load_layout
from printful_preview import build_preview_layout


def test_config_uses_selected_colors_and_original_placement_geometry():
    with storefront.app.test_client() as client:
        gray = client.get("/api/config").json["layout"]
        blue = client.get("/api/config?color=Mystic+Blue").json["layout"]
        assert client.get("/api/config?color=Stone").status_code == 400

        assert gray["color"] == "Gray"
        assert blue["color"] == "Mystic Blue"
        assert gray["designs"].keys() == storefront.ARTWORKS.keys() | storefront.VIRTUE_ARTWORKS.keys()
        breed = gray["designs"]["Beagle"]
        virtue = gray["designs"]["Mettā Loving-kindness"]
        assert breed["front"]["background_color"] == "#92928f"
        assert blue["designs"]["Beagle"]["front"]["background_color"] == "#5068AB"
        assert breed["front"]["box"] == pytest.approx({
            "left": 36.4083333333, "top": 18.75, "width": 26.85,
        })
        assert virtue["front"]["box"]["left"] > 50
        assert virtue["back"]["box"]["width"] == pytest.approx(32.8166666667)
        assert breed["back"]["placement"] == "label_outside"
        assert breed["back"]["artwork_path"] == "/static/bhante-sujatha-logo.png"
        assert breed["back"]["image_path"] == virtue["back"]["image_path"]
        assert breed["back"]["box"] == pytest.approx({"left": 45, "top": 10, "width": 10})
        for view in (*breed.values(), *virtue.values()):
            assert view["image_path"].startswith("/static/printful-templates/")
            assert client.get(view["image_path"]).status_code == 200


def test_both_pages_render_first_template_and_inline_box(monkeypatch):
    monkeypatch.setattr(storefront, "available_mockups", lambda *args: {})
    with storefront.app.test_client() as client:
        for path, artwork in (("/kindness/", b"rescue-dog-loving-kindness.webp"), ("/virtues/", b"metta-loving-kindness.webp")):
            page = client.get(path).data
            assert b'printful-template" id="shirt"' in page
            assert b'style="background-color:#92928f"' in page
            assert b'style="left:' in page
            assert artwork in page


def test_photo_fallback_requires_snapshot_without_templates(monkeypatch, tmp_path):
    monkeypatch.setattr(storefront, "available_mockups", lambda *args: {})
    layout = load_layout()
    layout.pop("templates")
    monkeypatch.setattr(storefront, "load_layout", lambda **_: layout)
    app = storefront.create_app({"ORDER_DATABASE": tmp_path / "orders.db"})
    with app.test_client() as client:
        assert client.get("/api/config").json["layout"]["designs"] == {}
        assert b'/static/garment-ivory.png' in client.get("/kindness/").data
        assert b'/static/garment-ivory.png' in client.get("/virtues/").data


def test_partial_template_snapshot_does_not_silently_fall_back():
    layout = load_layout()
    layout["templates"] = [row for row in layout["templates"] if row["placement"] != "front"]
    with pytest.raises(PlacementError, match="Expected one front preview template"):
        build_preview_layout(layout, {"Gray": storefront.COLORS["Gray"]}, storefront.SIZES, "/static", Path("static"))
