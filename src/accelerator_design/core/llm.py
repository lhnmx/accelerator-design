"""Per-run reservations and explicit, bounded OpenAI calls."""
from __future__ import annotations
import math
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Mapping
from pathlib import Path
from .config import get_openai_client, settings
from .records import digest, write_json
from .token_estimates import estimate_prompt

# Legacy estimates only; live experiments must provide frozen prices.
MODEL_PRICING = {"gpt-4o": (2.50, 10.00), "gpt-4o-mini": (0.15, 0.60),
                 "gpt-4-turbo": (10.00, 30.00)}

class BudgetExceededError(RuntimeError):
    def __init__(self, message, *, code="budget_limit", details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}

def read_usage_journal(path, run_id):
    snapshot = json.loads(Path(path).read_text())
    if not isinstance(snapshot, dict):
        raise ValueError('Invalid usage journal')
    claimed = snapshot.pop('digest', None)
    if (snapshot.get('schema') != 1 or snapshot.get('run_id') != run_id
            or not isinstance(snapshot.get('usage'), dict) or digest(snapshot) != claimed):
        raise ValueError('Usage journal integrity or run identity mismatch')
    return snapshot['usage']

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
    estimation: dict | None = None
    resolved_model: str | None = None
    response_id: str | None = None

@dataclass
class BudgetTracker:
    max_total_tokens: int = field(default_factory=lambda: settings.max_total_tokens)
    max_cost_usd: float = 1.0
    pricing: tuple[float, float] | None = None
    records: list[TokenRecord] = field(default_factory=list)
    blocked: bool = False
    last_rejection: dict | None = None
    _journal_path: Path | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        if self.max_total_tokens <= 0 or not math.isfinite(self.max_cost_usd) or self.max_cost_usd <= 0:
            raise ValueError("Token and dollar budgets must be positive and finite")

    def bind_journal(self, path):
        path = Path(path).resolve()
        if self._journal_path is not None and self._journal_path != path:
            raise ValueError('A budget tracker cannot be shared across run journals')
        self._journal_path = path
        self._persist()

    def _persist(self):
        if self._journal_path is not None:
            snapshot = {'schema': 1, 'run_id': self._journal_path.parent.name, 'usage': self.to_dict()}
            snapshot['digest'] = digest(snapshot)
            write_json(self._journal_path, snapshot)

    def release_unsent(self, record):
        """Release a reservation only when client setup failed before transport."""
        if record.state != 'reserved' or not any(record is item for item in self.records):
            raise ValueError('Unknown or reconciled reservation')
        self.records.remove(record)
        self._persist()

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

    @property
    def remaining_dollars(self):
        return max(0.0, self.max_cost_usd - self.total_cost_usd)

    def budget_snapshot(self):
        return {"token_limit": self.max_total_tokens, "tokens_used": self.total_tokens,
                "tokens_remaining": self.remaining_tokens, "dollar_limit": self.max_cost_usd,
                "estimated_dollars_used": self.total_cost_usd,
                "estimated_dollars_remaining": self.remaining_dollars}

    def check_budget(self):
        if self.blocked:
            state = self.records[-1].state if self.records else "unknown"
            raise BudgetExceededError("Accounting stopped: " + state,
                                      code="accounting_blocked", details=self.budget_snapshot())
        if self.total_tokens >= self.max_total_tokens:
            raise BudgetExceededError("Session token limit reached", code="token_limit",
                                      details=self.budget_snapshot())
        if self.total_cost_usd >= self.max_cost_usd:
            raise BudgetExceededError("Session estimated dollar limit reached", code="dollar_limit",
                                      details=self.budget_snapshot())

    def reserve(self, role, model, prompt_bound, completion_bound, estimation=None):
        self.check_budget()
        if type(prompt_bound) is not int or type(completion_bound) is not int or min(prompt_bound, completion_bound) < 1:
            raise ValueError("Reservation bounds must be positive integers")
        cost = calculate_cost(model, prompt_bound, completion_bound, self.pricing)
        needed = prompt_bound + completion_bound
        token_shortfall = needed > self.remaining_tokens
        dollar_shortfall = cost > self.remaining_dollars
        if token_shortfall or dollar_shortfall:
            limits = (["tokens"] if token_shortfall else []) + (["dollars"] if dollar_shortfall else [])
            details = dict(self.budget_snapshot(), limiting_budgets=limits, role=role, model=model,
                           prompt_tokens_reserved=prompt_bound, completion_tokens_reserved=completion_bound,
                           next_request_tokens=needed, next_request_estimated_dollars=cost,
                           estimation=estimation)
            self.last_rejection = details
            parts = []
            if token_shortfall:
                parts.append(f"Token reservation requires {needed:,}; {self.remaining_tokens:,} remain")
            if dollar_shortfall:
                parts.append(f"Dollar reservation requires ${cost:.4f}; ${self.remaining_dollars:.4f} remain")
            raise BudgetExceededError("; ".join(parts), code="request_reservation", details=details)
        record = TokenRecord(datetime.now(timezone.utc).isoformat(), role, model,
                             TokenUsage(prompt_bound, completion_bound,
                                        prompt_bound + completion_bound, cost),
                             False, "reserved", estimation)
        self.records.append(record)
        try:
            self._persist()  # Must succeed before a client or transport can start.
        except BaseException:
            self.records.remove(record)
            raise
        return record

    def reconcile(self, record, prompt_tokens=None, completion_tokens=None):
        if record.state != "reserved" or not any(record is r for r in self.records):
            raise ValueError("Unknown or already reconciled reservation")
        if (type(prompt_tokens) is not int or type(completion_tokens) is not int
                or min(prompt_tokens, completion_tokens) < 0):
            record.state = "unknown_usage_reservation_retained"
            self.blocked = True
            self._persist()
            return record.usage
        cost = calculate_cost(record.model, prompt_tokens, completion_tokens, self.pricing)
        if (prompt_tokens > record.usage.prompt_tokens
                or completion_tokens > record.usage.completion_tokens):
            self.blocked = True
        record.usage = TokenUsage(prompt_tokens, completion_tokens,
                                  prompt_tokens + completion_tokens, cost)
        record.usage_known = True
        record.state = "reported_bound_exceeded" if self.blocked else "reported"
        self._persist()
        # Preserve the paid response, including when it consumes the exact limit.
        return record.usage

    def record(self, role, model, prompt_tokens, completion_tokens):
        """Import existing usage; never use this to authorize a model request."""
        usage = TokenUsage(prompt_tokens, completion_tokens, prompt_tokens + completion_tokens,
                           calculate_cost(model, prompt_tokens, completion_tokens, self.pricing))
        self.records.append(TokenRecord(datetime.now(timezone.utc).isoformat(), role, model, usage))
        if self.total_tokens > self.max_total_tokens or self.total_cost_usd > self.max_cost_usd:
            self.blocked = True
            self._persist()
            raise BudgetExceededError("Token budget exceeded")
        self._persist()
        return usage

    def usage_by_role(self):
        result = {}
        for record in self.records:
            result[record.role] = result.get(record.role, TokenUsage()) + record.usage
        return result

    def to_dict(self):
        return {"accounted_tokens": self.total_tokens, "estimated_cost_usd": self.total_cost_usd,
                "reported_tokens": sum(r.usage.total_tokens for r in self.records if r.usage_known),
                "retained_reservation_tokens": sum(r.usage.total_tokens for r in self.records if not r.usage_known),
                "blocked": self.blocked, "last_rejection": self.last_rejection,
                **self.budget_snapshot(), "records": [asdict(r) for r in self.records]}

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
    def __init__(self, tracker=None, model=None, client_factory=None, timeout=60, transcript_path=None):
        self.tracker = tracker if tracker is not None else BudgetTracker()
        self.model = model or settings.openai_model
        self.client_factory = client_factory
        self.timeout = timeout
        self._client = None
        self._closed = False
        self.transcript_path = Path(transcript_path) if transcript_path is not None else None
        if not self.model:
            raise ValueError("Select a model explicitly")

    def close(self):
        """Release this service's client; subsequent requests are disallowed."""
        if not self._closed:
            self._closed = True
            if self._client is not None:
                self._client.close()

    def complete(self, role, messages: list[Mapping[str, str]], temperature=0.2,
                 max_completion_tokens=2048, json_mode=False, response_schema=None):
        if self._closed:
            raise RuntimeError('LLM service is closed')
        if not messages or any(set(m) != {"role", "content"} or
                               not all(isinstance(v, str) for v in m.values()) for m in messages):
            raise ValueError("Only text role/content messages are supported")
        if type(max_completion_tokens) is not int or max_completion_tokens < 1:
            raise ValueError("An explicit positive completion cap is required")
        estimation = estimate_prompt(messages, self.model)
        if response_schema is not None:
            # Provider schema framing is not identical to ordinary messages.
            # Reserve serialized UTF-8 bytes plus overhead, then reconcile the
            # complete provider prompt usage. Never omit schema input costs.
            schema_allowance = len(json.dumps(response_schema, separators=(',', ':')).encode('utf-8')) + 256
            estimation['schema_tokens_reserved'] = schema_allowance
            estimation['prompt_tokens_reserved'] += schema_allowance
        reservation = self.tracker.reserve(role, self.model, estimation["prompt_tokens_reserved"],
                                           max_completion_tokens, estimation=estimation)
        def audit(event, **fields):
            if self.transcript_path is not None:
                self.transcript_path.parent.mkdir(parents=True, exist_ok=True)
                with self.transcript_path.open('a') as stream:
                    stream.write(json.dumps(dict(event=event, request=len(self.tracker.records),
                        role=role, model=self.model, **fields), sort_keys=True) + '\n')
        # Reserve before constructing a client: denied requests are entirely local.
        try:
            if self._client is None:
                self._client = self.client_factory() if self.client_factory else get_openai_client(self.timeout)
            client = self._client
        except BaseException:
            self.tracker.release_unsent(reservation)  # No transport was attempted.
            raise
        try:
            options = ({"response_format": {"type": "json_schema", "json_schema": response_schema}}
                       if response_schema is not None else {"response_format": {"type": "json_object"}} if json_mode else {})
            audit('request', messages=messages, temperature=temperature,
                  max_completion_tokens=max_completion_tokens, options=options)
            response = client.chat.completions.create(
                model=self.model, messages=messages, temperature=temperature,
                max_completion_tokens=max_completion_tokens, timeout=self.timeout, **options)
        except BaseException as error:
            # Ctrl+C can interrupt a request after it reaches the provider.
            # Preserve its reservation and disallow another request on reuse.
            self.tracker.reconcile(reservation)
            audit('transport_error', error_type=type(error).__name__)
            raise
        reported = getattr(response, "usage", None)
        reservation.resolved_model = response.model if isinstance(getattr(response, 'model', None), str) else None
        reservation.response_id = response.id if isinstance(getattr(response, 'id', None), str) else None
        usage = self.tracker.reconcile(
            reservation, getattr(reported, "prompt_tokens", None),
            getattr(reported, "completion_tokens", None))
        if not response.choices:
            raise ValueError("Model response contains no choices")
        choice = response.choices[0]
        audit('response', content=choice.message.content, finish_reason=choice.finish_reason,
              response_id=reservation.response_id, resolved_model=reservation.resolved_model,
              usage=asdict(usage))
        return LLMResponse(choice.message.content or "", usage, choice.finish_reason or "unknown")
