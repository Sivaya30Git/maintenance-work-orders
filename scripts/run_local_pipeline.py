"""Run the pipeline's own scripts locally, without AWS.

python scripts/run_local_pipeline.py                      # passes the gate
python scripts/run_local_pipeline.py --algorithm dummy    # must be rejected (exit code 1)
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
from gate import load_criteria, report_decision  # noqa: E402


def run(script, *args):
    print(f"\n== {script}", flush=True)
    subprocess.run([sys.executable, str(ROOT / script), *map(str, args)], check=True)


def run_pipeline(algorithm, work):
    work = Path(work)
    run("ml/preprocess.py", "--input", ROOT / "data" / "raw", "--output", work / "data")
    run(
        "ml/code/train.py",
        *("--algorithm", algorithm),
        *("--train", work / "data" / "train"),
        *("--validation", work / "data" / "validation"),
        *("--model-dir", work / "model"),
        *("--archive-dir", work / "archive"),
    )
    run(
        "ml/evaluate.py",
        *("--model", work / "archive"),  # the model.tar.gz, as in the cloud
        *("--test", work / "data" / "test"),
        *("--output", work / "evaluation"),
    )
    print("\n== registration gate", flush=True)
    report = json.loads((work / "evaluation" / "evaluation.json").read_text())
    return report_decision(report, load_criteria())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--algorithm", default="random_forest", choices=["random_forest", "dummy"])
    args = parser.parse_args()
    sys.exit(0 if run_pipeline(args.algorithm, ROOT / ".local" / args.algorithm) else 1)
