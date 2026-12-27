"""Unit tests for request bodies, receipts and the batch loop, using a scripted fake channel."""

import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from contract_reference_detection.detection.answer import read_verdict, read_verdict_lines
from contract_reference_detection.detection.request import Request
from contract_reference_detection.execution.delivery import Delivery, DeliveryGate
from contract_reference_detection.execution.runner import (
    payload,
    receive,
    run_batch,
    validate_body,
    write_json,
)

REQUEST = Request("Audit.", "user", "p", "numbered", "verdict", {})
SYSTEM_REQUEST = Request("Audit.", "system", "p", "numbered", "verdict", {})
PARAMS = {"max_tokens": 131072, "temperature": 0}
GOOD_TEXT = "Reference relevant: yes\nYES\nbecause"


def good(model="m"):
    """Return a complete, well-formed delivery for `model`."""
    return Delivery(model, "r", "end_turn", True, True, GOOD_TEXT, {})


def body(model="m", **extra):
    """Return a request body that passes the owner's rules, plus any overrides."""
    base = {
        "model": model,
        "max_tokens": 131072,
        "system": "",
        "messages": [{"role": "user", "content": "x"}],
    }
    return base | extra


def job(slot_id, model):
    """Return one minimal batch job with a valid body."""
    return {"slot_id": slot_id, "model": model, "body": body(model), "reader": read_verdict}


class FakeChannel:
    """Answers with what `respond(body)` returns, keeping its model and stamping a fresh id.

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

    def generate(self, body_):
        """Answer one call; exceptions from `respond` are raised, deliveries get a fresh id."""
        if self.probe:
            self.archived_before_call.append(self.probe())
        self.calls += 1
        result = self.respond(body_)
        if isinstance(result, Exception):
            raise result
        delivery = result[0] if isinstance(result, tuple) else result
        returned = (
            delivery.returned_model if delivery.returned_model is not None else body_["model"]
        )
        fresh = Delivery(
            returned,
            f"r{self.calls}",
            delivery.stop_reason,
            delivery.complete,
            delivery.thinking_evidence,
            delivery.text,
            delivery.usage,
        )
        return (fresh, result[1], result[2]) if isinstance(result, tuple) else (fresh, b"", {})


class ValidateBodyTests(unittest.TestCase):
    """The owner's rules hold on the wire, not only in the builder."""

    def test_bad_bodies_are_refused(self):
        for bad in (
            {"model": "m"},
            {"model": "m", "max_tokens": 0},
            {"model": "m", "max_tokens": -5},
            {"model": "m", "max_tokens": True},
            {"model": "m", "max_tokens": "auto"},
            {"model": "m", "max_tokens": None},
            {"max_tokens": 10},
            {"model": "", "max_tokens": 10},
            body(tools=[{"x": 1}]),
            body(messages="x"),
            body(system=1),
            "not an object",
        ):
            with self.assertRaises(ValueError):
                validate_body(bad)
        validate_body(body())
        validate_body(body(messages=[], system="s"))

    def test_payload_rejects_non_object_parameters(self):
        with self.assertRaises(ValueError):
            payload("m", REQUEST, [("max_tokens", 1)])

    def test_user_and_system_channels(self):
        self.assertEqual(
            payload("m", REQUEST, PARAMS)["messages"], [{"role": "user", "content": "Audit."}]
        )
        self.assertEqual(payload("m", SYSTEM_REQUEST, PARAMS)["system"], "Audit.")


class ReceiveTests(unittest.TestCase):
    """The body is archived before the call; the receipt records everything else."""

    def test_archives_before_sending_and_writes_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            probe = lambda: (archive / "request_body.json").is_file()  # noqa: E731
            raw = json.dumps({"id": "r1", "content": [{"type": "text", "text": "YES"}]}).encode()
            channel = FakeChannel(lambda b: (good(), raw, {"k": 1}), probe=probe)
            receipt = receive(channel, "m", body(), DeliveryGate(), read_verdict, archive=archive)
            self.assertEqual(channel.archived_before_call, [True])
            self.assertEqual(
                (receipt["decision"]["status"], receipt["answer"]["verdict"]), ("ok", "YES")
            )
            self.assertIn(b'"id":"r1"', (archive / "evidence.bin").read_bytes())

    def test_reader_specific_readability_preserves_the_old_unknown_behavior(self):
        """The old reader accepts UNKNOWN as readable while the new reader does not."""
        reply = "Reference relevant: yes\nUNKNOWN"
        with tempfile.TemporaryDirectory() as tmp:
            old = receive(
                FakeChannel(lambda b: Delivery("m", "r", "end_turn", True, True, reply, {})),
                "m",
                body(),
                DeliveryGate(),
                read_verdict,
                archive=Path(tmp) / "old",
            )
            new = receive(
                FakeChannel(lambda b: Delivery("m", "r", "end_turn", True, True, reply, {})),
                "m",
                body(),
                DeliveryGate(),
                read_verdict_lines,
                archive=Path(tmp) / "new",
            )
        self.assertEqual(old["decision"]["status"], "ok")
        self.assertEqual(new["decision"]["status"], "invalid_output")
        self.assertEqual(old["answer"]["verdict"], new["answer"]["verdict"])
        self.assertEqual((old["answer"]["readable"], new["answer"]["readable"]), (True, False))

    def test_any_channel_exception_becomes_a_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            for error in (
                HTTPError("u", 503, "down", {}, None),
                TypeError("malformed"),
                KeyError("delta"),
            ):
                archive = Path(tmp) / type(error).__name__
                receipt = receive(
                    FakeChannel(lambda b, e=error: e),
                    "m",
                    body(),
                    DeliveryGate(),
                    read_verdict,
                    archive=archive,
                )
                self.assertEqual(receipt["decision"]["status"], "service_failure")
                expected = {"stage": "generate", "type": type(error).__name__}
                if isinstance(error, HTTPError):
                    expected["http_status"] = 503
                self.assertEqual(receipt["failure"], expected)
                self.assertFalse((archive / "evidence.bin").exists())

    def test_evidence_is_redacted_before_it_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            raw = b'{"id":"r","type":"reasoning","reasoning":"SECRET",'
            raw += b'"content":[{"type":"text","text":"YES"}]}'
            receive(
                FakeChannel(lambda b: (good(), raw, {})),
                "m",
                body(),
                DeliveryGate(),
                read_verdict,
                archive=archive,
            )
            self.assertNotIn(b"SECRET", (archive / "evidence.bin").read_bytes())
            self.assertTrue((archive / "receipt.json").is_file())

    def test_body_is_validated_before_anything_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            with self.assertRaises(ValueError):
                receive(
                    FakeChannel(lambda b: good()),
                    "m",
                    {"model": "m"},
                    DeliveryGate(),
                    read_verdict,
                    archive=archive,
                )
            self.assertFalse(archive.exists())

    def test_write_json_leaves_no_file_on_an_unserialisable_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.json"
            with self.assertRaises(TypeError):
                write_json(path, {"a": object()})
            self.assertFalse(path.exists())
            write_json(path, {"a": 1})
            with self.assertRaises(FileExistsError):
                write_json(path, {"a": 2})


class BatchTests(unittest.TestCase):
    """Every job ends in the ledger exactly once; stop rules leave the rest unsent."""

    def test_batch_writes_ledgers_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"s{i}", "m") for i in range(3)]
            summary = run_batch(FakeChannel(lambda b: good()), jobs, output, workers_per_model=2)
            self.assertEqual((summary["planned"], summary["sent"]), (3, 3))
            rows = (output / "terminal.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 3)
            self.assertTrue((output / "slots" / "s0" / "receipt.json").is_file())
            with self.assertRaises(FileExistsError):
                run_batch(FakeChannel(lambda b: good()), [job("z", "m")], output)

    def test_a_crashing_channel_still_produces_a_complete_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"s{i}", "m") for i in range(3)]
            summary = run_batch(
                FakeChannel(lambda b: TypeError("malformed")), jobs, output, workers_per_model=1
            )
            self.assertEqual(summary["terminal_states"], {"service_failure": 3})
            self.assertTrue((output / "complete.json").is_file())
            rows = (output / "terminal.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 3)

    def test_stop_rule_marks_the_rest_not_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"b{i}", "bad") for i in range(4)] + [job("g0", "good"), job("g1", "good")]
            channel = FakeChannel(
                lambda b: OSError("down") if b["model"] == "bad" else good(b["model"])
            )
            summary = run_batch(channel, jobs, output, workers_per_model=1)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 1)
            self.assertEqual(summary["stopped_models"], {"bad": "consecutive_service_failures"})

    def test_stop_all_records_every_model_with_unsent_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job("a1", "a"), job("b1", "b"), job("b2", "b")]
            wrong = Delivery("wrong-model", "r", "end_turn", True, True, GOOD_TEXT, {})

            def respond(body_):
                """Model a's reply carries the wrong identity; model b answers well."""
                return wrong if body_["model"] == "a" else good("b")

            summary = run_batch(FakeChannel(respond), jobs, output, workers_per_model=1)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 1)
            self.assertEqual(summary["terminal_states"].get("ok"), 1)
            self.assertEqual(
                summary["stopped_models"], {"a": "model_id_mismatch", "b": "model_id_mismatch"}
            )

    def test_a_reader_exception_stops_the_batch_and_leaves_a_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            jobs = [job(f"s{i}", "m") for i in range(3)]

            def reader(text):
                """A reader that cannot cope with this reply."""
                raise TypeError("reader broke")

            jobs = [job | {"reader": reader} for job in jobs]
            summary = run_batch(FakeChannel(lambda b: good()), jobs, output, workers_per_model=1)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 2)
            receipt_path = output / "slots" / "s0" / "receipt.json"
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(receipt["failure"]["stage"], "reader")
            self.assertTrue(receipt["decision"]["stop_all"])

    def test_rejects_bad_batches_before_creating_anything(self):
        cases = [
            ([], {}),
            ([job("../escape", "m")], {}),
            ([job("a/b", "m")], {}),
            ([job("s", "m"), job("s", "m")], {}),
            ([job("A", "m"), job("a", "m")], {}),
            ([job("a.", "m")], {}),
            ([job(".a", "m")], {}),
            ([job("NUL", "m")], {}),
            ([job("NUL.txt", "m")], {}),
            ([job("com1.log", "m")], {}),
            ([job("com1", "m")], {}),
            ([job("x" * 65, "m")], {}),
            ([job("s", "m")], {"workers_per_model": 1.5}),
        ]
        for jobs, kwargs in cases:
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / "run"
                with self.assertRaises(ValueError):
                    run_batch(FakeChannel(lambda b: good()), jobs, output, **kwargs)
                self.assertFalse(output.exists())
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            bad_body = {
                "slot_id": "s",
                "model": "m",
                "body": {"model": "m"},
                "reader": read_verdict,
            }
            with self.assertRaises(ValueError):
                run_batch(FakeChannel(lambda b: good()), [bad_body], output)
            self.assertFalse(output.exists())


class EvidenceAndEncodingTests(unittest.TestCase):
    """Unknown evidence shapes are recorded, not dropped; encoding precedes opening."""

    def test_unknown_evidence_shape_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            receipt = receive(
                FakeChannel(lambda b: (good(), b"plain-text error body", {})),
                "m",
                body(),
                DeliveryGate(),
                read_verdict,
                archive=archive,
            )
            self.assertEqual(receipt["failures"], [{"stage": "evidence", "type": "UnknownShape"}])
            self.assertEqual(receipt["decision"]["status"], "ok")
            self.assertFalse((archive / "evidence.bin").exists())

    def test_a_lone_surrogate_leaves_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.json"
            with self.assertRaises(UnicodeEncodeError):
                write_json(path, {"a": "\ud800"})
            self.assertFalse(path.exists())


class RoundTwoTests(unittest.TestCase):
    """Gate exceptions, first-failure preservation, sent counts and all-reasoning streams."""

    def test_gate_exception_stops_and_keeps_the_first_failure_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"

            def reader(text):
                """The reader fails first."""
                raise TypeError("reader broke")

            class Gate(DeliveryGate):
                """A gate whose check also fails."""

                def check(self, *args, **kwargs):
                    """Raise instead of classifying."""
                    raise RuntimeError("gate broke")

            channel = FakeChannel(lambda b: good())
            receipt = receive(channel, "m", body(), Gate(), reader, archive=archive)
            self.assertEqual(receipt["failure"]["stage"], "reader")
            self.assertEqual([f["stage"] for f in receipt["failures"]], ["reader", "gate"])
            self.assertTrue(receipt["decision"]["stop_all"])

    def test_a_pre_call_failure_is_not_counted_as_sent_and_stops_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            lone = body()
            lone["messages"] = [{"role": "user", "content": "\ud800"}]
            failing = {"slot_id": "s0", "model": "m", "body": lone, "reader": read_verdict}
            jobs = [failing, job("s1", "m")]
            summary = run_batch(FakeChannel(lambda b: good()), jobs, output, workers_per_model=1)
            self.assertEqual(summary["sent"], 0)
            self.assertEqual(summary["planned"], 2)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 1)

    def test_an_all_reasoning_stream_is_not_an_unknown_shape(self):
        event = {
            "type": "content_block_delta",
            "delta": {"type": "thinking_delta", "thinking": "s"},
        }
        stream = ("data: " + json.dumps(event) + "\n").encode()
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "slot"
            channel = FakeChannel(lambda b: (good(), stream, {}))
            receipt = receive(channel, "m", body(), DeliveryGate(), read_verdict, archive=archive)
            self.assertIsNone(receipt["failure"])

    def test_a_post_call_failure_is_still_counted_as_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            nan = body()
            nan["messages"] = [{"role": "user", "content": float("nan")}]
            jobs = [
                {"slot_id": "s0", "model": "m", "body": nan, "reader": read_verdict},
                job("s1", "m"),
            ]
            summary = run_batch(FakeChannel(lambda b: good()), jobs, output, workers_per_model=1)
            self.assertEqual(summary["sent"], 1)
            self.assertEqual(summary["terminal_states"].get("not_sent"), 1)
            rows = [
                json.loads(line) for line in (output / "terminal.jsonl").read_text().splitlines()
            ]
            self.assertTrue(rows[0]["receipt"]["reached_channel"])


if __name__ == "__main__":
    unittest.main()
