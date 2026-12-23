import json

import httpx
import pytest

from agents.architecture_planner.main import ArchitecturePlanner, check_plan
from agents.code_generator.main import CodeGenerator
from agents.deployer.github_client import GitHubClient
from agents.deployer.main import Deployer
from agents.deployer.vercel_client import VercelClient, VercelError
from agents.design_interpreter.main import DesignInterpreter
from agents.validator.checks import Report, Toolchain, check_conformance, parse_tsc, text_coverage
from agents.validator.main import Validator
from shared.config import Settings
from shared.llm import LLMClient, LLMError, parse_code, parse_json
from shared.schemas import (
    ArchitecturePlan, ArchitecturePlanReady, CodeGenerated, DesignSpec, DesignSpecReady, FigmaIngest, ValidationResult,
)
from shared.storage import PipelineStore
from tests.conftest import ID
from tests.design import coffee_shop
from tests.fakes import FILES, FakeLLM


async def run_until_generated(settings, store, llm):
    store.write_json("figma.json", coffee_shop())
    await DesignInterpreter(settings, llm).handle(FigmaIngest(pipeline_id=ID), store)
    await ArchitecturePlanner(settings, llm).handle(DesignSpecReady(pipeline_id=ID, pages=2, components=0, assets=0), store)
    return await CodeGenerator(settings, llm).handle(ArchitecturePlanReady(pipeline_id=ID, routes=[], components=[]), store)


class PassingToolchain:
    async def check(self, project, after_build=None):
        return Report({"types": True, "lint": True, "tests": True, "build": True})


# --- Planner ---


async def test_planner_drops_what_the_design_does_not_have(settings, store):
    await run_until_generated(settings, store, FakeLLM())
    plan = store.read_model("architecture_plan.json", ArchitecturePlan)
    assert [c.name for c in plan.components] == ["Navbar", "Hero", "Drinks", "ContactForm"]
    assert [(r.path, r.components) for r in plan.routes] == [("/", ["Navbar", "Hero", "ContactForm"]), ("/menu", ["Navbar", "Drinks"])]
    assert any("Newsletter" in d for d in plan.dropped) and any("9:9" in d for d in plan.dropped)


def test_sign_in_forms_are_drawn_but_not_connected(store):
    from agents.design_interpreter.figma_parser import compact, find_pages
    from shared.schemas import PageSpec

    tree = compact(find_pages(coffee_shop())[0])
    spec = DesignSpec(name="x", pages=[PageSpec(id="1:1", name="Home", route="/", tree=tree)])
    raw = {
        "pages": [{"id": "1:1", "components": ["Login"]}],
        "components": [{"name": "Login", "node_ids": ["1:40"], "form": [{"name": "email"}, {"name": "password", "type": "password"}]}],
    }
    plan = check_plan(raw, spec)
    assert plan.components[0].form == [] and "sign-in" in plan.dropped[0]


# --- Generator ---


async def test_generator_writes_the_planned_files(settings, store):
    event = await run_until_generated(settings, store, FakeLLM())
    assert set(FILES) <= set(event.files)
    assert {"package.json", "package-lock.json", "app/layout.tsx", "app/globals.css"} <= set(event.files)
    assert store.read_file("components/Hero.tsx").startswith("export default function Hero")
    assert r'"A \"cozy\" coffee shop"' in store.read_file("app/layout.tsx")


async def test_generator_continues_where_it_stopped(settings, store):
    await run_until_generated(settings, store, FakeLLM())
    store.project_path("components/Hero.tsx").unlink()
    llm = FakeLLM()
    await CodeGenerator(settings, llm).handle(ArchitecturePlanReady(pipeline_id=ID, routes=[], components=[]), store)
    assert len(llm.prompts) == 1 and "components/Hero.tsx" in llm.prompts[0]


# --- Validator ---


@pytest.mark.parametrize(
    "code, problem",
    [
        ('import fs from "fs";\nexport default function Hero() { return null }', '"fs" is not allowed'),
        ('import axios from "axios";\nexport default function Hero() { return null }', '"axios" is not allowed'),
        ('export default function Hero() { const x = require("child_process"); return null }', '"child_process" is not allowed'),
        ("export default function Hero() { return <p>{process.env.GEMINI_API_KEY}</p> }", "uses process"),
        ("export function Hero() { return null }", "no default export"),
    ],
)
async def test_code_outside_the_rules_never_reaches_the_build(settings, store, code, problem):
    await run_until_generated(settings, store, FakeLLM(first={"components/Hero.tsx": code}))
    errors = check_conformance(store, store.read_model("architecture_plan.json", ArchitecturePlan))
    assert any(problem in message for message in errors["components/Hero.tsx"])


async def test_extra_files_are_reported(settings, store):
    await run_until_generated(settings, store, FakeLLM())
    store.write_file("app/api/route.ts", "export const GET = () => {}")
    assert "app/api/route.ts" in check_conformance(store, store.read_model("architecture_plan.json", ArchitecturePlan))


@pytest.mark.parametrize(
    "path, code, problem",
    [
        ("components/ContactForm.tsx", "export default function ContactForm() { return <form /> }", "not connected"),
        ("components/Drinks.tsx", "export default function Drinks() { return null }", "not loaded"),
        ("components/Hero.tsx", 'import { submitForm } from "@/lib/forms";\nexport default function Hero() { return null }', "not allowed"),
    ],
)
async def test_behavior_in_the_plan_must_be_in_the_code(settings, store, path, code, problem):
    await run_until_generated(settings, store, FakeLLM(first={path: code}))
    errors = check_conformance(store, store.read_model("architecture_plan.json", ArchitecturePlan))
    assert any(problem in m for m in errors[path])


async def test_text_coverage(settings, store):
    await run_until_generated(settings, store, FakeLLM())
    plan, spec = store.read_model("architecture_plan.json", ArchitecturePlan), store.read_model("design_spec.json", DesignSpec)
    assert text_coverage(store, plan, spec) == 1.0
    store.write_file("components/Hero.tsx", "export default function Hero() { return null }")
    assert 0.8 < text_coverage(store, plan, spec) < 1.0


async def test_validator_stops_when_repairs_change_nothing(settings, store):
    bad = 'import x from "left-pad";\nexport default function Hero() { return null }'
    llm = FakeLLM(first={"components/Hero.tsx": bad}, fixes={"components/Hero.tsx": bad})
    await run_until_generated(settings, store, llm)
    result = await Validator(settings, llm, PassingToolchain()).handle(CodeGenerated(pipeline_id=ID, files=[]), store)
    assert not result.success and result.fix_attempts == 2 and llm.fixed == ["components/Hero.tsx"] * 2
    assert "left-pad" in result.errors[0]


def test_parse_tsc():
    output = "components/Hero.tsx(3,9): error TS2322: Type 'string' is not assignable.\n  detail\n"
    assert parse_tsc(output) == {"components/Hero.tsx": ["line 3: TS2322: Type 'string' is not assignable."]}


# --- Deployer ---


async def test_deploys_once_and_waits_until_live(settings, store):
    await run_until_generated(settings, store, FakeLLM())
    calls = []

    def vercel(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["name"] == "beanhouse-abc123" and body["projectSettings"]["framework"] == "nextjs"
            assert {"package.json", "app/page.tsx"} <= {f["file"] for f in body["files"]}
            return httpx.Response(200, json={"id": "d1", "readyState": "BUILDING", "url": "x.vercel.app"})
        return httpx.Response(200, json={"id": "d1", "readyState": "READY", "url": "x.vercel.app", "alias": ["beanhouse.vercel.app"]})

    client = VercelClient("t", httpx.AsyncClient(transport=httpx.MockTransport(vercel)), poll_seconds=0)
    agent = Deployer(settings, vercel=client)
    first = await agent.handle(ValidationResult(pipeline_id=ID, success=True), store)
    again = await agent.handle(ValidationResult(pipeline_id=ID, success=True), store)
    assert first.url == again.url == "https://beanhouse.vercel.app"
    assert calls == ["POST", "GET"]


@pytest.mark.parametrize("vercel_has_access", [True, False])
async def test_deploys_from_github_when_it_can(settings, store, vercel_has_access):
    await run_until_generated(settings, store, FakeLLM())
    sources, pushed = [], []

    def github(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        pushed.append((request.method, request.url.path.rsplit("/", 1)[-1]))
        if request.url.path == "/user/repos":
            assert body["private"]
            return httpx.Response(201, json={"id": 42, "default_branch": "main", "html_url": "https://github.com/me/site"})
        return httpx.Response(201, json={"sha": "abc"})

    def vercel(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sources.append("github" if "gitSource" in body else "files")
        if "gitSource" in body:
            assert body["gitSource"] == {"type": "github", "repoId": 42, "ref": "main"}
            if not vercel_has_access:
                return httpx.Response(400, json={"error": {"message": "Repository not found"}})
        return httpx.Response(200, json={"id": "d1", "readyState": "READY", "url": "x.vercel.app"})

    agent = Deployer(
        settings, VercelClient("t", httpx.AsyncClient(transport=httpx.MockTransport(vercel))),
        GitHubClient("t", "me", httpx.AsyncClient(transport=httpx.MockTransport(github))),
    )
    event = await agent.handle(ValidationResult(pipeline_id=ID, success=True), store)
    assert (event.url, event.github_url) == ("https://x.vercel.app", "https://github.com/me/site")
    assert sources == (["github"] if vercel_has_access else ["github", "files"])
    assert pushed[0] == ("POST", "repos") and pushed[-1] == ("PATCH", "main")


async def test_vercel_errors_are_readable():
    def vercel(request):
        return httpx.Response(403, json={"error": {"message": "Not authorized"}})

    with pytest.raises(VercelError, match="Not authorized"):
        await VercelClient("t", httpx.AsyncClient(transport=httpx.MockTransport(vercel))).deploy("x", {})


async def test_failed_validation_is_not_deployed(settings, store):
    assert await Deployer(settings).handle(ValidationResult(pipeline_id=ID, success=False), store) is None


# --- LLM client and storage ---


async def test_llm_falls_back_to_groq():
    def respond(request: httpx.Request) -> httpx.Response:
        if "googleapis" in request.url.host:
            assert "gemini-key" not in str(request.url)
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]})

    settings = Settings(gemini_api_key="gemini-key", groq_api_key="groq-key")
    client = LLMClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(respond)), backoff=0)
    assert await client.text("hello") == "hi"


async def test_cut_off_answers_are_errors():
    def respond(request):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "half"}]}, "finishReason": "MAX_TOKENS"}]})

    settings = Settings(gemini_api_key="k", groq_api_key="")
    with pytest.raises(LLMError, match="cut off"):
        await LLMClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(respond)), backoff=0).text("hello")


def test_parse_answers():
    assert parse_code("Sure!\n```tsx\nconst a = 1;\n```\nDone.") == "const a = 1;\n"
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json("no")


def test_storage_stays_in_its_folder(settings, store):
    with pytest.raises(ValueError):
        store.write_file("../../escape.txt", "x")
    with pytest.raises(ValueError):
        PipelineStore(settings.data_dir, "../etc")


async def test_generated_code_never_sees_our_keys(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    tool = tmp_path / "node_modules/.bin/show"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\nenv\n")
    tool.chmod(0o755)
    code, output = await Toolchain(settings.toolchain_dir, 10).run(tmp_path, "show")
    assert code == 0 and "NODE_ENV=production" in output and "secret" not in output
