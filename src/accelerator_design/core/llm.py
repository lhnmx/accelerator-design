"""Per-run reservations and explicit, bounded OpenAI calls."""
from __future__ import annotations
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Mapping
from .config import get_openai_client, settings

# Legacy estimates only; live experiments must provide frozen prices.
MODEL_PRICING = {"gpt-4o": (2.50, 10.00), "gpt-4o-mini": (0.15, 0.60),
                 "gpt-4-turbo": (10.00, 30.00)}

class BudgetExceededError(RuntimeError):
    pass

def calculate_cost(model, prompt_tokens, completion_tokens, pricing=None):
    rates = pricing if pricing is not None else MODEL_PRICING.get(model)
    if rates is None:
        raise ValueError("Unknown model pricing; supply explicit input/output USD per million")
    if any(not math.isfinite(x) or x < 0 for x in rates):
        raise ValueError("Prices must be finite and nonnegative")
    return (prompt_tokens * rates[0] + completion_tokens * rates[1]) / 1_000_000

@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0

    def __add__(self, other):
        return TokenUsage(*(getattr(self, k) + getattr(other, k)
                            for k in self.__dataclass_fields__))

@dataclass
class TokenRecord:
    timestamp: str
    role: str
    model: str
    usage: TokenUsage
    usage_known: bool = True
    state: str = "reported"

@dataclass
class BudgetTracker:
    max_total_tokens: int = field(default_factory=lambda: settings.max_total_tokens)
    max_cost_usd: float = 1.0
    pricing: tuple[float, float] | None = None
    records: list[TokenRecord] = field(default_factory=list)
    blocked: bool = False

    def __post_init__(self):
        if self.max_total_tokens <= 0 or not math.isfinite(self.max_cost_usd) or self.max_cost_usd <= 0:
            raise ValueError("Token and dollar budgets must be positive and finite")

    @property
    def total_tokens(self):
        return sum(r.usage.total_tokens for r in self.records)

    @property
    def prompt_tokens(self):
        return sum(r.usage.prompt_tokens for r in self.records)

    @property
    def completion_tokens(self):
        return sum(r.usage.completion_tokens for r in self.records)

    @property
    def total_cost_usd(self):
        return sum(r.usage.estimated_cost_usd for r in self.records)

    @property
    def remaining_tokens(self):
        return max(0, self.max_total_tokens - self.total_tokens)

    def check_budget(self):
        if self.blocked or self.total_tokens >= self.max_total_tokens or self.total_cost_usd >= self.max_cost_usd:
            raise BudgetExceededError("Token budget exceeded or cost/usage accounting stopped this run")

    def reserve(self, role, model, prompt_bound, completion_bound):
        self.check_budget()
        if type(prompt_bound) is not int or type(completion_bound) is not int or min(prompt_bound, completion_bound) < 1:
            raise ValueError("Reservation bounds must be positive integers")
        cost = calculate_cost(model, prompt_bound, completion_bound, self.pricing)
        if (self.total_tokens + prompt_bound + completion_bound > self.max_total_tokens
                or self.total_cost_usd + cost > self.max_cost_usd):
            raise BudgetExceededError("Insufficient budget for the next request reservation")
        record = TokenRecord(datetime.now(timezone.utc).isoformat(), role, model,
                             TokenUsage(prompt_bound, completion_bound,
                                        prompt_bound + completion_bound, cost),
                             False, "reserved")
        self.records.append(record)
        return record

    def reconcile(self, record, prompt_tokens=None, completion_tokens=None):
        if record.state != "reserved" or not any(record is r for r in self.records):
            raise ValueError("Unknown or already reconciled reservation")
        if (type(prompt_tokens) is not int or type(completion_tokens) is not int
                or min(prompt_tokens, completion_tokens) < 0):
            record.state = "unknown_usage_reservation_retained"
            self.blocked = True
            return record.usage
        cost = calculate_cost(record.model, prompt_tokens, completion_tokens, self.pricing)
        if (prompt_tokens > record.usage.prompt_tokens
                or completion_tokens > record.usage.completion_tokens):
            self.blocked = True
        record.usage = TokenUsage(prompt_tokens, completion_tokens,
                                  prompt_tokens + completion_tokens, cost)
        record.usage_known = True
        record.state = "reported_bound_exceeded" if self.blocked else "reported"
        # Preserve the paid response, including when it consumes the exact limit.
        return record.usage

    def record(self, role, model, prompt_tokens, completion_tokens):
        """Import existing usage; never use this to authorize a model request."""
        usage = TokenUsage(prompt_tokens, completion_tokens, prompt_tokens + completion_tokens,
                           calculate_cost(model, prompt_tokens, completion_tokens, self.pricing))
        self.records.append(TokenRecord(datetime.now(timezone.utc).isoformat(), role, model, usage))
        if self.total_tokens > self.max_total_tokens or self.total_cost_usd > self.max_cost_usd:
            self.blocked = True
            raise BudgetExceededError("Token budget exceeded")
        return usage

    def usage_by_role(self):
        result = {}
        for record in self.records:
            result[record.role] = result.get(record.role, TokenUsage()) + record.usage
        return result

    def to_dict(self):
        return {"accounted_tokens": self.total_tokens, "estimated_cost_usd": self.total_cost_usd,
                "blocked": self.blocked, "records": [asdict(r) for r in self.records]}

    def summary(self):
        lines = [f"Tokens: {self.total_tokens:,} / {self.max_total_tokens:,}",
                 f"Estimated cost/reservations: ${self.total_cost_usd:.4f}"]
        lines += [f"{role}: {usage.total_tokens:,}" for role, usage in self.usage_by_role().items()]
        return "\n".join(lines)

# Compatibility export. New services get a fresh tracker.
default_tracker = BudgetTracker()

@dataclass
class LLMResponse:
    content: str
    usage: TokenUsage
    finish_reason: str

class LLMService:
    def __init__(self, tracker=None, model=None, client_factory=None, timeout=60):
        self.tracker = tracker if tracker is not None else BudgetTracker()
        self.model = model or settings.openai_model
        self.client_factory = client_factory
        self.timeout = timeout
        if not self.model:
            raise ValueError("Select a model explicitly")

    def complete(self, role, messages: list[Mapping[str, str]], temperature=0.2,
                 max_completion_tokens=2048):
        if not messages or any(set(m) != {"role", "content"} or
                               not all(isinstance(v, str) for v in m.values()) for m in messages):
            raise ValueError("Only text role/content messages are supported")
        if type(max_completion_tokens) is not int or max_completion_tokens < 1:
            raise ValueError("An explicit positive completion cap is required")
        # Conservative byte allowance plus framing; not a provider-certified
        # bound for all future models. Any reported overrun stops further calls.
        prompt_bound = 256 + sum(len(m["content"].encode("utf-8")) + 256 for m in messages)
        client = self.client_factory() if self.client_factory else get_openai_client(self.timeout)
        reservation = self.tracker.reserve(role, self.model, prompt_bound, max_completion_tokens)
        try:
            response = client.chat.completions.create(
                model=self.model, messages=messages, temperature=temperature,
                max_completion_tokens=max_completion_tokens, timeout=self.timeout)
        except Exception:
            self.tracker.reconcile(reservation)
            raise
        reported = getattr(response, "usage", None)
        usage = self.tracker.reconcile(
            reservation, getattr(reported, "prompt_tokens", None),
            getattr(reported, "completion_tokens", None))
        if not response.choices:
            raise ValueError("Model response contains no choices")
        choice = response.choices[0]
        return LLMResponse(choice.message.content or "", usage, choice.finish_reason or "unknown")
