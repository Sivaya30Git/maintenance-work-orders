"""Clean the AI4I 2020 data and create stratified train/validation/test files."""

import argparse
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

SEED = 42
RENAME = {
    "Type": "product_type",
    "Air temperature [K]": "air_temperature_k",
    "Process temperature [K]": "process_temperature_k",
    "Rotational speed [rpm]": "rotational_speed_rpm",
    "Torque [Nm]": "torque_nm",
    "Tool wear [min]": "tool_wear_min",
    "Machine failure": "machine_failure",
}
# Deliberately not carried forward:
#   TWF, HDF, PWF, OSF, RNF - the failure modes that define the label (leakage)
#   UDI, Product ID         - identifiers with no predictive meaning


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="/opt/ml/processing/raw")
    parser.add_argument("--output", default="/opt/ml/processing/output")
    args = parser.parse_args()

    # The source file starts with a byte-order mark, hence utf-8-sig.
    data = pd.read_csv(Path(args.input) / "ai4i2020.csv", encoding="utf-8-sig")
    missing = [c for c in RENAME if c not in data.columns]
    if missing:
        raise SystemExit("input data is missing columns: {}".format(missing))
    data = data[list(RENAME)].rename(columns=RENAME)
    if data.isnull().values.any():
        raise SystemExit("input data contains empty values")
    if set(data["machine_failure"].unique()) != {0, 1}:
        raise SystemExit("target must contain both 0 and 1")

    # 60 / 20 / 20, keeping the ~3.4% failure rate in every split.
    rest, test = train_test_split(
        data, test_size=0.2, stratify=data["machine_failure"], random_state=SEED
    )
    train, validation = train_test_split(
        rest, test_size=0.25, stratify=rest["machine_failure"], random_state=SEED
    )
    for name, frame in (("train", train), ("validation", validation), ("test", test)):
        folder = Path(args.output) / name
        folder.mkdir(parents=True, exist_ok=True)
        frame.to_csv(str(folder / "{}.csv".format(name)), index=False)
        print("{}: {} rows, {} failures".format(name, len(frame), frame["machine_failure"].sum()))


if __name__ == "__main__":
    main()
