"""Define, create and start the SageMaker pipeline.

    python ml/pipeline.py --upsert --start --wait --algorithm random forest   # must pass the gate
    python ml/pipeline.py --upsert --start --wait --algorithm dummy   # must fail the gate

Steps: Preprocess -> Train -> Evaluate -> CheckQuality -> Register | RejectModel
"""

import argparse
import os
import sys
import time
from pathlib import Path

import boto3

# SDK v2 is pinned on purpose (see README); silence its notice about v3.
os.environ.setdefault("SAGEMAKER_SUPPRESS_V2_WARNING", "1")

from sagemaker import image_uris
from sagemaker.model import Model
from sagemaker.model_metrics import MetricsSource, ModelMetrics
from sagemaker.processing import FrameworkProcessor, ProcessingInput, ProcessingOutput
from sagemaker.sklearn.estimator import SKLearn
from sagemaker.sklearn.processing import SKLearnProcessor
from sagemaker.workflow.condition_step import ConditionStep
from sagemaker.workflow.conditions import ConditionGreaterThanOrEqualTo
from sagemaker.workflow.execution_variables import ExecutionVariables
from sagemaker.workflow.fail_step import FailStep
from sagemaker.workflow.functions import Join, JsonGet
from sagemaker.workflow.model_step import ModelStep
from sagemaker.workflow.parameters import ParameterString
from sagemaker.workflow.pipeline import Pipeline
from sagemaker.workflow.pipeline_context import PipelineSession
from sagemaker.workflow.properties import PropertyFile
from sagemaker.workflow.steps import ProcessingStep

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
from gate import load_criteria  # noqa: E402

FRAMEWORK_VERSION = "1.2-1"
# New accounts get 0 training-job quota and 0 ml.m5.large processing quota but
# a few ml.t3 processing instances, so every step, training included, is a
# processing job on ml.t3.medium. 10,000 rows train in seconds on it.
INSTANCE_TYPE = "ml.t3.medium"
DATA_KEY = "data/raw/ai4i2020.csv"


def build_pipeline(session, role, bucket, project):
    algorithm = ParameterString(
        "Algorithm", default_value="random_forest", enum_values=["random_forest", "dummy"]
    )
    input_data = ParameterString("InputData", default_value=f"s3://{bucket}/{DATA_KEY}")

    def processor(name):
        return SKLearnProcessor(
            framework_version=FRAMEWORK_VERSION,
            role=role,
            instance_type=INSTANCE_TYPE,
            instance_count=1,
            base_job_name=f"{project}-{name}",
            sagemaker_session=session,
        )

    preprocess = ProcessingStep(
        name="Preprocess",
        step_args=processor("preprocess").run(
            # A file:// URI, because the SDK parses "C:\..." on Windows as URL scheme "c".
            code=(ROOT / "ml" / "preprocess.py").as_uri(),
            inputs=[ProcessingInput(source=input_data, destination="/opt/ml/processing/raw")],
            outputs=[
                ProcessingOutput(output_name=n, source=f"/opt/ml/processing/output/{n}")
                for n in ("train", "validation", "test")
            ],
        ),
    )
    splits = preprocess.properties.ProcessingOutputConfig.Outputs

    # FrameworkProcessor uploads the whole code folder, because train.py
    # imports features.py and ships inference.py inside the model.
    trainer = FrameworkProcessor(
        estimator_cls=SKLearn,
        framework_version=FRAMEWORK_VERSION,
        py_version="py3",
        role=role,
        instance_type=INSTANCE_TYPE,
        instance_count=1,
        max_runtime_in_seconds=900,
        base_job_name=f"{project}-train",
        code_location=f"s3://{bucket}/code",
        sagemaker_session=session,
    )
    train = ProcessingStep(
        name="Train",
        step_args=trainer.run(
            code="train.py",
            source_dir=str(ROOT / "ml" / "code"),
            arguments=[
                *("--algorithm", algorithm),
                *("--train", "/opt/ml/processing/train"),
                *("--validation", "/opt/ml/processing/validation"),
                *("--model-dir", "/opt/ml/processing/work"),
                *("--archive-dir", "/opt/ml/processing/model"),
            ],
            inputs=[
                ProcessingInput(
                    source=splits[n].S3Output.S3Uri, destination=f"/opt/ml/processing/{n}"
                )
                for n in ("train", "validation")
            ],
            outputs=[
                ProcessingOutput(
                    output_name="model",
                    source="/opt/ml/processing/model",
                    # One folder per run, so each registered version keeps its own model.
                    destination=Join(
                        on="/",
                        values=[f"s3://{bucket}/models", ExecutionVariables.PIPELINE_EXECUTION_ID],
                    ),
                )
            ],
        ),
    )
    model_prefix = train.properties.ProcessingOutputConfig.Outputs["model"].S3Output.S3Uri
    artifact = Join(on="/", values=[model_prefix, "model.tar.gz"])

    report = PropertyFile(name="Evaluation", output_name="evaluation", path="evaluation.json")
    evaluate = ProcessingStep(
        name="Evaluate",
        step_args=processor("evaluate").run(
            code=(ROOT / "ml" / "evaluate.py").as_uri(),
            inputs=[
                ProcessingInput(source=artifact, destination="/opt/ml/processing/model"),
                ProcessingInput(
                    source=splits["test"].S3Output.S3Uri, destination="/opt/ml/processing/test"
                ),
            ],
            outputs=[
                ProcessingOutput(output_name="evaluation", source="/opt/ml/processing/evaluation")
            ],
        ),
        property_files=[report],
    )

    # Serving code is already inside the artifact (see train.py), so the
    # registered package needs no repacking step.
    model = Model(
        image_uri=image_uris.retrieve(
            "sklearn", session.boto_region_name, version=FRAMEWORK_VERSION, image_scope="inference"
        ),
        model_data=artifact,
        role=role,
        env={
            "SAGEMAKER_PROGRAM": "inference.py",
            "SAGEMAKER_SUBMIT_DIRECTORY": "/opt/ml/model/code",
        },
        sagemaker_session=session,
    )
    register = ModelStep(
        name="Register",
        step_args=model.register(
            content_types=["application/json"],
            response_types=["application/json"],
            inference_instances=["ml.m5.large"],
            transform_instances=["ml.m5.large"],
            model_package_group_name=project,
            approval_status="PendingManualApproval",
            description="Machine failure classifier (AI4I 2020)",
            model_metrics=ModelMetrics(
                model_statistics=MetricsSource(
                    s3_uri=Join(
                        on="/",
                        values=[
                            evaluate.properties.ProcessingOutputConfig.Outputs[
                                "evaluation"
                            ].S3Output.S3Uri,
                            "evaluation.json",
                        ],
                    ),
                    content_type="application/json",
                )
            ),
        ),
    )

    def metric(name):
        return JsonGet(
            step_name=evaluate.name,
            property_file=report,
            json_path=f"binary_classification_metrics.{name}.value",
        )

    criteria = load_criteria()
    reject = FailStep(
        name="RejectModel",
        error_message=Join(
            on=" ",
            values=[
                "Quality gate failed, model not registered. Minimums: "
                + ", ".join(f"{n} {m}" for n, m in criteria.items())
                + ". Actual values:",
                evaluate.properties.ProcessingOutputConfig.Outputs["evaluation"].S3Output.S3Uri,
            ],
        ),
    )
    check = ConditionStep(
        name="CheckQuality",
        conditions=[
            ConditionGreaterThanOrEqualTo(left=metric(n), right=m) for n, m in criteria.items()
        ],
        if_steps=[register],
        else_steps=[reject],
    )
    return Pipeline(
        name=f"{project}-training",
        parameters=[algorithm, input_data],
        steps=[preprocess, train, evaluate, check],
        pipeline_experiment_config=None,
        sagemaker_session=session,
    )


def wait_for(client, arn):
    while True:
        status = client.describe_pipeline_execution(PipelineExecutionArn=arn)
        state = status["PipelineExecutionStatus"]
        print("pipeline status:", state, flush=True)
        if state in ("Succeeded", "Failed", "Stopped"):
            break
        time.sleep(30)
    steps = client.list_pipeline_execution_steps(PipelineExecutionArn=arn, SortOrder="Ascending")
    for step in steps["PipelineExecutionSteps"]:
        print(f"  {step['StepName']:<24} {step['StepStatus']}  {step.get('FailureReason', '')}")
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default=os.environ.get("PROJECT_NAME", "pmwo"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--algorithm", default="random_forest", choices=["random_forest", "dummy"])
    parser.add_argument("--upsert", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()

    boto = boto3.Session(region_name=args.region)
    account = boto.client("sts").get_caller_identity()["Account"]
    bucket = f"{args.project}-{account}-{args.region}"
    role = f"arn:aws:iam::{account}:role/{args.project}-sagemaker-exec"
    client = boto.client("sagemaker")

    if args.upsert:
        boto.client("s3").upload_file(str(ROOT / DATA_KEY), bucket, DATA_KEY)
        session = PipelineSession(boto_session=boto, default_bucket=bucket)
        pipeline = build_pipeline(session, role, bucket, args.project)
        print("pipeline:", pipeline.upsert(role_arn=role)["PipelineArn"])
    if args.start:
        execution = client.start_pipeline_execution(
            PipelineName=f"{args.project}-training",
            PipelineParameters=[{"Name": "Algorithm", "Value": args.algorithm}],
        )["PipelineExecutionArn"]
        print("execution:", execution)
        if args.wait and wait_for(client, execution) != "Succeeded":
            sys.exit(1)


if __name__ == "__main__":
    main()
