import pytest

from shared.config import ROOT, Settings
from shared.storage import PipelineStore

ID = "abc123def456"


@pytest.fixture
def settings(tmp_path):
    # Explicit, so a developer's own .env never reaches the tests.
    return Settings(
        data_dir=tmp_path / "data", toolchain_dir=ROOT / "toolchain", figma_token="", gemini_api_key="", groq_api_key="",
        vercel_token="", github_token="", github_owner="", max_pages=8, max_fix_attempts=7, build_timeout=240,
    )


@pytest.fixture
def store(settings):
    return PipelineStore(settings.data_dir, ID)
