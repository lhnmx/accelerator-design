"""Environment settings. Offline tools never import OpenAI or read .env."""
from __future__ import annotations
import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None = field(default_factory=lambda: os.getenv("OPENAI_API_KEY"))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", ""))
    max_candidate_evals: int = 10
    max_total_tokens: int = 100000
    resource_cap_cells: int = 5000
    iverilog_path: str = field(default_factory=lambda: os.getenv("IVERILOG_PATH", "iverilog"))
    yosys_path: str = field(default_factory=lambda: os.getenv("YOSYS_PATH", "yosys"))

settings = Settings()

def get_openai_client(timeout=60):
    """Disable implicit SDK retries; every request must have its own reservation."""
    from openai import OpenAI
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("Set OPENAI_API_KEY before an authorized live run")
    return OpenAI(api_key=key, timeout=timeout, max_retries=0)
