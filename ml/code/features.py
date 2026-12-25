"""Feature definitions shared by training, evaluation and inference.

This file is packed into the model artifact, so the endpoint always computes
features with the same code the model was trained with (no training/serving skew).
Kept compatible with the Python and pandas versions in the SageMaker
scikit-learn 1.2-1 container.
"""

import math

import pandas as pd

# Raw inputs, in the names used by the API and the endpoint.
RAW_COLUMNS = [
    "product_type",
    "air_temperature_k",
    "process_temperature_k",
    "rotational_speed_rpm",
    "torque_nm",
    "tool_wear_min",
]
TARGET = "machine_failure"
PRODUCT_TYPE_CODES = {"L": 0, "M": 1, "H": 2}
FEATURE_COLUMNS = [
    "product_type_code",
    "air_temperature_k",
    "process_temperature_k",
    "rotational_speed_rpm",
    "torque_nm",
    "tool_wear_min",
    "temperature_difference_k",
    "mechanical_power_w",
    "wear_torque",
]


def build_features(raw):
    """Turn a DataFrame with RAW_COLUMNS into the model's feature matrix."""
    missing = [c for c in RAW_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError("missing input columns: {}".format(missing))
    codes = raw["product_type"].map(PRODUCT_TYPE_CODES)
    if codes.isnull().any():
        raise ValueError("product_type must be one of L, M, H")

    out = pd.DataFrame(index=raw.index)
    out["product_type_code"] = codes.astype(int)
    for column in RAW_COLUMNS[1:]:
        out[column] = raw[column].astype(float)
    if out.isnull().values.any():
        raise ValueError("sensor values must not be empty")

    out["temperature_difference_k"] = out["process_temperature_k"] - out["air_temperature_k"]
    out["mechanical_power_w"] = out["torque_nm"] * out["rotational_speed_rpm"] * 2 * math.pi / 60
    out["wear_torque"] = out["torque_nm"] * out["tool_wear_min"]
    return out[FEATURE_COLUMNS]
