"""Create the dashboard and the alerts in Datadog, or update them.

    DD_API_KEY=... DD_APP_KEY=... python observability/apply.py

Set DD_SITE if your account is not on datadoghq.com, for example to datadoghq.eu.
"""
import json
import os
from pathlib import Path

import httpx

HERE = Path(__file__).parent


def apply(client: httpx.Client) -> None:
    def call(method: str, path: str, **kwargs):
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    def save(kind: str, existing: dict[str, object], wanted: dict, name: str) -> None:
        if name in existing:
            call("PUT", f"/api/v1/{kind}/{existing[name]}", json=wanted)
        else:
            call("POST", f"/api/v1/{kind}", json=wanted)
        print(f"{'updated' if name in existing else 'created'}: {name}")

    dashboard = json.loads((HERE / "dashboards/pipeline-overview.json").read_text("utf-8"))
    dashboards = {d["title"]: d["id"] for d in call("GET", "/api/v1/dashboard")["dashboards"]}
    save("dashboard", dashboards, dashboard, dashboard["title"])

    monitors = {m["name"]: m["id"] for m in call("GET", "/api/v1/monitor", params={"monitor_tags": "project:figma2deploy"})}
    for monitor in json.loads((HERE / "monitors/agent-alerts.json").read_text("utf-8")):
        save("monitor", monitors, monitor, monitor["name"])


if __name__ == "__main__":
    keys = {"DD-API-KEY": os.environ["DD_API_KEY"], "DD-APPLICATION-KEY": os.environ["DD_APP_KEY"]}
    with httpx.Client(base_url=f"https://api.{os.getenv('DD_SITE', 'datadoghq.com')}", headers=keys, timeout=30) as datadog:
        apply(datadog)
