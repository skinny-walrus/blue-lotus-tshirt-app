"""Server-priced review, checkout and receipts."""
import json
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from email.message import EmailMessage
from urllib.parse import urlsplit

from flask import abort, jsonify, render_template, request, session, url_for

from order_requests import send_order_message, validate_customer
from payments import create_checkout_session, handle_webhook


def register_checkout(app, csrf_token, validate_item, price_item, save_order, get_order, draft_fulfillment):
    database = app.config["ORDER_DATABASE"]
    app.add_template_filter(lambda cents: f"${cents / 100:,.2f}", "checkout_money")

    def owned_order(order_id):
        if order_id not in session.get("checkout_receipts", []):
            abort(404)
        order = get_order(database, order_id)
        if not order or not order["checkout"]:
            abort(404)
        return order

    @app.before_request
    def protect_checkout_transport():
        if (
            request.method == "POST" and request.path.startswith("/api/checkout/")
            and not app.testing and not request.is_secure
            and urlsplit(request.host_url).hostname not in ("localhost", "127.0.0.1", "::1")
        ):
            abort(400, description="Use the HTTPS address to submit checkout details.")

    @app.post("/api/checkout/review")
    def checkout_review_create():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, description="Invalid checkout details.")
        customer = validate_customer(data.get("customer"), require_phone=False)
        if not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", customer["postal_code"]):
            abort(400, description="Enter a valid US ZIP code.")
        if data.get("consent") is not True:
            abort(400, description="Confirm that we may use these details for this checkout.")
        raw_items = data.get("items")
        if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= 20:
            abort(400, description="Your cart must contain between 1 and 20 items.")
        items = []
        for raw in raw_items:
            if not isinstance(raw, dict) or type(raw.get("quantity")) is not int:
                abort(400, description="Enter a whole-number quantity for each item.")
            item = price_item(validate_item(raw))
            check_prices(raw, item, ("unit_price_cents", "line_total_cents"))
            is_shirt = not item.get("product_type")
            item["size_surcharge_cents"] = app.config["TWO_XL_SURCHARGE_CENTS"] if is_shirt and item["size"] == "2XL" else 0
            item["embroidery_surcharge_cents"] = app.config["EMBROIDERY_SURCHARGE_CENTS"] if item.get("logo_style") == "embroidered" else 0
            items.append(item)
        shipping = app.config["CHECKOUT_SHIPPING_ESTIMATE_CENTS"]
        totals = {
            "merchandise_cents": sum(item["line_total_cents"] for item in items),
            "2xl_surcharge_cents": sum(item["size_surcharge_cents"] * item["quantity"] for item in items),
            "embroidery_surcharge_cents": sum(item["embroidery_surcharge_cents"] * item["quantity"] for item in items),
            "shipping_cents": shipping,
            "tax_cents": 0,
        }
        totals["total_cents"] = totals["merchandise_cents"] + shipping
        check_prices(data, totals, ("total_cents",))
        order_id = secrets.token_hex(16)
        mode = app.config["STRIPE_MODE"]
        checkout = {
            "mode": mode,
            "automatic_tax": mode == "test" and app.config["STRIPE_AUTOMATIC_TAX"],
            "totals": totals,
        }
        save_order(database, order_id, "pending", items, totals["total_cents"], customer=customer, checkout=checkout)
        session["checkout_receipts"] = (session.get("checkout_receipts", []) + [order_id])[-12:]
        return jsonify(review_url=url_for("checkout_review", order_id=order_id)), 201

    @app.get("/checkout/review/<order_id>")
    def checkout_review(order_id):
        order = owned_order(order_id)
        return render_template("checkout.html", order=order, csrf_token=csrf_token())

    @app.post("/api/checkout/<order_id>/pay")
    def checkout_pay(order_id):
        order = owned_order(order_id)
        review = order["checkout"]
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or "total_cents" not in data:
            abort(400, description="Review the order total before paying.")
        check_prices(data, review["totals"], ("total_cents",))
        receipt = url_for("order_status", order_id=order_id)
        if order["status"] == "paid":
            return jsonify(checkout_url=receipt)
        if order["status"] != "pending" or review["mode"] != app.config["STRIPE_MODE"]:
            abort(400, description="Start a new checkout for this cart.")
        if review["mode"] == "stub":
            draft = draft_fulfillment(order, asset_origin(app))
            if transition(database, order, "paid", draft):
                send_stub_order_review(app, order, draft)
            elif get_order(database, order_id)["status"] != "paid":
                abort(409, description="This order is no longer pending.")
            return jsonify(checkout_url=receipt)
        if review["session_url"]:
            return jsonify(checkout_url=review["session_url"])
        origin = asset_origin(app)
        try:
            checkout = create_checkout_session(app.config, order, origin + receipt, origin + url_for("checkout_review", order_id=order_id))
        except Exception:
            return jsonify(ok=False, error="Stripe test checkout is temporarily unavailable."), 502
        checkout_url = urlsplit(checkout.url)
        if checkout.livemode is not False or checkout_url.scheme != "https" or checkout_url.netloc != "checkout.stripe.com":
            return jsonify(ok=False, error="Stripe did not return a test Checkout session."), 502
        with sqlite3.connect(database) as db:
            db.execute("UPDATE orders SET stripe_session_id = ? WHERE id = ? AND status = 'pending' AND stripe_session_id IS NULL", (checkout.id, order_id))
            if db.execute("SELECT stripe_session_id FROM orders WHERE id = ? AND status = 'pending'", (order_id,)).fetchone() != (checkout.id,):
                return jsonify(ok=False, error="This checkout has already changed. Refresh and try again."), 409
            db.execute("UPDATE checkout_details SET session_url = ? WHERE order_id = ?", (checkout.url, order_id))
        return jsonify(checkout_url=checkout.url)

    @app.post("/api/checkout/<order_id>/cancel")
    def checkout_cancel(order_id):
        order = owned_order(order_id)
        if not transition(database, order, "cancelled", require_no_stripe=True):
            abort(409, description="This order cannot be cancelled here.")
        return jsonify(checkout_url=url_for("order_status", order_id=order_id))

    @app.post("/webhooks/stripe")
    def stripe_webhook():
        if app.config["STRIPE_MODE"] != "test":
            abort(404)
        try:
            verified = handle_webhook(app.config, request.get_data(), request.headers.get("Stripe-Signature", ""))
        except Exception:
            return "Invalid webhook", 400
        if verified is None:
            return "", 204
        event_type, checkout = verified
        order_id = (checkout.get("metadata") or {}).get("order_id")
        if not order_id:
            return "", 204
        order = get_order(database, order_id)
        if not order or not order["checkout"] or order["checkout"]["mode"] != "test":
            return "", 204
        if checkout.get("livemode") is not False or checkout.get("client_reference_id") != order_id:
            return "Session does not match the order", 400
        if not order["stripe_session_id"]:
            return "Session not recorded yet", 409
        if order["stripe_session_id"] != checkout.get("id"):
            return "Session does not match the order", 400
        if event_type == "checkout.session.expired":
            transition(database, order, "cancelled")
            return "", 204
        if checkout.get("payment_status") != "paid":
            return "", 204

        totals = order["checkout"]["totals"]
        tax = (checkout.get("total_details") or {}).get("amount_tax", 0)
        if (
            checkout.get("currency") != "usd" or type(tax) is not int or tax < 0
            or type(checkout.get("amount_total")) is not int
            or (tax and not order["checkout"]["automatic_tax"])
            or checkout.get("amount_total") != totals["merchandise_cents"] + totals["shipping_cents"] + tax
        ):
            return "Payment amount does not match the order", 400
        if order["status"] == "pending":
            transition(database, order, "paid", draft_fulfillment(order, asset_origin(app)), tax=tax)
        return "", 204


def send_stub_order_review(app, order, draft):
    order_id = order["id"]
    recipient = app.config["ORDER_REVIEW_EMAIL"].strip()
    if not recipient:
        app.logger.warning("Skipping stub order review for %s because ORDER_REVIEW_EMAIL is not set.", order_id)
        return

    try:
        message = EmailMessage()
        message["Subject"] = f"[STUB] Order #{order_id} – review Printful payload"
        message["From"] = app.config["ORDER_EMAIL_FROM"]
        message["To"] = recipient
        message.set_content(stub_order_summary(order, draft))
        message.add_attachment(
            json.dumps(draft["printful_order"], indent=2, ensure_ascii=False).encode("utf-8"),
            maintype="application", subtype="json", filename=f"order-{order_id}-printful.json",
        )
        send_order_message(app, message)
    except Exception:
        # Mail errors can include message content or SMTP authentication details.
        app.logger.warning("Could not send stub order review email for %s.", order_id)


def stub_order_summary(order, draft):
    customer = order["customer"]
    totals = order["checkout"]["totals"]
    manual_items = draft["manual_items"]
    printful_order = draft["printful_order"]
    lines = [
        "Stub payment recorded. No money was collected and nothing was sent to Printful.",
        "",
        "Customer and shipping address",
        f'{customer["name"]} <{customer["email"]}>',
        customer["address1"],
    ]
    if customer["address2"]:
        lines.append(customer["address2"])
    lines.extend([
        f'{customer["city"]}, {customer["state"]} {customer["postal_code"]}, {customer["country"]}',
        "",
        "Would go to Printful",
    ])
    if printful_order:
        printful_items = (item for item in order["items"] if item not in manual_items)
        for item, payload in zip(printful_items, printful_order["items"], strict=True):
            placements = ", ".join(
                "outside collar label" if file["type"] == "label_outside" else file["type"].replace("_", " ")
                for file in payload["files"]
            )
            lines.append(f"{review_item_line(item)} | Placement: {placements}")
    else:
        lines.append("None. The JSON attachment is null because this order has no Printful items.")

    lines.extend(["", "Manual fulfillment"])
    for item in manual_items:
        detail = "No Printful placement"
        if item.get("front_placement"):
            detail = f'Front: {item["front_placement"]} | Back: {item["back_placement"]}'
        lines.append(f"{review_item_line(item)} | {detail}")
    if not manual_items:
        lines.append("None.")

    lines.extend([
        "",
        f'Merchandise subtotal: ${totals["merchandise_cents"] / 100:.2f}',
        f'  Includes 2XL surcharge: ${totals["2xl_surcharge_cents"] / 100:.2f}',
        f'  Includes embroidery surcharge: ${totals["embroidery_surcharge_cents"] / 100:.2f}',
        f'Shipping estimate: ${totals["shipping_cents"] / 100:.2f}',
        f'Tax: ${totals["tax_cents"] / 100:.2f}',
        f'Order total: ${totals["total_cents"] / 100:.2f}',
    ])
    return "\n".join(lines)


def review_item_line(item):
    return (
        f'{item["quantity"]} × {item["breed"]} | {item["color"]} | {item["size"]}'
        f' | ${item["line_total_cents"] / 100:.2f}'
    )


def check_prices(supplied, expected, fields):
    for field in fields:
        if field in supplied and (type(supplied[field]) is not int or supplied[field] != expected[field]):
            abort(400, description="The cart price changed or did not match. Update your cart and try again.")


def asset_origin(app):
    configured = app.config["CHECKOUT_PUBLIC_ORIGIN"]
    if configured:
        return configured
    origin = request.host_url.rstrip("/")
    if app.config["STRIPE_MODE"] == "stub" or urlsplit(origin).hostname in ("localhost", "127.0.0.1", "::1"):
        return origin
    abort(503, description="Configure a public HTTPS origin for Stripe test checkout.")


def transition(database, order, status, draft=None, *, tax=0, require_no_stripe=False):
    """One pending-to-final transition, committed with the totals and draft."""
    totals = dict(order["checkout"]["totals"])
    totals["tax_cents"] = tax
    totals["total_cents"] = totals["merchandise_cents"] + totals["shipping_cents"] + tax
    condition = " AND stripe_session_id IS NULL" if require_no_stripe else ""
    with sqlite3.connect(database) as db:
        changed = db.execute(
            "UPDATE orders SET status = ?, total_cents = ?, updated_at = ? WHERE id = ? AND status = 'pending'" + condition,
            (status, totals["total_cents"], datetime.now(timezone.utc).isoformat(), order["id"]),
        ).rowcount
        if changed:
            db.execute("UPDATE checkout_details SET totals_json = ?, fulfillment_json = ? WHERE order_id = ?",
                       (json.dumps(totals), json.dumps(draft) if draft is not None else None, order["id"]))
        return bool(changed)
