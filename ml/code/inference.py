"""Serving code for the SageMaker scikit-learn container.

Request:  {"instances": [{<RAW_COLUMNS>}, ...]}
Response: {"predictions": [{"failure_probability", "will_fail", "threshold"}, ...]}
"""

import json
from pathlib import Path

import joblib
import pandas as pd
from features import RAW_COLUMNS, build_features

MAX_INSTANCES = 100


def model_fn(model_dir):
    model_dir = Path(model_dir)
    return {
        "model": joblib.load(str(model_dir / "model.joblib")),
        "metadata": json.loads((model_dir / "metadata.json").read_text()),
    }


def input_fn(body, content_type):
    if content_type.split(";")[0].strip() != "application/json":
        raise ValueError("content type must be application/json")
    instances = json.loads(body).get("instances")
    if not isinstance(instances, list) or not 1 <= len(instances) <= MAX_INSTANCES:
        raise ValueError("instances must be a list of 1 to {} records".format(MAX_INSTANCES))
    return pd.DataFrame(instances, columns=RAW_COLUMNS)


def predict_fn(raw, bundle):
    threshold = bundle["metadata"]["threshold"]
    scores = bundle["model"].predict_proba(build_features(raw))[:, 1]
    return [
        {
            "failure_probability": round(float(s), 4),
            "will_fail": bool(s >= threshold),
            "threshold": round(threshold, 4),
        }
        for s in scores
    ]


def output_fn(predictions, accept):
    return json.dumps({"predictions": predictions}), "application/json"
