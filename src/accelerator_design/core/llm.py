"""OpenAI LLM interaction layer with token tracking and budget enforcement."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from accelerator_design.core.config import get_openai_client, settings

logger = logging.getLogger(__name__)

# Standard per-1M token pricing (USD)
MODEL_PRICING: dict[str, tuple[float, float]] = {
    # (prompt_price_per_1m, completion_price_per_1m)
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
}


class BudgetExceededError(Exception):
    """Raised when cumulative token consumption exceeds the configured budget."""


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            estimated_cost_usd=self.estimated_cost_usd + other.estimated_cost_usd,
        )


def calculate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Calculate approximate USD cost for a given model and token counts."""
    pricing = MODEL_PRICING.get(model, (2.50, 10.00))  # Default to gpt-4o rates
    prompt_cost = (prompt_tokens / 1_000_000) * pricing[0]
    completion_cost = (completion_tokens / 1_000_000) * pricing[1]
    return prompt_cost + completion_cost


@dataclass
class TokenRecord:
    timestamp: datetime
    role: str
    model: str
    usage: TokenUsage


@dataclass
class BudgetTracker:
    max_total_tokens: int = field(default_factory=lambda: settings.max_total_tokens)
    records: list[TokenRecord] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return sum(r.usage.total_tokens for r in self.records)

    @property
    def prompt_tokens(self) -> int:
        return sum(r.usage.prompt_tokens for r in self.records)

    @property
    def completion_tokens(self) -> int:
        return sum(r.usage.completion_tokens for r in self.records)

    @property
    def total_cost_usd(self) -> float:
        return sum(r.usage.estimated_cost_usd for r in self.records)

    @property
    def remaining_tokens(self) -> int:
        return max(0, self.max_total_tokens - self.total_tokens)

    def check_budget(self) -> None:
        """Check whether total budget has been exceeded."""
        if self.total_tokens >= self.max_total_tokens:
            raise BudgetExceededError(
                f"Token budget exceeded: used {self.total_tokens} of {self.max_total_tokens} tokens."
            )

    def record(self, role: str, model: str, prompt_tokens: int, completion_tokens: int) -> TokenUsage:
        """Record usage from an LLM call and check budget limits."""
        cost = calculate_cost(model, prompt_tokens, completion_tokens)
        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            estimated_cost_usd=cost,
        )
        self.records.append(
            TokenRecord(
                timestamp=datetime.now(timezone.utc),
                role=role,
                model=model,
                usage=usage,
            )
        )
        self.check_budget()
        return usage

    def usage_by_role(self) -> dict[str, TokenUsage]:
        """Aggregate token usage per agent role."""
        breakdown: dict[str, TokenUsage] = {}
        for record in self.records:
            current = breakdown.get(record.role, TokenUsage())
            breakdown[record.role] = current + record.usage
        return breakdown

    def summary(self) -> str:
        """Return a formatted markdown summary of budget and consumption."""
        lines = [
            "### Token & Cost Summary",
            f"- **Total Tokens Used:** {self.total_tokens:,} / {self.max_total_tokens:,} ({self.remaining_tokens:,} remaining)",
            f"- **Estimated Cost:** ${self.total_cost_usd:.4f}",
            "",
            "| Agent Role | Prompt Tokens | Completion Tokens | Total Tokens | Cost (USD) |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        by_role = self.usage_by_role()
        if not by_role:
            lines.append("| *(None)* | 0 | 0 | 0 | $0.0000 |")
        else:
            for role, usage in sorted(by_role.items()):
                lines.append(
                    f"| `{role}` | {usage.prompt_tokens:,} | {usage.completion_tokens:,} | "
                    f"{usage.total_tokens:,} | ${usage.estimated_cost_usd:.4f} |"
                )
        return "\n".join(lines)


# Global default tracker
default_tracker = BudgetTracker()


@dataclass
class LLMResponse:
    content: str
    usage: TokenUsage
    finish_reason: str


class LLMService:
    """Wrapper around OpenAI chat completions with budget accounting."""

    def __init__(self, tracker: BudgetTracker | None = None, model: str | None = None) -> None:
        self.tracker = tracker or default_tracker
        self.model = model or settings.openai_model

    def complete(
        self,
        role: str,
        messages: list[Mapping[str, str]],
        temperature: float = 0.2,
        max_completion_tokens: int | None = None,
    ) -> LLMResponse:
        """Execute a chat completion, check budget, and track token usage."""
        self.tracker.check_budget()
        client = get_openai_client()

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_completion_tokens is not None:
            kwargs["max_completion_tokens"] = max_completion_tokens

        logger.info("Calling OpenAI model %s for role '%s'", self.model, role)
        response = client.chat.completions.create(**kwargs)

        choice = response.choices[0]
        content = choice.message.content or ""
        finish_reason = choice.finish_reason or "stop"

        prompt_tokens = response.usage.prompt_tokens if response.usage else 0
        completion_tokens = response.usage.completion_tokens if response.usage else 0

        usage = self.tracker.record(
            role=role,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

        return LLMResponse(content=content, usage=usage, finish_reason=finish_reason)
