"""The shared volume: one folder per pipeline.

    data/<pipeline_id>/
        figma.json  design_spec.json  architecture_plan.json  deploy.json
        assets/     images exported from Figma
        frames/     each page as Figma draws it
        screenshots/  each page as the generated site draws it
        project/    the generated Next.js app
"""
import json
import os
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from shared.schemas import PIPELINE_ID

T = TypeVar("T", bound=BaseModel)

IGNORED = {"node_modules", ".next", ".git", "coverage"}


class PipelineStore:
    def __init__(self, data_dir: Path, pipeline_id: str):
        if not PIPELINE_ID.match(pipeline_id):
            raise ValueError("invalid pipeline id")
        self.root = Path(data_dir) / pipeline_id
        self.project = self.root / "project"
        self.assets = self.root / "assets"
        self.frames = self.root / "frames"  # the design, as Figma draws it
        self.screenshots = self.root / "screenshots"  # the generated site

    # Documents

    def write_json(self, name: str, value: BaseModel | dict) -> None:
        text = value.model_dump_json(indent=2) if isinstance(value, BaseModel) else json.dumps(value, indent=2)
        self._write(self.root / name, text)

    def read_json(self, name: str) -> dict:
        return json.loads((self.root / name).read_text("utf-8"))

    def read_model(self, name: str, model: type[T]) -> T:
        return model.model_validate_json((self.root / name).read_text("utf-8"))

    def exists(self, name: str) -> bool:
        return (self.root / name).exists()

    # Generated project

    def project_path(self, relative: str) -> Path:
        """Resolve a project file and refuse anything outside the project."""
        path = (self.project / relative).resolve()
        if not path.is_relative_to(self.project.resolve()):
            raise ValueError(f"path escapes the project: {relative}")
        return path

    def write_file(self, relative: str, content: str) -> None:
        self._write(self.project_path(relative), content)

    def read_file(self, relative: str) -> str:
        return self.project_path(relative).read_text("utf-8")

    def project_files(self) -> list[str]:
        if not self.project.exists():
            return []
        return sorted(
            p.relative_to(self.project).as_posix()
            for p in self.project.rglob("*")
            if p.is_file() and not IGNORED & set(p.relative_to(self.project).parts)
        )

    @staticmethod
    def _write(path: Path, text: str) -> None:
        # Write then rename, so another agent never reads half a file.
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, "utf-8")
        os.replace(tmp, path)
