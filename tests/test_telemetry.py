"""One design is one trace, and the metrics on the dashboard are really sent."""
import importlib.util
import json
import re
import socket
import subprocess
import sys

import httpx

from shared.config import ROOT

# In its own process: ddtrace changes the process that it runs in.
SCRIPT = """
import asyncio, sys, uuid
from dataclasses import replace
from pathlib import Path
from ddtrace.trace import tracer, TraceFilter

spans = []
class Collect(TraceFilter):
    def process_trace(self, trace):
        spans.extend(trace)
        return None
tracer.configure(trace_processors=[Collect()])

from shared import telemetry
telemetry.init("test")
import confluent_kafka
from shared.bus import KafkaBus
from shared.config import Settings
from tests.design import coffee_shop
from tests.fakes import FakeLLM
from tests.test_agents import PassingToolchain
from tests.test_pipeline import finish, running

async def main():
    cluster = confluent_kafka.Producer({"test.mock.num.brokers": 1, "bootstrap.servers": "mock"})
    broker = str(next(iter(cluster.list_topics(timeout=10).brokers.values()))).split("/")[0]
    settings = Settings(data_dir=Path(sys.argv[1]), database_url="", vercel_token="", github_token="", github_owner="", figma_token="")
    async with running(settings, lambda: KafkaBus(broker), FakeLLM(), PassingToolchain()) as client:
        for _ in range(2):
            started = await client.post("/pipelines", json={"figma_json": coffee_shop()})
            assert (await finish(client, started.json()["id"], 60))["stage"] == "completed"
        await asyncio.sleep(0.5)

asyncio.run(main())
tracer.flush()
for s in spans:
    if s.name in ("agent.handle", "pipeline.start"):
        print("SPAN", s.trace_id, s.resource)
"""


def test_one_trace_per_design_over_kafka(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as agent:
        agent.bind(("127.0.0.1", 0))
        agent.settimeout(1)
        env = {
            "PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT), "DD_AGENT_HOST": "127.0.0.1", "DD_ENV": "test",
            "DD_DOGSTATSD_PORT": str(agent.getsockname()[1]), "DD_INSTRUMENTATION_TELEMETRY_ENABLED": "false",
            "DD_REMOTE_CONFIGURATION_ENABLED": "false",
        }
        done = subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path)], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr[-3000:]
        received = ""
        try:
            while True:
                received += agent.recv(65535).decode() + "\n"
        except TimeoutError:
            pass

    traces: dict[str, list[str]] = {}
    for trace, step in re.findall(r"^SPAN (\d+) (.+)$", done.stdout, re.MULTILINE):
        traces.setdefault(trace, []).append(step)
    steps = ["POST /pipelines", "architecture-planner", "code-generator", "deployer", "design-interpreter", "validator"]
    assert [sorted(t) for t in traces.values()] == [steps, steps]

    for metric in ("pipeline.duration", "pipeline.finished", "agent.processing_time", "agent.retries"):
        assert f"figma2deploy.{metric}:" in received
    assert "env:test" in received and "result:completed" in received


def test_dashboard_and_alerts_use_metrics_that_exist():
    code = "".join(p.read_text("utf-8") for folder in ("shared", "agents", "api") for p in (ROOT / folder).rglob("*.py"))
    sent = set(re.findall(r'telemetry\.(?:count|record|timed)\(\s*"([\w.]+)"', code))
    files = [ROOT / "observability/dashboards/pipeline-overview.json", ROOT / "observability/monitors/agent-alerts.json"]
    used = set(re.findall(r"figma2deploy\.([\w.]+?)(?:\.(?:avg|95percentile))?\{", "".join(f.read_text("utf-8") for f in files)))
    assert used and used <= sent


def test_apply_updates_instead_of_duplicating():
    module = importlib.util.spec_from_file_location("apply", ROOT / "observability/apply.py")
    apply = importlib.util.module_from_spec(module)
    module.loader.exec_module(apply)
    calls = []

    def datadog(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            existing = {"dashboards": [{"title": "Figma2Deploy pipeline", "id": "abc"}]}
            return httpx.Response(200, json=existing if "dashboard" in request.url.path else [])
        calls.append((request.method, request.url.path, bool(json.loads(request.content))))
        return httpx.Response(200, json={})

    apply.apply(httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(datadog)))
    assert calls == [("PUT", "/api/v1/dashboard/abc", True)] + [("POST", "/api/v1/monitor", True)] * 4
