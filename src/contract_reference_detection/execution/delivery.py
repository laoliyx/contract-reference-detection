"""Decide what counts as one delivered answer, and when a model must stop.

A receipt is only a delivery when the provider said it completed, the response
identity is new, the stop reason is a normal one and the answer parsed. The
gate also carries the batch-level stop rules: a wrong model identity or a
repeated response id stops everything; repeated missing thinking, three
consecutive service failures or a truncation rate above 20 percent stop that
model. All state is guarded by a lock so worker threads can share one gate.
"""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock

SUCCESS_STOPS = {"end_turn", "stop", "stop_sequence"}
TRUNCATED_STOPS = {"max_tokens", "length"}


@dataclass(frozen=True)
class Delivery:
    """What the channel reports for one call after transport normalisation.

    `returned_model`, `response_id` and `stop_reason` come from the provider;
    `complete` is True only when the stream reached its end; `thinking_evidence`
    is True, False or None when unknown; `text` is the public answer text;
    `usage` holds the provider's token counts.
    """

    returned_model: str | None
    response_id: str | None
    stop_reason: str | None
    complete: bool
    thinking_evidence: bool | None
    text: str | None = None
    usage: dict | None = None


@dataclass(frozen=True)
class Decision:
    """The gate's verdict for one receipt: a status, an optional reason, and stop flags.

    `stop_all` halts the whole batch; `stop_model` halts further sends to that model.
    """

    status: str
    reason: str | None = None
    stop_all: bool = False
    stop_model: bool = False


class DeliveryGate:
    """Classify receipts and enforce the per-model stop rules across a batch."""

    def __init__(self, prior_ids=(), *, enforce_run_thresholds: bool = False):
        """Remember response ids seen before this run; optionally enable the run thresholds."""
        self._seen = set(prior_ids)
        self._missing: dict[str, int] = {}
        self._disabled: set[str] = set()
        self._fatal = False
        self._lock = Lock()
        self._enforce_run_thresholds = enforce_run_thresholds
        self._service_failures: dict[str, int] = {}
        self._terminal_counts: dict[str, int] = {}
        self._truncations: dict[str, int] = {}

    def dispatch_allowed(self, model: str) -> bool:
        """Return whether a new request to `model` may be sent under the current state."""
        with self._lock:
            return not self._fatal and model not in self._disabled

    def _terminal(
        self, model: str, status: str, reason=None, *, stop_model: bool = False
    ) -> Decision:
        """Count one terminal receipt for `model` and apply the run thresholds, under the lock.

        The archived rule counts every receipt that reaches this method,
        service failures and invalid outputs included, as the denominator of
        the truncation rate; identity mismatches and duplicate ids return
        before reaching it.
        """
        if self._enforce_run_thresholds:
            completed = self._terminal_counts.get(model, 0) + 1
            self._terminal_counts[model] = completed
            self._service_failures[model] = (
                self._service_failures.get(model, 0) + 1 if status == "service_failure" else 0
            )
            if self._service_failures[model] >= 3:
                reason = "consecutive_service_failures"
                stop_model = True
            if status == "truncated":
                truncations = self._truncations.get(model, 0) + 1
                self._truncations[model] = truncations
                if 5 * truncations > completed:
                    reason = "cumulative_truncation_rate_exceeded"
                    stop_model = True
        if stop_model:
            self._disabled.add(model)
        return Decision(status, reason, stop_model=stop_model)

    def check(
        self, expected: str, needs_thinking: bool, delivery: Delivery, parse: Callable[[str], bool]
    ) -> Decision:
        """Classify one receipt for model `expected` and update stop state in arrival order.

        `parse` returns True when the answer text holds a readable answer. Order of
        checks: model identity, duplicate response id, completeness, truncation,
        unexpected stop reason, missing thinking evidence, then the answer text.
        """
        with self._lock:
            if delivery.returned_model not in (None, expected) or (
                delivery.complete and delivery.returned_model != expected
            ):
                self._fatal = True
                return Decision("service_failure", "model_id_mismatch", stop_all=True)
            if delivery.response_id in self._seen:
                self._fatal = True
                return Decision("service_failure", "duplicate_response_id", stop_all=True)
            if delivery.response_id:
                self._seen.add(delivery.response_id)
            if not delivery.complete or not delivery.response_id:
                self._missing[expected] = 0
                return self._terminal(expected, "service_failure", "incomplete_provider_receipt")
            if delivery.stop_reason in TRUNCATED_STOPS:
                self._missing[expected] = 0
                return self._terminal(expected, "truncated", delivery.stop_reason)
            if delivery.stop_reason not in SUCCESS_STOPS:
                self._missing[expected] = 0
                return self._terminal(expected, "service_failure", "unexpected_terminal_state")
            if needs_thinking and delivery.thinking_evidence is not True:
                misses = self._missing.get(expected, 0) + 1
                self._missing[expected] = misses
                return self._terminal(
                    expected, "invalid_output", "thinking_evidence_missing", stop_model=misses >= 3
                )
            self._missing[expected] = 0
            self._terminal(expected, "ok")
        if delivery.text is None or not parse(delivery.text):
            return Decision("invalid_output", "answer_format_or_schema")
        return Decision("ok")
