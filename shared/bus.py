"""Message bus: Kafka in production, in-memory for local runs and tests."""
import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from shared import telemetry
from shared.schemas import Event, Topic


@dataclass
class Message:
    topic: Topic
    value: dict
    commit: Callable[[], Awaitable[None]]
    headers: dict[str, str] = field(default_factory=dict)


class Subscription(Protocol):
    def __aiter__(self) -> AsyncIterator[Message]: ...
    async def close(self) -> None: ...


class Bus(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def publish(self, topic: Topic, event: Event) -> None: ...
    async def subscribe(self, topics: list[Topic], group: str) -> Subscription: ...


# --- In memory --------------------------------------------------------------


class _MemorySubscription:
    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()

    async def __aiter__(self) -> AsyncIterator[Message]:
        async def commit() -> None: ...

        while True:
            topic, raw, headers = await self.queue.get()
            yield Message(topic, json.loads(raw), commit, headers)

    async def close(self) -> None: ...


class MemoryBus:
    """Same semantics the agents rely on: each group gets every message once."""

    def __init__(self) -> None:
        self._groups: dict[tuple[Topic, str], _MemorySubscription] = {}

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: Topic, event: Event) -> None:
        raw = event.model_dump_json()  # serialize, so tests catch what Kafka would
        for (subscribed, _), sub in self._groups.items():
            if subscribed == topic:
                await sub.queue.put((topic, raw, telemetry.headers()))

    async def subscribe(self, topics: list[Topic], group: str) -> _MemorySubscription:
        sub = _MemorySubscription()
        for topic in topics:
            self._groups[(topic, group)] = sub
        return sub


# --- Kafka ------------------------------------------------------------------

# A pipeline step can take many minutes (LLM calls, then a full build). Kafka
# must not decide that a busy agent is dead and hand its message to another.
MAX_POLL_INTERVAL_MS = 45 * 60 * 1000


class _KafkaSubscription:
    def __init__(self, consumer) -> None:
        self.consumer = consumer

    async def __aiter__(self) -> AsyncIterator[Message]:
        async for record in self.consumer:
            try:
                value = json.loads(record.value)
            except ValueError:
                value = {}  # rejected by the agent's schema, never blocks the topic
            headers = {k: v.decode("utf-8", "replace") for k, v in record.headers or [] if v is not None}
            yield Message(Topic(record.topic), value, self.consumer.commit, headers)

    async def close(self) -> None:
        await self.consumer.stop()


class KafkaBus:
    def __init__(self, broker: str) -> None:
        self.broker = broker
        self.producer = None

    async def start(self, attempts: int = 30) -> None:
        from aiokafka import AIOKafkaProducer
        from aiokafka.errors import KafkaConnectionError

        for attempt in range(attempts):  # the broker may still be starting
            self.producer = AIOKafkaProducer(bootstrap_servers=self.broker, acks="all")
            try:
                await self.producer.start()
                return
            except KafkaConnectionError:
                await self.producer.stop()
                if attempt == attempts - 1:
                    raise
                await asyncio.sleep(2)

    async def stop(self) -> None:
        if self.producer:
            await self.producer.stop()

    async def publish(self, topic: Topic, event: Event) -> None:
        # Keyed by pipeline, so one pipeline's events stay in order.
        await self.producer.send_and_wait(
            topic.value, event.model_dump_json().encode(), key=event.pipeline_id.encode(),
            headers=[(k, v.encode()) for k, v in telemetry.headers().items()],
        )

    async def subscribe(self, topics: list[Topic], group: str) -> _KafkaSubscription:
        from aiokafka import AIOKafkaConsumer

        consumer = AIOKafkaConsumer(
            *[t.value for t in topics],
            bootstrap_servers=self.broker,
            group_id=group,
            enable_auto_commit=False,  # commit only once the work is done
            auto_offset_reset="earliest",  # a restarted agent picks up what it missed
            max_poll_records=1,
            max_poll_interval_ms=MAX_POLL_INTERVAL_MS,
        )
        await consumer.start()
        return _KafkaSubscription(consumer)
