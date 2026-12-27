"""Unit tests for request bodies, receipts and the batch loop, using a scripted fake channel."""

import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from contract_reference_detection.detection.answer import read_verdict
from contract_reference_detection.detection.request import Request
from contract_reference_detection.execution.delivery import Delivery, DeliveryGate
from contract_reference_detection.execution.runner import payload, receive, run_batch, write_json

REQUEST = Request("Audit.", "user", "p", "numbered", "verdict", {})
SYSTEM_REQUEST = Request("Audit.", "system", "p", "numbered", "verdict", {})
PARAMS = {"max_tokens": 131072, "temperature": 0}
GOOD = Delivery("m", "r", "end_turn", True, True, "Reference relevant: yes\nYES\nbecause", {})


class FakeChannel:
    """Answers with what `respond(body)` returns, echoing the requested model and a fresh id.

    `respond` may return a Delivery, a (delivery, evidence, metadata) tuple, or an
    exception to raise. `probe` is called at the start of every call and its result
    is recorded, so a test can prove the archive existed before sending.
    """

    def __init__(self, respond, probe=None):
        """Store the responder and the optional probe."""
        self.respond = respond
        self.probe = probe
        self.archived_before_call = []
        self.calls = 0

    def generate(self, body):
        """Answer one call; exceptions from `respond` are raised, deliveries get a fresh id."""
        if self.probe:
            self.archived_before_call.append(self.probe())
        self.calls += 1
        result = self.respond(body)
        if isinstance(result, Exception):
            raise result
        delivery = result[0] if isinstance(result, tuple) else result
        fresh = Delivery(
            body["model"],
            f"r{self.calls}",
            delivery.stop_reason,
            delivery.complete,
            delivery.thinking_evidence,
            delivery.text,
            delivery.usage,
        )
        return (fresh, result[1], result[2]) if isinstance(result, tuple) else fresh


def job(slot_id, model):
    """Return one minimal batch job."""
    return {"slot_id": slot_id, "model": model, "body": {"model": model}, "reader": read_verdict}


class PayloadTests(unittest.TestCase):
    """The body carries the text on the profile's channel and nothing may override it."""

    def test_user_channel_and_guards(self):
        body = payload("m", REQUEST, PARAMS)
        self.assertEqual(body["system"], "")
        self.assertEqual(body["messages"], [{"role": "user", "content": "Audit."}])
        self.assertEqual(body["tools"], [])
        self.assertEqual(body["max_tokens"], 131072)
        with self.assertRaises(ValueError):
            payload("m", REQUEST, {"model": "x", "max_tokens": 1})
        with self.assertRaises(ValueError):
            payload("m", REQUEST, {"temperature": 0})

    def test_system_channel(self):
        body = payload("m", SYSTEM_REQUEST, PARAMS)
        self.assertEqual((body["system"], body["messages"]), ("Audit.", []))


class ReceiveTests(unittest.TestCase):
    """The body is archived before the call; the receipt records everything else."""

    def test_archives_before_sending_and_writes_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            probe = lambda: (archive / "request_body.json").is_file()  # noqa: E731
            channel = FakeChannel(lambda body: (GOOD, b"evidence", {"k": 1}), probe=probe)
            receipt = receive(
                channel, "m", {"model": "m"}, DeliveryGate(), read_verdict, archive=archive
            )
            self.assertEqual(channel.archived_before_call, [True])
            self.assertEqual(receipt["decision"]["status"], "ok")
            self.assertEqual(receipt["answer"]["verdict"], "YES")
            self.assertEqual((archive / "evidence.bin").read_bytes(), b"evidence")

    def test_provider_failure_becomes_a_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            channel = FakeChannel(lambda body: HTTPError("u", 503, "down", {}, None))
            receipt = receive(channel, "m", {}, DeliveryGate(), read_verdict, archive=archive)
            self.assertEqual(receipt["decision"]["status"], "service_failure")
            self.assertEqual(receipt["failure"], {"type": "HTTPError", "http_status": 503})

    def test_write_json_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.json"
            write_json(path, {"a": 1})
            with self.assertRaises(FileExistsError):
                write_json(path, {"a": 2})


class BatchTests(unittest.TestCase):
    """Every job ends in the ledger exactly once; stop rules leave the rest unsent."""

    def test_batch_writes_ledgers_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"s{i}", "m") for i in range(3)]
            channel = FakeChannel(lambda body: (GOOD, b"", {}))
            summary = run_batch(channel, jobs, output, workers_per_model=2)
            self.assertEqual((summary["planned"], summary["sent"]), (3, 3))
            rows = (output / "terminal.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 3)
            self.assertTrue((output / "slots" / "s0" / "receipt.json").is_file())
            with self.assertRaises(FileExistsError):
                run_batch(channel, [], output)

    def test_stop_rule_marks_the_rest_not_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"b{i}", "bad") for i in range(4)] + [job("g0", "good")]
            channel = FakeChannel(
                lambda body: OSError("down") if body["model"] == "bad" else (GOOD, b"", {})
            )
            summary = run_batch(channel, jobs, output, workers_per_model=1)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 1)
            self.assertEqual(summary["terminal_states"].get("ok"), 1)
            self.assertEqual(summary["stopped_models"], {"bad": "consecutive_service_failures"})


if __name__ == "__main__":
    unittest.main()
