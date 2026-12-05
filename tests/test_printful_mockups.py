import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from PIL import Image
import pytest

import app as storefront
from printful_mockups import available_mockups
from scripts import generate_mockups as mockups


class Response(BytesIO):
    def geturl(self):
        return "https://images.example.test/mockup.jpg"


def jpeg():
    image = BytesIO()
    Image.new("RGB", (12, 8), "white").save(image, format="JPEG")
    return image.getvalue()


@pytest.fixture
def jobs():
    return mockups.make_jobs(
        storefront.app.extensions["printful_layout"], ["Beagle", "Mettā Loving-kindness"],
        {"Gray": storefront.COLORS["Gray"]},
        storefront.app.config["PRINTFUL_CATALOG_VARIANTS"],
        "https://store.example.test", Path("static"),
    )


@pytest.fixture
def clock(monkeypatch):
    now = [1000]
    monkeypatch.setattr(mockups, "time", lambda: now[0])
    monkeypatch.setattr(mockups, "monotonic", lambda: now[0])
    monkeypatch.setattr(mockups, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    return now


def test_mockup_jobs_use_original_hash_and_same_print_positions(jobs):
    assert [job["image"] for job in jobs] == [
        "beagle-gray-front.jpg", "beagle-gray-back.jpg",
        "metta-loving-kindness-gray-front.jpg", "metta-loving-kindness-gray-back.jpg",
    ]
    for job, source in zip(jobs, (
        "beagle-loving-kindness.png", "bhante-sujatha-logo.png",
        "bhante-sujatha-logo.png", "metta-loving-kindness.png",
    )):
        assert job["artwork_sha256"] == hashlib.sha256((Path("static") / source).read_bytes()).hexdigest()
        assert job["payload"]["files"][0]["image_url"] == f"https://store.example.test/static/{source}"
    label = jobs[1]["payload"]["files"][0]
    assert label["placement"] == "label_outside"
    assert label["position"] == {
        "area_width": 450, "area_height": 450, "width": 450, "height": 450,
        "left": 0, "top": 0, "limit_to_print_area": True,
    }
    assert jobs[2]["payload"]["files"][0]["position"]["left"] == 1125
    assert jobs[3]["payload"]["files"][0]["position"]["width"] == 1650


def test_generator_resumes_rate_limits_and_skips_current_photos(jobs, tmp_path, monkeypatch, clock):
    directory = tmp_path / "mockups"
    state = tmp_path / "instance" / "state.json"
    creation_times, payloads, downloads = [], [], []
    polls = 0
    interrupted = False
    artwork_checks = []
    monkeypatch.setattr(mockups, "_verify_artwork_url", lambda *identity: artwork_checks.append(identity))

    def open_request(request, timeout):
        nonlocal polls, interrupted
        parsed = urlsplit(request.full_url)
        if parsed.hostname == "images.example.test":
            assert request.get_header("Authorization") is None
            downloads.append(request.full_url)
            return Response(jpeg())
        assert request.get_header("Authorization") == "Bearer test-token"
        assert request.get_header("X-pf-store-id") == "12345"
        if parsed.path == "/mockup-generator/create-task/586":
            creation_times.append(clock[0])
            if len(creation_times) == 1:
                raise HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "45"}, BytesIO())
            payloads.append(json.loads(request.data))
            result = {"task_key": f"task-{len(payloads)}"}
        else:
            assert parsed.path == "/mockup-generator/task"
            polls += 1
            if not interrupted:
                interrupted = True
                raise KeyboardInterrupt
            if polls == 2:
                result = {"status": "pending"}
            else:
                payload = payloads[-1]
                result = {"status": "completed", "mockups": [{
                    "placement": payload["files"][0]["placement"],
                    "variant_ids": payload["variant_ids"],
                    "mockup_url": "https://images.example.test/mockup.jpg",
                }]}
        return Response(json.dumps({"result": result}).encode())

    monkeypatch.setattr(mockups, "urlopen", open_request)
    run = lambda: mockups.generate(jobs[:2], 586, directory, state, "test-token", "12345")
    with pytest.raises(KeyboardInterrupt):
        run()
    assert json.loads(state.read_text())["pending"][jobs[0]["image"]]["key"] == "task-1"
    run()
    assert creation_times == [1000, 1045, 1075]
    assert payloads == [job["payload"] for job in jobs[:2]]
    assert len(downloads) == 2
    assert len(artwork_checks) == 2
    manifest = json.loads((directory / "manifest.json").read_text())
    assert {row["artwork_sha256"] for row in manifest["images"]} == {job["artwork_sha256"] for job in jobs[:2]}
    assert all((directory / row["image"]).is_file() and row["width"] == 12 for row in manifest["images"])

    run()
    assert len(creation_times) == 3
    assert len(downloads) == 2
    assert len(artwork_checks) == 2
    changed = dict(jobs[0], artwork_sha256="changed", fingerprint="changed")
    mockups.generate([changed], 586, directory, state, "test-token", "12345")
    assert creation_times[-1] - creation_times[-2] >= 30
    assert len(downloads) == 3


def test_pages_use_manifest_photos_for_selected_design_color_and_side(tmp_path, monkeypatch):
    directory = tmp_path / "static/mockups"
    directory.mkdir(parents=True)
    records = [
        ("Rescue Dog", "rescue-dog-gray-front.jpg", "front"),
        ("Mettā Loving-kindness", "metta-loving-kindness-gray-back.jpg", "back"),
        ("Beagle", "beagle-gray-front.jpg", "front"),
    ]
    for _, image, _ in records[:2]:
        (directory / image).write_bytes(jpeg())
    (directory / "manifest.json").write_text(json.dumps({"images": [
        {"design": design, "color": "Gray", "side": side, "image": file, "width": 12, "height": 8}
        for design, file, side in records
    ]}))
    monkeypatch.setattr(storefront, "available_mockups", lambda _, *args:
                        available_mockups(directory, *args))
    with storefront.app.test_client() as client:
        for route, (_, file, _) in zip(("/kindness/", "/virtues/"), records):
            html = client.get(route).data
            assert b'has-mockup" id="shirt"' in html
            assert f'src="/static/mockups/{file}"'.encode() in html
            assert b"beagle-gray-front.jpg" not in html
        (directory / records[0][1]).unlink()
        assert b'has-mockup" id="shirt"' not in client.get("/kindness/").data



def test_public_artwork_must_match_the_original_bytes(monkeypatch):
    response = Response(b"public artwork bytes")
    monkeypatch.setattr(mockups, "urlopen", lambda *args, **kwargs: response)

    with pytest.raises(mockups.MockupError, match="differs from the local original PNG"):
        mockups._verify_artwork_url("https://store.example.test/static/art.png", "wrong-digest")
