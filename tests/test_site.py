"""The generated site itself: its forms at run time, its own tests, and how it looks."""
import json
import os
import shutil
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import httpx
import pytest

from agents.validator.checks import Toolchain, start, stop
from agents.validator.main import Validator
from agents.validator.visual import _free_port, _wait, compare, image_name, similarity
from shared.schemas import ArchitecturePlan, CodeGenerated, DesignSpec
from shared.config import ROOT
from tests.conftest import ID
from tests.fakes import FILES, FakeLLM
from tests.test_agents import run_until_generated

pytestmark = [
    pytest.mark.build,
    pytest.mark.skipif(not (ROOT / "toolchain/node_modules").exists(), reason="run `npm ci --ignore-scripts` in toolchain/"),
]


@pytest.fixture
async def browser():
    api = pytest.importorskip("playwright.async_api")
    async with api.async_playwright() as p:
        try:
            await (await p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None)).close()
        except api.Error:
            pytest.skip("run `playwright install chromium`, or set CHROMIUM_PATH")


async def test_a_form_that_sends_nothing_is_found(settings, store):
    silent = FILES["components/ContactForm.tsx"].replace("onSubmit={send}", "").replace("async function send", "// eslint-disable-next-line\n  async function send")
    llm = FakeLLM(first={"components/ContactForm.tsx": silent})
    await run_until_generated(settings, store, llm)
    result = await Validator(settings, llm).handle(CodeGenerated(pipeline_id=ID, files=[]), store)
    assert result.success and llm.fixed == ["components/ContactForm.tsx"]
    assert "sends nothing" in llm.prompts[-1]


async def test_forms_deliver_messages(settings, store):
    received = []

    class Webhook(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args): ...

    webhook = HTTPServer(("127.0.0.1", 0), Webhook)
    Thread(target=webhook.serve_forever, daemon=True).start()
    await run_until_generated(settings, store, FakeLLM())

    async def use(built):
        good = {"email": "ada@example.com", "message": "Hi", "extra": "ignored"}
        for url, cases in [
            (None, [("contact-form", good, 503)]),
            (f"http://127.0.0.1:{webhook.server_port}", [
                ("contact-form", good, 200), ("contact-form", good | {"email": "nope"}, 400),
                ("contact-form", {"email": "a@b.co"}, 400), ("other", good, 404), ("constructor", good, 404),
            ]),
        ]:
            (built / ".env.local").write_text(f"FORM_WEBHOOK_URL={url}" if url else "")
            port = _free_port()
            server = await start(built, "next", "start", "-p", str(port), "-H", "127.0.0.1")
            try:
                await _wait(port)
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    for form, body, status in cases:
                        assert (await client.post(f"/api/forms/{form}", json=body)).status_code == status, (url, form, body)
            finally:
                await stop(server)

    report = await Toolchain(settings.toolchain_dir, 240).check(store.project, use)
    webhook.shutdown()
    assert not report.errors
    assert received == [{"form": "contact-form", "values": {"email": "ada@example.com", "message": "Hi"}}]


async def test_visual_match(settings, store, browser):
    await run_until_generated(settings, store, FakeLLM())
    plan, spec = store.read_model("architecture_plan.json", ArchitecturePlan), store.read_model("design_spec.json", DesignSpec)
    scores = []

    async def look(built):
        assert await compare(built, store, plan, spec) is None  # nothing to compare with yet
        store.frames.mkdir(parents=True)
        for page in spec.pages:  # a perfect copy of the design
            shutil.copy(store.screenshots / image_name(page.id), store.frames / image_name(page.id))
        scores.append(await compare(built, store, plan, spec))
        shutil.copy(store.frames / image_name("2:1"), store.frames / image_name("1:1"))  # another page
        scores.append(await compare(built, store, plan, spec))

    assert not (await Toolchain(settings.toolchain_dir, 240).check(store.project, look)).errors
    assert scores[0] == 1.0 and scores[1] < 0.9


def test_similarity(tmp_path):
    image = pytest.importorskip("PIL.Image")
    image.new("RGB", (200, 100), "white").save(tmp_path / "a.png")
    image.new("RGB", (100, 100), "white").save(tmp_path / "b.png")
    image.new("RGB", (200, 100), "black").save(tmp_path / "c.png")
    assert similarity(tmp_path / "a.png", tmp_path / "a.png") == 1.0
    assert similarity(tmp_path / "a.png", tmp_path / "b.png") == 0.5  # twice as long
    assert similarity(tmp_path / "a.png", tmp_path / "c.png") == 0.0
