"""Registration gate: compare an evaluation report with the release criteria.

The cloud pipeline applies the same criteria file through a ConditionStep
(ml/pipeline.py). This module runs the identical comparison locally; a test
checks that the two never drift apart.

    python ml/gate.py path/to/evaluation.json     # exit code 0 = pass, 1 = fail
"""

import json
import math
import sys
from pathlib import Path

CRITERIA_FILE = Path(__file__).resolve().parent.parent / "config" / "release_criteria.json"


def load_criteria(path=CRITERIA_FILE):
    return json.loads(Path(path).read_text())["minimum"]


def check(report, criteria):
    """Return a list of (metric, actual, minimum, passed). Missing metrics fail."""
    metrics = report.get("binary_classification_metrics", {})
    results = []
    for name, minimum in criteria.items():
        actual = metrics.get(name, {}).get("value")
        valid = isinstance(actual, (int, float)) and not math.isnan(actual)
        results.append((name, actual, minimum, bool(valid and actual >= minimum)))
    return results


def report_decision(report, criteria):
    results = check(report, criteria)
    for name, actual, minimum, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {name:<14} actual={actual}  minimum={minimum}")
    passed = all(r[3] for r in results)
    print(
        "GATE PASSED: model may be registered as PendingManualApproval"
        if passed
        else "GATE FAILED: model is NOT registered"
    )
    return passed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python ml/gate.py <evaluation.json>")
    ok = report_decision(json.loads(Path(sys.argv[1]).read_text()), load_criteria())
    sys.exit(0 if ok else 1)
