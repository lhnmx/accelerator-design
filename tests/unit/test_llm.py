"""Compatibility tests for the public LLM helper API; no network requests."""
import unittest
from unittest.mock import MagicMock, patch

from accelerator_design.core import (
    BudgetExceededError, BudgetTracker, LLMService, calculate_cost,
)


class LLMCompatibilityTests(unittest.TestCase):
    def test_calculate_cost(self):
        self.assertAlmostEqual(calculate_cost("gpt-4o", 1_000_000, 1_000_000), 12.50)
        self.assertAlmostEqual(calculate_cost("gpt-4o-mini", 10_000, 2_000), 0.0027)

    def test_budget_tracker_records_and_role_breakdown(self):
        tracker = BudgetTracker(max_total_tokens=5000)
        tracker.record("orchestrator", "gpt-4o", 800, 200)
        tracker.record("designer", "gpt-4o", 1500, 500)
        tracker.record("orchestrator", "gpt-4o", 400, 100)
        self.assertEqual(tracker.total_tokens, 3500)
        self.assertEqual(tracker.prompt_tokens, 2700)
        self.assertEqual(tracker.completion_tokens, 800)
        self.assertEqual(tracker.remaining_tokens, 1500)
        self.assertEqual(tracker.usage_by_role()["orchestrator"].total_tokens, 1500)
        self.assertEqual(tracker.usage_by_role()["designer"].total_tokens, 2000)
        self.assertIn("3,500 / 5,000", tracker.summary())

    def test_budget_tracker_records_overrun(self):
        tracker = BudgetTracker(max_total_tokens=1000)
        tracker.record("tester", "gpt-4o", 700, 200)
        with self.assertRaises(BudgetExceededError):
            tracker.record("tester", "gpt-4o", 150, 50)
        self.assertEqual(tracker.total_tokens, 1100)

    @patch("accelerator_design.core.llm.get_openai_client")
    def test_llm_service_complete_records_usage(self, get_client):
        tracker = BudgetTracker(max_total_tokens=10000)
        service = LLMService(tracker=tracker, model="gpt-4o")
        client = MagicMock()
        get_client.return_value = client
        response = MagicMock()
        response.choices[0].message.content = "module dot_product (...); endmodule"
        response.choices[0].finish_reason = "stop"
        response.usage.prompt_tokens = 500
        response.usage.completion_tokens = 250
        client.chat.completions.create.return_value = response
        reply = service.complete("designer", [{"role": "user", "content": "Write dot product RTL"}])
        self.assertEqual(reply.content, "module dot_product (...); endmodule")
        self.assertEqual(reply.usage.total_tokens, 750)
        self.assertEqual(tracker.total_tokens, 750)
        self.assertEqual(tracker.usage_by_role()["designer"].total_tokens, 750)


if __name__ == "__main__":
    unittest.main()
