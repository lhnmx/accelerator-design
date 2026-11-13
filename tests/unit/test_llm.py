"""Tests for token tracking, budget enforcement, and LLMService."""

from unittest.mock import MagicMock, patch
import pytest

from accelerator_design.core import (
    BudgetExceededError,
    BudgetTracker,
    LLMService,
    calculate_cost,
)


def test_calculate_cost() -> None:
    # 1,000,000 prompt tokens + 1,000,000 completion tokens on gpt-4o = $2.50 + $10.00 = $12.50
    cost = calculate_cost("gpt-4o", 1_000_000, 1_000_000)
    assert pytest.approx(cost, 0.001) == 12.50

    # 10,000 prompt + 2,000 completion on gpt-4o-mini = (0.01 * 0.15) + (0.002 * 0.60) = 0.0015 + 0.0012 = 0.0027
    mini_cost = calculate_cost("gpt-4o-mini", 10_000, 2_000)
    assert pytest.approx(mini_cost, 0.0001) == 0.0027


def test_budget_tracker_records_and_role_breakdown() -> None:
    tracker = BudgetTracker(max_total_tokens=5000)

    # Orchestrator uses 1000 tokens
    tracker.record(role="orchestrator", model="gpt-4o", prompt_tokens=800, completion_tokens=200)
    # Designer uses 2000 tokens
    tracker.record(role="designer", model="gpt-4o", prompt_tokens=1500, completion_tokens=500)
    # Orchestrator uses another 500 tokens
    tracker.record(role="orchestrator", model="gpt-4o", prompt_tokens=400, completion_tokens=100)

    assert tracker.total_tokens == 3500
    assert tracker.prompt_tokens == 2700
    assert tracker.completion_tokens == 800
    assert tracker.remaining_tokens == 1500

    by_role = tracker.usage_by_role()
    assert by_role["orchestrator"].total_tokens == 1500
    assert by_role["designer"].total_tokens == 2000

    summary = tracker.summary()
    assert "orchestrator" in summary
    assert "designer" in summary
    assert "3,500 / 5,000" in summary


def test_budget_tracker_enforces_limit() -> None:
    tracker = BudgetTracker(max_total_tokens=1000)

    tracker.record(role="tester", model="gpt-4o", prompt_tokens=700, completion_tokens=200)
    assert tracker.total_tokens == 900

    # Next call exceeds the 1000 limit
    with pytest.raises(BudgetExceededError) as exc_info:
        tracker.record(role="tester", model="gpt-4o", prompt_tokens=150, completion_tokens=50)

    assert "Token budget exceeded" in str(exc_info.value)


@patch("accelerator_design.core.llm.get_openai_client")
def test_llm_service_complete_records_usage(mock_get_client: MagicMock) -> None:
    tracker = BudgetTracker(max_total_tokens=10000)
    service = LLMService(tracker=tracker, model="gpt-4o")

    mock_client = MagicMock()
    mock_get_client.return_value = mock_client

    mock_response = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = "module dot_product (...); endmodule"
    mock_choice.finish_reason = "stop"
    mock_response.choices = [mock_choice]
    mock_response.usage.prompt_tokens = 500
    mock_response.usage.completion_tokens = 250
    mock_client.chat.completions.create.return_value = mock_response

    resp = service.complete(
        role="designer",
        messages=[{"role": "user", "content": "Write dot product RTL"}],
    )

    assert resp.content == "module dot_product (...); endmodule"
    assert resp.usage.total_tokens == 750
    assert tracker.total_tokens == 750
    assert tracker.usage_by_role()["designer"].total_tokens == 750
