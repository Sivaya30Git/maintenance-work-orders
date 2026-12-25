"""Lambda entry point behind an IAM-authenticated HTTP API."""

import base64
import json
import os

from workorders.aws import FailureRiskModel, WorkOrderModel, bedrock_client
from workorders.errors import DependencyError, RequestError
from workorders.service import create_work_order

_clients = {}


def _risk_model():
    if "risk" not in _clients:
        _clients["risk"] = FailureRiskModel(os.environ["ENDPOINT_NAME"])
    return _clients["risk"]


def _bedrock():
    if "bedrock" not in _clients:
        _clients["bedrock"] = bedrock_client()
    return _clients["bedrock"]


def _reply(status, body, request_id, log):
    # Metadata only: no names, notes, prompts or generated text.
    print(json.dumps({"request_id": request_id, "http_status": status, **log}))
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps({"request_id": request_id, **body}),
    }


def lambda_handler(event, context):
    request_id = context.aws_request_id
    remaining_ms = context.get_remaining_time_in_millis
    try:
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw)
        try:
            body = json.loads(raw)
        except ValueError:
            raise RequestError("body must be valid JSON") from None
        response, log = create_work_order(
            body,
            predict=lambda reading: _risk_model().predict(reading, remaining_ms),
            model=WorkOrderModel(
                os.environ["FM_MODEL_ID"],
                os.environ["GUARDRAIL_ID"],
                os.environ["GUARDRAIL_VERSION"],
                remaining_ms,
                client=_bedrock(),
            ),
        )
        return _reply(200, response, request_id, log)
    except RequestError as error:
        return _reply(400, {"error": str(error)}, request_id, {"error": "invalid_request"})
    except DependencyError as error:
        # Only prediction failures reach this point. No score is invented.
        return _reply(
            503,
            {
                "error": "The risk prediction is unavailable. Follow the manual inspection "
                "procedure for this machine and try again later.",
                "needs_manual_review": True,
            },
            request_id,
            {"error": error.code},
        )
    except Exception as error:  # last line of defence: no internals reach the caller
        return _reply(
            500,
            {"error": "Unexpected error. Treat this machine as not assessed."},
            request_id,
            {"error": "unexpected", "type": type(error).__name__},
        )
