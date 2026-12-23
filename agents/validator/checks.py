"""Checks on generated code: against the plan, then with the real toolchain."""
import asyncio
import html
import os
import re
import shutil
import signal
import tempfile
from collections import defaultdict
from pathlib import Path

from agents.code_generator.main import generated_files
from agents.design_interpreter.figma_parser import texts
from shared.schemas import ArchitecturePlan, DesignSpec
from shared.storage import IGNORED, PipelineStore

ALLOWED_IMPORTS = {"react", "next/link", "next/image"}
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
    allowed = ALLOWED_IMPORTS | {f"@/components/{c.name}" for c in plan.components}

    source = {p for p in store.project_files() if p.endswith((".ts", ".tsx", ".js", ".jsx"))} - {"app/layout.tsx"}
    for extra in source - set(expected):
        errors[extra].append("this file is not in the plan")
    for path in expected:
        if path not in source:
            errors[path].append("this file is missing")
            continue
        code = store.read_file(path)
        for module in IMPORT.findall(code):
            if module not in allowed:
                errors[path].append(f'import "{module}" is not allowed')
        for pattern, message in FORBIDDEN.items():
            if re.search(pattern, code):
                errors[path].append(message)
        if not re.search(r"\bexport\s+default\b", code):
            errors[path].append("no default export")
    return dict(errors)


def text_coverage(store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec) -> float:
    """Share of the design's texts that appear in the code. A quick measure of faithfulness."""
    squash = lambda s: re.sub(r"[\s\\{}\"'’“”`]+", "", html.unescape(s)).lower()  # noqa: E731
    code = squash("".join(store.read_file(p) for p in generated_files(plan)))
    wanted = {squash(t) for page in spec.pages for t in texts(page.tree)} - {""}
    return round(sum(t in code for t in wanted) / len(wanted), 2) if wanted else 1.0


class Toolchain:
    """Runs `tsc` and `next build` on a copy of the project.

    `next build` executes generated code. It therefore gets an environment
    without any of our keys, and a time limit.
    """

    def __init__(self, folder: Path, timeout: int):
        self.folder, self.timeout = folder.resolve(), timeout

    async def check(self, project: Path) -> tuple[bool, bool, Errors]:
        """Returns types_passed, build_passed, errors."""
        if not (self.folder / "node_modules").exists():
            raise RuntimeError(f"Build tools are not installed. Run `npm ci --ignore-scripts` in {self.folder}.")
        work = self.folder / "work"
        work.mkdir(exist_ok=True)
        copy = Path(tempfile.mkdtemp(dir=work))
        try:
            await asyncio.to_thread(self._prepare, project, copy)
            code, output = await self._run(copy, "tsc", "--noEmit", "--pretty", "false")
            if code:
                return False, False, parse_tsc(output)
            code, output = await self._run(copy, "next", "build")
            if code:
                return True, False, parse_build(output)
            return True, True, {}
        finally:
            await asyncio.to_thread(shutil.rmtree, copy, True)

    def _prepare(self, project: Path, copy: Path) -> None:
        shutil.copytree(project, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*IGNORED))
        # Hard links: a private node_modules in about a second, using no space.
        shutil.copytree(self.folder / "node_modules", copy / "node_modules", copy_function=os.link, symlinks=True)

    async def _run(self, cwd: Path, tool: str, *args: str) -> tuple[int, str]:
        env = {
            "PATH": os.environ.get("PATH", ""), "HOME": str(cwd), "NODE_ENV": "production", "CI": "1",
            "NEXT_TELEMETRY_DISABLED": "1", "NO_COLOR": "1",
        }
        process = await asyncio.create_subprocess_exec(
            str(cwd / "node_modules" / ".bin" / tool), *args, cwd=cwd, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(), self.timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            os.killpg(process.pid, signal.SIGKILL)  # the build starts workers of its own
            await process.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise
            return 1, f"{tool} took longer than {self.timeout} seconds"
        return process.returncode or 0, output.decode("utf-8", "replace")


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
