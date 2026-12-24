"""GitHub REST API: put a generated project in a new private repository."""
import base64
from typing import NamedTuple

import httpx

API = "https://api.github.com"


class Repository(NamedTuple):
    id: int
    branch: str
    url: str


class GitHubClient:
    def __init__(self, token: str, owner: str, http: httpx.AsyncClient | None = None):
        self.owner = owner
        self.http = http or httpx.AsyncClient(timeout=60)
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

    async def _call(self, method: str, path: str, body: dict) -> dict:
        res = await self.http.request(method, f"{API}{path}", headers=self.headers, json=body)
        res.raise_for_status()
        return res.json()

    async def push(self, name: str, files: dict[str, bytes]) -> Repository:
        """Create the repository with all files in one commit."""
        repo = await self._call("POST", "/user/repos", {"name": name, "private": True, "auto_init": True})
        base = f"/repos/{self.owner}/{name}"
        tree = []
        for path, content in files.items():
            blob = await self._call("POST", f"{base}/git/blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        root = await self._call("POST", f"{base}/git/trees", {"tree": tree})
        commit = await self._call("POST", f"{base}/git/commits", {"message": "Generate site from Figma design", "tree": root["sha"], "parents": []})
        await self._call("PATCH", f"{base}/git/refs/heads/{repo['default_branch']}", {"sha": commit["sha"], "force": True})
        return Repository(repo["id"], repo["default_branch"], repo["html_url"])
