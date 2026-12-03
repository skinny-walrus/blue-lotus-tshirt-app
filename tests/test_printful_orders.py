from io import BytesIO
import json
from unittest.mock import Mock

import pytest

from app import _save_order, _submit_printful_order, create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTUES_AUTO_FULFILL", raising=False)
    return create_app({
        "ORDER_DATABASE": tmp_path / "orders.db",
        "EXPORT_DIR": tmp_path / "exports",
        "PRINTFUL_TOKEN": "test-token",
        "PRINTFUL_STORE_ID": "12345",
        "PRINTFUL_VARIANT_IDS": "{}",
    })


def test_printful_order_sends_the_configured_pngs_and_pixel_positions(app, monkeypatch):
    app.config["VIRTUES_AUTO_FULFILL"] = True
    order_id = "test-order"
    _save_order(app.config["ORDER_DATABASE"], order_id, "paid", [
        {"breed": "Beagle", "color": "Gray", "size": "M", "quantity": 2},
        {"breed": "Mettā Loving-kindness", "color": "Moss", "size": "XL", "quantity": 1},
    ], 10500)
    checkout = {"customer_details": {"email": "buyer@example.test"}}
    shipping = {
        "name": "Sample Buyer",
        "address": {
            "line1": "1 Sample Road", "line2": "Apt 2", "city": "Woodstock",
            "state": "IL", "country": "US", "postal_code": "60098",
        },
    }
    send = Mock(return_value=BytesIO(b'{"result":{"id":789}}'))
    monkeypatch.setattr("app.urllib.request.urlopen", send)

    with app.test_request_context(base_url="https://store.example.test"):
        assert _submit_printful_order(app, order_id, checkout, shipping) == 789

    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.full_url == "https://api.printful.com/orders?confirm=true"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer test-token"
    assert request.get_header("X-pf-store-id") == "12345"
    assert json.loads(request.data) == {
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
            {
                "variant_id": 17702,
                "quantity": 1,
                "files": [
                    {
                        "type": "front",
                        "url": "https://store.example.test/static/bhante-sujatha-logo.png",
                        "position": {
                            "area_width": 1800, "area_height": 2400,
                            "width": 525, "height": 525,
                            "left": 1125, "top": 150, "limit_to_print_area": True,
                        },
                    },
                    {
                        "type": "back",
                        "url": "https://store.example.test/static/metta-loving-kindness.png",
                        "position": {
                            "area_width": 1800, "area_height": 2400,
                            "width": 1650, "height": 2100,
                            "left": 75, "top": 150, "limit_to_print_area": True,
                        },
                    },
                ],
            },
        ],
    }


def test_printful_keeps_mixed_orders_with_virtues_manual_by_default(app, monkeypatch):
    assert app.config["VIRTUES_AUTO_FULFILL"] is False
    _save_order(app.config["ORDER_DATABASE"], "manual-virtues-order", "paid", [
        {"breed": "Beagle", "color": "Gray", "size": "M", "quantity": 1},
        {"breed": "Mettā Loving-kindness", "color": "Moss", "size": "XL", "quantity": 1},
    ], 7000)
    send = Mock()
    monkeypatch.setattr("app.urllib.request.urlopen", send)

    with app.test_request_context(), pytest.raises(ValueError, match="Virtues shirts require manual fulfillment"):
        _submit_printful_order(app, "manual-virtues-order", {}, {})

    send.assert_not_called()


@pytest.mark.parametrize("auto_fulfill", [False, True])
def test_printful_keeps_caps_manual_before_sending_any_request(app, monkeypatch, auto_fulfill):
    app.config["VIRTUES_AUTO_FULFILL"] = auto_fulfill
    _save_order(app.config["ORDER_DATABASE"], "cap-order", "paid", [
        {"breed": "Mettā Loving-kindness Cap", "color": "Stone", "size": "One size fits all", "quantity": 1},
    ], 3500)
    send = Mock()
    monkeypatch.setattr("app.urllib.request.urlopen", send)

    with app.test_request_context(), pytest.raises(ValueError, match="Caps require manual fulfillment"):
        _submit_printful_order(app, "cap-order", {}, {})

    send.assert_not_called()
