"""Stripe Checkout in stub or Stripe test mode only."""
import os
import re

from dotenv import dotenv_values


def payment_settings(env_path):
    local = dotenv_values(env_path, interpolate=False)
    defaults = {
        "STRIPE_MODE": "stub",
        "STRIPE_SECRET_KEY": "",
        "STRIPE_WEBHOOK_SECRET": "",
        "STRIPE_PUBLISHABLE_KEY": "",
        "STRIPE_AUTOMATIC_TAX": "false",
        "CHECKOUT_PUBLIC_ORIGIN": "",
        "ORDER_REVIEW_EMAIL": "",
        "CHECKOUT_SHIPPING_ESTIMATE_CENTS": "500",
    }
    settings = {key: os.environ.get(key, local.get(key) or default) for key, default in defaults.items()}
    settings["STRIPE_AUTOMATIC_TAX"] = settings["STRIPE_AUTOMATIC_TAX"].lower() == "true"
    settings["CHECKOUT_SHIPPING_ESTIMATE_CENTS"] = int(settings["CHECKOUT_SHIPPING_ESTIMATE_CENTS"])
    return settings


def validate_payment_settings(config):
    if config["STRIPE_MODE"] not in ("stub", "test"):
        raise ValueError("STRIPE_MODE must be stub or test.")
    for name in ("STRIPE_SECRET_KEY", "STRIPE_PUBLISHABLE_KEY", "STRIPE_WEBHOOK_SECRET"):
        if config[name].strip().startswith(("sk_live_", "pk_live_", "rk_live_")):
            raise ValueError("Live Stripe keys are prohibited.")
    if config["STRIPE_MODE"] == "test":
        if not config["STRIPE_SECRET_KEY"].startswith("sk_test_"):
            raise ValueError("Stripe test mode requires a test secret key.")
        if not config["STRIPE_WEBHOOK_SECRET"].startswith("whsec_"):
            raise ValueError("Stripe test mode requires a webhook signing secret.")
    shipping = config["CHECKOUT_SHIPPING_ESTIMATE_CENTS"]
    if type(shipping) is not int or shipping < 0:
        raise ValueError("CHECKOUT_SHIPPING_ESTIMATE_CENTS must be a nonnegative integer.")
    origin = config["CHECKOUT_PUBLIC_ORIGIN"]
    if origin and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?", origin):
        raise ValueError("CHECKOUT_PUBLIC_ORIGIN must be an HTTPS origin.")


def create_checkout_session(config, order, success_url, cancel_url):
    if order["checkout"]["mode"] == "stub":
        return None

    import stripe

    line_items = [
        {
            "price_data": {
                "currency": "usd",
                "product_data": {"name": f'{item["breed"]} · {item["color"]} · {item["size"]}'},
                "unit_amount": item["unit_price_cents"],
                "tax_behavior": "exclusive",
            },
            "quantity": item["quantity"],
        }
        for item in order["items"]
    ]
    shipping = order["checkout"]["totals"]["shipping_cents"]
    if shipping:
        # The app already collects the shipping address, so send the fixed
        # estimate alongside the other priced lines without collecting it twice.
        line_items.append({
            "price_data": {
                "currency": "usd",
                "product_data": {"name": "Estimated shipping"},
                "unit_amount": shipping,
                "tax_behavior": "exclusive",
            },
            "quantity": 1,
        })
    return stripe.checkout.Session.create(
        api_key=config["STRIPE_SECRET_KEY"],
        idempotency_key=f'checkout-{order["id"]}',
        mode="payment",
        payment_method_types=["card"],
        customer_email=order["customer"]["email"],
        client_reference_id=order["id"],
        metadata={"order_id": order["id"]},
        line_items=line_items,
        adaptive_pricing={"enabled": False},
        automatic_tax={"enabled": order["checkout"]["automatic_tax"]},
        success_url=success_url,
        cancel_url=cancel_url,
    )


def handle_webhook(config, payload, signature):
    """Verify the Stripe signature before exposing a recognized test event."""
    import stripe

    event = stripe.Webhook.construct_event(payload, signature, config["STRIPE_WEBHOOK_SECRET"])
    if event.get("livemode") is not False or event["type"] not in (
        "checkout.session.completed", "checkout.session.expired",
    ):
        return None
    return event["type"], event["data"]["object"]
