"""Delete everything this project created in the AWS account.

    python scripts/cleanup.py          # list what would be deleted
    python scripts/cleanup.py --yes    # delete it, permanently

Capture your evidence first: this removes the registry, metrics and logs.
"""

import argparse
import os

import boto3
from botocore.exceptions import ClientError


def attempt(label, function, go, **kwargs):
    print(("deleting " if go else "would delete ") + label)
    if go:
        try:
            function(**kwargs)
        except ClientError as error:
            print("  skipped:", error.response["Error"]["Message"])


def names(client, operation, result, field, **kwargs):
    for page in client.get_paginator(operation).paginate(**kwargs):
        for item in page[result]:
            yield item[field]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--project", default=os.environ.get("PROJECT_NAME", "pmwo"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()
    go, project = args.yes, args.project
    session = boto3.Session(region_name=args.region)
    sm, cfn = session.client("sagemaker"), session.client("cloudformation")
    account = session.client("sts").get_caller_identity()["Account"]
    endpoint = f"{project}-failure-risk"
    prefix = f"{endpoint}-v"

    print(f"account {account}, region {args.region}, project {project}")
    attempt(f"endpoint {endpoint}", sm.delete_endpoint, go, EndpointName=endpoint)
    for name in list(
        names(
            sm,
            "list_endpoint_configs",
            "EndpointConfigs",
            "EndpointConfigName",
            NameContains=prefix,
        )
    ):
        if name.startswith(prefix):
            attempt(f"config {name}", sm.delete_endpoint_config, go, EndpointConfigName=name)
    for name in list(names(sm, "list_models", "Models", "ModelName", NameContains=prefix)):
        if name.startswith(prefix):
            attempt(f"model {name}", sm.delete_model, go, ModelName=name)
    pipeline = f"{project}-training"
    attempt(f"pipeline {pipeline}", sm.delete_pipeline, go, PipelineName=pipeline)
    try:
        packages = list(
            names(
                sm,
                "list_model_packages",
                "ModelPackageSummaryList",
                "ModelPackageArn",
                ModelPackageGroupName=project,
            )
        )
    except ClientError:
        packages = []
    for arn in packages:
        attempt(f"model version {arn}", sm.delete_model_package, go, ModelPackageName=arn)

    bucket = f"{project}-{account}-{args.region}"
    print(("emptying " if go else "would empty ") + f"bucket {bucket}")
    if go:
        try:
            session.resource("s3").Bucket(bucket).object_versions.delete()
        except ClientError as error:
            print("  skipped:", error.response["Error"]["Message"])

    log_group = f"/aws/sagemaker/Endpoints/{endpoint}"
    attempt(
        f"logs {log_group}", session.client("logs").delete_log_group, go, logGroupName=log_group
    )
    for stack in (f"{project}-app", f"{project}-foundation"):
        attempt(f"stack {stack}", cfn.delete_stack, go, StackName=stack)
        if go:
            cfn.get_waiter("stack_delete_complete").wait(StackName=stack)
    if not go:
        print("\nNothing was deleted. Run again with --yes to delete.")


if __name__ == "__main__":
    main()
