# AI-assisted maintenance work orders

A prototype for maintenance planners. A machine learning model predicts which machines are likely to fail. For those at risk, a foundation model turns the operator's notes into a draft work order, which a planner reviews.

![Architecture](docs/architecture.png)

| Document | Purpose |
|---|---|
| [Technical decision note](docs/decision_note.pdf) ([source](docs/decision_note.md)) | Design, release criteria, safety controls, rollback |
| [Evidence checklist](docs/evidence.md) | Each marking criterion, where it is implemented and its evidence |
| [Demonstration script](docs/demo_script.md) | Five-minute recording plan |
| Demonstration video | TODO: add link |

## Repository map

| Path | Contents |
|---|---|
| `ml/` | Preprocessing, training, evaluation, gate and pipeline definition |
| `config/` | Release criteria and deployment smoke tests |
| `deploy/` | Model approval, deployment and verification |
| `app/` | Work order service (Lambda) |
| `infra/` | CloudFormation templates |
| `.github/workflows/` | `ci.yml`, `train.yml` and `deploy.yml` |
| `scripts/` | Local pipeline, API client, guardrail check, outage demo, clean-up |
| `data/` | Public dataset and fabricated requests ([sources](data/SOURCE.md)) |

## 1. Run locally (no AWS account needed)

Use Python 3.11, because the pinned scikit-learn matches the SageMaker container.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

pytest
python scripts/run_local_pipeline.py                     # GATE PASSED
python scripts/run_local_pipeline.py --algorithm dummy   # GATE FAILED, exit code 1
```

The dummy model always predicts "no failure". It is 96.6% accurate and finds no failures, so the gate rejects it.

## 2. Set up AWS

You need the AWS CLI with administrator access to a personal or sandbox account, and the GitHub CLI. The defaults use `us-east-1`, where Nova 2 Lite is reached through the `us` inference profile.

Push this repository to GitHub first. Use a public repository, or a plan that supports environments in private ones, because the deployment role trusts only the `production` environment.

```bash
export AWS_REGION=us-east-1 PROJECT_NAME=pmwo

# GitHub's identity prefix for this repository. New repositories include numeric IDs.
SUB=$(gh api repos/{owner}/{repo}/actions/oidc/customization/sub --jq .sub_claim_prefix)
echo "$SUB"     # if empty, use repo:OWNER/REPO

aws cloudformation deploy --stack-name $PROJECT_NAME-foundation \
  --template-file infra/foundation.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides ProjectName=$PROJECT_NAME GitHubSubjectPrefix="$SUB"
# If the GitHub identity provider already exists, add: CreateOidcProvider=false

aws cloudformation describe-stacks --stack-name $PROJECT_NAME-foundation \
  --query "Stacks[0].Outputs" --output table
```

In the GitHub repository settings:

1. Add the variables `AWS_TRAIN_ROLE_ARN` and `AWS_DEPLOY_ROLE_ARN` from the stack outputs. They are not secrets, and no AWS keys are stored in GitHub.
2. Create an environment called `production`. Allow only the `main` branch, and add yourself as a required reviewer.

## 3. Train, approve and deploy a model

```bash
gh workflow run train.yml            # wait for it to finish
python deploy/registry.py list       # version 1 is PendingManualApproval
python deploy/registry.py approve --version 1 --reason "Meets criteria; reviewed metrics"
gh workflow run deploy.yml           # deploys the newest approved version and verifies it
```

To see the cloud gate reject a model: `gh workflow run train.yml -f algorithm=dummy`. That run is meant to fail, and no version is registered.

## 4. Deploy the work order API

```bash
BUCKET=$PROJECT_NAME-$(aws sts get-caller-identity --query Account --output text)-$AWS_REGION
aws cloudformation package --template-file infra/app.yaml \
  --s3-bucket $BUCKET --s3-prefix lambda --output-template-file packaged.yaml
aws cloudformation deploy --stack-name $PROJECT_NAME-app --template-file packaged.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides ProjectName=$PROJECT_NAME

python scripts/call_api.py at_risk              # draft from the foundation model
python scripts/call_api.py at_risk --unsigned   # 403
python scripts/call_api.py unsafe_notes         # blocked, template returned
python scripts/check_guardrail.py               # guardrail cases, input and output
python scripts/fm_outage.py on                  # then call the API, then "off"
```

## 5. Roll back

```bash
python deploy/registry.py reject --version 2 --reason "Too many false alarms"
gh workflow run deploy.yml -f model_version=1
python scripts/call_api.py at_risk              # model_variant must be model-v1
```

The deployment script also confirms that the endpoint's model points to registry version 1 and that the smoke tests pass.

## 6. Clean up

Capture your evidence first. Deletion is permanent.

```bash
python scripts/cleanup.py          # preview
python scripts/cleanup.py --yes    # delete
```

Costs come from short `ml.m5.large` jobs, endpoint and API requests, Bedrock tokens and guardrail checks, and a little storage. Nothing here runs continuously, but set an AWS budget alert anyway.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | `GitHubSubjectPrefix` does not match, the run is not on `main`, or the `production` environment is missing |
| `ResourceLimitExceeded` | New AWS accounts may have a zero quota for `ml.m5.large` processing or training jobs. Request an increase in Service Quotas |
| First API call returns 503 | Serverless cold start. Try again |
| `fallback_reason: foundation_model_unavailable` | Check that the account can use Nova 2 Lite in the Bedrock playground, and that `fm_outage.py` is off |

## Known limits

- The dataset is synthetic. Results do not show performance on real machines.
- The guardrail and foundation model are probabilistic. A valid draft can occasionally be replaced by the template.
- SageMaker Python SDK v2 is pinned and on a deprecation path; v3 changes the pipeline API.
- PII rules cover the formats listed in `app/workorders/pii.py`. Another country's formats need new rules.

## Reused code and contributions

- **Dataset:** AI4I 2020, by S. Matzka (see `data/SOURCE.md`).
- **Libraries and services:** listed in `requirements-dev.txt` and the architecture diagram.
- **Workshop code:** none was copied. TODO: update this if you add any.
- **AI assistance:** the initial code, tests and documents were generated with Claude (Anthropic).
- **My own contributions:** TODO: describe what you changed, configured, deployed, tested and decided.
