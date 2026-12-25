"""Calls to SageMaker and Bedrock, with timeouts, one retry and safe error codes.

A call starts only if it can still time out before the Lambda itself does, so the
caller always gets an answer instead of a gateway error.
"""

import json
import random
import time
from collections import Counter

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .errors import DependencyError
from .prompt import SYSTEM

CONNECT_TIMEOUT = 2
PREDICT_TIMEOUT = 14  # leaves room for a serverless cold start
BEDROCK_TIMEOUT = 8
MARGIN_MS = 500
TRANSIENT = {
    "ThrottlingException",
    "ServiceUnavailableException",
    "InternalServerException",
    "ModelTimeoutException",
    "ModelNotReadyException",
}


def _client(service, read_timeout):
    # Retries are handled here, where the remaining time is known.
    return boto3.client(
        service,
        config=Config(
            connect_timeout=CONNECT_TIMEOUT,
            read_timeout=read_timeout,
            retries={"total_max_attempts": 1},
        ),
    )


def _call(function, code, timeout, remaining_ms, attempts=2, **kwargs):
    for attempt in range(1, attempts + 1):
        if remaining_ms() < (CONNECT_TIMEOUT + timeout) * 1000 + MARGIN_MS:
            raise DependencyError(f"{code}_deadline")
        try:
            return function(**kwargs)
        except ClientError as error:
            transient = error.response.get("Error", {}).get("Code") in TRANSIENT
        except BotoCoreError:  # timeouts and connection errors
            transient = True
        if not transient or attempt == attempts:
            raise DependencyError(f"{code}_unavailable")
        time.sleep(random.uniform(0.1, 0.4))


class FailureRiskModel:
    def __init__(self, endpoint, client=None):
        self.endpoint = endpoint
        self.client = client or _client("sagemaker-runtime", PREDICT_TIMEOUT)

    def predict(self, reading, remaining_ms):
        response = _call(
            self.client.invoke_endpoint,
            "prediction",
            PREDICT_TIMEOUT,
            remaining_ms,
            attempts=1,
            EndpointName=self.endpoint,
            ContentType="application/json",
            Body=json.dumps({"instances": [reading]}),
        )
        try:
            result = json.loads(response["Body"].read())["predictions"][0]
            probability, will_fail = result["failure_probability"], result["will_fail"]
            if not 0 <= probability <= 1 or not isinstance(will_fail, bool):
                raise ValueError
            return {
                "failure_probability": probability,
                "will_fail": will_fail,
                "threshold": result["threshold"],
                "model_variant": response["InvokedProductionVariant"],
            }
        except (ValueError, KeyError, IndexError, TypeError, BotoCoreError):
            raise DependencyError("prediction_invalid") from None


class WorkOrderModel:
    """Foundation model plus guardrail. Create one per request."""

    def __init__(self, model_id, guardrail_id, guardrail_version, remaining_ms, client=None):
        self.model_id = model_id
        self.guardrail_id = guardrail_id
        self.guardrail_version = guardrail_version
        self.remaining_ms = remaining_ms
        self.client = client or bedrock_client()

    def screen_input(self, text):
        """Mask remaining PII and stop unsafe requests before the model sees the text."""
        result = _call(
            self.client.apply_guardrail,
            "guardrail",
            BEDROCK_TIMEOUT,
            self.remaining_ms,
            guardrailIdentifier=self.guardrail_id,
            guardrailVersion=self.guardrail_version,
            source="INPUT",
            content=[{"text": {"text": text}}],
        )
        if result["action"] != "GUARDRAIL_INTERVENED":
            return text, Counter()
        blocked, masked = _read_assessments(result.get("assessments", []))
        if blocked or not masked or not result.get("outputs"):
            raise DependencyError("input_blocked_by_guardrail")
        return result["outputs"][0]["text"], masked

    def generate(self, messages):
        result = _call(
            self.client.converse,
            "foundation_model",
            BEDROCK_TIMEOUT,
            self.remaining_ms,
            modelId=self.model_id,
            system=[{"text": SYSTEM}],
            messages=messages,
            inferenceConfig={"maxTokens": 900, "temperature": 0},
            # The trace tells masking apart from blocking. It holds original
            # values, so it is read here and never logged or returned.
            guardrailConfig={
                "guardrailIdentifier": self.guardrail_id,
                "guardrailVersion": self.guardrail_version,
                "trace": "enabled",
            },
        )
        reason = result.get("stopReason")
        if reason == "guardrail_intervened":
            trace = result.get("trace", {}).get("guardrail", {})
            found = list(trace.get("inputAssessment", {}).values())
            for group in trace.get("outputAssessments", {}).values():
                found.extend(group)
            blocked, masked = _read_assessments(found)
            if blocked or not masked:
                raise DependencyError("output_blocked_by_guardrail")
        elif reason != "end_turn":
            raise DependencyError("foundation_model_incomplete")
        try:
            blocks = result["output"]["message"]["content"]
            return "".join(b["text"] for b in blocks if "text" in b)
        except (KeyError, TypeError):
            raise DependencyError("foundation_model_invalid") from None


def bedrock_client():
    return _client("bedrock-runtime", BEDROCK_TIMEOUT)


def _read_assessments(assessments):
    """Return (blocked, Counter of masked types). Matched values are not read."""
    blocked, masked = False, Counter()

    def walk(node):
        nonlocal blocked
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if node.get("action") == "BLOCKED":
                blocked = True
            elif node.get("action") == "ANONYMIZED":
                masked[node.get("type") or node.get("name") or "OTHER"] += 1
            for value in node.values():
                walk(value)

    walk(assessments)
    return blocked, masked
