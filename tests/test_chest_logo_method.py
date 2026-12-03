from io import BytesIO
import json
from pathlib import Path
from unittest.mock import Mock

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


def test_default_does_not_require_an_embroidery_file(tmp_path, monkeypatch):
    monkeypatch.delenv("CHEST_LOGO_METHOD", raising=False)
    app = make_app(tmp_path)
    assert app.config["CHEST_LOGO_METHOD"] == "dtg"
    front, back = printing.placements_for(DESIGN, app.extensions["printful_layout"])
    assert (front["placement"], front["file"]) == ("front", "bhante-sujatha-logo.png")
    assert back["placement"] == "back"
    assert "thread_colors" not in front


def test_missing_embroidery_art_stops_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "embroidery")
    monkeypatch.setattr(printing, "STATIC_DIR", tmp_path)
    with pytest.raises(
        printing.PlacementError,
        match=r"CHEST_LOGO_METHOD=embroidery requires static/bhante-sujatha-logo-embroidery\.png",
    ):
        make_app(tmp_path)


def test_rejects_unknown_method(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "screen-print")
    with pytest.raises(printing.PlacementError, match="CHEST_LOGO_METHOD must be dtg or embroidery"):
        make_app(tmp_path)


def test_embroidery_preview_selects_the_full_front_template_and_ignores_old_dtg_photo(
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
        data = client.get("/api/config").json["layout"]["designs"]
        front = data[DESIGN]["front"]
        assert front["placement"] == "embroidery_chest_left"
        assert front["artwork_path"] == "/static/bhante-sujatha-logo-embroidery.png"
        assert front["image_path"] == data["Beagle"]["front"]["image_path"]
        assert front["box"] == pytest.approx({"left": 58.0375, "top": 20.8125, "width": 7.458333333})
        page = client.get("/virtues/").data
        assert b'id="chestLogo"' in page
        assert b'/static/bhante-sujatha-logo-embroidery.png' in page
        assert filename.encode() not in page


def test_embroidery_order_and_mockup_use_same_artwork_position_and_thread_colors(
    embroidery_art, tmp_path, monkeypatch,
):
    monkeypatch.setenv("CHEST_LOGO_METHOD", "embroidery")
    monkeypatch.setenv("VIRTUES_AUTO_FULFILL", "true")
    app = make_app(tmp_path)
    storefront._save_order(app.config["ORDER_DATABASE"], "test-embroidered-order", "paid", [
        {"breed": DESIGN, "color": "Gray", "size": "M", "quantity": 1},
    ], 3500)
    send = Mock(return_value=BytesIO(b'{"result":{"id":789}}'))
    monkeypatch.setattr("app.urllib.request.urlopen", send)
    with app.test_request_context(base_url="https://store.example.test"):
        assert storefront._submit_printful_order(app, "test-embroidered-order", {}, {}) == 789
    item, = json.loads(send.call_args.args[0].data)["items"]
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
