import json

import httpx
import pytest

from agents.design_interpreter.figma_client import FigmaClient, FigmaError, file_key
from agents.design_interpreter.figma_parser import DesignError, color, compact, find_pages, prune, texts, walk
from agents.design_interpreter.main import DesignInterpreter
from shared.llm import LLMError
from shared.schemas import DesignSpec, FigmaIngest
from tests.conftest import ID
from tests.design import coffee_shop, frame, rgb, text
from tests.fakes import FakeLLM


def test_pages_are_visible_top_level_frames():
    data = coffee_shop()
    canvas = data["document"]["children"][0]
    canvas["children"].append(frame("3:1", "Old", [], (0, 0, 1, 1)) | {"visible": False})
    canvas["children"].append({"id": "4:0", "type": "SECTION", "children": [frame("4:1", "In a section", [], (0, 0, 1, 1))]})
    assert [p["name"] for p in find_pages(data)] == ["Home", "Menu page", "In a section"]


@pytest.mark.parametrize("data", [{}, {"document": {"type": "DOCUMENT", "children": []}}, {"document": 5}])
def test_rejects_json_without_a_design(data):
    with pytest.raises(DesignError):
        find_pages(data)


def test_reads_exact_values():
    home = compact(find_pages(coffee_shop())[0])
    nav = home["children"][0]
    assert (nav["layout"], nav["gap"], nav["padding"], nav["bg"]) == ("row", 24, [0, 32, 0, 32], "#ffffff")
    title = next(n for n in walk(home) if n["id"] == "1:21")
    assert (title["text"], title["size"], title["weight"], title["color"]) == ("Coffee that's worth the walk", 48, 700, "#ffffff")


def test_hidden_layers_are_left_out():
    assert "secret draft" not in texts(compact(find_pages(coffee_shop())[0]))


def test_translucent_color():
    assert color({"color": rgb("ff0000"), "opacity": 0.5}) == "#ff000080"


def test_prune_fits_the_budget_and_stays_valid():
    deep = compact(frame("1:1", "Root", [frame("1:2", "Inner", [text(f"1:{i}", f"Text number {i}") for i in range(3, 60)], (0, 0, 9, 9))], (0, 0, 9, 9)))
    small = prune(deep, 1500)
    assert len(json.dumps(small)) <= 1500 < len(json.dumps(deep))
    assert "Text number 3" in json.dumps(small)  # what was cut is still summarized


@pytest.mark.parametrize("url", ["https://www.figma.com/design/AbC123/Name?node-id=1", "https://figma.com/file/AbC123"])
def test_file_key(url):
    assert file_key(url) == "AbC123"


@pytest.mark.parametrize("url", ["https://evil.com/figma.com/file/AbC", "figma", "http://169.254.169.254/file/a"])
def test_file_key_rejects_other_links(url):
    with pytest.raises(FigmaError):
        file_key(url)


async def test_interprets_a_file_and_exports_images(settings, store):
    def figma(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/files/KEY":
            return httpx.Response(200, json=coffee_shop())
        if request.url.path == "/v1/images/KEY":
            assert request.url.params["ids"] == "1:22"
            return httpx.Response(200, json={"images": {"1:22": "https://cdn.test/photo.png"}})
        assert "X-Figma-Token" not in request.headers  # never sent to another host
        return httpx.Response(200, content=b"png")

    client = FigmaClient("token", httpx.AsyncClient(transport=httpx.MockTransport(figma)))
    event = await DesignInterpreter(settings, FakeLLM(), client).handle(
        FigmaIngest(pipeline_id=ID, figma_url="https://www.figma.com/design/KEY/x"), store
    )
    spec = store.read_model("design_spec.json", DesignSpec)
    assert (event.pages, event.assets) == (2, 1)
    assert [p.route for p in spec.pages] == ["/", "/menu"]
    assert spec.styles["fonts"] == ["Inter"] and "#78350f" in spec.styles["colors"]
    assert spec.components[0] == {"name": "Navbar", "uses": 2}
    assert (store.assets / spec.assets[0].file).read_bytes() == b"png"


async def test_survives_an_unavailable_llm(settings, store):
    class Down:
        async def text(self, *args, **kwargs):
            raise LLMError("down")

    store.write_json("figma.json", coffee_shop())
    await DesignInterpreter(settings, Down()).handle(FigmaIngest(pipeline_id=ID), store)
    assert [p.route for p in store.read_model("design_spec.json", DesignSpec).pages] == ["/", "/menu-page"]


async def test_unsafe_or_duplicate_routes_are_replaced(settings, store):
    class Odd:
        async def text(self, *args, **kwargs):
            return json.dumps({"pages": [{"id": "1:1", "route": "/../../etc"}, {"id": "2:1", "route": "/"}]})

    store.write_json("figma.json", coffee_shop())
    await DesignInterpreter(settings, Odd()).handle(FigmaIngest(pipeline_id=ID), store)
    assert [p.route for p in store.read_model("design_spec.json", DesignSpec).pages] == ["/", "/menu-page-2"]
