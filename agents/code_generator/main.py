"""Agent 3. Writes the Next.js project to the shared volume, one file at a time.

It only generates. Checking and fixing the code is the validator's job.
"""
import asyncio
import hashlib
import shutil

from agents.code_generator.prompts import SYSTEM, component_prompt, page_prompt
from agents.code_generator.scaffold import copy_assets, scaffold
from shared.agent import Agent, main
from shared.llm import LLM, LLMClient, parse_code
from shared.schemas import ArchitecturePlan, ArchitecturePlanReady, CodeGenerated, DesignSpec, Topic
from shared.storage import PipelineStore


def page_file(route: str) -> str:
    return "app/page.tsx" if route == "/" else f"app{route}/page.tsx"


def generated_files(plan: ArchitecturePlan) -> list[str]:
    return [f"components/{c.name}.tsx" for c in plan.components] + [page_file(r.path) for r in plan.routes]


class CodeGenerator(Agent):
    name = "code-generator"
    consumes = Topic.ARCHITECTURE_PLAN
    produces = Topic.CODE_GENERATED
    event_type = ArchitecturePlanReady

    def __init__(self, settings, llm: LLM | None = None):
        super().__init__(settings)
        self.llm = llm or LLMClient(settings)

    async def handle(self, event: ArchitecturePlanReady, store: PipelineStore) -> CodeGenerated:
        spec = store.read_model("design_spec.json", DesignSpec)
        plan = store.read_model("architecture_plan.json", ArchitecturePlan)

        # Checkpoint: after a crash, continue with the files that are missing.
        # A different plan means starting over.
        fingerprint = hashlib.sha256(plan.model_dump_json().encode()).hexdigest()
        if not store.exists("generation.json") or store.read_json("generation.json")["plan"] != fingerprint:
            shutil.rmtree(store.project, ignore_errors=True)
            store.write_json("generation.json", {"plan": fingerprint})

        for path, content in scaffold(plan, spec, self.settings.toolchain_dir).items():
            store.write_file(path, content)
        copy_assets(store.assets, store.project)

        jobs = {f"components/{c.name}.tsx": component_prompt(c, plan, spec) for c in plan.components}
        jobs |= {page_file(r.path): page_prompt(r, plan, spec) for r in plan.routes}
        limit = asyncio.Semaphore(self.settings.llm_concurrency)

        async def write(path: str, prompt: str) -> None:
            if store.exists(f"project/{path}"):
                return
            async with limit:
                store.write_file(path, parse_code(await self.llm.text(prompt, system=SYSTEM)))
                self.log.info("[%s] wrote %s", event.pipeline_id, path)

        async with asyncio.TaskGroup() as group:
            for path, prompt in jobs.items():
                group.create_task(write(path, prompt))

        return CodeGenerated(pipeline_id=event.pipeline_id, files=store.project_files())


if __name__ == "__main__":
    main(CodeGenerator)
