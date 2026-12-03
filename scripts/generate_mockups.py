"""Generate or resume Printful product photos using the storefront placement config."""

import argparse
from contextlib import contextmanager
from datetime import timezone
from email.utils import parsedate_to_datetime
import fcntl
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
import os
from pathlib import Path
import sys
from time import monotonic, sleep, time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from PIL import Image

from printful_layout import CHEST_THREAD_OPTION, PlacementError, placements_for, to_printful_position
from printful_mockups import mockup_filename, placement_side
from scripts.fetch_printful_layout import API, ROOT, write_atomic

MIN_CREATE_INTERVAL = 30
POLL_INTERVAL = 10
POLL_TIMEOUT = 600
MAX_RATE_RETRIES = 5
MAX_IMAGE_BYTES = 20_000_000
MAX_ARTWORK_BYTES = 50_000_000
USER_AGENT = "blue-lotus-mockup-generator/1.0"


class MockupError(RuntimeError):
    pass


class MockupHTTPError(MockupError):
    def __init__(self, status):
        super().__init__(f"Printful returned HTTP {status}.")
        self.status = status


def _retry_delay(headers):
    raw = headers.get("Retry-After", "").strip()
    try:
        if raw.isascii() and raw.isdecimal():
            return max(1, int(raw))
        retry_at = parsedate_to_datetime(raw)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(1, retry_at.timestamp() - time())
    except (TypeError, ValueError, OverflowError):
        return 60


def _open_retry(request, before_attempt=None, on_rate_limit=None):
    for attempt in range(MAX_RATE_RETRIES + 1):
        if before_attempt:
            before_attempt()
        try:
            return urlopen(request, timeout=30)
        except HTTPError as error:
            if error.code != 429:
                status = error.code
                error.close()
                raise MockupHTTPError(status) from None
            delay = _retry_delay(error.headers)
            error.close()
            if on_rate_limit:
                on_rate_limit(delay)
            if attempt == MAX_RATE_RETRIES:
                raise MockupHTTPError(429) from None
            print(f"Printful rate limit reached. Waiting {delay:.0f} seconds.", file=sys.stderr)
            sleep(delay)
        except (URLError, TimeoutError):
            raise MockupError("Could not reach Printful.") from None


def _api(path, token, store_id, *, payload=None, before_attempt=None, on_rate_limit=None):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(
        API + path, data=body,
        headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    if store_id:
        request.add_unredirected_header("X-PF-Store-Id", store_id)
    try:
        with _open_retry(request, before_attempt, on_rate_limit) as response:
            result = json.load(response)["result"]
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (KeyError, TypeError, ValueError):
        raise MockupError(f"Unexpected Printful response for {path.split('?')[0]}.") from None


def _verify_artwork_url(url, expected_digest):
    """Verify the public source matches the original whose hash will be recorded."""
    request = Request(url, headers={"User-Agent": USER_AGENT})
    digest = sha256()
    size = 0
    with _open_retry(request) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise MockupError("Artwork download redirected to a non-HTTPS URL.")
        while chunk := response.read(1_048_576):
            size += len(chunk)
            if size > MAX_ARTWORK_BYTES:
                raise MockupError("Public artwork exceeds Printful's 50 MB limit.")
            digest.update(chunk)
    if digest.hexdigest() != expected_digest:
        raise MockupError(f"The public artwork at {urlsplit(url).path} differs from the local original PNG.")


def _download_jpeg(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise MockupError("Printful returned an invalid mockup image URL.")
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with _open_retry(request) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise MockupError("Mockup download redirected to a non-HTTPS URL.")
        content = response.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise MockupError("Mockup image exceeds the download size limit.")
    try:
        with Image.open(BytesIO(content)) as image:
            if image.format != "JPEG":
                raise MockupError("Printful returned a non-JPEG mockup for a JPG request.")
            width, height = image.size
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise MockupError("Printful returned an unreadable JPEG mockup.") from None
    return content, width, height


def _read_json(path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def _write_json(path, data):
    write_atomic(path, (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode())


@contextmanager
def _generator_lock(state_path):
    """Serialize the rate limit and pending-task checkpoint across processes."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise MockupError("Another mockup generator is already running in this checkout.") from None
        yield


def make_jobs(layout, designs, colors, variant_ids, base_url, static_dir, side=None):
    jobs = []
    artwork_hashes = {}
    filenames = set()
    for design in designs:
        for art in placements_for(design, layout):
            placement = art["placement"]
            face = placement_side(placement)
            if side and face != side:
                continue
            artwork = art["file"]
            if artwork not in artwork_hashes:
                artwork_hashes[artwork] = sha256((static_dir / artwork).read_bytes()).hexdigest()
            for color, details in colors.items():
                # The storefront photo represents the default size M.
                variant = variant_ids[details["printful_color"], "M"]
                filename = mockup_filename(design, color, face)
                if filename in filenames:
                    raise MockupError(f"More than one placement maps to mockup {filename}.")
                filenames.add(filename)
                payload = {
                    "variant_ids": [variant],
                    "format": "jpg",
                    "files": [{
                        "placement": placement,
                        "image_url": f"{base_url}/static/{quote(artwork)}",
                        "position": to_printful_position(art, layout),
                    }],
                }
                if placement == "embroidery_chest_left":
                    payload["product_options"] = {CHEST_THREAD_OPTION: art["thread_colors"]}
                art_hash = artwork_hashes[artwork]
                fingerprint = sha256(json.dumps({
                    "artwork_sha256": art_hash, "product_id": layout["product_id"], "request": payload,
                }, sort_keys=True).encode()).hexdigest()
                jobs.append({
                    "design": design, "color": color, "side": face, "image": filename,
                    "placement": placement,
                    "artwork_sha256": art_hash, "fingerprint": fingerprint, "payload": payload,
                })
    return jobs


def _completed_url(result, job):
    file = job["payload"]["files"][0]
    variant = job["payload"]["variant_ids"][0]
    try:
        urls = {
            row["mockup_url"] for row in result["mockups"]
            if row["placement"] == file["placement"] and variant in row["variant_ids"]
        }
    except (KeyError, TypeError):
        raise MockupError("Printful mockup result has unexpected fields.") from None
    if len(urls) != 1 or not all(isinstance(url, str) for url in urls):
        raise MockupError(f"Expected one primary Printful mockup for {job['image']}.")
    return urls.pop()


def generate(jobs, product_id, directory, state_path, token, store_id=None, *,
             create_interval=MIN_CREATE_INTERVAL):
    if not isfinite(create_interval) or create_interval < MIN_CREATE_INTERVAL:
        raise MockupError("The task creation interval must be at least 30 seconds.")
    manifest_path = directory / "manifest.json"
    with _generator_lock(state_path):
        manifest = _read_json(manifest_path, {"images": []})
        entries = {record["image"]: record for record in manifest["images"]}
        state = _read_json(state_path, {"last_create_at": 0, "pending": {}})
        pending = state["pending"]
        verified_artwork = set()

        def wait_until(timestamp):
            remaining = timestamp - time()
            while remaining > 0:
                sleep(remaining)
                remaining = timestamp - time()

        def wait_for_rate_limit():
            wait_until(state.get("retry_not_before", 0))

        def record_rate_limit(delay):
            state["retry_not_before"] = time() + delay
            _write_json(state_path, state)

        def reserve_creation_slot():
            wait_for_rate_limit()
            wait_until(state["last_create_at"] + create_interval)
            state["last_create_at"] = time()
            _write_json(state_path, state)

        for job in jobs:
            name, fingerprint = job["image"], job["fingerprint"]
            image_path = directory / name
            if image_path.is_file() and entries.get(name, {}).get("fingerprint") == fingerprint:
                print(f"Current {name}")
                continue
            task = pending.get(name)
            if not task or task["fingerprint"] != fingerprint:
                artwork_url = job["payload"]["files"][0]["image_url"]
                identity = (artwork_url, job["artwork_sha256"])
                if identity not in verified_artwork:
                    _verify_artwork_url(*identity)
                    verified_artwork.add(identity)
                result = _api(
                    f"/mockup-generator/create-task/{product_id}", token, store_id,
                    payload=job["payload"], before_attempt=reserve_creation_slot,
                    on_rate_limit=record_rate_limit,
                )
                task_key = result.get("task_key")
                if not isinstance(task_key, str) or not task_key:
                    raise MockupError("Printful did not return a mockup task key.")
                task = {"key": task_key, "fingerprint": fingerprint, "created_at": time()}
                pending[name] = task
                _write_json(state_path, state)
                print(f"Queued {name}", flush=True)
            else:
                print(f"Resuming {name}", flush=True)

            wait = task["created_at"] + POLL_INTERVAL - time()
            if wait > 0:
                sleep(wait)
            deadline = monotonic() + POLL_TIMEOUT
            path = "/mockup-generator/task?" + urlencode({"task_key": task["key"]})
            while True:
                try:
                    result = _api(path, token, store_id, before_attempt=wait_for_rate_limit,
                                  on_rate_limit=record_rate_limit)
                except MockupHTTPError as error:
                    if error.status == 404:
                        del pending[name]
                        _write_json(state_path, state)
                        raise MockupError(f"Printful no longer has the task for {name}. Rerun to regenerate it.") from None
                    raise
                status = result.get("status")
                if status == "completed":
                    break
                if status == "failed":
                    del pending[name]
                    _write_json(state_path, state)
                    raise MockupError(f"Printful failed to generate {name}.")
                if status != "pending":
                    raise MockupError(f"Unexpected Printful task status for {name}.")
                if monotonic() >= deadline:
                    raise MockupError(f"{name} is still pending. Rerun to resume the existing task.")
                sleep(POLL_INTERVAL)

            try:
                content, width, height = _download_jpeg(_completed_url(result, job))
            except MockupHTTPError as error:
                if error.status in (404, 410):
                    del pending[name]
                    _write_json(state_path, state)
                    raise MockupError(f"Mockup URL for {name} has expired. Rerun to regenerate it.") from None
                raise
            write_atomic(image_path, content)
            entries[name] = {key: value for key, value in job.items() if key != "payload"}
            entries[name].update(width=width, height=height)
            _write_json(manifest_path, {"images": [entries[key] for key in sorted(entries)]})
            del pending[name]
            _write_json(state_path, state)
            print(f"Saved {name}", flush=True)


def main():
    from app import ARTWORKS, COLORS, VIRTUE_ARTWORKS, app

    designs = tuple((*ARTWORKS, *VIRTUE_ARTWORKS))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.environ.get("PRINTFUL_ARTWORK_BASE_URL"),
                        help="Public storefront HTTPS origin serving the original PNGs.")
    parser.add_argument("--design", action="append", choices=designs, help="Limit to this design; repeat as needed.")
    parser.add_argument("--color", action="append", choices=COLORS, help="Limit to this color; repeat as needed.")
    parser.add_argument("--side", choices=("front", "back"))
    args = parser.parse_args()
    token = os.environ.get("PRINTFUL_TOKEN", "").strip()
    if not token:
        parser.error("Set PRINTFUL_TOKEN in the environment.")
    base_url = (args.base_url or "").rstrip("/")
    parsed = urlsplit(base_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment):
        parser.error("--base-url must be a public HTTPS origin.")
    store_id = os.environ.get("PRINTFUL_STORE_ID", "").strip()
    if store_id and (not store_id.isascii() or not store_id.isdecimal()):
        parser.error("PRINTFUL_STORE_ID must be numeric.")
    layout = app.extensions["printful_layout"]
    selected_colors = {name: COLORS[name] for name in dict.fromkeys(args.color or COLORS)}
    try:
        jobs = make_jobs(
            layout, dict.fromkeys(args.design or designs), selected_colors,
            app.config["PRINTFUL_CATALOG_VARIANTS"], base_url, ROOT / "static", args.side,
        )
        generate(jobs, layout["product_id"], ROOT / "static/mockups",
                 ROOT / "instance/printful-mockups.json", token, store_id)
    except (MockupError, PlacementError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Mockup generation stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
