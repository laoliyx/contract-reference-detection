"""Send request bodies through a channel and write one receipt per call, then per batch.

Nothing here knows a prompt or a provider. A job carries a request body and
the answer reader its profile named. Before anything is sent the body is
validated against the owner's rules: a positive integer `max_tokens` and no
tools. The body is archived before the call; the reply is classified with the
gate and the reader; the receipt is written after it. A failing call of any
kind becomes a receipt with `failure` set. Only a keyboard interrupt or a
system exit propagates.
"""

import json
import re
from collections import Counter, defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError

from ..detection.answer import Answer
from ..detection.request import Request
from ..hashing import digest
from .channel import Channel
from .delivery import Decision, Delivery, DeliveryGate
from .transport import UnknownEvidence, redacted_evidence

SLOT_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9_-])?\Z")
SLOT_ID_MAX = 64
RESERVED_NAMES = frozenset(
    [
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
    ]
    + [f"LPT{i}" for i in range(1, 10)]
)


def valid_slot_id(slot_id) -> bool:
    """Return True when `slot_id` is a safe directory name on every platform.

    A plain name of up to 64 characters: letters, digits, `_`, `-`, `.`; it may
    not start or end with a dot, contain `..`, or have a Windows device name
    such as `NUL` or `COM1` as its stem before the first dot (case-insensitive).
    """
    return (
        isinstance(slot_id, str)
        and len(slot_id) <= SLOT_ID_MAX
        and bool(SLOT_ID.fullmatch(slot_id))
        and ".." not in slot_id
        and slot_id.upper().split(".", 1)[0] not in RESERVED_NAMES
    )


def write_json(path: Path, data) -> None:
    """Write a new JSON record and refuse to overwrite.

    The bytes are produced before the file is opened, so a value that cannot
    be serialised (TypeError or ValueError) or encoded (UnicodeEncodeError)
    raises and leaves no file behind. FileExistsError when the file exists.
    """
    data = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with path.open("xb") as handle:
        handle.write(data)


def append_record(handle, row) -> None:
    """Write one JSON line to a ledger and flush it, so finished rows survive a crash."""
    handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    handle.flush()


def validate_body(body) -> None:
    """Raise ValueError unless `body` may go on the wire under the owner's rules.

    A body is an object with a non-empty string `model`, a positive integer
    `max_tokens` (a bool does not count; the batch plan supplies the model's
    registered maximum, this function checks presence and sign only), no
    `tools` or an empty list, and `messages` as a list or `system` as a string
    when present.
    """
    if not isinstance(body, dict):
        raise ValueError("Request body must be an object")
    model = body.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("Request body needs a model name")
    limit = body.get("max_tokens")
    if type(limit) is not int or limit <= 0:
        raise ValueError("max_tokens must be a positive integer: the model's registered maximum")
    if body.get("tools", []) != []:
        raise ValueError("Request body must not carry tools")
    if "messages" in body and not isinstance(body["messages"], list):
        raise ValueError("messages must be a list")
    if "system" in body and not isinstance(body["system"], str):
        raise ValueError("system must be a string")


def payload(model: str, request: Request, parameters: dict) -> dict:
    """Return the API body: model, the text on the profile's channel, parameters, no tools.

    Raises ValueError when `parameters` is not an object, overrides model,
    system, messages or tools, or when the resulting body fails `validate_body`
    (`max_tokens` is therefore required).
    """
    if not isinstance(parameters, dict):
        raise ValueError("parameters must be an object")
    if set(parameters) & {"model", "system", "messages", "tools"}:
        raise ValueError("Model parameters cannot override request fields")
    base = parameters | {"model": model, "tools": []}
    if request.channel == "system":
        body = base | {"system": request.text, "messages": []}
    else:
        body = base | {"system": "", "messages": [{"role": "user", "content": request.text}]}
    validate_body(body)
    return body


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
    """Validate the body, then run `_receive`; a failure after validation becomes a failed receipt.

    The failed receipt says whether the call had already reached the channel,
    so a run never counts a made call as not sent. A body that fails
    `validate_body` raises ValueError before anything is written.
    """
    validate_body(body)
    state = {"reached": False}
    try:
        return _receive(
            channel,
            model,
            body,
            gate,
            reader,
            archive=archive,
            needs_thinking=needs_thinking,
            state=state,
        )
    except Exception as error:
        return _failed_receipt(error, reached=state["reached"])


def _receive(
    channel: Channel,
    model: str,
    body: dict,
    gate: DeliveryGate,
    reader,
    *,
    archive: Path,
    needs_thinking: bool,
    state: dict,
) -> dict:
    """Send one body (archived first), parse the reply with `reader`, return the receipt.

    The body is validated before anything is written, `request_body.json` is
    written before the call and never overwritten, `receipt.json` follows the
    call, and `evidence.bin` is written last and only after redaction. Any
    exception from the channel or from evidence handling becomes a receipt
    `failure` is the first failure and `failures` lists them all, each with its
    stage (`generate`, `reader`, `gate`, `evidence`) and type; evidence of an
    unknown shape is recorded as `UnknownShape` and not written; raw evidence
    is never written unredacted. `reached_channel` is True once the call was
    handed to the channel. A reader or gate exception also stops the batch,
    because it is not a provider failure.
    """
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    write_json(archive / "request_body.json", body)
    started = datetime.now(timezone.utc).isoformat()
    failures: list[dict] = []
    raw_evidence = b""
    metadata: dict = {}
    delivery = Delivery(None, None, None, False, None)
    reached_channel = False
    try:
        reached_channel = state["reached"] = True
        delivery, raw_evidence, metadata = channel.generate(body)
    except Exception as error:
        entry = {"stage": "generate", "type": type(error).__name__}
        if isinstance(error, HTTPError):
            entry["http_status"] = error.code
        failures.append(entry)
    reader_error = None
    try:
        answer: Answer | None = reader(delivery.text) if delivery.text is not None else None
    except Exception as error:
        answer = None
        reader_error = type(error).__name__
        failures.append({"stage": "reader", "type": reader_error})
    readable = answer is not None and answer.verdict is not None
    try:
        decision = gate.check(model, needs_thinking, delivery, lambda _text: readable)
    except Exception as error:
        failures.append({"stage": "gate", "type": type(error).__name__})
        decision = Decision("failed", type(error).__name__, stop_all=True)
    if reader_error:
        decision = Decision("failed", reader_error, stop_all=True)
    evidence = b""
    if raw_evidence:
        try:
            evidence, _, _ = redacted_evidence(raw_evidence)
        except UnknownEvidence:
            failures.append({"stage": "evidence", "type": "UnknownShape"})
        except Exception as error:
            failures.append({"stage": "evidence", "type": type(error).__name__})
    failure = failures[0] if failures else None
    accepted = decision.status == "ok"
    text = delivery.text
    answer_sha = sha256(text.encode()).hexdigest() if text is not None else None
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
        "failures": failures,
        "reached_channel": reached_channel,
        "decision": asdict(decision),
        "answer_text_sha256": answer_sha,
        "answer": asdict(answer) if accepted and answer is not None else None,
    }
    write_json(archive / "receipt.json", receipt)
    if evidence:
        with (archive / "evidence.bin").open("xb") as handle:
            handle.write(evidence)
    return receipt


def _failed_receipt(error: Exception, *, reached: bool = False) -> dict:
    """Return the receipt for a runner-stage exception; it stops the batch.

    `reached` says whether the call had already been handed to the channel.
    """
    kind = type(error).__name__
    decision = {"status": "failed", "reason": kind, "stop_all": True, "stop_model": False}
    return {
        "decision": decision,
        "failure": {"stage": "runner", "type": kind},
        "failures": [{"stage": "runner", "type": kind}],
        "reached_channel": reached,
    }


def run_batch(
    channel: Channel,
    jobs: list[dict],
    output: Path,
    *,
    workers_per_model: int = 4,
    prior_ids=(),
    needs_thinking: bool = True,
) -> dict:
    """Run every job with a per-model worker limit and write ledgers plus a summary.

    Each job holds `slot_id`, `model`, `body` and `reader`. Everything is
    validated before `output` is created: at least one job, an integer worker
    limit from 1 to 8, slot ids that are safe directory names and unique
    ignoring case, and bodies that pass `validate_body`. Every job ends in
    `terminal.jsonl` exactly once: with a receipt, or as `not_sent` when a stop
    rule prevented it. `sent` counts the jobs that reached the channel.
    Returns the summary also written to `complete.json`.
    """
    if not jobs:
        raise ValueError("A batch needs at least one job")
    if type(workers_per_model) is not int or not 1 <= workers_per_model <= 8:
        raise ValueError("workers_per_model must be an integer from 1 to 8")
    slot_ids = [job["slot_id"] for job in jobs]
    for slot_id in slot_ids:
        if not valid_slot_id(slot_id):
            raise ValueError(f"slot_id {slot_id!r} must be a plain, non-reserved name")
    folded = [slot_id.casefold() for slot_id in slot_ids]
    if len(set(folded)) != len(folded):
        raise ValueError("slot_id must be unique ignoring case")
    for job in jobs:
        validate_body(job["body"])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    start = {"planned": len(jobs), "workers_per_model": workers_per_model}
    write_json(output / "start.json", start)
    gate = DeliveryGate(prior_ids, enforce_run_thresholds=True)
    backlogs: dict[str, deque] = defaultdict(deque)
    for job in jobs:
        backlogs[job["model"]].append(job)
    collecting: Counter = Counter()
    counts: Counter = Counter()
    stopped: dict[str, str | None] = {}
    stop_all_reason: str | None = None
    halted = False
    reached = 0
    with (
        (output / "terminal.jsonl").open("x", encoding="utf-8", newline="\n") as ledger,
        (output / "launched.jsonl").open("x", encoding="utf-8", newline="\n") as launched,
        ThreadPoolExecutor(max_workers=len(backlogs) * workers_per_model) as pool,
    ):
        pending = {}
        while pending or any(backlogs.values()):
            for model, backlog in backlogs.items():
                room = collecting[model] < workers_per_model
                while backlog and room and not halted and gate.dispatch_allowed(model):
                    job = backlog.popleft()
                    append_record(launched, {"slot_id": job["slot_id"], "model": model})
                    archive = output / "slots" / job["slot_id"]
                    future = pool.submit(
                        receive,
                        channel,
                        model,
                        job["body"],
                        gate,
                        job["reader"],
                        archive=archive,
                        needs_thinking=needs_thinking,
                    )
                    pending[future] = job
                    collecting[model] += 1
                    room = collecting[model] < workers_per_model
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                job = pending.pop(future)
                collecting[job["model"]] -= 1
                try:
                    receipt = future.result()
                except Exception as error:
                    receipt = _failed_receipt(error)
                status = receipt["decision"]["status"]
                row = {"slot_id": job["slot_id"], "model": job["model"], "terminal_status": status}
                append_record(ledger, row | {"receipt": receipt})
                counts[status] += 1
                if receipt.get("reached_channel"):
                    reached += 1
                if receipt["decision"]["stop_all"]:
                    halted = True
                    stop_all_reason = receipt["decision"]["reason"]
                if receipt["decision"]["stop_all"] or receipt["decision"]["stop_model"]:
                    stopped[job["model"]] = receipt["decision"]["reason"]
        for model, backlog in backlogs.items():
            for job in backlog:
                row = {"slot_id": job["slot_id"], "model": model, "terminal_status": "not_sent"}
                append_record(ledger, row | {"receipt": None})
                counts["not_sent"] += 1
                if halted:
                    stopped.setdefault(model, stop_all_reason)
    if sum(counts.values()) != len(jobs):
        raise ValueError("The ledger does not reconcile all planned jobs")
    summary = {
        "planned": len(jobs),
        "sent": reached,
        "terminal_states": dict(counts),
        "stopped_models": stopped,
    }
    write_json(output / "complete.json", summary)
    return summary
