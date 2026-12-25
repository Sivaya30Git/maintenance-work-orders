"""Cause a real foundation model failure for the demo, then undo it.

    python scripts/fm_outage.py on       # point the Lambda at a model that does not exist
    python scripts/fm_outage.py off      # restore the configured model

The application has no special test mode: it meets a genuine Bedrock error.
"""

import os
import sys

import boto3

PROJECT = os.environ.get("PROJECT_NAME", "pmwo")
REGION = os.environ.get("AWS_REGION", "us-east-1")
SUFFIX = "-outage-demo"


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("on", "off"):
        sys.exit(__doc__)
    client = boto3.client("lambda", region_name=REGION)
    name = f"{PROJECT}-work-orders"
    variables = client.get_function_configuration(FunctionName=name)["Environment"]["Variables"]
    model = variables["FM_MODEL_ID"].removesuffix(SUFFIX)
    variables["FM_MODEL_ID"] = model + SUFFIX if sys.argv[1] == "on" else model
    client.update_function_configuration(FunctionName=name, Environment={"Variables": variables})
    client.get_waiter("function_updated_v2").wait(FunctionName=name)
    print("FM_MODEL_ID is now", variables["FM_MODEL_ID"])


if __name__ == "__main__":
    main()
