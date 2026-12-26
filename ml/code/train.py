"""Training entry point. Runs in a SageMaker processing job and locally.

--algorithm dummy trains a model that always predicts "no failure". It scores
about 97% accuracy but finds no failures, and exists to prove that the
registration gate rejects a bad model.
"""

import argparse
import json
import os
import shutil
import tarfile
from pathlib import Path

import joblib
import pandas as pd
import sklearn
from features import FEATURE_COLUMNS, TARGET, build_features
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import precision_recall_curve

SEED = 42


def make_model(algorithm):
    if algorithm == "random_forest":
        return RandomForestClassifier(
            n_estimators=300,
            min_samples_leaf=2,
            class_weight="balanced_subsample",
            random_state=SEED,
            n_jobs=-1,
        )
    if algorithm == "dummy":
        return DummyClassifier(strategy="most_frequent")
    raise ValueError("unknown algorithm: {}".format(algorithm))


def choose_threshold(y_true, scores):
    """Pick the threshold with the best F2 score on validation data.

    F2 weights recall above precision because a missed failure costs more
    than an unnecessary inspection.
    """
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    f2 = 5 * precision * recall / (4 * precision + recall + 1e-12)
    best = float(thresholds[f2[:-1].argmax()])
    # A constant scorer yields 0.0, which would flag every machine.
    return best if best > 0 else 0.5


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--algorithm", default="random_forest")
    parser.add_argument("--train", default=os.environ.get("SM_CHANNEL_TRAIN"))
    parser.add_argument("--validation", default=os.environ.get("SM_CHANNEL_VALIDATION"))
    parser.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR"))
    # Set when training runs as a processing job: writes model.tar.gz here,
    # the format the Model Registry and evaluate.py expect.
    parser.add_argument("--archive-dir")
    args, _ = parser.parse_known_args()

    train = pd.read_csv(Path(args.train) / "train.csv")
    validation = pd.read_csv(Path(args.validation) / "validation.csv")

    model = make_model(args.algorithm)
    model.fit(build_features(train), train[TARGET])
    scores = model.predict_proba(build_features(validation))[:, 1]
    threshold = choose_threshold(validation[TARGET], scores)

    model_dir = Path(args.model_dir)
    code_dir = model_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, str(model_dir / "model.joblib"))
    (model_dir / "metadata.json").write_text(
        json.dumps(
            {
                "algorithm": args.algorithm,
                "threshold": threshold,
                "features": FEATURE_COLUMNS,
                "sklearn_version": sklearn.__version__,
                "training_rows": int(len(train)),
            },
            indent=2,
        )
    )
    # Ship the serving code inside the artifact so each registered version is
    # self-contained. Rolling back restores model and code together.
    here = Path(__file__).resolve().parent
    for name in ("inference.py", "features.py"):
        shutil.copy(str(here / name), str(code_dir / name))
    if args.archive_dir:
        archive_dir = Path(args.archive_dir)
        archive_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(str(archive_dir / "model.tar.gz"), "w:gz") as tar:
            for item in model_dir.iterdir():
                tar.add(str(item), arcname=item.name)
    print("trained {} with threshold {:.4f}".format(args.algorithm, threshold))


if __name__ == "__main__":
    main()
