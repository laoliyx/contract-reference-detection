"""Send request bodies through a channel and write one receipt per call, then per batch.

Nothing here knows a prompt or a provider. A job carries the request body and
the answer reader its profile named; the runner archives the body before the
call, classifies the reply with the gate, and writes the receipt after it.
Provider failures never raise: they become a receipt with `failure` set.
"""

import json
from collections import Counter, defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from ..detection.answer import Answer
from ..detection.request import Request
from ..hashing import digest
from .channel import Channel
from .delivery import Delivery, DeliveryGate


def write_json(path: Path, data) -> None:
    """Write a new JSON record; refuse to overwrite, so no run can erase another's evidence."""
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def append_record(handle, row) -> None:
    """Write one JSON line to a ledger and flush it, so finished rows survive a crash."""
    handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    handle.flush()


def payload(model: str, request: Request, parameters: dict) -> dict:
    """Return the API body: model, the text on the profile's channel, parameters, no tools.

    `parameters` are the model's generation settings and must include
    `max_tokens` (the owner's rule: the model's maximum). They may not override
    model, system, messages or tools. Raises ValueError otherwise.
    """
    if set(parameters) & {"model", "system", "messages", "tools"}:
        raise ValueError("Model parameters cannot override request fields")
    if "max_tokens" not in parameters:
        raise ValueError("max_tokens is required; set it to the model's maximum")
    base = parameters | {"model": model, "tools": []}
    if request.channel == "system":
        return base | {"system": request.text, "messages": []}
    return base | {"system": "", "messages": [{"role": "user", "content": request.text}]}


def receive(
    channel: Channel,
    model: str,
    body: dict,
    gate: DeliveryGate,
    reader,
    *,
    archive: Path,
    needs_thinking: bool = True,
) -> dict:
    """Send one body (archived first), parse the reply with `reader`, return the receipt.

    `archive/request_body.json` is written before the call and never overwritten;
    `archive/receipt.json` and, when present, `archive/evidence.bin` follow it.
    Provider errors are caught and recorded under `failure`.
    """
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    write_json(archive / "request_body.json", body)
    started = datetime.now(timezone.utc).isoformat()
    failure = None
    evidence = b""
    metadata: dict = {}
    try:
        delivery, evidence, metadata = channel.generate(body)
    except (ValueError, OSError, HTTPException) as error:
        delivery = Delivery(None, None, None, False, None)
        failure = {"type": type(error).__name__}
        if isinstance(error, HTTPError):
            failure["http_status"] = error.code
    decision = gate.check(
        model, needs_thinking, delivery, lambda text: reader(text).verdict is not None
    )
    answer: Answer | None = reader(delivery.text) if delivery.text is not None else None
    accepted = decision.status == "ok"
    receipt = {
        "started_utc": started,
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "request_sha256": digest(body),
        "returned_model": delivery.returned_model,
        "response_id": delivery.response_id,
        "provider_stop_reason": delivery.stop_reason,
        "thinking_evidence": delivery.thinking_evidence,
        "usage": delivery.usage,
        "metadata": metadata,
        "failure": failure,
        "decision": asdict(decision),
        "answer_text_sha256": sha256(delivery.text.encode()).hexdigest()
        if delivery.text is not None
        else None,
        "answer": asdict(answer) if accepted and answer is not None else None,
    }
    if evidence:
        with (archive / "evidence.bin").open("xb") as handle:
            handle.write(evidence)
    write_json(archive / "receipt.json", receipt)
    return receipt


def run_batch(
    channel: Channel,
    jobs: list[dict],
    output: Path,
    *,
    workers_per_model: int = 4,
    prior_ids=(),
    needs_thinking: bool = True,
) -> dict:
    """Run every job with a per-model worker limit and write ledgers plus a summary under `output`.

    Each job holds `slot_id`, `model`, `body` and `reader`. `output` must not
    exist. Every job ends in `terminal.jsonl` exactly once: with a receipt, or
    as `not_sent` when a stop rule prevented it. Returns the summary that is
    also written to `complete.json`.
    """
    if not 1 <= workers_per_model <= 8:
        raise ValueError("workers_per_model must be between 1 and 8")
    slot_ids = [job["slot_id"] for job in jobs]
    if len(set(slot_ids)) != len(slot_ids):
        raise ValueError("slot_id must be unique")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    write_json(
        output / "start.json", {"planned": len(jobs), "workers_per_model": workers_per_model}
    )
    gate = DeliveryGate(prior_ids, enforce_run_thresholds=True)
    backlogs: dict[str, deque] = defaultdict(deque)
    for job in jobs:
        backlogs[job["model"]].append(job)
    collecting: Counter = Counter()
    counts: Counter = Counter()
    stopped: dict[str, str | None] = {}
    with (
        (output / "terminal.jsonl").open("x", encoding="utf-8", newline="\n") as ledger,
        (output / "launched.jsonl").open("x", encoding="utf-8", newline="\n") as launched,
        ThreadPoolExecutor(max_workers=len(backlogs) * workers_per_model) as pool,
    ):
        pending = {}
        while pending or any(backlogs.values()):
            for model, backlog in backlogs.items():
                while (
                    backlog
                    and collecting[model] < workers_per_model
                    and gate.dispatch_allowed(model)
                ):
                    job = backlog.popleft()
                    append_record(launched, {"slot_id": job["slot_id"], "model": model})
                    future = pool.submit(
                        receive,
                        channel,
                        model,
                        job["body"],
                        gate,
                        job["reader"],
                        archive=output / "slots" / job["slot_id"],
                        needs_thinking=needs_thinking,
                    )
                    pending[future] = job
                    collecting[model] += 1
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                job = pending.pop(future)
                collecting[job["model"]] -= 1
                receipt = future.result()
                status = receipt["decision"]["status"]
                append_record(
                    ledger,
                    {
                        "slot_id": job["slot_id"],
                        "model": job["model"],
                        "terminal_status": status,
                        "receipt": receipt,
                    },
                )
                counts[status] += 1
                if receipt["decision"]["stop_all"] or receipt["decision"]["stop_model"]:
                    stopped[job["model"]] = receipt["decision"]["reason"]
        for backlog in backlogs.values():
            for job in backlog:
                append_record(
                    ledger,
                    {
                        "slot_id": job["slot_id"],
                        "model": job["model"],
                        "terminal_status": "not_sent",
                        "receipt": None,
                    },
                )
                counts["not_sent"] += 1
    if sum(counts.values()) != len(jobs):
        raise ValueError("The ledger does not reconcile all planned jobs")
    summary = {
        "planned": len(jobs),
        "sent": len(jobs) - counts["not_sent"],
        "terminal_states": dict(counts),
        "stopped_models": stopped,
    }
    write_json(output / "complete.json", summary)
    return summary
