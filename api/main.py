"""HTTP API: start a pipeline, follow it, read or download the result."""
import asyncio
import io
import logging
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from agents.design_interpreter.figma_client import FigmaError, file_key
from agents.design_interpreter.figma_parser import DesignError, find_pages
from api.status import FINISHED, StatusStore
from shared import telemetry
from shared.bus import Bus, KafkaBus
from shared.config import Settings
from shared.schemas import FigmaIngest, Topic
from shared.storage import PipelineStore

RETRY_SECONDS = 2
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
    telemetry.init("api")

    async def report(app: FastAPI, pipeline_id: str) -> None:
        """Metrics for a finished pipeline."""
        state = await asyncio.to_thread(app.state.status.get, pipeline_id)
        if state["stage"] in FINISHED:
            took = datetime.fromisoformat(state["updated_at"]) - datetime.fromisoformat(state["created_at"])
            telemetry.record("pipeline.duration", took.total_seconds(), result=state["stage"])
            telemetry.count("pipeline.finished", result=state["stage"])

    async def follow(app: FastAPI, subscription) -> None:
        async for message in subscription:
            while True:
                try:
                    if await asyncio.to_thread(app.state.status.apply, message.topic, message.value):
                        changed, app.state.changed = app.state.changed, asyncio.Event()
                        changed.set()  # wakes every open WebSocket
                        await report(app, message.value["pipeline_id"])
                    break
                except (KeyError, TypeError, ValueError):
                    log.exception("skipping a malformed event from %s", message.topic.value)
                    break
                except Exception:  # the database is away: wait, or this progress would be lost
                    log.exception("could not save an event from %s, trying again", message.topic.value)
                    await asyncio.sleep(RETRY_SECONDS)
            await message.commit()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.status = await asyncio.to_thread(StatusStore, settings.data_dir / "pipelines.db", settings.database_url)
        app.state.changed = asyncio.Event()
        app.state.bus = bus or KafkaBus(settings.kafka_broker)
        await app.state.bus.start()
        subscription = await app.state.bus.subscribe(list(Topic), group="api")
        app.state.follower = asyncio.create_task(follow(app, subscription))
        yield
        app.state.follower.cancel()
        await asyncio.gather(app.state.follower, return_exceptions=True)
        await subscription.close()
        await app.state.bus.stop()
        app.state.status.close()

    app = FastAPI(title="Figma2Deploy", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return Response("The design is too large.", status_code=413)
        return await call_next(request)

    async def pipeline(pipeline_id: str) -> dict:
        found = await asyncio.to_thread(app.state.status.get, pipeline_id)
        if not found:
            raise HTTPException(404, "No such pipeline.")
        return found

    @app.get("/health")
    async def health(response: Response) -> dict:
        if app.state.follower.done():  # no longer hears from the agents, so it needs a restart
            response.status_code = 503
            return {"status": "error"}
        return {"status": "ok"}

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
        await asyncio.to_thread(app.state.status.create, pipeline_id, request.project_name)
        with telemetry.span("pipeline.start", "POST /pipelines", pipeline_id=pipeline_id):
            await app.state.bus.publish(
                Topic.FIGMA_INGEST,
                FigmaIngest(
                    pipeline_id=pipeline_id, project_name=request.project_name,
                    figma_url=request.figma_url, description=request.description,
                ),
            )
        return await pipeline(pipeline_id)

    @app.get("/pipelines/{pipeline_id}")
    async def status(pipeline_id: str) -> dict:
        return await pipeline(pipeline_id)

    @app.websocket("/pipelines/{pipeline_id}/live")
    async def live(socket: WebSocket, pipeline_id: str) -> None:
        """Sends the pipeline each time it changes, until it is finished."""
        # Browsers do not apply CORS to WebSockets, so the origin is checked here.
        origin = socket.headers.get("origin")
        same_site = origin and urlsplit(origin).netloc == socket.headers.get("host")
        if origin and not same_site and origin not in settings.cors_origins:
            await socket.close(1008)
            return
        await socket.accept()
        sent = None
        try:
            while True:
                changed = app.state.changed  # taken before reading, so no change is missed
                current = await asyncio.to_thread(app.state.status.get, pipeline_id)
                if not current:
                    await socket.close(1008, "No such pipeline.")
                    return
                if current != sent:
                    await socket.send_json(current)
                    sent = current
                if current["stage"] in FINISHED:
                    await socket.close()
                    return
                # Another copy of the API may receive the event, so look again now and then.
                try:
                    await asyncio.wait_for(changed.wait(), 2)
                except asyncio.TimeoutError:
                    pass
        except WebSocketDisconnect:
            pass

    @app.get("/pipelines/{pipeline_id}/files")
    async def files(pipeline_id: str) -> dict[str, str]:
        """The files the agents wrote, without the shared scaffold."""
        await pipeline(pipeline_id)
        store = PipelineStore(settings.data_dir, pipeline_id)
        return {p: store.read_file(p) for p in store.project_files() if p.endswith(".tsx")}

    @app.get("/pipelines/{pipeline_id}/download")
    async def download(pipeline_id: str) -> Response:
        await pipeline(pipeline_id)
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
