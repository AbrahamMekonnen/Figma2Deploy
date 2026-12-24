"""The loop every agent runs: consume, work, publish, commit."""
import asyncio
import logging
from abc import ABC, abstractmethod
from typing import ClassVar

from shared import telemetry
from shared.bus import Bus, KafkaBus
from shared.config import Settings
from shared.schemas import DeadLetter, Event, Topic
from shared.storage import PipelineStore


class Agent(ABC):
    name: ClassVar[str]
    consumes: ClassVar[Topic]
    produces: ClassVar[Topic]
    event_type: ClassVar[type[Event]]

    def __init__(self, settings: Settings):
        self.settings = settings
        self.log = logging.getLogger(self.name)

    @abstractmethod
    async def handle(self, event: Event, store: PipelineStore) -> Event | None:
        """Do the work. Return the next event, or None when there is none."""

    async def run(self, bus: Bus, ready: asyncio.Event | None = None) -> None:
        subscription = await bus.subscribe([self.consumes], group=self.name)
        self.log.info("listening on %s", self.consumes.value)
        if ready:
            ready.set()
        try:
            async for message in subscription:
                await self._process(bus, message.value, message.headers)
                # Commit last: a crash mid-work means the message is redelivered.
                await message.commit()
        finally:
            await subscription.close()

    async def _process(self, bus: Bus, value: dict, headers: dict[str, str]) -> None:
        try:
            event = self.event_type.model_validate(value)
        except ValueError as exc:
            self.log.error("dropping malformed message: %s", exc)
            return
        # Everything below, publishing included, belongs to the trace of this design.
        with telemetry.span("agent.handle", self.name, headers, pipeline_id=event.pipeline_id) as span:
            try:
                self.log.info("[%s] started", event.pipeline_id)
                with telemetry.timed("agent.processing_time", agent=self.name):
                    result = await self.handle(event, PipelineStore(self.settings.data_dir, event.pipeline_id))
                if result:
                    await bus.publish(self.produces, result)
                self.log.info("[%s] finished", event.pipeline_id)
            except Exception as exc:  # one bad design must not stop the agent
                self.log.exception("[%s] failed", event.pipeline_id)
                telemetry.count("agent.errors", agent=self.name)
                if span:
                    span.set_exc_info(type(exc), exc, exc.__traceback__)
                await bus.publish(
                    Topic.DEAD_LETTER,
                    DeadLetter(pipeline_id=event.pipeline_id, agent=self.name, error=str(exc)[:500] or type(exc).__name__),
                )


def main(agent_type: type[Agent]) -> None:
    """Entry point for running one agent as its own process, on Kafka."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    telemetry.init(agent_type.name)

    async def _run() -> None:
        settings = Settings()
        bus = KafkaBus(settings.kafka_broker)
        await bus.start()
        try:
            await agent_type(settings).run(bus)
        finally:
            await bus.stop()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass
