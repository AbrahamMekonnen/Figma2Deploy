"""Compares the generated site with the Figma frames, as pictures.

This gives a rough score to look into, not a verdict: fonts and responsive
layout make small differences normal. It is reported and never blocks a site.
"""
import asyncio
import logging
import os
import socket
from pathlib import Path

from agents.validator.checks import start, stop
from shared.schemas import ArchitecturePlan, DesignSpec
from shared.storage import PipelineStore

log = logging.getLogger("visual")

GRID = 48  # blocks across the page
TOLERANCE = 32  # how far apart two block colors may be, per channel of 255


def image_name(node_id: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in node_id) + ".png"


def similarity(design: Path, site: Path) -> float:
    """Share of the page's blocks that have about the same color in both pictures."""
    from PIL import Image

    pictures = []
    for path in (design, site):
        with Image.open(path) as image:
            rgba = image.convert("RGBA")
            flat = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
            rows = max(1, round(GRID * flat.height / flat.width))
            pictures.append(flat.resize((GRID, rows), Image.Resampling.BOX))
    first, second = pictures
    rows = max(first.height, second.height)  # extra length counts as different
    same = sum(
        all(abs(a - b) <= TOLERANCE for a, b in zip(first.getpixel((x, y)), second.getpixel((x, y))))
        for y in range(min(first.height, second.height)) for x in range(GRID)
    )
    return round(same / (GRID * rows), 2)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _wait(port: int, seconds: float = 30) -> None:
    async with asyncio.timeout(seconds):
        while True:
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                return
            except OSError:
                await asyncio.sleep(0.2)


async def capture(built: Path, pages: list[tuple[str, int, Path]]) -> None:
    """Screenshot each (route, width, file) of a built site."""
    from playwright.async_api import async_playwright

    port = _free_port()
    server = await start(built, "next", "start", "-p", str(port), "-H", "127.0.0.1")
    try:
        await _wait(port)
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None)
            for route, width, file in pages:
                page = await browser.new_page(viewport={"width": width, "height": 900})

                async def local_only(r):  # generated pages have no reason to call anyone else
                    host = r.request.url.split("/")[2]
                    ok = host == f"127.0.0.1:{port}" or host in ("fonts.googleapis.com", "fonts.gstatic.com")
                    await (r.continue_() if ok else r.abort())

                await page.route("**/*", local_only)
                await page.goto(f"http://127.0.0.1:{port}{route}", wait_until="load", timeout=30_000)
                file.parent.mkdir(parents=True, exist_ok=True)
                await page.screenshot(path=file, full_page=True)
                await page.close()
            await browser.close()
    finally:
        await stop(server)


async def compare(built: Path, store: PipelineStore, plan: ArchitecturePlan, spec: DesignSpec) -> float | None:
    """Average likeness of the pages that have a Figma picture. None if it could not be measured."""
    pages = {p.id: p for p in spec.pages}
    shots = [
        (r.path, min(max(round(pages[r.page_id].tree.get("w", 1440)), 320), 2560), store.screenshots / image_name(r.page_id))
        for r in plan.routes
    ]
    try:
        await capture(built, shots)
        scores = [
            similarity(store.frames / file.name, file) for _, _, file in shots if (store.frames / file.name).exists()
        ]
    except Exception as exc:  # no browser installed, for example
        log.warning("no visual check: %s", str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
        return None
    return round(sum(scores) / len(scores), 2) if scores else None
