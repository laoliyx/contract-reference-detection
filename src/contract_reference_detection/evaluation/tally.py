"""Count the answers of one run and join a human classification table.

The tally reads what the runner wrote (`terminal.jsonl` and slot receipts),
the batch plan that says which cell each slot is, and optionally a human
classification table in the format the review sheets already use (columns
`pair`, `side`, `model`, `round`, `分类`). It counts; it never judges. A YES
reason is "on report" only when a person classified it so; a YES without a
classification is counted as unclassified, never guessed. Planned cells,
calls that reached the channel and answer outcomes are kept apart.
"""

import csv
import json
from collections import Counter
from pathlib import Path

ON_REPORT = "原漏洞"
NOTE_1 = "Counts only. A YES is on report only when a person classified its reason so;"
NOTE_2 = "unclassified YES answers are listed separately and never inferred."
HEADER_1 = "| model | arm | planned | sent | valid | invalid | failed calls | YES | NO | UNKNOWN |"
HEADER_MID = " rel yes | rel no |"
HEADER_2 = " on report | off report | unclassified YES |"
RULE = "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
ROW = (
    "| {model} | {arm} | {planned} | {sent} | {valid} | {invalid} | {failed_calls}"
    " | {yes} | {no} | {unknown}"
    " | {rel_yes} | {rel_no} | {on_report} | {off_report} | {unclassified_yes} |"
)
OFF_REPORT = "别的问题"


def read_plan(path: Path) -> list[dict]:
    """Return the batch plan rows: each holds slot_id, pair, model, arm and repeat.

    The plan is a CSV with those columns (UTF-8, a BOM is tolerated). Raises
    ValueError when a column is missing or a slot_id repeats.
    """
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    required = {"slot_id", "pair", "model", "arm", "repeat"}
    if rows and not required <= set(rows[0]):
        raise ValueError(f"plan needs columns {sorted(required)}")
    slot_ids = [row["slot_id"] for row in rows]
    if len(set(slot_ids)) != len(slot_ids):
        raise ValueError("plan slot_id must be unique")
    return rows


def read_run(run_dir: Path) -> dict[str, dict]:
    """Return slot_id -> ledger row for every row of `terminal.jsonl` under `run_dir`.

    Raises ValueError when the ledger is missing, a row has no slot_id, or a
    slot_id appears twice.
    """
    ledger = Path(run_dir) / "terminal.jsonl"
    if not ledger.is_file():
        raise ValueError(f"no terminal.jsonl under {run_dir}")
    rows = {}
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        slot_id = row.get("slot_id")
        if not slot_id or slot_id in rows:
            raise ValueError(f"ledger row without a unique slot_id: {line[:60]}")
        rows[slot_id] = row
    return rows


def read_classes(path: Path) -> dict[tuple, str]:
    """Return (pair, side, model, round) -> 分类 from a human classification table.

    The table is the review sheet format: CSV with columns `pair`, `side`,
    `model`, `round`, `分类` (UTF-8, a BOM is tolerated). Raises ValueError
    when a column is missing or a key repeats with a different classification.
    """
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if rows and not {"pair", "side", "model", "round", "分类"} <= set(rows[0]):
        raise ValueError("classification table needs pair, side, model, round, 分类")
    classes = {}
    for row in rows:
        key = (row["pair"], row["side"], row["model"], row["round"])
        if key in classes and classes[key] != row["分类"]:
            raise ValueError(f"conflicting classifications for {key}")
        classes[key] = row["分类"]
    return classes


def build_cells(
    plan: list[dict], run: dict[str, dict], classes: dict[tuple, str], side_by_arm: dict
) -> list[dict]:
    """Return one row per planned cell with its outcome and, for a YES, its human classification.

    `side_by_arm` maps an arm to the side name the classification table uses
    (for example "withref" -> "修前"). A planned slot with no ledger row is
    kept with status `missing`. `answer_delivered` is derived from the receipt's
    answer-text digest and is False when the channel returned no answer. The
    classification is looked up by (pair, side, model, repeat) and is None when
    nobody classified the cell. The function reads no files and raises KeyError
    or TypeError for malformed plan or ledger rows.
    """
    cells = []
    for row in plan:
        ledger = run.get(row["slot_id"], {})
        receipt = ledger.get("receipt") or {}
        answer = receipt.get("answer") or {}
        side = side_by_arm.get(row["arm"])
        key = (row["pair"], side, row["model"], row["repeat"]) if side else None
        cells.append(
            {
                "slot_id": row["slot_id"],
                "pair": row["pair"],
                "model": row["model"],
                "arm": row["arm"],
                "repeat": row["repeat"],
                "status": ledger.get("terminal_status", "missing"),
                "reached_channel": bool(receipt.get("reached_channel")),
                "answer_delivered": receipt.get("answer_text_sha256") is not None,
                "request_sha256": receipt.get("request_sha256"),
                "verdict": answer.get("verdict"),
                "valid": bool(answer.get("valid")),
                "ambiguous": bool(answer.get("ambiguous")),
                "conflict": bool(answer.get("conflict")),
                "reference_relevant": answer.get("reference_relevant"),
                "reason": answer.get("reason", ""),
                "reader": answer.get("reader"),
                "classification": classes.get(key) if key else None,
            }
        )
    return cells


def tally(cells: list[dict]) -> dict:
    """Return per (model, arm) counts: planned, sent, valid, invalid, verdicts, relevance, classes.

    `planned` counts cells and `sent` the cells whose call reached the channel.
    `valid` counts accepted YES/NO answers; `unknown` counts stored UNKNOWN
    answers; `invalid` counts other delivered answers not accepted as valid,
    including text whose reader raised; `failed_calls` counts reached calls
    that returned no answer. These four
    categories are disjoint and sum to `sent`. Verdicts and relevance are
    counted over valid answers only; `ambiguous` and `conflict` over all
    answers. `on_report` and `off_report`
    count YES answers a person classified; `unclassified_yes` counts YES
    answers nobody classified. Nothing is inferred for the unclassified. Each
    input cell must have the fields produced by `build_cells`; missing fields
    raise KeyError.
    """
    groups: dict = {}
    for cell in cells:
        key = (cell["model"], cell["arm"])
        counts = groups.setdefault(
            key,
            Counter(
                planned=0,
                sent=0,
                valid=0,
                invalid=0,
                failed_calls=0,
                yes=0,
                no=0,
                unknown=0,
                ambiguous=0,
                conflict=0,
                rel_yes=0,
                rel_no=0,
                on_report=0,
                off_report=0,
                unclassified_yes=0,
            ),
        )
        counts["planned"] += 1
        counts["sent"] += cell["reached_channel"]
        counts["ambiguous"] += cell["ambiguous"]
        counts["conflict"] += cell["conflict"]
        if not cell["reached_channel"]:
            continue
        if cell["status"] == "ok" and cell["valid"] and cell["verdict"] in ("YES", "NO"):
            counts["valid"] += 1
            verdict = cell["verdict"]
            counts["yes" if verdict == "YES" else "no"] += 1
            counts["rel_yes"] += cell["reference_relevant"] is True
            counts["rel_no"] += cell["reference_relevant"] is False
            if verdict == "YES":
                if cell["classification"] == ON_REPORT:
                    counts["on_report"] += 1
                elif cell["classification"] == OFF_REPORT:
                    counts["off_report"] += 1
                else:
                    counts["unclassified_yes"] += 1
        elif cell["verdict"] == "UNKNOWN":
            counts["unknown"] += 1
        elif cell["answer_delivered"]:
            counts["invalid"] += 1
        else:
            counts["failed_calls"] += 1
    return {f"{model}|{arm}": dict(counts) for (model, arm), counts in sorted(groups.items())}


def write_tables(cells: list[dict], out_dir: Path) -> tuple[Path, Path]:
    """Write `cells.csv` and `tally.md` under `out_dir`; return both paths.

    The function creates `out_dir` when needed and writes both files exactly
    once. `out_dir` must not already hold either file. The markdown shows one
    line per (model, arm) with planned, sent, valid, invalid, failed calls,
    YES/NO/UNKNOWN, relevance and the human classifications side by side.
    Raises FileExistsError when either output already exists; other file-system
    errors propagate from directory creation or file writing.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path, md_path = out_dir / "cells.csv", out_dir / "tally.md"
    if csv_path.exists() or md_path.exists():
        raise FileExistsError(f"{out_dir} already holds cells.csv or tally.md")
    fields = list(cells[0]) if cells else ["slot_id"]
    with csv_path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(cells)
    lines = [
        "# Tally",
        "",
        NOTE_1,
        NOTE_2,
        "",
        HEADER_1 + HEADER_MID + HEADER_2,
        RULE,
    ]
    for key, c in tally(cells).items():
        model, arm = key.split("|", 1)
        lines.append(ROW.format(model=model, arm=arm, **c))
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return csv_path, md_path
