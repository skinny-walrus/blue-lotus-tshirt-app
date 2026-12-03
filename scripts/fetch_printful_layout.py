"""Fetch verified 1717 print areas and cache the site's mockup templates.

Run from the repository root: python -m scripts.fetch_printful_layout
"""
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from PIL import Image

API = "https://api.printful.com"
USER_AGENT = "blue-lotus-layout-fetcher/1.0"
PRODUCT_ID = 586
PLACEMENTS = ("front", "back", "embroidery_chest_left", "label_outside")
ROOT = Path(__file__).resolve().parents[1]
IMAGE_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


class LayoutError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise LayoutError(message)


def get_json(path, token, *, optional=False, store_id=None):
    request = Request(API + path, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    if store_id:
        request.add_unredirected_header("X-PF-Store-Id", store_id)
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        if optional and exc.code in (401, 403, 404, 501):
            print(f"V2 templates unavailable (HTTP {exc.code}).", file=sys.stderr)
            return None
        retry = exc.headers.get("Retry-After") if exc.code == 429 else None
        detail = f" Retry-After: {retry}." if retry else ""
        try:
            payload = json.loads(exc.read(8192))
        except (ValueError, OSError, AttributeError):
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            message = error.get("message") or error.get("reason") if isinstance(error, dict) else error
            message = message or payload.get("result")
            if isinstance(message, str):
                redacted = " ".join(message.replace(token, "[redacted]").split())
                detail += f" Printful says: {redacted[:500]}"
        raise LayoutError(f"{path} returned HTTP {exc.code}.{detail}") from None
    except (URLError, TimeoutError, ValueError):
        raise LayoutError(f"{path} did not return a readable JSON response.") from None


def read_catalog(result):
    product = result["product"]
    name = product["title"]
    require(
        product["id"] == PRODUCT_ID and "Comfort Colors 1717" in name,
        f"Expected product {PRODUCT_ID} to be Comfort Colors 1717, received {name!r}.",
    )
    variants = [
        {key: row[key] for key in ("id", "color", "color_code", "size")}
        for row in result["variants"]
    ]
    require(bool(variants), "Catalog returned no variants.")
    for row in variants:
        require(
            type(row["id"]) is int and row["id"] > 0
            and all(isinstance(row[key], str) and row[key] for key in ("color", "color_code", "size")),
            "Catalog variant has invalid ID, color, color code, or size.",
        )
    require(len({row["id"] for row in variants}) == len(variants), "Duplicate catalog variant IDs.")
    return name, sorted(variants, key=lambda row: row["id"])


def print_areas(result, variant_ids, placements):
    require(result["product_id"] == PRODUCT_ID, "Print files refer to a different product.")
    files = {row["printfile_id"]: row for row in result["printfiles"]}
    groups = {placement: defaultdict(set) for placement in placements}
    for mapping in result["variant_printfiles"]:
        variant_id = mapping["variant_id"]
        require(variant_id in variant_ids, "Print file refers to an unknown variant.")
        for placement in placements:
            if placement not in mapping["placements"]:
                continue
            row = files[mapping["placements"][placement]]
            dimensions = (row["width"], row["height"], row["dpi"])
            require(
                all(type(value) is int and value > 0 for value in dimensions),
                f"Invalid print file dimensions for {placement}.",
            )
            groups[placement][dimensions].add(variant_id)

    output = {}
    for placement, areas in groups.items():
        require(bool(areas), f"No variant print files for advertised placement {placement}.")
        output[placement] = [
            {"width": width, "height": height, "dpi": dpi,
             "width_inches": width / dpi, "height_inches": height / dpi,
             "variant_ids": sorted(ids)}
            for (width, height, dpi), ids in sorted(areas.items())
        ]
    return output


def get_templates(token, variant_ids, site_ids):
    templates = []
    offset = 0
    while True:
        query = urlencode({"placements": ",".join(PLACEMENTS), "limit": 100, "offset": offset})
        response = get_json(
            f"/v2/catalog-products/{PRODUCT_ID}/mockup-templates?{query}",
            token,
            optional=offset == 0,
        )
        if response is None:
            return None
        rows, paging = response["data"], response["paging"]
        require(isinstance(rows, list) and paging["offset"] == offset, "Invalid V2 template page.")
        total = paging["total"]
        require(type(total) is int and total >= offset + len(rows), "Invalid V2 template total.")
        for row in rows:
            placement = row["placement"]
            require(placement in PLACEMENTS, "Unexpected V2 template placement.")
            ids = row["catalog_variant_ids"]
            require(
                isinstance(ids, list) and bool(ids) and set(ids) <= variant_ids,
                "V2 template refers to missing or unknown variants.",
            )
            dimensions = {
                key: row[key] for key in (
                    "template_width", "template_height", "print_area_width",
                    "print_area_height", "print_area_top", "print_area_left",
                )
            }
            invalid_dimensions = {}
            for key, value in dimensions.items():
                minimum = 0 if key in ("print_area_top", "print_area_left") else 1
                # Printful V2 also encodes whole pixel counts as JSON decimals.
                if type(value) is float and value.is_integer():
                    value = int(value)
                    dimensions[key] = value
                if type(value) is not int or value < minimum:
                    invalid_dimensions[key] = (
                        value if value is None or type(value) in (int, float)
                        else type(value).__name__
                    )
            require(
                not invalid_dimensions,
                f"Invalid V2 {placement} template dimensions for variant {ids[0]}: "
                f"{json.dumps(invalid_dimensions, sort_keys=True)}",
            )
            require(
                row["background_color"] is None or isinstance(row["background_color"], str),
                "Invalid V2 template background color.",
            )
            url = urlsplit(row["image_url"])
            require(
                url.scheme == "https" and url.hostname and not url.username and not url.password,
                "V2 template is missing a valid HTTPS image URL.",
            )
            templates.append({
                "placement": placement, "variant_ids": sorted(set(ids)),
                "image_url": row["image_url"], "background_color": row["background_color"],
                **dimensions,
            })
        offset += len(rows)
        if offset == total:
            break
        require(bool(rows), "V2 pagination ended before the reported total.")

    for placement in ("front", "back"):
        covered = {id_ for row in templates if row["placement"] == placement for id_ in row["variant_ids"]}
        require(site_ids <= covered, f"V2 {placement} templates missing for variants {sorted(site_ids - covered)}.")
    return sorted(templates, key=lambda row: json.dumps(row, sort_keys=True))


def download_image(url):
    # The API bearer token is never sent to template hosts.
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
        require(urlsplit(response.geturl()).scheme == "https", "Template image redirected to a non-HTTPS URL.")
        data = response.read(20_000_001)
    require(len(data) <= 20_000_000, "Template image exceeds 20 MB.")
    with Image.open(BytesIO(data)) as image:
        extension = IMAGE_EXTENSIONS.get(image.format)
        require(extension is not None, "Unexpected template image format.")
        image.verify()
    return f"{sha256(data).hexdigest()}.{extension}", data


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def fetch_layout(token, root, colors, sizes, *, store_id=None):
    catalog = get_json(f"/products/{PRODUCT_ID}", token)["result"]
    name, variants = read_catalog(catalog)
    variant_ids = {row["id"] for row in variants}
    expected = {(color, size) for color in colors for size in sizes}
    matching = {
        row["id"]: ({"Grey": "Gray"}.get(row["color"], row["color"]), row["size"])
        for row in variants
    }
    site_ids = {id_ for id_, pair in matching.items() if pair in expected}
    for color, size in sorted(expected - set(matching.values())):
        print(f"Missing catalog variant: {color} | {size}", file=sys.stderr)

    path = f"/mockup-generator/printfiles/{PRODUCT_ID}"
    result = get_json(path, token, store_id=store_id)["result"]
    available = result["available_placements"]
    require(all(placement in available for placement in ("front", "back")), "Missing front or back print placement.")
    placements = print_areas(result, variant_ids, [p for p in PLACEMENTS if p in available])
    for face in ("front", "back"):
        covered = {id_ for area in placements[face] for id_ in area["variant_ids"]}
        require(site_ids <= covered, f"{face} print files missing for variants {sorted(site_ids - covered)}.")

    templates = get_templates(token, variant_ids, site_ids)
    label = "label_outside"
    if label in placements:
        covered = {id_ for area in placements[label] for id_ in area["variant_ids"]}
        missing = sorted(site_ids - covered)
        if missing:
            print(f"Outside label print area missing for storefront variants: {missing}", file=sys.stderr)
        label_templates = {id_ for row in templates or [] if row["placement"] == label for id_ in row["variant_ids"]}
        missing_templates = sorted(site_ids - label_templates)
        if missing_templates:
            print(f"Outside label mockup missing for storefront variants: {missing_templates}", file=sys.stderr)
    else:
        print("Printful did not return a V1 outside label print area.", file=sys.stderr)
    chest = "embroidery_chest_left"
    offers_embroidery = any(
        technique["key"] == "EMBROIDERY" for technique in catalog["product"].get("techniques", [])
    )
    has_chest_template = any(row["placement"] == chest for row in templates or [])
    if chest not in placements and (offers_embroidery or has_chest_template):
        embroidery = get_json(f"{path}?technique=EMBROIDERY", token, store_id=store_id)["result"]
        if chest in embroidery["available_placements"]:
            placements.update(print_areas(embroidery, variant_ids, (chest,)))
        else:
            require(not has_chest_template, "V2 chest template has no matching V1 embroidery print area.")

    layout = {
        "product_id": PRODUCT_ID, "product_name": name,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "variants": variants, "placements": placements,
    }
    if templates is not None:
        layout["templates"] = templates
        cached = {}
        for row in templates:
            if not site_ids.intersection(row["variant_ids"]):
                continue
            url = row["image_url"]
            if url not in cached:
                filename, data = download_image(url)
                path = Path("static/printful-templates") / filename
                write_atomic(root / path, data)
                cached[url] = path.as_posix()
            row["local_path"] = cached[url]

    output = root / "printful/layout_1717.json"
    write_atomic(output, (json.dumps(layout, indent=2, sort_keys=True) + "\n").encode())
    return output


def main():
    token = os.environ.get("PRINTFUL_TOKEN", "").strip()
    if not token:
        print("Set PRINTFUL_TOKEN in the environment before fetching from Printful.", file=sys.stderr)
        return 1

    from app import COLORS, SIZES

    store_id = os.environ.get("PRINTFUL_STORE_ID", "").strip()
    try:
        require(not store_id or (store_id.isascii() and store_id.isdecimal()),
                "PRINTFUL_STORE_ID must be a numeric store ID.")
        output = fetch_layout(token, ROOT, COLORS, SIZES, store_id=store_id)
        print(f"Wrote {output.relative_to(ROOT)}")
    except LayoutError as exc:
        print(f"Printful layout fetch stopped: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError, AttributeError, OSError):
        print("Printful layout fetch stopped: unexpected response fields, invalid image, or I/O failure.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
