"""Settings, read from the environment (and .env when present)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    # An empty value (e.g. a blank line in .env) counts as unset.
    return os.getenv(name) or default


@dataclass(frozen=True)
class Settings:
    kafka_broker: str = field(default_factory=lambda: _env("KAFKA_BROKER", "localhost:9092"))
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", str(ROOT / "data"))))
    toolchain_dir: Path = field(default_factory=lambda: Path(_env("TOOLCHAIN_DIR", str(ROOT / "toolchain"))))

    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"), repr=False)  # empty: a SQLite file

    figma_token: str = field(default_factory=lambda: _env("FIGMA_TOKEN"), repr=False)
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"), repr=False)
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.6-flash"))
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"), repr=False)
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "llama-3.3-70b-versatile"))
    vercel_token: str = field(default_factory=lambda: _env("VERCEL_TOKEN"), repr=False)
    github_token: str = field(default_factory=lambda: _env("GITHUB_TOKEN"), repr=False)
    github_owner: str = field(default_factory=lambda: _env("GITHUB_OWNER"))

    max_pages: int = field(default_factory=lambda: int(_env("MAX_PAGES", "8")))
    max_fix_attempts: int = field(default_factory=lambda: int(_env("MAX_FIX_ATTEMPTS", "7")))
    llm_concurrency: int = field(default_factory=lambda: int(_env("LLM_CONCURRENCY", "2")))
    build_timeout: int = field(default_factory=lambda: int(_env("BUILD_TIMEOUT", "300")))
    cors_origins: tuple = field(
        default_factory=lambda: tuple(o.strip() for o in _env("CORS_ORIGINS", "http://localhost:5173").split(","))
    )
