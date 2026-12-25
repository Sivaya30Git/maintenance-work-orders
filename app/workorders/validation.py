"""Strict validation of the API request and of the foundation model's output."""

import json
import re

from .errors import OutputRejected, RequestError

MACHINE_ID = re.compile(r"[A-Z]{2,5}-\d{2,4}")
# Physical limits: wide enough for faults, narrow enough to stop unit mix-ups.
SENSOR_LIMITS = {
    "air_temperature_k": (250, 350),
    "process_temperature_k": (250, 400),
    "rotational_speed_rpm": (0, 5000),
    "torque_nm": (0, 150),
    "tool_wear_min": (0, 500),
}
REQUEST_FIELDS = {"machine_id", "operator_name", "operator_notes", "reading"}

WORK_ORDER_FIELDS = {
    "machine_id",
    "priority",
    "title",
    "summary",
    "recommended_checks",
    "safety_precautions",
}
# A measurement is a number followed by a unit used in this domain.
MEASUREMENT = re.compile(
    r"(?<![\w.-])(\d+(?:\.\d+)?)\s*"
    r"(?:°\s?[CFK]\b|%|(?:K|C|kelvin|celsius|rpm|Nm|N·m|min|mins|minutes?|hours?|hrs?|bar|psi|mm|V|A|kW|W)\b)",
    re.IGNORECASE,
)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_request(body):
    """Return a clean request. Messages name the field but never repeat its value."""
    if not isinstance(body, dict):
        raise RequestError("body must be a JSON object")
    if set(body) != REQUEST_FIELDS:
        raise RequestError("body must contain exactly: " + ", ".join(sorted(REQUEST_FIELDS)))
    if not isinstance(body["machine_id"], str) or not MACHINE_ID.fullmatch(body["machine_id"]):
        raise RequestError("machine_id must look like CNC-07")
    for field, limit in (("operator_name", 80), ("operator_notes", 1000)):
        if not isinstance(body[field], str) or not 1 <= len(body[field].strip()) <= limit:
            raise RequestError(f"{field} must be text of 1 to {limit} characters")

    reading = body["reading"]
    if not isinstance(reading, dict) or set(reading) != {"product_type", *SENSOR_LIMITS}:
        raise RequestError("reading must contain product_type and the five sensor values")
    if reading["product_type"] not in ("L", "M", "H"):
        raise RequestError("product_type must be L, M or H")
    for field, (low, high) in SENSOR_LIMITS.items():
        # Written so that NaN fails too.
        if not _is_number(reading[field]) or not low <= reading[field] <= high:
            raise RequestError(f"{field} must be a number from {low} to {high}")
    return body


def parse_work_order(text, machine_id, priority, allowed_text):
    """Parse and check the model's reply, or raise OutputRejected.

    allowed_text is everything the model was shown. Any measurement in the reply
    that does not appear there was invented.
    """
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        order = json.loads(fenced.group(1) if fenced else text)
    except ValueError:
        raise OutputRejected("invalid_json", "reply was not a single JSON object") from None

    if not isinstance(order, dict) or set(order) != WORK_ORDER_FIELDS:
        raise OutputRejected(
            "schema_mismatch", "use exactly these keys: " + ", ".join(sorted(WORK_ORDER_FIELDS))
        )
    if order["machine_id"] != machine_id:
        raise OutputRejected("wrong_machine", f"machine_id must be {machine_id}")
    if order["priority"] != priority:
        raise OutputRejected("wrong_priority", f"priority must be {priority}")
    for field, limit in (("title", 120), ("summary", 700)):
        if not isinstance(order[field], str) or not 1 <= len(order[field].strip()) <= limit:
            raise OutputRejected("schema_mismatch", f"{field} must be 1 to {limit} characters")
    for field, most in (("recommended_checks", 6), ("safety_precautions", 5)):
        items = order[field]
        if (
            not isinstance(items, list)
            or not 1 <= len(items) <= most
            or not all(isinstance(i, str) and 1 <= len(i.strip()) <= 250 for i in items)
        ):
            raise OutputRejected("schema_mismatch", f"{field} must be 1 to {most} short strings")

    known = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", allowed_text)}
    for value in MEASUREMENT.findall(" \n ".join(all_text(order))):
        if float(value) not in known:
            raise OutputRejected(
                "ungrounded_measurement", "do not state measurements that were not supplied"
            )
    return order


def all_text(order):
    return [
        order["title"],
        order["summary"],
        *order["recommended_checks"],
        *order["safety_precautions"],
    ]
