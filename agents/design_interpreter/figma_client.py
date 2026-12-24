"""Figma REST API: read a file and export its images."""
import logging
import re
from pathlib import Path

import httpx

API = "https://api.figma.com/v1"
FIGMA_URL = re.compile(r"^https://(?:www\.)?figma\.com/(?:file|design|proto)/([A-Za-z0-9]+)")

log = logging.getLogger("figma")


class FigmaError(RuntimeError):
    pass


def file_key(url: str) -> str:
    match = FIGMA_URL.match(url.strip())
    if not match:
        raise FigmaError("Not a Figma file link.")
    return match.group(1)


class FigmaClient:
    def __init__(self, token: str, http: httpx.AsyncClient | None = None):
        if not token:
            raise FigmaError("FIGMA_TOKEN is not set. Add it to .env, or paste the design JSON instead.")
        self.http = http or httpx.AsyncClient(timeout=60)
        self.headers = {"X-Figma-Token": token}

    async def get_file(self, key: str) -> dict:
        res = await self.http.get(f"{API}/files/{key}", headers=self.headers)
        if res.status_code in (403, 404):
            raise FigmaError("Figma refused the file. Check that the link is right and the token can open it.")
        res.raise_for_status()
        return res.json()

    async def export_images(self, key: str, node_ids: list[str], folder: Path, scale: int = 2) -> dict[str, str]:
        """Save nodes as PNG. Returns node id -> file name, for those that worked."""
        if not node_ids:
            return {}
        res = await self.http.get(
            f"{API}/images/{key}", headers=self.headers, params={"ids": ",".join(node_ids), "format": "png", "scale": scale}
        )
        res.raise_for_status()
        folder.mkdir(parents=True, exist_ok=True)
        saved = {}
        for node_id, url in (res.json().get("images") or {}).items():
            if not url:
                continue
            try:
                image = await self.http.get(url)  # a signed link: no token here
                image.raise_for_status()
            except httpx.HTTPError as exc:
                log.warning("could not export %s: %s", node_id, exc)
                continue
            name = re.sub(r"[^A-Za-z0-9]", "-", node_id) + ".png"
            (folder / name).write_bytes(image.content)
            saved[node_id] = name
        return saved
