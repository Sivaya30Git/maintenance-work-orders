"""List, approve or reject registered model versions.

    python deploy/registry.py list
    python deploy/registry.py approve --version 1 --reason "Meets criteria, reviewed confusion matrix"
    python deploy/registry.py reject  --version 2 --reason "Rolled back: too many false alarms"

Approval is a person's decision. Neither GitHub Actions role is allowed to do it.
"""

import argparse
import json
import os
from urllib.parse import urlparse

import boto3


def list_versions(client, group):
    pages = client.get_paginator("list_model_packages").paginate(
        ModelPackageGroupName=group, SortBy="CreationTime", SortOrder="Descending"
    )
    return [p for page in pages for p in page["ModelPackageSummaryList"]]


def find_version(client, group, version=None):
    """Return the requested version, or the newest approved one. Never an unapproved one."""
    packages = list_versions(client, group)
    if version is None:
        approved = [p for p in packages if p["ModelApprovalStatus"] == "Approved"]
        if not approved:
            raise SystemExit("no approved model version exists; approve one first")
        return max(approved, key=lambda p: p["ModelPackageVersion"])
    for package in packages:
        if package["ModelPackageVersion"] == version:
            if package["ModelApprovalStatus"] != "Approved":
                raise SystemExit(
                    f"version {version} is {package['ModelApprovalStatus']}, not Approved"
                )
            return package
    raise SystemExit(f"version {version} does not exist in {group}")


def read_metrics(session, arn):
    package = session.client("sagemaker").describe_model_package(ModelPackageName=arn)
    uri = package["ModelMetrics"]["ModelQuality"]["Statistics"]["S3Uri"]
    location = urlparse(uri)
    body = session.client("s3").get_object(Bucket=location.netloc, Key=location.path.lstrip("/"))
    return json.loads(body["Body"].read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["list", "approve", "reject"])
    parser.add_argument("--version", type=int)
    parser.add_argument("--reason")
    parser.add_argument("--project", default=os.environ.get("PROJECT_NAME", "pmwo"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()
    session = boto3.Session(region_name=args.region)
    client = session.client("sagemaker")

    if args.action == "list":
        for p in list_versions(client, args.project):
            print(
                f"v{p['ModelPackageVersion']:<4} {p['ModelApprovalStatus']:<24} {p['CreationTime']}"
            )
        return

    if args.version is None or not args.reason:
        parser.error("approve and reject need --version and --reason")
    package = next(
        (
            p
            for p in list_versions(client, args.project)
            if p["ModelPackageVersion"] == args.version
        ),
        None,
    )
    if package is None:
        raise SystemExit(f"version {args.version} does not exist")
    if args.action == "approve":
        print(json.dumps(read_metrics(session, package["ModelPackageArn"]), indent=2))
        if input(f"Approve version {args.version} for deployment? [y/N] ").strip().lower() != "y":
            raise SystemExit("not approved")
    status = "Approved" if args.action == "approve" else "Rejected"
    client.update_model_package(
        ModelPackageArn=package["ModelPackageArn"],
        ModelApprovalStatus=status,
        ApprovalDescription=args.reason,
    )
    print(f"version {args.version} is now {status}")


if __name__ == "__main__":
    main()
