"""Pipeline, gate, registry and deployment rules."""

import io
import json
from pathlib import Path
from unittest.mock import MagicMock

import deploy_endpoint
import gate
import inference
import pandas as pd
import pytest
import registry
from run_local_pipeline import run_pipeline

ROOT = Path(__file__).resolve().parent.parent
SMOKE = json.loads((ROOT / "config" / "smoke_tests.json").read_text())


@pytest.fixture(scope="session")
def good_model(tmp_path_factory):
    work = tmp_path_factory.mktemp("good")
    assert run_pipeline("random_forest", work) is True
    return work


def test_gate_rejects_weak_model_despite_high_accuracy(tmp_path):
    assert run_pipeline("dummy", tmp_path) is False
    report = json.loads((tmp_path / "evaluation" / "evaluation.json").read_text())
    metrics = report["binary_classification_metrics"]
    assert metrics["accuracy"]["value"] > 0.95
    assert metrics["recall"]["value"] == 0


def test_gate_fails_closed_on_missing_or_nan_metrics():
    criteria = {"recall": 0.5}
    nan = {"binary_classification_metrics": {"recall": {"value": float("nan")}}}
    assert gate.report_decision({}, criteria) is False
    assert gate.report_decision(nan, criteria) is False


def test_no_leakage_columns_reach_training(good_model):
    columns = set(pd.read_csv(good_model / "data" / "train" / "train.csv").columns)
    assert columns.isdisjoint({"TWF", "HDF", "PWF", "OSF", "RNF", "UDI", "Product ID"})


def test_serving_code_passes_the_deployment_smoke_tests(good_model):
    bundle = inference.model_fn(good_model / "model")
    for case in SMOKE:
        raw = inference.input_fn(json.dumps({"instances": [case["reading"]]}), "application/json")
        body, _ = inference.output_fn(inference.predict_fn(raw, bundle), "application/json")
        prediction = json.loads(body)["predictions"][0]
        assert prediction["will_fail"] is case["expected_will_fail"], case["name"]


def test_cloud_pipeline_uses_the_same_criteria_and_manual_approval():
    pytest.importorskip("sagemaker")
    from pipeline import build_pipeline
    from sagemaker.workflow.pipeline_context import PipelineSession

    boto = MagicMock()
    boto.region_name = "us-east-1"
    session = PipelineSession(boto_session=boto, sagemaker_client=MagicMock(), default_bucket="b")
    role = "arn:aws:iam::123456789012:role/r"
    steps = {
        s["Name"]: s
        for s in json.loads(build_pipeline(session, role, "b", "pmwo").definition())["Steps"]
    }
    assert list(steps) == ["Preprocess", "Train", "Evaluate", "CheckQuality"]
    # New accounts have no training-job quota; training runs as a processing job.
    assert steps["Train"]["Type"] == "Processing"
    check = steps["CheckQuality"]["Arguments"]
    cloud = {
        c["LeftValue"]["Std:JsonGet"]["Path"].split(".")[1]: c["RightValue"]
        for c in check["Conditions"]
    }
    assert cloud == gate.load_criteria()
    assert {c["Type"] for c in check["Conditions"]} == {"GreaterThanOrEqualTo"}
    (register,) = check["IfSteps"]
    assert register["Arguments"]["ModelApprovalStatus"] == "PendingManualApproval"
    assert [s["Type"] for s in check["ElseSteps"]] == ["Fail"]


# --- registry selection -------------------------------------------------------


def package(version, status):
    return {
        "ModelPackageVersion": version,
        "ModelApprovalStatus": status,
        "ModelPackageArn": f"arn:pkg/pmwo/{version}",
    }


def registry_client(*packages):
    client = MagicMock()
    client.get_paginator.return_value.paginate.return_value = [
        {"ModelPackageSummaryList": list(packages)}
    ]
    return client


def test_newest_approved_version_is_chosen_not_newest_overall():
    client = registry_client(
        package(3, "PendingManualApproval"), package(2, "Approved"), package(1, "Approved")
    )
    assert registry.find_version(client, "pmwo")["ModelPackageVersion"] == 2


@pytest.mark.parametrize("status", ["PendingManualApproval", "Rejected"])
def test_unapproved_version_cannot_be_deployed(status):
    with pytest.raises(SystemExit, match="not Approved"):
        registry.find_version(registry_client(package(3, status)), "pmwo", 3)


def test_rollback_can_name_an_older_approved_version():
    client = registry_client(package(2, "Rejected"), package(1, "Approved"))
    assert registry.find_version(client, "pmwo", 1)["ModelPackageVersion"] == 1


# --- deployment ---------------------------------------------------------------


class FakeSageMaker:
    """Just enough endpoint state to test deployment and automatic restore."""

    def __init__(self, live=None):
        self.live, self.configs, self.models = live, {}, {}

    def create_model(self, ModelName, ExecutionRoleArn, Containers):
        self.models[ModelName] = Containers

    def create_endpoint_config(self, EndpointConfigName, ProductionVariants):
        self.configs[EndpointConfigName] = ProductionVariants

    def describe_endpoint(self, EndpointName):
        if self.live is None:
            from botocore.exceptions import ClientError

            raise ClientError(
                {"Error": {"Code": "ValidationException", "Message": "Could not find endpoint"}},
                "DescribeEndpoint",
            )
        return {"EndpointConfigName": self.live, "EndpointStatus": "InService"}

    def create_endpoint(self, EndpointName, EndpointConfigName):
        assert self.live is None
        self.live = EndpointConfigName

    def update_endpoint(self, EndpointName, EndpointConfigName):
        assert self.live is not None
        self.live = EndpointConfigName

    def describe_endpoint_config(self, EndpointConfigName):
        return {"ProductionVariants": self.configs[EndpointConfigName]}

    def describe_model(self, ModelName):
        return {"Containers": self.models[ModelName]}

    def get_waiter(self, name):
        return MagicMock()


def runtime(client, will_fail):
    def invoke(EndpointName, ContentType, Body):
        answer = {"predictions": [{"will_fail": will_fail(json.loads(Body)["instances"][0])}]}
        return {
            "Body": io.BytesIO(json.dumps(answer).encode()),
            "InvokedProductionVariant": client.configs[client.live][0]["VariantName"],
        }

    return MagicMock(invoke_endpoint=invoke)


def deploy(client, version, will_fail):
    return deploy_endpoint.deploy(
        client, runtime(client, will_fail), package(version, "Approved"), "pmwo-x", "role", SMOKE
    )


def test_first_deployment_is_verified_by_version():
    client = FakeSageMaker()
    record = deploy(client, 1, lambda r: r["tool_wear_min"] > 200)
    assert record["verified"] and record["model_version"] == 1
    assert client.configs[client.live][0]["VariantName"] == "model-v1"


def test_failed_verification_restores_the_previous_version():
    client = FakeSageMaker()
    first = deploy(client, 1, lambda r: r["tool_wear_min"] > 200)["endpoint_config"]
    with pytest.raises(deploy_endpoint.VerificationError):
        deploy(client, 2, lambda r: False)  # a model that never predicts failure
    assert client.live == first
