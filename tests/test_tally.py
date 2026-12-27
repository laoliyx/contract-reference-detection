"""Unit tests for the tally on a synthetic run built with the fake channel."""

import csv
import tempfile
import unittest
from pathlib import Path

from contract_reference_detection.detection.answer import read_verdict_lines
from contract_reference_detection.evaluation.tally import (
    build_cells,
    read_classes,
    read_plan,
    read_run,
    tally,
    write_tables,
)
from contract_reference_detection.execution.delivery import Delivery
from contract_reference_detection.execution.runner import run_batch
from tests.test_runner import FakeChannel

YES_TEXT = "Reference relevant: yes\nYES\nThe target updates poolSize before checking assets."
NO_TEXT = "Reference relevant: no\nNO"
UNK_TEXT = "Reference relevant: yes\nUNKNOWN"
AMBIGUOUS_TEXT = "Reference relevant: yes\nYES or NO"
SIDES = {"withref": "修前"}
REPLIES = {
    "s1": YES_TEXT,
    "s2": YES_TEXT,
    "s3": NO_TEXT,
    "s4": UNK_TEXT,
    "s5": AMBIGUOUS_TEXT,
    "s6": YES_TEXT,
}


def body(model):
    """Return a valid request body for `model`."""
    return {
        "model": model,
        "max_tokens": 131072,
        "system": "",
        "messages": [{"role": "user", "content": "x"}],
    }


def write_plan(path, rows):
    """Write a plan CSV."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["slot_id", "pair", "model", "arm", "repeat"])
        writer.writeheader()
        writer.writerows(rows)


def write_classes(path, rows):
    """Write a classification table in the review-sheet format."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["pair", "side", "model", "round", "分类"])
        writer.writeheader()
        writer.writerows(rows)


class TallyTests(unittest.TestCase):
    """Planned, sent and valid cells stay apart; classifications come only from the table."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        plan = [
            {"slot_id": f"s{i}", "pair": "01", "model": "m", "arm": "withref", "repeat": str(i)}
            for i in range(1, 7)
        ] + [{"slot_id": "s7", "pair": "01", "model": "m", "arm": "noref", "repeat": "1"}]
        self.plan_path = self.root / "plan.csv"
        write_plan(self.plan_path, plan)
        self.classes_path = self.root / "classes.csv"
        write_classes(
            self.classes_path,
            [
                {"pair": "01", "side": "修前", "model": "m", "round": "1", "分类": "原漏洞"},
                {"pair": "01", "side": "修前", "model": "m", "round": "2", "分类": "别的问题"},
            ],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts_keep_planned_sent_valid_apart_and_use_the_table(self):
        run_dir = self.root / "run"

        def respond(body_):
            """Answer by slot through the request content; s7 fails at the channel."""
            slot = body_["messages"][0]["content"]
            if slot == "s7":
                raise OSError("down")
            return Delivery("m", "r", "end_turn", True, True, REPLIES[slot], {})

        jobs = [
            {
                "slot_id": f"s{i}",
                "model": "m",
                "body": body("m") | {"messages": [{"role": "user", "content": f"s{i}"}]},
                "reader": read_verdict_lines,
            }
            for i in range(1, 8)
        ]
        run_batch(FakeChannel(respond), jobs, run_dir, workers_per_model=1)
        cells = build_cells(
            read_plan(self.plan_path),
            read_run(run_dir),
            read_classes(self.classes_path),
            SIDES,
        )
        self.assertEqual(len(cells), 7)
        self.assertTrue(all(c["reader"] == "verdict_lines" for c in cells if c["status"] == "ok"))
        counts = tally(cells)
        withref = counts["m|withref"]
        self.assertEqual(
            (withref["planned"], withref["sent"], withref["valid"], withref["invalid"]),
            (6, 6, 4, 1),
        )
        self.assertEqual((withref["yes"], withref["no"], withref["unknown"]), (3, 1, 1))
        self.assertEqual(withref["failed_calls"], 0)
        self.assertEqual(
            withref["sent"],
            sum(withref[key] for key in ("valid", "unknown", "invalid", "failed_calls")),
        )
        self.assertEqual(withref["ambiguous"], 1)
        self.assertEqual(
            (withref["on_report"], withref["off_report"], withref["unclassified_yes"]), (1, 1, 1)
        )
        self.assertEqual((withref["rel_yes"], withref["rel_no"]), (3, 1))
        noref = counts["m|noref"]
        self.assertEqual(
            (noref["planned"], noref["sent"], noref["valid"], noref["invalid"]), (1, 1, 0, 0)
        )
        self.assertEqual(noref["failed_calls"], 1)
        self.assertFalse(cells[6]["answer_delivered"])

    def test_disjoint_outcomes_cover_old_unknown_rejected_yes_and_reader_error(self):
        """Tally keeps rejected answers and reader failures distinct from failed calls."""
        base = {
            "model": "m",
            "arm": "withref",
            "reached_channel": True,
            "ambiguous": False,
            "conflict": False,
            "reference_relevant": None,
            "classification": None,
            "answer_delivered": True,
        }
        cells = [
            base | {"status": "ok", "verdict": "UNKNOWN", "valid": False, "reader": "verdict"},
            base | {"status": "truncated", "verdict": "YES", "valid": True, "reader": "verdict"},
            base | {"status": "failed", "verdict": None, "valid": False, "reader": "verdict"},
        ]
        counts = tally(cells)["m|withref"]
        self.assertEqual((counts["valid"], counts["unknown"]), (0, 1))
        self.assertEqual((counts["invalid"], counts["failed_calls"]), (2, 0))
        self.assertEqual(
            counts["sent"],
            sum(counts[key] for key in ("valid", "unknown", "invalid", "failed_calls")),
        )

    def test_a_planned_slot_without_a_ledger_row_is_missing_not_sent(self):
        run_dir = self.root / "run2"
        jobs = [
            {
                "slot_id": f"s{i}",
                "model": "m",
                "body": body("m") | {"messages": [{"role": "user", "content": f"s{i}"}]},
                "reader": read_verdict_lines,
            }
            for i in range(1, 4)
        ]
        run_batch(
            FakeChannel(lambda b: Delivery("m", "r", "end_turn", True, True, YES_TEXT, {})),
            jobs,
            run_dir,
            workers_per_model=1,
        )
        cells = build_cells(read_plan(self.plan_path), read_run(run_dir), {}, {})
        self.assertEqual([c["status"] for c in cells][3:7], ["missing"] * 4)
        self.assertEqual(tally(cells)["m|withref"]["sent"], 3)

    def test_tables_are_written_once(self):
        run_dir = self.root / "run3"
        jobs = [{"slot_id": "s1", "model": "m", "body": body("m"), "reader": read_verdict_lines}]
        run_batch(
            FakeChannel(lambda b: Delivery("m", "r", "end_turn", True, True, YES_TEXT, {})),
            jobs,
            run_dir,
        )
        cells = build_cells(
            read_plan(self.plan_path),
            read_run(run_dir),
            read_classes(self.classes_path),
            SIDES,
        )
        csv_path, md_path = write_tables(cells, self.root / "out")
        self.assertTrue(csv_path.is_file() and md_path.is_file())
        self.assertIn("unclassified YES", md_path.read_text(encoding="utf-8"))
        self.assertIn("failed calls", md_path.read_text(encoding="utf-8"))
        self.assertIn("answer_delivered", csv_path.read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            write_tables(cells, self.root / "out")

    def test_bad_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            read_run(self.root / "nowhere")
        bad = self.root / "bad.csv"
        bad.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            read_plan(bad)
        with self.assertRaises(ValueError):
            read_classes(bad)
        dup = self.root / "dup.csv"
        write_classes(
            dup,
            [
                {"pair": "1", "side": "修前", "model": "m", "round": "1", "分类": "原漏洞"},
                {"pair": "1", "side": "修前", "model": "m", "round": "1", "分类": "别的问题"},
            ],
        )
        with self.assertRaises(ValueError):
            read_classes(dup)


if __name__ == "__main__":
    unittest.main()
