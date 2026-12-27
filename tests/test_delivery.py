"""Unit tests for the delivery gate and its stop rules."""

import unittest

from contract_reference_detection.execution.delivery import Delivery, DeliveryGate

GOOD_TEXT = "Reference relevant: yes\nYES\nreason"
ALWAYS_TRUE = lambda text: True  # noqa: E731


def ok(rid="r1", model="m", text=GOOD_TEXT):
    """Return a complete, well-formed delivery."""
    return Delivery(model, rid, "end_turn", True, True, text, {})


def no_thinking(rid):
    """Return a complete delivery without thinking evidence."""
    return Delivery("m", rid, "end_turn", True, False, GOOD_TEXT)


class GateTests(unittest.TestCase):
    """Only a complete, new, normally stopped, parseable receipt is a delivery."""

    def test_good_receipt_is_ok(self):
        self.assertEqual(DeliveryGate().check("m", True, ok(), ALWAYS_TRUE).status, "ok")

    def test_model_identity_mismatch_stops_everything(self):
        gate = DeliveryGate()
        decision = gate.check("m", True, ok(model="other"), ALWAYS_TRUE)
        self.assertTrue(decision.stop_all)
        self.assertFalse(gate.dispatch_allowed("any"))

    def test_duplicate_response_id_stops_everything(self):
        gate = DeliveryGate()
        gate.check("m", True, ok(rid="same"), ALWAYS_TRUE)
        decision = gate.check("m", True, ok(rid="same"), ALWAYS_TRUE)
        self.assertEqual(
            (decision.status, decision.reason, decision.stop_all),
            ("service_failure", "duplicate_response_id", True),
        )

    def test_incomplete_and_truncated_receipts(self):
        gate = DeliveryGate()
        incomplete = Delivery("m", "r", None, False, True, GOOD_TEXT)
        reason = gate.check("m", True, incomplete, ALWAYS_TRUE).reason
        self.assertEqual(reason, "incomplete_provider_receipt")
        truncated = Delivery("m", "r2", "max_tokens", True, True, GOOD_TEXT)
        self.assertEqual(gate.check("m", True, truncated, ALWAYS_TRUE).status, "truncated")

    def test_missing_thinking_three_times_stops_that_model_only(self):
        gate = DeliveryGate()
        for rid in ("a", "b"):
            self.assertFalse(gate.check("m", True, no_thinking(rid), ALWAYS_TRUE).stop_model)
        self.assertTrue(gate.check("m", True, no_thinking("c"), ALWAYS_TRUE).stop_model)
        self.assertFalse(gate.dispatch_allowed("m"))
        self.assertTrue(gate.dispatch_allowed("other"))

    def test_run_thresholds(self):
        gate = DeliveryGate(enforce_run_thresholds=True)
        incomplete = Delivery("m", None, None, False, None)
        for _ in range(3):
            gate.check("m", True, incomplete, ALWAYS_TRUE)
        self.assertFalse(gate.dispatch_allowed("m"))
        other = DeliveryGate(enforce_run_thresholds=True)
        other.check("m", True, ok(rid="x"), ALWAYS_TRUE)
        truncated = Delivery("m", "y", "length", True, True, GOOD_TEXT)
        decision = other.check("m", True, truncated, ALWAYS_TRUE)
        self.assertEqual(decision.reason, "cumulative_truncation_rate_exceeded")

    def test_unparseable_text_is_invalid_output(self):
        decision = DeliveryGate().check("m", True, ok(text="nothing"), lambda text: False)
        self.assertEqual(
            (decision.status, decision.reason), ("invalid_output", "answer_format_or_schema")
        )


if __name__ == "__main__":
    unittest.main()
