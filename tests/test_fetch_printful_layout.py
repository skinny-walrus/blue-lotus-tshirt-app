from io import BytesIO
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from PIL import Image
import pytest

from scripts import fetch_printful_layout as fetch


class MockResponse(BytesIO):
    def geturl(self):
        return "https://cdn.example.test/shirt.png"


@pytest.fixture
def sample():
    return json.loads(Path(__file__).with_name("fixtures").joinpath("printful_layout_sample.json").read_text())


def mock_printful(monkeypatch, sample, *, templates=True, outside_label=False):
    calls = []
    png = BytesIO()
    Image.new("RGB", (2, 2)).save(png, format="PNG")

    def respond(request, timeout):
        calls.append(request)
        assert request.get_header("User-agent") == fetch.USER_AGENT
        url = urlsplit(request.full_url)
        if url.hostname == "cdn.example.test":
            assert not request.has_header("Authorization")
            return MockResponse(png.getvalue())
        assert url.hostname == "api.printful.com"
        assert request.get_header("Authorization") == "Bearer test-token"
        assert request.get_method() == "GET"
        if url.path == "/products/586":
            payload = sample["catalog"]
        elif url.path == "/mockup-generator/printfiles/586":
            payload = sample["embroidery"] if url.query else sample["printfiles"]
        elif url.path == "/v2/catalog-products/586/mockup-templates":
            if not templates:
                raise HTTPError(request.full_url, 403, "Forbidden", {}, None)
            offset = int(parse_qs(url.query)["offset"][0])
            faces = ("front", "back", "label_outside") if outside_label else ("front", "back")
            assert "label_outside" in parse_qs(url.query)["placements"][0].split(",")
            row = dict(sample["template"], placement=faces[offset])
            payload = {"data": [row], "paging": {"total": len(faces), "offset": offset}}
        else:
            pytest.fail(f"Unexpected URL: {request.full_url}")
        return MockResponse(json.dumps(payload).encode())

    monkeypatch.setattr(fetch, "urlopen", respond)
    return calls


def test_fetch_layout_snapshot(tmp_path, monkeypatch, sample, capsys):
    calls = mock_printful(monkeypatch, sample)
    output = fetch.fetch_layout("test-token", tmp_path, ("Gray", "Moss"), ("S", "2XL"))
    assert output == tmp_path / "printful/layout_1717.json"
    layout = json.loads(output.read_text())
    assert [row["id"] for row in layout["variants"]] == [101, 102]
    assert layout["variants"][0]["color"] == "Grey"
    assert layout["placements"]["front"][0]["width_inches"] == 12
    assert layout["placements"]["back"][0]["height_inches"] == 14
    assert len(layout["placements"]["back"]) == 2
    assert layout["placements"]["embroidery_chest_left"][0]["width_inches"] == 4
    assert {row["placement"] for row in layout["templates"]} == {"front", "back"}
    paths = {row["local_path"] for row in layout["templates"]}
    assert len(paths) == 1
    assert (tmp_path / paths.pop()).is_file()
    assert sum("cdn.example.test" in request.full_url for request in calls) == 1
    assert "Missing catalog variant: Gray | 2XL" in capsys.readouterr().err


def test_optional_v2_denial_still_saves_v1(tmp_path, monkeypatch, sample):
    mock_printful(monkeypatch, sample, templates=False)
    output = fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",))
    assert "templates" not in json.loads(output.read_text())


def test_wrong_product_stops_before_other_requests(tmp_path, monkeypatch, sample):
    sample["catalog"]["result"]["product"]["title"] = "Unexpected product"
    calls = mock_printful(monkeypatch, sample)
    with pytest.raises(fetch.LayoutError, match="Expected product 586"):
        fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",))
    assert len(calls) == 1
    assert not (tmp_path / "printful").exists()


def test_unknown_printfile_does_not_write_snapshot(tmp_path, monkeypatch, sample):
    sample["printfiles"]["result"]["variant_printfiles"][0]["placements"]["front"] = 999
    mock_printful(monkeypatch, sample)
    with pytest.raises(KeyError):
        fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",))
    assert not (tmp_path / "printful").exists()


def test_printful_http_error_reports_message_without_token(monkeypatch):
    def reject(request, timeout):
        body = BytesIO(b'{"error":{"message":"Store type unsupported for test-token"}}')
        raise HTTPError(request.full_url, 400, "Bad Request", {}, body)

    monkeypatch.setattr(fetch, "urlopen", reject)
    with pytest.raises(fetch.LayoutError) as error:
        fetch.get_json("/mockup-generator/printfiles/586", "test-token")

    assert "HTTP 400" in str(error.value)
    assert "Store type unsupported for [redacted]" in str(error.value)
    assert "test-token" not in str(error.value)


def test_account_token_sends_store_id_only_to_printfiles(tmp_path, monkeypatch, sample):
    calls = mock_printful(monkeypatch, sample)
    fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",), store_id="12345")

    for request in calls:
        path = urlsplit(request.full_url).path
        expected = "12345" if path == "/mockup-generator/printfiles/586" else None
        assert request.get_header("X-pf-store-id") == expected


def test_invalid_v2_dimensions_reports_placement_and_field(tmp_path, monkeypatch, sample):
    sample["template"]["print_area_top"] = 2.5
    calls = mock_printful(monkeypatch, sample)

    with pytest.raises(fetch.LayoutError, match='Invalid V2 front template dimensions.*"print_area_top": 2.5'):
        fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",))

    assert not (tmp_path / "printful").exists()
    assert all("cdn.example.test" not in request.full_url for request in calls)


def test_v2_whole_pixel_decimals_are_saved_as_integers(tmp_path, monkeypatch, sample):
    dimensions = {
        "template_width": 3000.0,
        "template_height": 3000.0,
        "print_area_width": 1074.0,
        "print_area_height": 1432.0,
        "print_area_left": 950.0,
        "print_area_top": 295.0,
    }
    sample["template"].update(dimensions)
    mock_printful(monkeypatch, sample)

    output = fetch.fetch_layout("test-token", tmp_path, ("Gray",), ("S",))
    for row in json.loads(output.read_text())["templates"]:
        for key, value in dimensions.items():
            assert type(row[key]) is int
            assert row[key] == value



def test_fetch_saves_offered_outside_label(tmp_path, monkeypatch, sample):
    result = sample["printfiles"]["result"]
    result["available_placements"]["label_outside"] = "Outside label"
    result["printfiles"].append({"printfile_id": 4, "width": 450, "height": 450, "dpi": 150})
    for mapping in result["variant_printfiles"]:
        mapping["placements"]["label_outside"] = 4

    mock_printful(monkeypatch, sample, outside_label=True)
    output = fetch.fetch_layout("test-token", tmp_path, ("Gray", "Moss"), ("S",))
    layout = json.loads(output.read_text())
    assert layout["placements"]["label_outside"][0]["width_inches"] == 3.0
    template = next(row for row in layout["templates"] if row["placement"] == "label_outside")
    assert (tmp_path / template["local_path"]).is_file()
