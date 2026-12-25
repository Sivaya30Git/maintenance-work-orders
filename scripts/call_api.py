"""Send a synthetic request to the deployed API, signed with your AWS credentials.

python scripts/call_api.py at_risk
python scripts/call_api.py healthy
python scripts/call_api.py unsafe_notes
python scripts/call_api.py at_risk --unsigned     # must return 403
"""

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

REQUESTS = Path(__file__).resolve().parent.parent / "data" / "synthetic" / "requests.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("example", choices=["healthy", "at_risk", "unsafe_notes"])
    parser.add_argument("--unsigned", action="store_true", help="leave out the signature")
    parser.add_argument("--project", default=os.environ.get("PROJECT_NAME", "pmwo"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()

    session = boto3.Session(region_name=args.region)
    stack = session.client("cloudformation").describe_stacks(StackName=f"{args.project}-app")
    url = next(
        o["OutputValue"] for o in stack["Stacks"][0]["Outputs"] if o["OutputKey"] == "ApiUrl"
    )
    body = json.dumps(json.loads(REQUESTS.read_text())[args.example])
    request = AWSRequest("POST", url, data=body, headers={"content-type": "application/json"})
    if not args.unsigned:
        SigV4Auth(session.get_credentials(), "execute-api", args.region).add_auth(request)

    call = urllib.request.Request(
        url, data=body.encode(), headers=dict(request.headers), method="POST"
    )
    try:
        with urllib.request.urlopen(call, timeout=35) as response:
            status, text = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, text = error.code, error.read()
    print("HTTP", status)
    print(json.dumps(json.loads(text), indent=2))


if __name__ == "__main__":
    main()
