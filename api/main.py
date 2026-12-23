"""HTTP API: start a pipeline, follow it, read or download the result."""
import asyncio
import io
import logging
import uuid
import zipfile
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from agents.design_interpreter.figma_client import FigmaError, file_key
from agents.design_interpreter.figma_parser import DesignError, find_pages
from api.status import StatusStore
from shared.bus import Bus, KafkaBus
from shared.config import Settings
from shared.schemas import FigmaIngest, Topic
from shared.storage import PipelineStore

MAX_BODY = 25 * 1024 * 1024  # Figma JSON is large, but not this large

log = logging.getLogger("api")


class PipelineRequest(BaseModel):
    figma_url: str | None = None
    figma_json: dict | None = None
    project_name: str = Field("Untitled", max_length=80)
    description: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _one_source(self):
        if bool(self.figma_url) == bool(self.figma_json):
            raise ValueError("send either figma_url or figma_json")
        return self


def create_app(settings: Settings | None = None, bus: Bus | None = None) -> FastAPI:
    settings = settings or Settings()

    async def follow(app: FastAPI, subscription) -> None:
        async for message in subscription:
            try:
                app.state.status.apply(message.topic, message.value)
            except Exception:
                log.exception("could not apply an event from %s", message.topic)
            await message.commit()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.status = StatusStore(settings.data_dir / "pipelines.db")
        app.state.bus = bus or KafkaBus(settings.kafka_broker)
        await app.state.bus.start()
        subscription = await app.state.bus.subscribe(list(Topic), group="api")
        app.state.follower = asyncio.create_task(follow(app, subscription))
        yield
        app.state.follower.cancel()
        await asyncio.gather(app.state.follower, return_exceptions=True)
        await subscription.close()
        await app.state.bus.stop()

    app = FastAPI(title="Figma2Deploy", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return Response("The design is too large.", status_code=413)
        return await call_next(request)

    def pipeline(pipeline_id: str) -> dict:
        found = app.state.status.get(pipeline_id)
        if not found:
            raise HTTPException(404, "No such pipeline.")
        return found

    @app.get("/health")
    async def health() -> dict:
        return {"status": "error" if app.state.follower.done() else "ok"}

    @app.post("/pipelines", status_code=202)
    async def start(request: PipelineRequest) -> dict:
        # Obvious mistakes are answered now, rather than by a failed pipeline.
        try:
            file_key(request.figma_url) if request.figma_url else find_pages(request.figma_json)
        except (FigmaError, DesignError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if request.figma_url and not settings.figma_token:
            raise HTTPException(400, "The server has no Figma token. Paste the design JSON instead.")

        pipeline_id = uuid.uuid4().hex[:12]
        if request.figma_json:
            PipelineStore(settings.data_dir, pipeline_id).write_json("figma.json", request.figma_json)
        app.state.status.create(pipeline_id, request.project_name)
        await app.state.bus.publish(
            Topic.FIGMA_INGEST,
            FigmaIngest(
                pipeline_id=pipeline_id, project_name=request.project_name,
                figma_url=request.figma_url, description=request.description,
            ),
        )
        return app.state.status.get(pipeline_id)

    @app.get("/pipelines/{pipeline_id}")
    async def status(pipeline_id: str) -> dict:
        return pipeline(pipeline_id)

    @app.get("/pipelines/{pipeline_id}/files")
    async def files(pipeline_id: str) -> dict[str, str]:
        """The files the agents wrote, without the shared scaffold."""
        pipeline(pipeline_id)
        store = PipelineStore(settings.data_dir, pipeline_id)
        return {p: store.read_file(p) for p in store.project_files() if p.endswith(".tsx")}

    @app.get("/pipelines/{pipeline_id}/download")
    async def download(pipeline_id: str) -> Response:
        pipeline(pipeline_id)
        store = PipelineStore(settings.data_dir, pipeline_id)
        paths = store.project_files()
        if not paths:
            raise HTTPException(404, "No code yet.")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in paths:
                archive.write(store.project_path(path), path)
        headers = {"Content-Disposition": f'attachment; filename="figma2deploy-{pipeline_id}.zip"'}
        return Response(buffer.getvalue(), media_type="application/zip", headers=headers)

    return app
