"""Vercel REST API: create a deployment and wait until it is live."""
import asyncio
import base64
import time

import httpx

API = "https://api.vercel.com"


class VercelError(RuntimeError):
    pass


class VercelClient:
    def __init__(self, token: str, http: httpx.AsyncClient | None = None, poll_seconds: float = 4, timeout: float = 600):
        self.http = http or httpx.AsyncClient(timeout=120)
        self.headers = {"Authorization": f"Bearer {token}"}
        self.poll_seconds, self.timeout = poll_seconds, timeout

    async def deploy(self, name: str, files: dict[str, bytes]) -> str:
        """Upload the files. Returns the public URL."""
        return await self._create(name, {
            "files": [{"file": p, "data": base64.b64encode(c).decode(), "encoding": "base64"} for p, c in files.items()],
        })

    async def deploy_from_github(self, name: str, repository_id: int, branch: str) -> str:
        """Build from a repository. Needs Vercel's GitHub app to have access to it."""
        return await self._create(name, {"gitSource": {"type": "github", "repoId": repository_id, "ref": branch}})

    async def _create(self, name: str, source: dict) -> str:
        body = {"name": name, "target": "production", "projectSettings": {"framework": "nextjs"}, **source}
        res = await self.http.post(f"{API}/v13/deployments", headers=self.headers, json=body)
        deployment = self._read(res)

        deadline = time.monotonic() + self.timeout
        while deployment.get("readyState") not in ("READY", "ERROR", "CANCELED"):
            if time.monotonic() > deadline:
                raise VercelError("Vercel did not finish the deployment in time.")
            await asyncio.sleep(self.poll_seconds)
            res = await self.http.get(f"{API}/v13/deployments/{deployment['id']}", headers=self.headers)
            deployment = self._read(res)
        if deployment["readyState"] != "READY":
            raise VercelError(deployment.get("errorMessage") or "Vercel could not build the site.")
        # The production alias is shorter, and stays the same if the site is redeployed.
        return "https://" + ((deployment.get("alias") or [None])[0] or deployment["url"])

    @staticmethod
    def _read(res: httpx.Response) -> dict:
        if res.is_error:
            try:
                message = res.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = f"HTTP {res.status_code}"
            raise VercelError(f"Vercel: {message}")
        return res.json()
