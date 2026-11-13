"""Configuration and OpenAI client setup for accelerator-design."""

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

# Project root (directory containing pyproject.toml)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# Load .env file from project root
load_dotenv(dotenv_path=PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o")

    max_candidate_evals: int = int(os.getenv("MAX_CANDIDATE_EVALS", "10"))
    max_total_tokens: int = int(os.getenv("MAX_TOTAL_TOKENS", "100000"))
    resource_cap_cells: int = int(os.getenv("RESOURCE_CAP_CELLS", "5000"))

    iverilog_path: str = os.getenv("IVERILOG_PATH", "iverilog")
    yosys_path: str = os.getenv("YOSYS_PATH", "yosys")


settings = Settings()


def get_openai_client() -> OpenAI:
    """Return an OpenAI client configured with the environment API key."""
    if not settings.openai_api_key:
        raise ValueError(
            "OPENAI_API_KEY is not set. Please add it to your .env file."
        )
    return OpenAI(api_key=settings.openai_api_key)
