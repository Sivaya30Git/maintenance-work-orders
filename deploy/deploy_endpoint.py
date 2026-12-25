"""Deploy an approved model version to the serverless endpoint and verify it.

    python deploy/deploy_endpoint.py                # newest approved version
    python deploy/deploy_endpoint.py --version 1    # a specific approved version (rollback)

The production variant is named after the model version ("model-v1"). SageMaker
returns that name with every prediction, so each response proves which registered
version produced it. If verification fails after an update, the previous endpoint
configuration is restored and the script exits with an error.
"""

import argparse
import json
import os
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from registry import find_version

SMOKE_TESTS = Path(__file__).resolve().parent.parent / "config" / "smoke_tests.json"


class VerificationError(Exception):
    pass


def current_config(client, endpoint):
    """Return the live endpoint configuration, or None if there is no usable endpoint."""
    try:
        live = client.describe_endpoint(EndpointName=endpoint)
    except ClientError as error:
        if "Could not find endpoint" in str(error):
            return None
        raise
    if live["EndpointStatus"] == "Failed":
        # A first deployment that never came up cannot be updated, only recreated.
        client.delete_endpoint(EndpointName=endpoint)
        client.get_waiter("endpoint_deleted").wait(EndpointName=endpoint)
        return None
    return live["EndpointConfigName"]


def switch_to(client, endpoint, config, exists):
    if exists:
        client.update_endpoint(EndpointName=endpoint, EndpointConfigName=config)
    else:
        client.create_endpoint(EndpointName=endpoint, EndpointConfigName=config)
    client.get_waiter("endpoint_in_service").wait(
        EndpointName=endpoint, WaiterConfig={"Delay": 15, "MaxAttempts": 80}
    )


def verify(client, runtime, endpoint, package, smoke_tests):
    """Check the live endpoint, not our intentions."""
    variant = f"model-v{package['ModelPackageVersion']}"
    config_name = client.describe_endpoint(EndpointName=endpoint)["EndpointConfigName"]
    live = client.describe_endpoint_config(EndpointConfigName=config_name)["ProductionVariants"][0]
    if live["VariantName"] != variant:
        raise VerificationError(f"endpoint serves {live['VariantName']}, expected {variant}")
    model = client.describe_model(ModelName=live["ModelName"])
    container = model.get("PrimaryContainer") or model["Containers"][0]
    if container.get("ModelPackageName") != package["ModelPackageArn"]:
        raise VerificationError("deployed model does not come from the expected registry version")

    for test in smoke_tests:
        response = runtime.invoke_endpoint(
            EndpointName=endpoint,
            ContentType="application/json",
            Body=json.dumps({"instances": [test["reading"]]}),
        )
        prediction = json.loads(response["Body"].read())["predictions"][0]
        if response["InvokedProductionVariant"] != variant:
            raise VerificationError(f"prediction came from {response['InvokedProductionVariant']}")
        if prediction["will_fail"] is not test["expected_will_fail"]:
            raise VerificationError(f"smoke test '{test['name']}' returned {prediction}")
        print(f"smoke test passed: {test['name']} -> {prediction} from {variant}")


def deploy(client, runtime, package, endpoint, role, smoke_tests):
    version = package["ModelPackageVersion"]
    name = f"{endpoint}-v{version}-{int(time.time())}"
    client.create_model(
        ModelName=name,
        ExecutionRoleArn=role,
        Containers=[{"ModelPackageName": package["ModelPackageArn"]}],
    )
    client.create_endpoint_config(
        EndpointConfigName=name,
        ProductionVariants=[
            {
                "VariantName": f"model-v{version}",
                "ModelName": name,
                "ServerlessConfig": {"MemorySizeInMB": 2048, "MaxConcurrency": 2},
            }
        ],
    )
    previous = current_config(client, endpoint)
    try:
        switch_to(client, endpoint, name, exists=previous is not None)
        verify(client, runtime, endpoint, package, smoke_tests)
    except Exception:
        if previous is not None:
            print(f"deployment of version {version} failed; restoring {previous}")
            if current_config(client, endpoint) != previous:
                switch_to(client, endpoint, previous, exists=True)
        raise
    return {
        "endpoint": endpoint,
        "model_version": version,
        "endpoint_config": name,
        "previous_endpoint_config": previous,
        "verified": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", type=int, help="approved version; default is the newest")
    parser.add_argument("--project", default=os.environ.get("PROJECT_NAME", "pmwo"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()

    session = boto3.Session(region_name=args.region)
    client = session.client("sagemaker")
    account = session.client("sts").get_caller_identity()["Account"]
    package = find_version(client, args.project, args.version)
    print(f"deploying approved version {package['ModelPackageVersion']}")
    record = deploy(
        client,
        session.client("sagemaker-runtime"),
        package,
        endpoint=f"{args.project}-failure-risk",
        role=f"arn:aws:iam::{account}:role/{args.project}-sagemaker-exec",
        smoke_tests=json.loads(SMOKE_TESTS.read_text()),
    )
    text = json.dumps(record, indent=2)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write(f"### Deployment verified\n```json\n{text}\n```\n")


if __name__ == "__main__":
    main()
