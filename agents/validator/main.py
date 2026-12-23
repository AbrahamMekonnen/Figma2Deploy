"""Agent 4. Checks the generated project and repairs it.

Conformance to the plan, then types, then a real production build. Errors go back
to the LLM one file at a time, for a limited number of rounds. Only a project that
passes everything is deployed.
"""
from agents.code_generator.main import generated_files
from agents.code_generator.prompts import SYSTEM, component_prompt, fix_prompt, page_prompt
from agents.validator.checks import Errors, Toolchain, check_conformance, text_coverage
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

        attempts = 0
        while True:
            conforms, types, build, errors = await self._check(store, plan)
            if not errors or attempts == self.settings.max_fix_attempts:
                break
            attempts += 1
            self.log.info("[%s] fix %d: %s", event.pipeline_id, attempts, ", ".join(errors) or "project")
            await self._fix(store, plan, spec, errors)

        result = ValidationResult(
            pipeline_id=event.pipeline_id, success=not errors, conformance_passed=conforms, types_passed=types,
            build_passed=build, fix_attempts=attempts,
            text_coverage=text_coverage(store, plan, spec) if conforms else 0.0,
            errors=[f"{path}: {m}"[:600] if path else m[:600] for path, messages in errors.items() for m in messages][:20],
        )
        store.write_json("validation.json", result)
        return result

    async def _check(self, store: PipelineStore, plan: ArchitecturePlan) -> tuple[bool, bool, bool, Errors]:
        # First, because this also decides whether the code is fit to be run.
        if errors := check_conformance(store, plan):
            return False, False, False, errors
        types, build, errors = await self.toolchain.check(store.project)
        return True, types, build, errors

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
