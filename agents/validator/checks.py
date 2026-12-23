"""Checks on generated code: against the plan, then with the real toolchain."""
import asyncio
import html
import json
import os
import re
import shutil
import signal
import tempfile
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from agents.code_generator.main import generated_files
from agents.code_generator.prompts import allowed_imports
from agents.code_generator.scaffold import STATIC_CODE, page_file
from agents.design_interpreter.figma_parser import texts, walk
from shared.schemas import ArchitecturePlan, DesignSpec
from shared.storage import IGNORED, PipelineStore

IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)["'`]([^"'`]+)["'`]""")
# A landing page has no use for any of these, so their presence means the LLM
# went off track or followed text planted in a design.
FORBIDDEN = {
    r"\bprocess\s*[.\[]": "uses process",
    r"\bglobalThis\b": "uses globalThis",
    r"\beval\s*\(": "uses eval",
    r"\bnew\s+Function\b": "uses new Function",
    r"\bdangerouslySetInnerHTML\b": "uses dangerouslySetInnerHTML",
    r"\bfetch\s*\(": "fetches data, which the design does not ask for",
    r"[\"']use server[\"']": "declares a server action",
}

Errors = dict[str, list[str]]  # file -> messages. "" holds errors without a file.


def check_conformance(store: PipelineStore, plan: ArchitecturePlan) -> Errors:
    """Nothing missing from the plan, nothing added to it."""
    errors: Errors = defaultdict(list)
    expected = generated_files(plan)
    components = {f"components/{c.name}.tsx": c for c in plan.components}
    shared = {f"@/components/{c.name}" for c in plan.components}

    source = {p for p in store.project_files() if p.endswith((".ts", ".tsx", ".js", ".jsx"))} - STATIC_CODE
    for extra in source - set(expected):
        errors[extra].append("this file is not in the plan")
    for path in expected:
        if path not in source:
            errors[path].append("this file is missing")
            continue
        code = store.read_file(path)
        component = components.get(path)
        allowed = shared | set(allowed_imports(component))
        for module in IMPORT.findall(code):
            if module not in allowed:
                errors[path].append(f'import "{module}" is not allowed')
        for pattern, message in FORBIDDEN.items():
            if re.search(pattern, code):
                errors[path].append(message)
        if not re.search(r"\bexport\s+default\b", code):
            errors[path].append("no default export")
        if component and component.form and f'"{component.form_name}"' not in code:
            errors[path].append(f'the form is not connected: call submitForm("{component.form_name}", ...)')
        if component and component.data_path and f'"{component.data_path}"' not in code:
            errors[path].append(f'the content is not loaded: call getData("{component.data_path}", ...)')
    return dict(errors)


def text_coverage(store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec) -> float:
    """Share of the design's texts that appear in the code. A quick measure of faithfulness."""
    squash = lambda s: re.sub(r"[\s\\{}\"'’“”`]+", "", html.unescape(s)).lower()  # noqa: E731
    code = squash("".join(store.read_file(p) for p in generated_files(plan)))
    wanted = {squash(t) for page in spec.pages for t in texts(page.tree)} - {""}
    return round(sum(t in code for t in wanted) / len(wanted), 2) if wanted else 1.0


@dataclass
class Report:
    checks: dict[str, bool] = field(default_factory=dict)  # in the order they ran
    errors: Errors = field(default_factory=dict)
    test_coverage: float | None = None


class Toolchain:
    """Runs the type check, linter, tests and production build on a copy of the project.

    Tests and builds execute generated code. They get an environment without any
    of our keys, and a time limit.
    """

    def __init__(self, folder: Path, timeout: int):
        self.folder, self.timeout = folder.resolve(), timeout

    async def check(self, project: Path, after_build: Callable[[Path], Awaitable[None]] | None = None) -> Report:
        """Stops at the first tool that finds errors. `after_build` gets the built site."""
        if not (self.folder / "node_modules").exists():
            raise RuntimeError(f"Build tools are not installed. Run `npm ci --ignore-scripts` in {self.folder}.")
        work = self.folder / "work"
        work.mkdir(exist_ok=True)
        copy = Path(tempfile.mkdtemp(dir=work))
        report = Report()
        try:
            await asyncio.to_thread(self._prepare, project, copy)
            steps = [
                ("types", ("tsc", "--noEmit", "--pretty", "false"), parse_tsc),
                ("lint", ("eslint", ".", "--quiet", "--format", "json"), lambda out: parse_eslint(out, copy)),
                ("tests", ("vitest", "run", "--coverage", "--reporter=json", "--outputFile=coverage/tests.json"), lambda out: parse_tests(out, copy)),
                ("build", ("next", "build"), parse_build),
            ]
            for name, command, parse in steps:
                code, output = await self.run(copy, *command)
                report.checks[name] = code == 0
                if code:
                    report.errors = parse(output)
                    return report
                if name == "tests":
                    report.test_coverage = read_coverage(copy)
            if after_build:
                await after_build(copy)
            return report
        finally:
            await asyncio.to_thread(shutil.rmtree, copy, True)

    def _prepare(self, project: Path, copy: Path) -> None:
        shutil.copytree(project, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*IGNORED))
        # Hard links: a private node_modules in seconds, using no space.
        shutil.copytree(self.folder / "node_modules", copy / "node_modules", copy_function=os.link, symlinks=True)

    async def run(self, cwd: Path, tool: str, *args: str) -> tuple[int, str]:
        process = await start(cwd, tool, *args)
        try:
            output, _ = await asyncio.wait_for(process.communicate(), self.timeout)
        except asyncio.TimeoutError:
            return 1, f"{tool} took longer than {self.timeout} seconds"
        finally:
            await stop(process)
        return process.returncode or 0, output.decode("utf-8", "replace")


async def start(cwd: Path, tool: str, *args: str) -> asyncio.subprocess.Process:
    env = {
        "PATH": os.environ.get("PATH", ""), "HOME": str(cwd), "NODE_ENV": "test" if tool == "vitest" else "production",
        "CI": "1", "NEXT_TELEMETRY_DISABLED": "1", "NO_COLOR": "1",
    }
    return await asyncio.create_subprocess_exec(
        str(cwd / "node_modules" / ".bin" / tool), *args, cwd=cwd, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
    )


async def stop(process: asyncio.subprocess.Process) -> None:
    """Stop a tool and the workers it started."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await process.wait()


def parse_tsc(output: str) -> Errors:
    errors: Errors = defaultdict(list)
    for line in output.splitlines():
        if match := re.match(r"^(?:\./)?([^\s(]+)\((\d+),\d+\): error (TS\d+: .*)$", line):
            errors[match[1]].append(f"line {match[2]}: {match[3]}")
    return dict(errors) or {"": [output.strip()[-2000:]]}


def parse_build(output: str) -> Errors:
    files = re.findall(r"(?:\./|/ROOT/)?((?:app|components)/[\w./-]+\.tsx?)", output)
    message = output.strip()[-2500:]
    return {path: [message] for path in dict.fromkeys(files)} or {"": [message]}


def parse_eslint(output: str, root: Path) -> Errors:
    errors: Errors = defaultdict(list)
    try:
        results = json.loads(output[output.index("[") : output.rindex("]") + 1])
    except ValueError:
        return {"": [output.strip()[-2000:]]}
    for result in results:
        path = os.path.relpath(result["filePath"], root.resolve())
        for m in result["messages"]:
            if m["severity"] == 2:
                errors[path].append(f"line {m.get('line', '?')}: {m['message']} ({m['ruleId']})")
    return dict(errors) or {"": [output.strip()[-2000:]]}


def parse_tests(output: str, root: Path) -> Errors:
    """Failures as problems per page. The validator finds the component behind each."""
    errors: Errors = defaultdict(list)
    try:
        report = json.loads((root / "coverage/tests.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {"": [output.strip()[-2000:]]}
    failures = [m for suite in report["testResults"] for t in suite["assertionResults"] for m in t.get("failureMessages") or []]
    failures += [suite["message"] for suite in report["testResults"] if suite.get("message")]
    for message in failures:
        if match := re.search(r"CHECK (\{.*\})", message):
            check = json.loads(match[1][: match[1].rindex("}") + 1])
            errors[check["file"]].append("CHECK " + json.dumps(check))
        else:
            files = re.findall(r"((?:app|components)/[\w./-]+\.tsx)", message)
            errors[files[0] if files else ""].append("test failed: " + message[:1500])
    return dict(errors) or {"": [output.strip()[-2000:]]}


def read_coverage(root: Path) -> float | None:
    try:
        total = json.loads((root / "coverage/coverage-summary.json").read_text("utf-8"))["total"]["lines"]["pct"]
        return round(float(total) / 100, 2)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def assign_test_errors(errors: Errors, store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec) -> Errors:
    """Send each problem to the file that draws the element, not just to the page."""
    nodes = {n["id"]: n for page in spec.pages for n in walk(page.tree)}
    pages = {page_file(r.path): r for r in plan.routes}
    components = {c.name: c for c in plan.components}
    result: Errors = defaultdict(list)
    for path, messages in errors.items():
        for message in messages:
            if not message.startswith("CHECK ") or path not in pages:
                result[path].append(message)
                continue
            check, mine = json.loads(message[6:]), [components[n] for n in pages[path].components]
            for text in check.get("missing", []):
                owner = next((c for c in mine if any(text in texts(nodes[i]) for i in c.node_ids)), None)
                # With props, the text belongs to the page that passes them.
                target = f"components/{owner.name}.tsx" if owner and not owner.props else path
                result[target].append(f"The design's text {json.dumps(text, ensure_ascii=False)} is missing.")
            for problem in check.get("problems", []):
                css = re.search(r'class="([^"]+)"', problem["html"])
                files = [f"components/{c.name}.tsx" for c in mine]
                target = next((f for f in files if css and html.unescape(css[1]) in store.read_file(f)), path)
                result[target].append(f"Accessibility: {problem['message']}: {problem['html']}")
    return dict(result)
