"""Accelerator Design: Multi-Agent Hardware Exploration Framework."""

from accelerator_design.core import (
    BudgetExceededError,
    BudgetTracker,
    LLMResponse,
    LLMService,
    Settings,
    TokenUsage,
    get_openai_client,
    settings,
)


def main() -> None:
    from accelerator_design.cli import main as cli_main
    raise SystemExit(cli_main())


__all__ = [
    "main",
    "settings",
    "Settings",
    "get_openai_client",
    "LLMService",
    "LLMResponse",
    "BudgetTracker",
    "BudgetExceededError",
    "TokenUsage",
]
