"""The API and all five agents in one process, without Kafka.

    python -m api.local

For trying things out. The agents are the same; only the bus is different.
"""
import asyncio
import logging

import uvicorn

from agents.architecture_planner.main import ArchitecturePlanner
from agents.code_generator.main import CodeGenerator
from agents.deployer.main import Deployer
from agents.design_interpreter.main import DesignInterpreter
from agents.validator.main import Validator
from api.main import create_app
from shared.bus import MemoryBus
from shared.config import Settings

AGENTS = (DesignInterpreter, ArchitecturePlanner, CodeGenerator, Validator, Deployer)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings, bus = Settings(), MemoryBus()
    ready = [asyncio.Event() for _ in AGENTS]
    tasks = [asyncio.create_task(agent(settings).run(bus, r)) for agent, r in zip(AGENTS, ready)]
    await asyncio.gather(*(r.wait() for r in ready))
    try:
        await uvicorn.Server(uvicorn.Config(create_app(settings, bus), host="127.0.0.1", port=8001)).serve()
    finally:
        for task in tasks:
            task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
