"""All five agents together, driven through the API."""
import asyncio
import io
import zipfile
from contextlib import asynccontextmanager

import httpx
import pytest

from agents.architecture_planner.main import ArchitecturePlanner
from agents.code_generator.main import CodeGenerator
from agents.deployer.main import Deployer
from agents.design_interpreter.main import DesignInterpreter
from agents.validator.main import Validator
from api.main import create_app
from api.status import StatusStore
from shared.bus import KafkaBus, MemoryBus
from shared.config import ROOT
from shared.schemas import Topic
from tests.design import coffee_shop
from tests.fakes import FILES, FakeLLM
from tests.test_agents import PassingToolchain


@asynccontextmanager
async def running(settings, make_bus, llm, toolchain=None):
    agents = [
        DesignInterpreter(settings, llm), ArchitecturePlanner(settings, llm), CodeGenerator(settings, llm),
        Validator(settings, llm, toolchain), Deployer(settings),
    ]
    buses = [make_bus() for _ in agents]
    ready = [asyncio.Event() for _ in agents]
    for bus in buses:
        await bus.start()
    tasks = [asyncio.create_task(a.run(b, r)) for a, b, r in zip(agents, buses, ready)]
    await asyncio.wait_for(asyncio.gather(*(r.wait() for r in ready)), 60)
    app = create_app(settings, make_bus())
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            yield client
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for bus in buses:
        await bus.stop()


async def finish(client, pipeline_id, timeout):
    async with asyncio.timeout(timeout):
        while True:
            state = (await client.get(f"/pipelines/{pipeline_id}")).json()
            if state["stage"] in ("completed", "failed"):
                return state
            await asyncio.sleep(0.05)


def shared_memory_bus():
    bus = MemoryBus()
    return lambda: bus


async def test_design_to_site(settings):
    async with running(settings, shared_memory_bus(), FakeLLM(), PassingToolchain()) as client:
        started = await client.post("/pipelines", json={"figma_json": coffee_shop()})
        assert started.status_code == 202
        state = await finish(client, started.json()["id"], 20)
        assert state["stage"] == "completed", state
        assert state["details"]["routes"] == ["/", "/menu"] and state["details"]["skipped"]
        archive = await client.get(f"/pipelines/{state['id']}/download")
        assert "app/menu/page.tsx" in zipfile.ZipFile(io.BytesIO(archive.content)).namelist()


async def test_a_failure_is_reported_and_the_next_design_still_works(settings):
    llm, answer = FakeLLM(), FakeLLM.text

    async def fail_once(prompt, **kwargs):
        if prompt.startswith("Plan"):
            llm.text = lambda p, **k: answer(llm, p, **k)
            raise RuntimeError("quota exceeded")
        return await answer(llm, prompt, **kwargs)

    llm.text = fail_once
    async with running(settings, shared_memory_bus(), llm, PassingToolchain()) as client:
        ids = [(await client.post("/pipelines", json={"figma_json": coffee_shop()})).json()["id"] for _ in range(2)]
        first, second = [await finish(client, i, 20) for i in ids]
        assert first["stage"] == "failed" and first["details"]["error"] == "architecture-planner: quota exceeded"
        assert second["stage"] == "completed"


@pytest.mark.parametrize(
    "body, status",
    [
        ({}, 422), ({"figma_url": "https://example.com"}, 400), ({"figma_json": {"a": 1}}, 400),
        ({"figma_url": "https://www.figma.com/design/KEY/x"}, 400),  # no token on this server
    ],
)
async def test_bad_requests(settings, body, status):
    async with running(settings, shared_memory_bus(), FakeLLM(), PassingToolchain()) as client:
        assert (await client.post("/pipelines", json=body)).status_code == status
        assert (await client.get("/pipelines/000000000000")).status_code == 404


def test_progress_never_goes_backwards(tmp_path):
    status = StatusStore(tmp_path / "s.db")
    status.create("abc123def456", "x")
    status.apply(Topic.CODE_GENERATED, {"pipeline_id": "abc123def456", "files": []})
    status.apply(Topic.DESIGN_SPEC, {"pipeline_id": "abc123def456", "pages": 1})
    assert status.get("abc123def456")["stage"] == "validating"


@pytest.mark.build
@pytest.mark.skipif(not (ROOT / "toolchain/node_modules").exists(), reason="run `npm ci --ignore-scripts` in toolchain/")
async def test_real_build_with_repairs(settings):
    """The whole toolchain for real. One file is broken for each kind of check."""
    llm = FakeLLM(
        first={
            "components/Hero.tsx": 'import { motion } from "framer-motion";\nexport default function Hero() { return <motion.h1 /> }',  # plan
            "app/menu/page.tsx": FILES["app/menu/page.tsx"].replace("<Drinks />", '<Drinks title="x" />'),  # types
            "components/Navbar.tsx": FILES["components/Navbar.tsx"].replace('<Link href="/">Home</Link>', '<a href="/">Home</a>'),  # lint
            "components/ContactForm.tsx": FILES["components/ContactForm.tsx"].replace("<label>Email<", "<label>E-mail<").replace("Say hello", ""),
            "components/Drinks.tsx": FILES["components/Drinks.tsx"].replace("{drink.name}</h2>", "</h2>"),  # tests
        }
    )
    async with running(settings, shared_memory_bus(), llm) as client:
        started = await client.post("/pipelines", json={"figma_json": coffee_shop()})
        state = await finish(client, started.json()["id"], 500)
        details = state["details"]
        assert state["stage"] == "completed", state
        assert details["checks"] == {"conformance": True, "types": True, "lint": True, "tests": True, "build": True}
        assert llm.fixed[:3] == ["components/Hero.tsx", "app/menu/page.tsx", "components/Navbar.tsx"]
        assert "components/Drinks.tsx" in llm.fixed[3:]
        assert details["test_coverage"] >= 0.9


@pytest.mark.kafka
async def test_over_the_kafka_protocol(settings):
    """Real Kafka clients, consumer groups and commits, against librdkafka's built-in mock broker."""
    kafka = pytest.importorskip("confluent_kafka")
    cluster = kafka.Producer({"test.mock.num.brokers": 1, "bootstrap.servers": "mock"})
    broker = str(next(iter(cluster.list_topics(timeout=10).brokers.values()))).split("/")[0]
    async with running(settings, lambda: KafkaBus(broker), FakeLLM(), PassingToolchain()) as client:
        started = await client.post("/pipelines", json={"figma_json": coffee_shop()})
        state = await finish(client, started.json()["id"], 60)
        assert state["stage"] == "completed", state
