import pytest

from app import _draft_printful_order, _submit_printful_order, create_app


@pytest.fixture
def app(tmp_path):
    return create_app({
        "ORDER_DATABASE": tmp_path / "orders.db",
        "EXPORT_DIR": tmp_path / "exports",
        "PRINTFUL_VARIANT_IDS": "{}",
    })


def test_printful_draft_uses_configured_pngs_and_pixel_positions(app):
    order = {
        "id": "test-order",
        "items": [{"breed": "Beagle", "color": "Gray", "size": "M", "quantity": 2}],
        "customer": {
            "name": "Sample Buyer", "email": "buyer@example.test",
            "address1": "1 Sample Road", "address2": "Apt 2", "city": "Woodstock",
            "state": "IL", "country": "US", "postal_code": "60098",
        },
    }
    with app.test_request_context():
        draft = _draft_printful_order(app, order, "https://store.example.test")
    assert draft["manual_items"] == []
    assert draft["printful_order"] == {
        "external_id": "test-order",
        "recipient": {
            "name": "Sample Buyer", "email": "buyer@example.test",
            "address1": "1 Sample Road", "address2": "Apt 2", "city": "Woodstock",
            "state_code": "IL", "country_code": "US", "zip": "60098",
        },
        "items": [
            {
                "variant_id": 15177,
                "quantity": 2,
                "files": [
                    {
                        "type": "front",
                        "url": "https://store.example.test/static/beagle-loving-kindness.png",
                        "position": {
                            "area_width": 1800, "area_height": 2400,
                            "width": 1350, "height": 1725,
                            "left": 225, "top": 150, "limit_to_print_area": True,
                        },
                    },
                    {
                        "type": "label_outside",
                        "url": "https://store.example.test/static/bhante-sujatha-logo.png",
                        "position": {
                            "area_width": 450, "area_height": 450,
                            "width": 450, "height": 450,
                            "left": 0, "top": 0, "limit_to_print_area": True,
                        },
                    },
                ],
            },
        ],
    }


def test_printful_submission_is_disabled(app):
    with pytest.raises(RuntimeError, match="Printful order submission is disabled"):
        _submit_printful_order(app, "any-order", {}, {})
