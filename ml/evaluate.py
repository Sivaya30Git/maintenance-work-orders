"""Score the trained model on the held-out test set and write evaluation.json.

This step only measures. The pass/fail decision belongs to the gate, which
compares these numbers with config/release_criteria.json.
"""

import argparse
import json
import sys
import tarfile
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    precision_score,
    recall_score,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="/opt/ml/processing/model")
    parser.add_argument("--test", default="/opt/ml/processing/test")
    parser.add_argument("--output", default="/opt/ml/processing/evaluation")
    args = parser.parse_args()

    model_dir = Path(args.model)
    archive = model_dir / "model.tar.gz"
    if archive.exists():  # written by our own training job
        with tarfile.open(str(archive)) as tar:
            tar.extractall(path=str(model_dir))
    # Use the feature code shipped with this model, exactly as the endpoint will.
    sys.path.insert(0, str(model_dir / "code"))
    from features import TARGET, build_features

    model = joblib.load(str(model_dir / "model.joblib"))
    metadata = json.loads((model_dir / "metadata.json").read_text())
    test = pd.read_csv(Path(args.test) / "test.csv")
    y_true = test[TARGET]
    scores = model.predict_proba(build_features(test))[:, 1]
    y_pred = (scores >= metadata["threshold"]).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    metrics = {
        "recall": recall_score(y_true, y_pred, zero_division=0),
        "precision": precision_score(y_true, y_pred, zero_division=0),
        "pr_auc": average_precision_score(y_true, scores),
        "accuracy": accuracy_score(y_true, y_pred),  # reported, never gated
        "test_failures": int(y_true.sum()),
    }
    report = {
        "binary_classification_metrics": {
            k: {"value": round(float(v), 4), "standard_deviation": "NaN"}
            for k, v in metrics.items()
        },
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "algorithm": metadata["algorithm"],
        "threshold": metadata["threshold"],
    }
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "evaluation.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
