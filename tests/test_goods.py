import json
from pathlib import Path
import re

from app import create_app


def make_client(tmp_path, **config):
    return create_app({
        "TESTING": True,
        "ORDER_DATABASE": tmp_path / "orders.db",
        "EXPORT_DIR": tmp_path / "exports",
        **config,
    }).test_client()


def test_goods_lists_both_caps_and_every_mala(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/goods")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "<h1>Mindful Goods</h1>" in body
    assert "<h2 id=\"goods-caps\">Caps</h2>" in body
    assert "<h2 id=\"goods-malas\">Malas</h2>" in body
    assert "<h2 id=\"goods-totes\">Totes – coming soon</h2>" in body
    assert body.count("Pricing and ordering coming soon") == 3

    products = client.application.extensions["goods_products"]
    assert len(products) == 5
    for name, product in products.items():
        assert f"<h3>{name}</h3>" in body
        assert client.get("/static/" + product["image"]).status_code == 200
        assert (f'data-goods-name="{name}"' in body) == (product["category"] == "caps")
    assert body.count("$35.00") == 2


def test_goods_navigation_replaces_old_malas_links_and_virtue_cap_options(tmp_path):
    client = make_client(tmp_path)
    for path in ("/malas", "/malas/"):
        response = client.get(path)
        assert response.status_code == 301
        assert response.headers["Location"] == "/goods"
    for path in ("/", "/virtues/", "/goods"):
        body = client.get(path).get_data(as_text=True)
        assert 'href="/goods"' in body
        assert ">Mindful Goods</a>" in body
        assert 'href="/malas/' not in body
    virtues = client.get("/virtues/").get_data(as_text=True)
    selector = re.search(r'<select id="virtue">(.+?)</select>', virtues).group(1)
    assert "Loving-kindness" in selector and "Compassion" in selector
    assert "Cap" not in selector


def test_empty_totes_section_can_be_hidden_in_catalog(tmp_path):
    catalog = json.loads((Path(__file__).resolve().parents[1] / "goods.json").read_text())
    next(section for section in catalog["categories"] if section["id"] == "totes")["show_empty"] = False
    path = tmp_path / "goods.json"
    path.write_text(json.dumps(catalog))
    client = make_client(tmp_path, GOODS_CATALOG_PATH=path)
    assert b'goods-totes' not in client.get("/goods").data
