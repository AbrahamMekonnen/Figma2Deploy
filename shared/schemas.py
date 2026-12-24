"""Contracts between agents.

Kafka messages are small events. The documents themselves (design spec, plan,
generated files) live on the shared volume, keyed by pipeline id.
"""
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PIPELINE_ID = re.compile(r"^[a-f0-9]{12}$")


class Topic(str, Enum):
    FIGMA_INGEST = "figma_ingest"
    DESIGN_SPEC = "design_spec"
    ARCHITECTURE_PLAN = "architecture_plan"
    CODE_GENERATED = "code_generated"
    VALIDATION_RESULT = "validation_result"
    DEPLOY_EVENTS = "deploy_events"
    DEAD_LETTER = "dead_letter"


# --- Kafka events -----------------------------------------------------------


class Event(BaseModel):
    pipeline_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("pipeline_id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        # The id becomes a folder name, so it must never contain a path.
        if not PIPELINE_ID.match(value):
            raise ValueError("invalid pipeline id")
        return value


class FigmaIngest(Event):
    project_name: str = "Untitled"
    figma_url: str | None = None  # None: the design JSON is already on the volume
    description: str | None = None


class DesignSpecReady(Event):
    pages: int
    components: int
    assets: int


class ArchitecturePlanReady(Event):
    routes: list[str]
    components: list[str]


class CodeGenerated(Event):
    files: list[str]


class ValidationResult(Event):
    success: bool
    checks: dict[str, bool] = {}  # check -> passed, in the order they ran
    fix_attempts: int = 0
    text_coverage: float = 0.0  # share of the design's texts found in the code
    test_coverage: float | None = None  # share of generated lines that the tests run
    visual_match: float | None = None  # rough likeness to the Figma frames
    errors: list[str] = []


class DeployEvent(Event):
    success: bool
    url: str | None = None
    github_url: str | None = None
    skipped: bool = False  # no Vercel token configured
    error: str | None = None


class DeadLetter(Event):
    agent: str
    error: str


# --- Documents on the shared volume -----------------------------------------


class Section(BaseModel):
    name: str
    description: str = ""


class PageSpec(BaseModel):
    id: str
    name: str
    route: str
    purpose: str = ""
    sections: list[Section] = []
    tree: dict


class Asset(BaseModel):
    node_id: str
    name: str
    width: int
    height: int
    file: str | None = None  # file name in public/assets, when exported


class DesignSpec(BaseModel):
    name: str
    description: str = ""
    pages: list[PageSpec]
    components: list[dict] = []  # reusable Figma components: name and usage count
    styles: dict = {}  # colors, fonts, spacing, radii, most used first
    assets: list[Asset] = []


class Prop(BaseModel):
    name: str
    type: str = "string"
    optional: bool = False


class FormField(BaseModel):
    name: str
    type: str = "text"
    required: bool = False


class ComponentPlan(BaseModel):
    name: str
    description: str = ""
    node_ids: list[str]
    props: list[Prop] = []
    interactive: bool = False
    form: list[FormField] = []  # fields, when the component is a form
    data_path: str | None = None  # API path, when its content would come from a database

    @property
    def form_name(self) -> str:
        return re.sub(r"(?<!^)(?=[A-Z])", "-", self.name).lower()


class RoutePlan(BaseModel):
    path: str
    label: str = ""  # its name in the site's navigation
    page_id: str
    components: list[str] = []


class ArchitecturePlan(BaseModel):
    title: str
    description: str = ""
    routes: list[RoutePlan]
    components: list[ComponentPlan] = []
    dropped: list[str] = []  # what the LLM invented and the planner removed


Stage = Literal[
    "interpreting", "planning", "generating", "validating", "deploying", "completed", "failed"
]
