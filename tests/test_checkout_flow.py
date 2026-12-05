import hashlib
import hmac
import json
import smtplib
import time
from unittest.mock import MagicMock, Mock

import pytest

from app import _get_order, create_app
from payments import payment_settings


CUSTOMER = {
    "name": "Sample Customer", "email": "customer@example.test", "address1": "1 Sample Avenue",
    "city": "Woodstock", "state": "IL", "postal_code": "60098", "country": "US",
}
BREED = {"breed": "Beagle", "color": "Gray", "size": "2XL", "quantity": 2}
VIRTUE = {"breed": "Mettā Loving-kindness", "color": "Ivory", "size": "M", "quantity": 1,
          "logo_style": "embroidered"}
CAP = {"breed": "Karuṇā Compassion Cap", "color": "Stone", "size": "One size fits all", "quantity": 1}
MALA = {"breed": "The Journey Mala Bracelet", "color": "As shown", "size": "One size", "quantity": 1}
TEST_WEBHOOK_SECRET = "whsec_mock"


def make_checkout(tmp_path, **config):
    app = create_app({
        "TESTING": True, "SECRET_KEY": "checkout-test-session", "ORDER_DATABASE": tmp_path / "orders.db",
        "EXPORT_DIR": tmp_path / "exports", "STRIPE_MODE": "stub", "STRIPE_AUTOMATIC_TAX": False,
        "STRIPE_SECRET_KEY": "", "STRIPE_PUBLISHABLE_KEY": "", "STRIPE_WEBHOOK_SECRET": "",
        "CHECKOUT_PUBLIC_ORIGIN": "https://shop.example.test", "ORDER_REVIEW_EMAIL": "", **config,
    })
    client = app.test_client()
    headers = {"X-CSRF-Token": client.get("/api/config").json["csrf_token"]}
    return app, client, headers


def create_review(client, headers, items, **fields):
    return client.post("/api/checkout/review", json={
        "items": items, "customer": CUSTOMER, "consent": True, **fields,
    }, headers=headers)


def review(client, headers, items):
    response = create_review(client, headers, items)
    assert response.status_code == 201
    return response.json["review_url"].split("/")[-1]


def pay(client, headers, order_id, total):
    return client.post(f"/api/checkout/{order_id}/pay", json={"total_cents": total}, headers=headers)


def get_order(app, order_id):
    return _get_order(app.config["ORDER_DATABASE"], order_id)


def test_totals_and_stub_checkout_with_a_mixed_cart(tmp_path, monkeypatch):
    with open("goods.json", encoding="utf-8") as file:
        catalog = json.load(file)
    next(item for item in catalog["products"] if item["name"] == MALA["breed"]).update(
        price_cents=2450, published=True,
    )
    goods = tmp_path / "goods.json"
    goods.write_text(json.dumps(catalog), encoding="utf-8")
    app, client, headers = make_checkout(
        tmp_path, GOODS_CATALOG_PATH=goods, ORDER_REVIEW_EMAIL="review@example.test",
        ORDER_EMAIL_FROM="sender@example.test", ORDER_EMAIL_TO="requests@example.test",
        SMTP_HOST="smtp.example.test", SMTP_PORT=587, SMTP_USE_SSL=False,
        SMTP_USERNAME="sender@example.test", SMTP_PASSWORD="smtp-test-password",
        PRINTFUL_TOKEN="printful-test-token",
    )
    smtp_factory = MagicMock()
    smtp_client = smtp_factory.return_value.__enter__.return_value
    smtp_client.send_message.return_value = {}
    monkeypatch.setattr("order_requests.smtplib.SMTP", smtp_factory)
    send = Mock(side_effect=AssertionError("Checkout must stay offline"))
    monkeypatch.setattr("urllib.request.urlopen", send)
    monkeypatch.setattr("requests.sessions.Session.request", send)
    monkeypatch.setattr("stripe.checkout.Session.create", send)
    monkeypatch.setattr("app._submit_printful_order", send)

    assert b"Review order" in client.get("/checkout").data
    order_id = review(client, headers, [BREED, VIRTUE, CAP, MALA])
    pending = get_order(app, order_id)
    assert pending["status"] == "pending"
    assert pending["customer"]["postal_code"] == "60098"
    assert pending["checkout"]["fulfillment"] is None
    assert pending["checkout"]["totals"] == {
        "merchandise_cents": 17550, "2xl_surcharge_cents": 600, "embroidery_surcharge_cents": 500,
        "shipping_cents": 500, "tax_cents": 0, "total_cents": 18050,
    }
    review_page = client.get(f"/checkout/review/{order_id}")
    assert review_page.headers["Cache-Control"] == "no-store"
    for label in (b"2XL surcharge", b"Embroidery surcharge", b"Shipping estimate", b"$180.50"):
        assert label in review_page.data
    assert app.test_client().get(f"/checkout/review/{order_id}").status_code == 404

    response = pay(client, headers, order_id, 18050)
    assert response.status_code == 200
    receipt = response.json["checkout_url"]
    assert b"Paid (stub)" in client.get(receipt).data
    assert app.test_client().get(receipt).status_code == 404
    paid = get_order(app, order_id)
    assert paid["status"] == "paid" and paid["total_cents"] == 18050
    draft = paid["checkout"]["fulfillment"]
    assert draft["printful_order"]["recipient"]["zip"] == "60098"
    assert len(draft["printful_order"]["items"]) == 1
    assert [item["breed"] for item in draft["manual_items"]] == [VIRTUE["breed"], CAP["breed"], MALA["breed"]]
    assert draft["manual_items"][0]["logo_style"] == "embroidered"
    assert app.config["VIRTUES_AUTO_FULFILL"] is False
    assert pay(client, headers, order_id, 18050).json["checkout_url"] == receipt
    assert get_order(app, order_id)["checkout"]["fulfillment"] == draft
    smtp_client.send_message.assert_called_once()
    smtp_client.login.assert_called_once_with("sender@example.test", "smtp-test-password")
    smtp_client.starttls.assert_called_once()
    message = smtp_client.send_message.call_args.args[0]
    assert message["To"] == "review@example.test"
    assert message["From"] == "sender@example.test"
    assert message["Subject"] == f"[STUB] Order #{order_id} – review Printful payload"
    summary = message.get_body().get_content()
    assert "Sample Customer <customer@example.test>" in summary
    assert "1 Sample Avenue\nWoodstock, IL 60098, US" in summary
    printful, manual = summary.split("Manual fulfillment")
    assert "Would go to Printful\n2 × Beagle | Gray | 2XL" in printful
    assert "Placement: front, outside collar label" in printful
    assert "Embroidered Bhante Sujatha logo, left chest" in manual
    assert "Karuṇā Compassion Cap | Stone | One size fits all" in manual
    assert "The Journey Mala Bracelet | As shown | One size" in manual
    assert "2XL surcharge: $6.00" in summary
    assert "Includes embroidery surcharge: $5.00" in summary
    assert "Shipping estimate: $5.00" in summary and "Order total: $180.50" in summary
    attachment, = message.iter_attachments()
    assert attachment.get_content_type() == "application/json"
    assert attachment.get_filename() == f"order-{order_id}-printful.json"
    assert json.loads(attachment.get_payload(decode=True)) == draft["printful_order"]
    assert "printful-test-token" not in message.as_string()
    assert "smtp-test-password" not in message.as_string()
    assert client.post("/webhooks/stripe", data=b"{}").status_code == 404
    send.assert_not_called()


@pytest.mark.parametrize("recipient", ["", "review@example.test"])
def test_stub_review_email_does_not_block_manual_only_orders(tmp_path, monkeypatch, caplog, recipient):
    app, client, headers = make_checkout(tmp_path, ORDER_REVIEW_EMAIL=recipient)
    mail = Mock(side_effect=smtplib.SMTPException("simulated sensitive SMTP response"))
    monkeypatch.setattr("checkout_flow.send_order_message", mail)
    order_id = review(client, headers, [CAP])
    total = get_order(app, order_id)["total_cents"]

    response = pay(client, headers, order_id, total)
    assert response.status_code == 200
    assert b"Paid (stub)" in client.get(response.json["checkout_url"]).data
    assert get_order(app, order_id)["checkout"]["fulfillment"]["printful_order"] is None

    if recipient:
        mail.assert_called_once()
        message = mail.call_args.args[1]
        attachment, = message.iter_attachments()
        assert json.loads(attachment.get_payload(decode=True)) is None
        assert "Could not send stub order review email" in caplog.text
        assert "simulated sensitive SMTP response" not in caplog.text
    else:
        mail.assert_not_called()
        assert "ORDER_REVIEW_EMAIL is not set" in caplog.text


def test_tampered_prices_and_invalid_shipping_are_rejected(tmp_path):
    app, client, headers = make_checkout(tmp_path)
    assert create_review(client, headers, [BREED | {"unit_price_cents": 1}]).status_code == 400
    assert create_review(client, headers, [BREED | {"line_total_cents": 1}]).status_code == 400
    assert create_review(client, headers, [BREED], total_cents=1).status_code == 400
    assert create_review(client, headers, [BREED], customer=CUSTOMER | {"postal_code": "ABC"}).status_code == 400
    assert create_review(client, headers, [BREED | {"quantity": 1.5}]).status_code == 400
    assert create_review(client, {}, [BREED]).status_code == 403
    order_id = review(client, headers, [BREED])
    assert pay(client, headers, order_id, 1).status_code == 400
    assert get_order(app, order_id)["status"] == "pending"


def test_cancelled_order_cannot_be_paid(tmp_path):
    app, client, headers = make_checkout(tmp_path)
    order_id = review(client, headers, [BREED])
    result = client.post(f"/api/checkout/{order_id}/cancel", json={}, headers=headers)
    assert b"Order cancelled" in client.get(result.json["checkout_url"]).data
    assert pay(client, headers, order_id, 8100).status_code == 400
    order = get_order(app, order_id)
    assert order["status"] == "cancelled"
    assert order["checkout"]["fulfillment"] is None


@pytest.mark.parametrize("mode", ["stub", "test"])
def test_live_keys_are_rejected_at_startup(tmp_path, mode):
    with pytest.raises(ValueError, match=r"^Live Stripe keys are prohibited\.$"):
        make_checkout(tmp_path, STRIPE_MODE=mode, STRIPE_SECRET_KEY="sk_live_" + "mock")


def test_test_mode_requires_a_webhook_secret(tmp_path):
    with pytest.raises(ValueError, match="requires a webhook signing secret"):
        make_checkout(tmp_path, STRIPE_MODE="test", STRIPE_SECRET_KEY="sk_test_mock")


def test_dotenv_defaults_and_environment_override(tmp_path, monkeypatch):
    for name in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_MODE", "STRIPE_AUTOMATIC_TAX", "ORDER_REVIEW_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text("STRIPE_SECRET_KEY=sk_test_mock\nSTRIPE_MODE=test\nORDER_REVIEW_EMAIL=review@example.test\n", encoding="utf-8")
    settings = payment_settings(path)
    assert settings["ORDER_REVIEW_EMAIL"] == "review@example.test"
    assert settings["STRIPE_MODE"] == "test"
    assert settings["STRIPE_AUTOMATIC_TAX"] is False
    assert settings["STRIPE_SECRET_KEY"].startswith("sk_test_")
    monkeypatch.setenv("STRIPE_MODE", "stub")
    assert payment_settings(path)["STRIPE_MODE"] == "stub"


def signed_event(client, order_id, event_type="checkout.session.completed", **changes):
    checkout = {
        "id": "cs_test_mock", "object": "checkout.session", "livemode": False,
        "metadata": {"order_id": order_id}, "client_reference_id": order_id,
        "payment_status": "paid", "amount_total": 8100, "currency": "usd",
        **changes,
    }
    payload = json.dumps({"type": event_type, "object": "event", "livemode": False, "data": {"object": checkout}})
    timestamp = int(time.time())
    digest = hmac.new(TEST_WEBHOOK_SECRET.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return client.post("/webhooks/stripe", data=payload, headers={"Stripe-Signature": f"t={timestamp},v1={digest}"})


@pytest.mark.parametrize("automatic_tax, tax", [(False, 0), (True, 200)])
def test_stripe_test_payment_requires_matching_signed_event(tmp_path, monkeypatch, automatic_tax, tax):
    app, client, headers = make_checkout(
        tmp_path, STRIPE_MODE="test", STRIPE_SECRET_KEY="sk_test_mock", STRIPE_WEBHOOK_SECRET=TEST_WEBHOOK_SECRET,
        STRIPE_AUTOMATIC_TAX=automatic_tax,
    )
    create = Mock(return_value=Mock(id="cs_test_mock", url="https://checkout.stripe.com/mock", livemode=False))
    monkeypatch.setattr("stripe.checkout.Session.create", create)
    submit = Mock(side_effect=AssertionError("Printful must never be called"))
    monkeypatch.setattr("urllib.request.urlopen", submit)
    monkeypatch.setattr("requests.sessions.Session.request", submit)
    monkeypatch.setattr("app._submit_printful_order", submit)

    order_id = review(client, headers, [BREED])
    assert pay(client, headers, order_id, 8100).json["checkout_url"] == "https://checkout.stripe.com/mock"
    assert pay(client, headers, order_id, 8100).status_code == 200
    create.assert_called_once()
    call = create.call_args.kwargs
    assert call["idempotency_key"] == f"checkout-{order_id}"
    assert call["line_items"][0]["price_data"]["unit_amount"] == 3800
    assert call["line_items"][1]["price_data"]["unit_amount"] == 500
    assert call["adaptive_pricing"] == {"enabled": False}
    assert call["automatic_tax"] == {"enabled": automatic_tax}

    assert b"Payment pending" in client.get(f"/order/{order_id}").data
    assert client.post("/webhooks/stripe", data=b"{}").status_code == 400
    assert signed_event(client, order_id, amount_total=1).status_code == 400
    assert signed_event(client, order_id, id="other").status_code == 400
    assert signed_event(client, order_id, payment_status="unpaid").status_code == 204
    assert get_order(app, order_id)["status"] == "pending"
    for _ in range(2):
        assert signed_event(client, order_id, amount_total=8100 + tax, total_details={"amount_tax": tax}).status_code == 204
    assert signed_event(client, order_id, event_type="checkout.session.expired").status_code == 204
    paid = get_order(app, order_id)
    assert paid["status"] == "paid" and paid["total_cents"] == 8100 + tax
    assert paid["checkout"]["fulfillment"]["printful_order"]["items"]
    submit.assert_not_called()


def test_unpaid_stripe_session_expires_to_cancelled(tmp_path, monkeypatch):
    app, client, headers = make_checkout(
        tmp_path, STRIPE_MODE="test", STRIPE_SECRET_KEY="sk_test_mock", STRIPE_WEBHOOK_SECRET=TEST_WEBHOOK_SECRET,
    )
    monkeypatch.setattr("stripe.checkout.Session.create", Mock(return_value=Mock(
        id="cs_test_mock", url="https://checkout.stripe.com/mock", livemode=False,
    )))
    order_id = review(client, headers, [BREED])
    assert pay(client, headers, order_id, 8100).status_code == 200
    assert signed_event(client, order_id, event_type="checkout.session.expired", payment_status="unpaid").status_code == 204
    assert get_order(app, order_id)["status"] == "cancelled"
