# Blue Lotus Kindness Collection

An iPad-friendly direct-to-consumer Flask storefront for Blue Lotus Temple's breed-specific Choose Loving Kindness shirts.

## Customer experience

- ten selectable dog breeds with approved transparent artwork;
- Comfort Colors 1717 color, size, and quantity selection;
- realistic front and back shirt previews;
- full-screen detail viewer with buttons, touch panning, and pinch zoom;
- persistent browser shopping cart and server-authoritative pricing;
- Stripe-hosted checkout boundary with U.S. shipping-address collection, promotion codes, and optional automatic tax;
- customer order-status, shipping, returns, privacy, and terms pages;
- webhook-driven Printful fulfillment boundary and shipment tracking.

The launch price is configured in `app.py` as $34.95, with a $3.00 2XL surcharge. The app never trusts a price sent by the browser.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
flask --app app run
```

Open `http://127.0.0.1:5000`.

## Live commerce configuration

Store secrets in the hosting environment, never in Git:

- `FLASK_SECRET_KEY`
- `ORDER_DATABASE`
- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`
- `STRIPE_AUTOMATIC_TAX` (`true` or `false`)
- `PRINTFUL_TOKEN`
- `PRINTFUL_STORE_ID` when required
- `PRINTFUL_WEBHOOK_TOKEN`
- `PRINTFUL_VARIANT_IDS`, a JSON map such as `{"Grey|M": 123456}`

Until both Stripe secrets are present, the storefront remains safe to demonstrate: checkout returns a clear setup message and takes no payment. Printful submission occurs only after Stripe sends a verified `checkout.session.completed` event. The customer pays Blue Lotus through Stripe; Printful separately charges Blue Lotus for production and shipping.

Use a persistent location for `ORDER_DATABASE` on PythonAnywhere, for example `/home/skinnywalrus/blue-lotus-data/orders.sqlite3`.

Gray is the Comfort Colors Grey garment, not Pepper. Configure Gray (or Grey) and Mystic Blue Printful variant IDs for each size; never reuse Pepper IDs for Gray. All back prints use blue-lotus-logo.png.

Gray and Mystic Blue front/back product photos: https://www.oversizedtg.com/products/comfort-colors-1717 (downloaded September 10, 2026).

Ice Blue replaces Navy. Configure Ice Blue Printful variant IDs for all offered sizes. Ice Blue front/back photos: https://www.bigtopshirtshop.com/products/comfort-colors-mens-short-sleeve-crewneck-t-shirt-c1717-ice-blue

## Email-only checkout (current workflow)

`/checkout` collects contact/shipping details and explicit consent. `/api/checkout` validates the cart, recalculates prices, saves the request, and sends a plain-text email to the fixed order manager. It never creates a Stripe session or submits to Printful. SMTP acceptance is not a guarantee of inbox delivery. Failed/uncertain mail is retained as `email_attention` and is not automatically resent. Review these requests before contacting customers or resending.

Google SMTP defaults: `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USE_SSL=false` (mandatory STARTTLS), `SMTP_USERNAME=sid.overbey@melerai.com`, `ORDER_EMAIL_FROM=sid.overbey@melerai.com`, `ORDER_EMAIL_TO=sid.overbey@melerai.com`. Set `SMTP_PASSWORD` privately to an eligible Google app password; never commit it. If this address is an alias, configure the actual authorized sending account instead.

Before deployment, set a persistent `FLASK_SECRET_KEY`, `SESSION_COOKIE_SECURE=true`, and enable HTTPS-only hosting. Keep the database and mail credentials outside static/public directories, accessible only to the application owner. Back up the existing database and review personal-data retention. Verify SMTP connectivity and send one explicitly authorized synthetic order to confirm inbox receipt before enabling customer submissions. Google account/admin policy may require another authentication method if app passwords are unavailable.

Testing mocks SMTP; no real customer email is sent by the test suite.

### Product photos from Printful

Run the mockup generator from the repository root with `PRINTFUL_TOKEN` in
your environment. Set `PRINTFUL_STORE_ID` for an account-level token. Use
`--base-url` with the public HTTPS origin that serves the original artwork PNGs
at `/static/`.

```sh
python -m scripts.generate_mockups --base-url https://your-store.example \
  --design "Rescue Dog" --design "Mettā Loving-kindness" --color Gray
```

Omit the filters to generate all shirt designs and colors. Each photo represents
size M. The generator writes the JPEGs and manifest to `static/mockups/` and
keeps unfinished task keys in the ignored `instance/` directory. Rerun in the
same checkout to resume and skip photos whose artwork and settings still match.

### Virtues chest logo

Virtues shirts start with Printed selected. Embroidered is available when the
approved `static/bhante-sujatha-logo-embroidery.png` exists. Its starting
surcharge and physical placement are marked CONFIRM in
`printful/chest_logo_embroidery.json`. Virtues fulfillment is manual for both
styles. `CHEST_LOGO_METHOD` still controls the layout used by mockup tooling.

On December 3 the Printful catalog and authenticated embroidery printfile
response for product 586 confirmed `embroidery_chest_left` on all 30 storefront
variants (six colors, S through 2XL). The printfile is 1200 × 1200 px at 300 DPI
(4 × 4 inches). The catalog's `thread_colors_chest_left` palette is 1801 White,
1800 Black, 1718 Grey, 1672 Old Gold, 1951 Gold, 1987 Orange, 1910 Flamingo,
1839 Red, 1784 Maroon, 1966 Navy, 1842 Royal, 1695 Aqua/Teal, 1832 Purple,
1751 Kelly Green and 1848 Kiwi Green. The approved logo uses 1987 Orange
(`#E25C27`) and 1966 Navy (`#333366`).

## Checkout preview

Checkout starts at the storefront cart, collects a US shipping address, and
presents a server-priced review before payment. The default `STRIPE_MODE=stub`
records a simulated payment and shows **Paid (stub)**. It makes no Stripe call.
The flat shipping estimate defaults to $5.00. Set
`CHECKOUT_SHIPPING_ESTIMATE_CENTS` to change the estimate for the preview.

For Stripe-hosted **test** checkout, set the following in the ignored project
`.env` or the environment:

- `STRIPE_MODE=test`
- `STRIPE_SECRET_KEY` with a Stripe test secret
- `STRIPE_WEBHOOK_SECRET` with the signing secret for the test endpoint
- `ORDER_REVIEW_EMAIL` optionally receives a review copy after a stub payment via the existing order-request SMTP settings. The JSON attachment is the saved Printful payload, or `null` for manual-only orders.
- `CHECKOUT_PUBLIC_ORIGIN` with the app’s HTTPS origin when testing beyond localhost

Send test events for `checkout.session.completed` and `checkout.session.expired`
to `/webhooks/stripe`. Returning from Stripe shows the receipt. Only a matched,
signed test payment event marks a Stripe order as paid. Automatic tax defaults
to off and can be enabled for Stripe tests with `STRIPE_AUTOMATIC_TAX=true`.
Live keys are rejected in both modes.

Payment saves a Printful draft for eligible Kindness shirts and a separate list
of manual items. Virtues shirts, caps, and malas are manual. Printful receives no
order. The older email-request API remains available to existing clients.
