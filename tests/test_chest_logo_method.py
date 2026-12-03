import json

from PIL import Image
import pytest

import app as storefront
import printful_layout as printing
from scripts.generate_mockups import make_jobs

DESIGN = "Mettā Loving-kindness"


@pytest.fixture
def embroidery_art(tmp_path, monkeypatch):
    # Build a complete test-only static tree with the real source aspect ratios.
    static = tmp_path / "artwork"
    static.mkdir()
    originals = set(storefront.ARTWORKS.values()) | set(storefront.VIRTUE_ARTWORKS.values())
    for filename in originals | {"bhante-sujatha-logo.png"}:
        with Image.open(printing.STATIC_DIR / filename) as original:
            size = (round(original.width / 10), round(original.height / 10))
        Image.new("RGBA", size).save(static / filename)
    Image.new("RGBA", (768, 768), (226, 92, 39, 255)).save(static / printing.CHEST_EMBROIDERY_ART)
    monkeypatch.setattr(printing, "STATIC_DIR", static)
    return static


def make_app(tmp_path):
    return storefront.create_app({
        "ORDER_DATABASE": tmp_path / "orders.db",
        "EXPORT_DIR": tmp_path / "exports",
        "PRINTFUL_TOKEN": "test-token",
        "PRINTFUL_VARIANT_IDS": "{}",
    })


def test_default_does_not_require_an_embroidery_file(embroidery_art, tmp_path, monkeypatch):
    (embroidery_art / printing.CHEST_EMBROIDERY_ART).unlink()
    monkeypatch.delenv("CHEST_LOGO_METHOD", raising=False)
    app = make_app(tmp_path)
    assert app.config["CHEST_LOGO_METHOD"] == "dtg"
    front, back = printing.placements_for(DESIGN, app.extensions["printful_layout"])
    assert (front["placement"], front["file"]) == ("front", "bhante-sujatha-logo.png")
    assert back["placement"] == "back"
    assert "thread_colors" not in front
    with app.test_client() as client:
        assert client.get("/api/config").json["logo_styles"] == [{"value": "printed", "label": "Printed"}]


def test_missing_embroidery_art_stops_startup(embroidery_art, tmp_path, monkeypatch):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "embroidery")
    (embroidery_art / printing.CHEST_EMBROIDERY_ART).unlink()
    with pytest.raises(
        printing.PlacementError,
        match=r"CHEST_LOGO_METHOD=embroidery requires static/bhante-sujatha-logo-embroidery\.png",
    ):
        make_app(tmp_path)


def test_rejects_unknown_method(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "screen-print")
    with pytest.raises(printing.PlacementError, match="CHEST_LOGO_METHOD must be dtg or embroidery"):
        make_app(tmp_path)


def test_storefront_defaults_to_printed_even_when_tooling_uses_embroidery(
    embroidery_art, tmp_path, monkeypatch,
):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "embroidery")
    photos = tmp_path / "mockups"
    photos.mkdir()
    filename = "metta-loving-kindness-gray-front.jpg"
    (photos / filename).touch()
    (photos / "manifest.json").write_text(json.dumps({"images": [{
        "design": DESIGN, "color": "Gray", "side": "front", "image": filename,
        "width": 1000, "height": 1000,
    }]}))
    real_lookup = storefront.available_mockups
    monkeypatch.setattr(storefront, "available_mockups", lambda _, *args: real_lookup(photos, *args))
    app = make_app(tmp_path)

    with app.test_client() as client:
        config = client.get("/api/config").json
        data = config["layout"]["designs"]
        front = data[DESIGN]["front"]
        assert front["placement"] == "front"
        assert front["artwork_path"] == "/static/bhante-sujatha-logo.png"
        assert front["image_path"] == data["Beagle"]["front"]["image_path"]
        assert config["logo_styles"] == [
            {"value": "printed", "label": "Printed"},
            {"value": "embroidered", "label": "Embroidered",
             "artwork_path": "/static/bhante-sujatha-logo-embroidery.png"},
        ]
        page = client.get("/virtues/").data
        assert b'id="chestLogo"' in page
        assert b'/static/bhante-sujatha-logo-embroidery.png' in page
        assert filename.encode() in page
        assert b'<option value="printed" selected>Printed</option>' in page
        assert b'<option value="embroidered">Embroidered</option>' in page
        assert config["pricing"]["embroidery_surcharge_cents"] == 500


def test_embroidery_order_and_mockup_use_same_artwork_position_and_thread_colors(
    embroidery_art, tmp_path, monkeypatch,
):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "embroidery")
    monkeypatch.setenv("VIRTUES_AUTO_FULFILL", "true")
    app = make_app(tmp_path)
    with app.test_request_context(base_url="https://store.example.test"):
        item = storefront._printful_order_item(app, {
            "breed": DESIGN, "color": "Gray", "size": "M", "quantity": 1,
            "logo_style": "embroidered",
        }, {})
    chest, back = item["files"]
    assert chest == {
        "type": "embroidery_chest_left",
        "url": "https://store.example.test/static/bhante-sujatha-logo-embroidery.png",
        "position": {
            "area_width": 1200, "area_height": 1200, "width": 750, "height": 750,
            "left": 225, "top": 75, "limit_to_print_area": True,
        },
    }
    assert back["type"] == "back"
    assert back["url"].endswith("/metta-loving-kindness.png")
    assert item["options"] == [{"id": "thread_colors_chest_left", "value": ["#E25C27", "#333366"]}]

    job, = make_jobs(
        app.extensions["printful_layout"], [DESIGN], {"Gray": storefront.COLORS["Gray"]},
        app.config["PRINTFUL_CATALOG_VARIANTS"], "https://store.example.test",
        embroidery_art, side="front",
    )
    assert job["payload"]["files"] == [{
        "placement": chest["type"], "image_url": chest["url"], "position": chest["position"],
    }]
    assert job["payload"]["product_options"] == {"thread_colors_chest_left": ["#E25C27", "#333366"]}
