import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import pytest

from shared.config import ROOT, Settings
from shared.storage import PipelineStore

ID = "abc123def456"


@pytest.fixture
def settings(tmp_path):
    # Explicit, so a developer's own .env never reaches the tests.
    return Settings(
        data_dir=tmp_path / "data", toolchain_dir=ROOT / "toolchain", database_url="", figma_token="", gemini_api_key="", groq_api_key="",
        vercel_token="", github_token="", github_owner="", max_pages=8, max_fix_attempts=7, build_timeout=240,
    )


@pytest.fixture
def store(settings):
    return PipelineStore(settings.data_dir, ID)


@pytest.fixture(scope="session")
def postgres(tmp_path_factory):
    """A temporary PostgreSQL server, when one is installed."""
    folders = sorted(Path("/usr/lib/postgresql").glob("*/bin"))
    initdb = shutil.which("initdb") or (folders and folders[-1] / "initdb")
    if not initdb:
        pytest.skip("PostgreSQL is not installed")
    bin, home = Path(initdb).parent, Path(tempfile.mkdtemp())
    user = {}
    if os.getuid() == 0:  # PostgreSQL refuses to run as root
        shutil.chown(home, "nobody")
        user = {"user": "nobody"}
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run = lambda *args: subprocess.run([str(a) for a in args], check=True, capture_output=True, cwd=home, **user)  # noqa: E731
    run(bin / "initdb", "-D", home / "db", "-U", "test", "--auth=trust")
    run(bin / "pg_ctl", "-D", home / "db", "-w", "-l", home / "log", "-o", f"-p {port} -k {home} -h 127.0.0.1", "start")
    yield f"postgresql://test@127.0.0.1:{port}/postgres"
    run(bin / "pg_ctl", "-D", home / "db", "-m", "immediate", "stop")
    shutil.rmtree(home, ignore_errors=True)
