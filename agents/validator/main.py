"""Agent 4. Checks the generated project and repairs it.

Conformance to the plan, types, lint, tests, then a real production build. Errors go
back to the LLM one file at a time, for a limited number of rounds. Only a project
that passes everything is deployed. A visual comparison is added to the report.
"""
from pathlib import Path

from agents.code_generator.main import generated_files
from agents.code_generator.prompts import SYSTEM, component_prompt, fix_prompt, page_prompt
from agents.validator.checks import Errors, Report, Toolchain, assign_test_errors, check_conformance, text_coverage
from agents.validator.visual import compare
from shared import telemetry
from shared.agent import Agent, main
from shared.llm import LLM, LLMClient, parse_code
from shared.schemas import ArchitecturePlan, CodeGenerated, DesignSpec, Topic, ValidationResult
from shared.storage import PipelineStore


class Validator(Agent):
    name = "validator"
    consumes = Topic.CODE_GENERATED
    produces = Topic.VALIDATION_RESULT
    event_type = CodeGenerated

    def __init__(self, settings, llm: LLM | None = None, toolchain: Toolchain | None = None):
        super().__init__(settings)
        self.llm = llm or LLMClient(settings)
        self.toolchain = toolchain or Toolchain(settings.toolchain_dir, settings.build_timeout)

    async def handle(self, event: CodeGenerated, store: PipelineStore) -> ValidationResult:
        spec = store.read_model("design_spec.json", DesignSpec)
        plan = store.read_model("architecture_plan.json", ArchitecturePlan)

        attempts, seen = 0, []
        while True:
            report, visual = await self._check(store, plan, spec)
            if not report.errors or attempts == self.settings.max_fix_attempts:
                break
            if seen[-2:] == [report.errors] * 2:
                self.log.info("[%s] two repairs changed nothing, giving up", event.pipeline_id)
                break
            seen.append(report.errors)
            attempts += 1
            self.log.info("[%s] fix %d: %s", event.pipeline_id, attempts, ", ".join(report.errors) or "project")
            await self._fix(store, plan, spec, report.errors)

        conforms = report.checks["conformance"]
        result = ValidationResult(
            pipeline_id=event.pipeline_id, success=not report.errors, checks=report.checks, fix_attempts=attempts,
            text_coverage=text_coverage(store, plan, spec) if conforms else 0.0,
            test_coverage=report.test_coverage, visual_match=visual,
            errors=[f"{path}: {m}"[:600] if path else m[:600] for path, messages in report.errors.items() for m in messages][:20],
        )
        store.write_json("validation.json", result)
        telemetry.record("agent.retries", attempts, agent=self.name)
        if visual is not None:
            telemetry.record("site.visual_match", visual)
        return result

    async def _check(self, store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec) -> tuple[Report, float | None]:
        # First, because this also decides whether the code is fit to be run.
        if errors := check_conformance(store, plan):
            return Report({"conformance": False}, errors), None

        visual = None

        async def look(built: Path) -> None:
            nonlocal visual
            visual = await compare(built, store, plan, spec)

        report = await self.toolchain.check(store.project, look)
        report.checks = {"conformance": True, **report.checks}
        if report.checks.get("tests") is False:
            report.errors = assign_test_errors(report.errors, store, plan, spec)
        return report, visual

    async def _fix(self, store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec, errors: Errors) -> None:
        ours = generated_files(plan)
        # An error without a file, or in the scaffold, comes from some page.
        general = [m for path, messages in errors.items() if path not in ours for m in messages]
        targets = {path: messages for path, messages in errors.items() if path in ours}
        if not targets:
            targets = {ours[-1]: general}
        for path, messages in targets.items():
            if store.exists(f"project/{path}"):
                prompt = fix_prompt(path, store.read_file(path), messages, plan)
            else:
                prompt = self._original_prompt(path, plan, spec)
            store.write_file(path, parse_code(await self.llm.text(prompt, system=SYSTEM)))

    @staticmethod
    def _original_prompt(path: str, plan: ArchitecturePlan, spec: DesignSpec) -> str:
        index = generated_files(plan).index(path)
        if index < len(plan.components):
            return component_prompt(plan.components[index], plan, spec)
        return page_prompt(plan.routes[index - len(plan.components)], plan, spec)


if __name__ == "__main__":
    main(Validator)
