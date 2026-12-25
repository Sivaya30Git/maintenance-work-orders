"""The workflow: validate -> predict -> mask -> draft -> check -> hand to a planner."""

from . import pii, prompt, safety
from .errors import DependencyError, OutputRejected
from .fallback import template_work_order
from .validation import all_text, parse_work_order, validate_request

URGENT_PROBABILITY = 0.8
MAX_DRAFTS = 2


def priority_for(probability):
    """Priority is a business rule, never the foundation model's choice."""
    return "P1" if probability >= URGENT_PROBABILITY else "P2"


def _draft(request, priority, model):
    """Return (work order, masking counts) or raise."""
    names = [request["operator_name"]]
    masked, counts = pii.mask(request["operator_notes"], names)
    # Second layer. If it cannot run, the notes are not sent to the model at all.
    masked, guardrail_counts = model.screen_input(masked)
    counts.update(guardrail_counts)

    correction = None
    for attempt in range(1, MAX_DRAFTS + 1):
        text = model.generate(prompt.messages(request, priority, masked, correction))
        try:
            order = parse_work_order(
                text,
                request["machine_id"],
                priority,
                allowed_text=prompt.facts(request, priority) + masked,
            )
            safety.check_work_order(order)
            if any(pii.contains_pii(t, names) for t in all_text(order)):
                raise OutputRejected("pii_in_output", retryable=False)
            return order, counts
        except OutputRejected as error:
            if not error.retryable or attempt == MAX_DRAFTS:
                raise
            correction = error.detail


def create_work_order(body, predict, model):
    """Handle one request. Returns (response, log fields).

    predict(reading) and the methods of model raise DependencyError. A failed
    prediction is passed to the caller: a risk score must never be made up. A
    failed draft is not, because the template is a safe replacement.
    """
    request = validate_request(body)
    prediction = predict(request["reading"])
    response = {"machine_id": request["machine_id"], "prediction": prediction}
    log = {"model_variant": prediction["model_variant"], "will_fail": prediction["will_fail"]}

    if not prediction["will_fail"]:
        response.update(status="NO_ACTION", work_order=None)
        return response, {**log, "status": "NO_ACTION"}

    priority = priority_for(prediction["failure_probability"])
    reason, counts = None, {}
    try:
        order, counts = _draft(request, priority, model)
        source = "foundation_model"
    except (DependencyError, OutputRejected) as error:
        order = template_work_order(request["machine_id"], priority)
        source, reason = "template", error.code

    response.update(
        status="PENDING_PLANNER_REVIEW",
        work_order=order,
        draft_source=source,
        needs_manual_review=source == "template",
        fallback_reason=reason,
    )
    log.update(
        status=response["status"],
        draft_source=source,
        fallback_reason=reason,
        masked=dict(counts),  # types and counts only
    )
    return response, log
