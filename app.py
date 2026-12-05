from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, abort, current_app, jsonify, redirect, render_template, request, send_file, session, url_for
from PIL import Image

import printful_layout
from order_requests import register_order_requests, mail_ready
from printful_layout import (
    CHEST_EMBROIDERY_ART, CHEST_EMBROIDERY_FILE, CHEST_THREAD_OPTION, PlacementError,
    load_layout, placements_for, to_printful_position,
)
from printful_preview import build_preview_layout
from printful_mockups import available_mockups


BASE_DIR = Path(__file__).resolve().parent
TARGET_PIXELS = (2700, 3450)
TARGET_DPI = 300
PRINT_WIDTH_IN = 9
PRINT_HEIGHT_IN = 11.5
BASE_PRICE_CENTS = 3500
TWO_XL_SURCHARGE_CENTS = 300

COLORS = {
    "Gray": {"printful_color": "Grey", "hex": "#92928f", "image": "garment-gray-front.jpg", "back_image": "garment-gray-back.jpg"},
    "Mystic Blue": {"printful_color": "Mystic Blue", "hex": "#5068AB", "image": "garment-mystic-blue-front.jpg", "back_image": "garment-mystic-blue-back.jpg"},
    "Ice Blue": {
        "printful_color": "Ice Blue",
        "hex": "#7a9096",
        "image": "garment-ice-blue-front.webp",
        "back_image": "garment-ice-blue-back.webp",
        "colorized_templates": True,
    },
    "Moss": {"printful_color": "Moss", "hex": "#6b7053", "image": "garment-moss.png"},
    "Ivory": {"printful_color": "Ivory", "hex": "#fff4d9", "image": "garment-ivory.png"},
    "Bay": {"printful_color": "Bay", "hex": "#b8bfab", "image": "garment-bay.png"},
}
SIZES = ("S", "M", "L", "XL", "2XL")
ARTWORKS = {
    "Beagle": "beagle-loving-kindness.png",
    "Boston Terrier": "boston-terrier-loving-kindness.png",
    "Dachshund": "dachshund-loving-kindness.png",
    "French Bulldog": "french-bulldog-loving-kindness.png",
    "German Shepherd": "german-shepherd-loving-kindness.png",
    "Golden Retriever": "golden-retriever-loving-kindness.png",
    "Jagdterrier": "jagdterrier-loving-kindness.png",
    "Labradoodle": "labradoodle-loving-kindness.png",
    "Labrador Retriever": "labrador-retriever-loving-kindness.png",
    "Lhasa Apso": "lhasa-apso-loving-kindness.png",
    "Living and Dying": "living-and-dying.png",
    "Norwich Terrier": "norwich-terrier-loving-kindness.png",
    "Pit Bull": "pit-bull-loving-kindness.png",
    "Rescue Dog": "rescue-dog-loving-kindness.png",
    "Rottweiler": "rottweiler-loving-kindness.png",
    "Sinhala Hound": "sinhala-hound-loving-kindness.png",
}
BREEDS = tuple(ARTWORKS)
VIRTUE_ARTWORKS = {
    "Mettā Loving-kindness": "metta-loving-kindness.png",
    "Karuṇā Compassion": "karuna-softer-heart.png",
    "Karuṇā Compassion · Crane": "compassion-crane.png",
    "Muditā Joy": "mudita-joy.png",
    "Upekkhā Equanimity": "upekkha-equanimity.png",
    "Upekkhā Equanimity – Koi": "upekkha-equanimity-koi.png",
}
SHIRT_ARTWORKS = {**ARTWORKS, **VIRTUE_ARTWORKS}
INITIAL_BREED = "Rescue Dog"
POLICIES = {
    "shipping": ("Shipping", "Each shirt is made to order. Shipping cost and delivery timing will be confirmed with you before your order is accepted."),
    "returns": ("Returns & exchanges", "Because each item is made to order, we replace items that arrive damaged, misprinted, or incorrect. Contact us within 30 days of delivery with your order number and a photo. Size exchanges for correctly fulfilled items are not currently offered."),
    "privacy": ("Privacy", "We use customer contact and shipping details only to process, fulfill, and support orders. Order requests and customer details are stored by the shop and emailed to its order manager for follow-up. We do not collect card or bank details on this website."),
    "terms": ("Terms", "Product previews are representative. Garment-dyed shirts naturally vary slightly in color. Submitting a request does not charge you or confirm an order. Availability, shipping, tax, and payment arrangements will be confirmed with you before the order is accepted."),
}


STOREFRONT_COLLECTIONS = (
    {
        "endpoint": "kindness",
        "name": "The Kindness Collection",
        "description": "Original breed artwork on soft, garment-dyed tees.",
        "image": "mockups/rescue-dog-gray-front.jpg",
        "alt": "Gray shirt with a meditating rescue dog printed on the front",
    },
    {
        "endpoint": "virtues",
        "name": "The Virtues Collection",
        "description": "Shirts inspired by loving-kindness, compassion, joy, and equanimity.",
        "image": "mockups/metta-loving-kindness-gray-back.jpg",
        "alt": "Back of a gray Virtues shirt with the Mettā Loving Kindness landscape artwork",
    },
    {
        "endpoint": "goods",
        "name": "Mindful Goods",
        "description": "Caps and mala bracelets. Totes coming soon.",
        "image": "loving-kindness-cap.png",
        "alt": "Stone cap with an embroidered crane and Choose Loving Kindness lettering",
    },
)


HOME_COLLECTIONS = (*STOREFRONT_COLLECTIONS, {
    "id": "classic",
    "url": "https://www.wellhappypeaceful.me/collections/choose-loving-kindness-t-shirts-hoodies",
    "name": "Loving Kindness Classic",
    "description": "The original Choose Loving Kindness designs.",
    "image": "loving-kindness-classic-enhanced.jpg",
    "image_width": 544,
    "image_height": 680,
    "alt": "Model wearing a gray and charcoal raglan with the boxed Choose Loving Kindness logo",
})


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    embroidery_config = json.loads(CHEST_EMBROIDERY_FILE.read_text())
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=64 * 1024,
        EXPORT_DIR=Path(os.environ.get("EXPORT_DIR", "/tmp/blue-lotus-exports")),
        ORDER_DATABASE=Path(os.environ.get("ORDER_DATABASE", BASE_DIR / "instance" / "orders.sqlite3")),
        STRIPE_SECRET_KEY=os.environ.get("STRIPE_SECRET_KEY", ""),
        STRIPE_WEBHOOK_SECRET=os.environ.get("STRIPE_WEBHOOK_SECRET", ""),
        STRIPE_AUTOMATIC_TAX=os.environ.get("STRIPE_AUTOMATIC_TAX", "true").lower() == "true",
        EMBROIDERY_SURCHARGE_CENTS=embroidery_config["surcharge_cents"],
        CHEST_LOGO_METHOD=os.environ.get("CHEST_LOGO_METHOD", "dtg"),
        VIRTUES_AUTO_FULFILL=os.environ.get("VIRTUES_AUTO_FULFILL", "false").strip().lower() == "true",
        PRINTFUL_TOKEN=os.environ.get("PRINTFUL_TOKEN", ""),
        PRINTFUL_STORE_ID=os.environ.get("PRINTFUL_STORE_ID", ""),
        PRINTFUL_VARIANT_IDS=os.environ.get("PRINTFUL_VARIANT_IDS", "{}"),
        PRINTFUL_WEBHOOK_TOKEN=os.environ.get("PRINTFUL_WEBHOOK_TOKEN", ""),
        CHECKOUT_TEST_MODE=False,
        GOODS_CATALOG_PATH=BASE_DIR / "goods.json",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        SMTP_HOST=os.environ.get("SMTP_HOST", "smtp.gmail.com"),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USE_SSL=os.environ.get("SMTP_USE_SSL", "false").lower() == "true",
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", "sid.overbey@melerai.com"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        ORDER_EMAIL_FROM=os.environ.get("ORDER_EMAIL_FROM", "sid.overbey@melerai.com"),
        ORDER_EMAIL_TO=os.environ.get("ORDER_EMAIL_TO", "sid.overbey@melerai.com"),
    )
    if test_config:
        app.config.update(test_config)
    surcharge = app.config["EMBROIDERY_SURCHARGE_CENTS"]
    if type(surcharge) is not int or surcharge < 0:
        raise ValueError("EMBROIDERY_SURCHARGE_CENTS must be a nonnegative integer.")

    goods_catalog = json.loads(Path(app.config["GOODS_CATALOG_PATH"]).read_text(encoding="utf-8"))
    goods_products = {product["name"]: product for product in goods_catalog["products"]}
    app.extensions["goods_products"] = goods_products
    cart_goods = {
        name: {"color": row["color"], "size": row["size"], "price_cents": row["price_cents"]}
        for name, row in goods_products.items() if _goods_orderable(row)
    }
    goods_prices = {name: row["price_cents"] for name, row in cart_goods.items()}
    cart_config = {
        "goods": cart_goods, "colors": list(COLORS), "sizes": SIZES,
        "base_cents": BASE_PRICE_CENTS, "2xl_surcharge_cents": TWO_XL_SURCHARGE_CENTS,
        "embroidery_surcharge_cents": app.config["EMBROIDERY_SURCHARGE_CENTS"],
    }

    method = app.config["CHEST_LOGO_METHOD"]
    if method not in ("dtg", "embroidery"):
        raise PlacementError("CHEST_LOGO_METHOD must be dtg or embroidery.")
    layout_args = {"designs": (*ARTWORKS, *VIRTUE_ARTWORKS), "virtue_designs": VIRTUE_ARTWORKS}
    layout = load_layout(**layout_args)
    logo_layouts = {"printed": layout}
    if method == "embroidery" or (printful_layout.STATIC_DIR / CHEST_EMBROIDERY_ART).is_file():
        logo_layouts["embroidered"] = load_layout(**layout_args, chest_logo_method="embroidery")
    app.extensions["printful_layout"] = logo_layouts["embroidered" if method == "embroidery" else "printed"]
    app.extensions["logo_layouts"] = logo_layouts
    app.config["PRINTFUL_CATALOG_VARIANTS"] = _catalog_variant_ids(layout)
    preview_layout = build_preview_layout(layout, COLORS, SIZES, app.static_url_path, BASE_DIR / "static")

    def product_config():
        logo_styles = [{"value": "printed", "label": "Printed"}]
        if "embroidered" in logo_layouts:
            logo_styles.append({
                "value": "embroidered", "label": "Embroidered",
                "artwork_path": url_for("static", filename=embroidery_config["placement"]["file"]),
            })
        return {
            "colors": color_options(),
            "sizes": SIZES,
            "logo_styles": logo_styles,
            "pricing": {
                "base_cents": BASE_PRICE_CENTS,
                "2xl_surcharge_cents": TWO_XL_SURCHARGE_CENTS,
                "embroidery_surcharge_cents": app.config["EMBROIDERY_SURCHARGE_CENTS"],
                "currency": "usd",
            },
        }

    def collection_mockups(designs):
        return available_mockups(
            BASE_DIR / "static/mockups", app.static_url_path, designs, COLORS,
            layout["design_placements"],
        )

    def collection_preview(designs):
        return {
            color: {name: views[name] for name in designs}
            for color, views in preview_layout.items()
        }

    Path(app.config["EXPORT_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["ORDER_DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    _init_database(app.config["ORDER_DATABASE"])

    def csrf_token() -> str:
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(24)
        return session["csrf_token"]

    def checkout_ready() -> bool:
        return mail_ready(app)

    @app.before_request
    def protect_api() -> None:
        if request.method == "POST" and request.path.startswith("/api/"):
            supplied = request.headers.get("X-CSRF-Token", "")
            if not secrets.compare_digest(supplied, csrf_token()):
                abort(403, description="The page security token is missing or expired. Refresh and try again.")

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def api_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": getattr(error, "description", "Request failed")}), error.code
        return render_template("policies.html", title="Page not found", body="That page could not be found."), error.code

    @app.context_processor
    def storefront_collections():
        return {"storefront_collections": STOREFRONT_COLLECTIONS}

    @app.get("/")
    def home():
        return render_template("home.html", cart_config=cart_config, home_collections=HOME_COLLECTIONS)

    @app.get("/kindness/")
    def kindness():
        return render_template(
            "app.html", breeds=BREEDS, colors=COLORS, sizes=SIZES,
            artworks=SHIRT_ARTWORKS | {name: row["image"] for name, row in goods_products.items()},
            goods_prices=goods_prices,
            initial_breed=INITIAL_BREED, preview_layout=collection_preview(ARTWORKS),
            mockup_photos=collection_mockups(ARTWORKS),
            csrf_token=csrf_token(), base_price_cents=BASE_PRICE_CENTS,
            two_xl_surcharge_cents=TWO_XL_SURCHARGE_CENTS, checkout_configured=checkout_ready(),
        )

    @app.get("/virtues/")
    def virtues():
        return render_template(
            "virtues.html",
            cart_config=cart_config,
            preview_layout=collection_preview(VIRTUE_ARTWORKS),
            mockup_photos=collection_mockups(VIRTUE_ARTWORKS),
            product_config=product_config(),
            chest_logo_file=next(
                placement["file"] for placement in placements_for("Mettā Loving-kindness", layout)
                if placement["placement"] in ("front", "embroidery_chest_left")
            ),
        )

    @app.get("/goods")
    def goods():
        groups = [
            {**category, "products": [
                {**product, "orderable": _goods_orderable(product)}
                for product in goods_products.values() if product["category"] == category["id"]
            ]}
            for category in goods_catalog["categories"]
        ]
        return render_template("goods.html", groups=groups, cart_config=cart_config)

    @app.get("/malas", strict_slashes=False)
    def malas():
        return redirect(url_for("goods"), code=301)

    @app.get("/api/health")
    def health():
        return jsonify({
            "ok": True, "service": "blue-lotus-tshirt-store",
            "checkout_configured": checkout_ready(),
            "printful_connected": bool(app.config["PRINTFUL_TOKEN"]),
        })

    def color_options():
        return [{"name": name, **details} for name, details in COLORS.items()]

    @app.get("/api/config")
    def config():
        color = request.args.get("color", "Gray")
        if color not in COLORS:
            return jsonify({"ok": False, "error": "Unknown shirt color"}), 400
        return jsonify({
            "ok": True,
            "breeds": [{"name": name, "artwork": ARTWORKS[name]} for name in BREEDS],
            **product_config(),
            "layout": {"color": color, "designs": preview_layout.get(color, {})},
            "checkout_configured": checkout_ready(), "csrf_token": csrf_token(),
        })

    register_order_requests(app, csrf_token, _validate_selection, _price_item, _save_order, _update_order, _get_order, BASE_PRICE_CENTS, TWO_XL_SURCHARGE_CENTS, goods_prices)

    @app.post("/webhooks/stripe")
    def stripe_webhook():
        if not (app.config["STRIPE_SECRET_KEY"] and app.config["STRIPE_WEBHOOK_SECRET"]):
            abort(404)
        try:
            import stripe

            event = stripe.Webhook.construct_event(
                request.get_data(), request.headers.get("Stripe-Signature", ""), app.config["STRIPE_WEBHOOK_SECRET"]
            )
        except Exception:
            return "Invalid webhook", 400
        if event["type"] == "checkout.session.completed":
            checkout = event["data"]["object"]
            order_id = checkout.get("metadata", {}).get("order_id")
            if order_id:
                shipping = checkout.get("shipping_details") or checkout.get("customer_details") or {}
                _update_order(app.config["ORDER_DATABASE"], order_id, "paid", customer=shipping)
                if app.config["PRINTFUL_TOKEN"]:
                    try:
                        printful_id = _submit_printful_order(app, order_id, checkout, shipping)
                        _update_order(app.config["ORDER_DATABASE"], order_id, "submitted_to_printful", printful_id=str(printful_id))
                    except Exception:
                        app.logger.exception("Printful submission failed for %s", order_id)
                        _update_order(app.config["ORDER_DATABASE"], order_id, "fulfillment_attention")
        return "", 204

    @app.post("/webhooks/printful/<token>")
    def printful_webhook(token: str):
        expected = app.config["PRINTFUL_WEBHOOK_TOKEN"]
        if not expected or not hmac.compare_digest(token, expected):
            abort(404)
        event = request.get_json(silent=True) or {}
        data = event.get("data") or {}
        order = data.get("order") or {}
        external_id = order.get("external_id")
        if external_id:
            status = str(event.get("type", "printful_update"))
            tracking = (data.get("shipment") or {}).get("tracking_url")
            _update_order(app.config["ORDER_DATABASE"], external_id, status, tracking_url=tracking)
        return "", 204

    @app.get("/order/<order_id>")
    def order_status(order_id: str):
        order = _get_order(app.config["ORDER_DATABASE"], order_id)
        if not order:
            abort(404)
        if order["status"] in ("request_sent", "sending_request", "email_attention") and order_id not in session.get("request_receipts", []):
            abort(404)
        return render_template("order.html", order=order)

    @app.get("/policies/<name>")
    def policy(name: str):
        if name not in POLICIES:
            abort(404)
        return render_template("policies.html", title=POLICIES[name][0], body=POLICIES[name][1])

    # Kept as a staff-side production check while the public storefront uses checkout.
    @app.post("/api/prepare")
    def prepare_print_file():
        payload = _json_payload()
        selection = _validate_selection(payload)
        if selection["breed"] not in SHIRT_ARTWORKS:
            abort(400, description="Print-file export is available for shirts only.")
        if payload.get("approved") is not True:
            abort(400, description="Approve the design before preparing the print file.")
        draft_id = uuid.uuid4().hex
        filename = f"blue-lotus-{selection['breed'].lower().replace(' ', '-')}-{draft_id[:8]}.png"
        output = Path(app.config["EXPORT_DIR"]) / filename
        verification = _prepare_print_file(_artwork_path(selection["breed"]), output)
        return jsonify({"ok": True, "draft_id": draft_id, "verification": verification, "download_url": url_for("staff_print_file", filename=filename)})

    @app.get("/api/print-file/<filename>")
    def staff_print_file(filename: str):
        safe_name = Path(filename).name
        path = Path(app.config["EXPORT_DIR"]) / safe_name
        if not path.is_file():
            abort(404, description="That prepared file is no longer available.")
        return send_file(path, mimetype="image/png", as_attachment=True, download_name=safe_name)

    return app


def _json_payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="A JSON request body is required.")
    return payload


def _goods_orderable(product: dict[str, Any]) -> bool:
    price = product.get("price_cents")
    return bool(product.get("published")) and type(price) is int and price >= 0


def _validate_selection(payload: dict[str, Any]) -> dict[str, Any]:
    breed, color, size = (str(payload.get(key, "")).strip() for key in ("breed", "color", "size"))
    try:
        quantity = int(payload.get("quantity", 1))
    except (TypeError, ValueError):
        abort(400, description="Quantity must be a whole number.")
    goods = current_app.extensions["goods_products"].get(breed)
    if breed not in SHIRT_ARTWORKS and (goods is None or not _goods_orderable(goods)):
        abort(400, description="Choose an available product.")
    if color not in ((goods["color"],) if goods else COLORS):
        abort(400, description="Choose an available color.")
    if size not in ((goods["size"],) if goods else SIZES):
        abort(400, description="Choose an available size.")
    if not 1 <= quantity <= 10:
        abort(400, description="Quantity must be between 1 and 10.")
    item = {"breed": breed, "color": color, "size": size, "quantity": quantity, "design": "Choose Loving Kindness", "garment": "Comfort Colors 1717"}
    logo_style = payload.get("logo_style", "printed")
    if not isinstance(logo_style, str) or logo_style not in current_app.extensions["logo_layouts"]:
        abort(400, description="Choose an available logo style.")
    if breed in VIRTUE_ARTWORKS:
        item.update(
            design=breed, collection="The Virtues Collection", logo_style=logo_style,
            front_placement=f"{logo_style.capitalize()} Bhante Sujatha logo, left chest",
            back_placement=breed + " artwork (11 × 14 inches)",
        )
    elif logo_style != "printed":
        abort(400, description="Embroidery is only available on Virtues shirts.")
    if goods:
        item.update(design=breed, collection="Mindful Goods", garment=goods["type"],
                    product_type=goods["type"].lower())
    return item


def _price_item(selection: dict[str, Any]) -> dict[str, Any]:
    breed = selection["breed"]
    goods = current_app.extensions["goods_products"].get(breed)
    if goods:
        unit, artwork = goods["price_cents"], goods["image"]
    else:
        unit = BASE_PRICE_CENTS + (TWO_XL_SURCHARGE_CENTS if selection["size"] == "2XL" else 0)
        if selection.get("logo_style") == "embroidered":
            unit += current_app.config["EMBROIDERY_SURCHARGE_CENTS"]
        artwork = SHIRT_ARTWORKS[breed]
    return {**selection, "unit_price_cents": unit, "line_total_cents": unit * selection["quantity"], "artwork": artwork}


def _artwork_path(breed: str) -> Path:
    return BASE_DIR / "static" / SHIRT_ARTWORKS[breed]


def _init_database(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            status TEXT NOT NULL, total_cents INTEGER NOT NULL, items_json TEXT NOT NULL,
            stripe_session_id TEXT, printful_id TEXT, customer_json TEXT, tracking_url TEXT
        )""")


def _save_order(path: Path, order_id: str, status: str, items: list[dict[str, Any]], total_cents: int) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO orders (id, created_at, updated_at, status, total_cents, items_json) VALUES (?, ?, ?, ?, ?, ?)",
                   (order_id, now, now, status, total_cents, json.dumps(items)))


def _update_order(path: Path, order_id: str, status: str, **values: Any) -> None:
    allowed = {"stripe_session_id", "printful_id", "customer", "tracking_url"}
    fields, params = ["status = ?", "updated_at = ?"], [status, datetime.now(timezone.utc).isoformat()]
    for key, value in values.items():
        if key not in allowed:
            continue
        column = "customer_json" if key == "customer" else key
        fields.append(f"{column} = ?")
        params.append(json.dumps(value) if key == "customer" else value)
    params.append(order_id)
    with sqlite3.connect(path) as db:
        db.execute(f"UPDATE orders SET {', '.join(fields)} WHERE id = ?", params)


def _get_order(path: Path, order_id: str) -> dict[str, Any] | None:
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return None
    result = dict(row)
    result["items"] = json.loads(result.pop("items_json"))
    result["customer"] = json.loads(result.pop("customer_json")) if result.get("customer_json") else None
    result.pop("customer_json", None)
    return result


def _catalog_variant_ids(layout: dict) -> dict[tuple[str, str], int]:
    """Index one verified catalog variant for every supported color and size."""
    wanted = {color["printful_color"]: color["hex"] for color in COLORS.values()}
    variants = {}
    for variant in layout["variants"]:
        color, size = variant["color"], variant["size"]
        if color not in wanted or size not in SIZES:
            continue
        key = (color, size)
        if key in variants:
            raise ValueError(f"Multiple Printful variants for {color} {size}")
        if variant["color_code"].casefold() != wanted[color].casefold():
            raise ValueError(f"Printful swatch for {color} {size} does not match COLORS")
        variants[key] = variant["id"]
    for color in wanted:
        for size in SIZES:
            if (color, size) not in variants:
                raise ValueError(f"Missing Printful variant for {color} {size}")
    return variants


def _variant_map(app: Flask) -> dict[str, int]:
    try:
        overrides = json.loads(app.config["PRINTFUL_VARIANT_IDS"])
    except (TypeError, ValueError):
        return {}
    if not isinstance(overrides, dict):
        return {}
    valid = {}
    for key, value in overrides.items():
        if type(value) is int and value > 0:
            valid[key] = value
        elif isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
            valid[key] = int(value)
    return valid


def _variant_id_for(app, color, size, overrides):
    printful_color = COLORS[color]["printful_color"]
    return (
        overrides.get(f"{color}|{size}")
        or overrides.get(f"{printful_color}|{size}")
        or app.config["PRINTFUL_CATALOG_VARIANTS"][(printful_color, size)]
    )


def _printful_order_item(app: Flask, item: dict[str, Any], overrides: dict) -> dict[str, Any]:
    """Build the placement payload independently of permission to submit it."""
    design = item["breed"]
    style = item.get("logo_style") if design in VIRTUE_ARTWORKS else "printed"
    layout = app.extensions["logo_layouts"][style] if style else app.extensions["printful_layout"]
    placements = placements_for(design, layout)
    result = {
        "variant_id": _variant_id_for(app, item["color"], item["size"], overrides),
        "quantity": item["quantity"],
        "files": [
            {
                "type": placement["placement"],
                "url": url_for("static", filename=placement["file"], _external=True),
                "position": to_printful_position(placement, layout),
            }
            for placement in placements
        ],
    }
    for placement in placements:
        if placement["placement"] == "embroidery_chest_left":
            result["options"] = [{"id": CHEST_THREAD_OPTION, "value": placement["thread_colors"]}]
    return result


def _submit_printful_order(app: Flask, order_id: str, checkout: dict[str, Any], shipping: dict[str, Any]) -> int:
    order = _get_order(app.config["ORDER_DATABASE"], order_id)
    if not order:
        raise ValueError("Order not found")
    for item in order["items"]:
        if item["breed"] not in SHIRT_ARTWORKS:
            raise ValueError("Mindful Goods require manual fulfillment")
        if item["breed"] in VIRTUE_ARTWORKS and not app.config["VIRTUES_AUTO_FULFILL"]:
            raise ValueError("Virtues shirts require manual fulfillment unless VIRTUES_AUTO_FULFILL is enabled")
    address = shipping.get("address") or {}
    overrides = _variant_map(app)
    items = [_printful_order_item(app, item, overrides) for item in order["items"]]
    payload = {
        "external_id": order_id,
        "recipient": {
            "name": shipping.get("name") or (checkout.get("customer_details") or {}).get("name"),
            "email": (checkout.get("customer_details") or {}).get("email"),
            "address1": address.get("line1"), "address2": address.get("line2"),
            "city": address.get("city"), "state_code": address.get("state"),
            "country_code": address.get("country"), "zip": address.get("postal_code"),
        },
        "items": items,
    }
    headers = {"Authorization": f"Bearer {app.config['PRINTFUL_TOKEN']}", "Content-Type": "application/json"}
    if app.config["PRINTFUL_STORE_ID"]:
        headers["X-PF-Store-Id"] = str(app.config["PRINTFUL_STORE_ID"])
    req = urllib.request.Request("https://api.printful.com/orders?confirm=true", data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors="replace")) from exc
    return int(result["result"]["id"])


def _prepare_print_file(source_path: Path, output_path: Path) -> dict[str, Any]:
    with Image.open(source_path) as source:
        source.load()
        source_rgba = source.convert("RGBA")
        if source_rgba.width < TARGET_PIXELS[0] or source_rgba.height < TARGET_PIXELS[1]:
            raise ValueError(f"{source_path.name} is {source_rgba.size}; production requires at least {TARGET_PIXELS} without upscaling")
        if source_rgba.getextrema()[3] == (255, 255):
            raise ValueError(f"{source_path.name} does not contain transparency")
        if source_rgba.size != TARGET_PIXELS:
            source_rgba.thumbnail(TARGET_PIXELS, Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", TARGET_PIXELS, (0, 0, 0, 0))
            canvas.alpha_composite(source_rgba, ((TARGET_PIXELS[0] - source_rgba.width) // 2, (TARGET_PIXELS[1] - source_rgba.height) // 2))
            source_rgba = canvas
        source_rgba.save(output_path, format="PNG", dpi=(TARGET_DPI, TARGET_DPI), optimize=True)
    with Image.open(output_path) as verified:
        dpi = tuple(round(value) for value in verified.info.get("dpi", (0, 0)))
        digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
        return {"pixels": list(verified.size), "dpi": list(dpi), "transparent_alpha": verified.mode == "RGBA", "upscaled": False, "sha256": digest}


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
