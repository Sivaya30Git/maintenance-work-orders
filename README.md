# AI-assisted maintenance work orders

This is a prototype for maintenance planners.

When a machine is about to break, someone has to write a work order for it. That takes time, and the operator's notes are often short and messy. This project tries to help in two steps:

1. A machine learning model looks at sensor readings and guesses which machines are likely to fail soon.
2. For a machine at risk, a foundation model (Amazon Nova 2 Lite on Bedrock) reads the operator's notes and writes a draft work order.

A human planner always checks the draft before anything happens. The AI only writes a first version.

![Architecture](docs/architecture.png)

## Other documents

- [Technical decision note](docs/decision_note.pdf) ([source](docs/decision_note.md)): how it is designed, when a model is allowed to go live, the safety checks, and how to roll back.
- [Evidence checklist](docs/evidence.md): each marking criterion, where I handled it, and the proof.
- Demo video: TODO: add link

## What is in each folder

- `ml/`: data preparation, training, evaluation, the release gate and the pipeline
- `config/`: release rules and the smoke tests run after a deployment
- `deploy/`: approving, deploying and checking a model
- `app/`: the work order service (an AWS Lambda function)
- `infra/`: CloudFormation templates
- `.github/workflows/`: `ci.yml`, `train.yml` and `deploy.yml`
- `scripts/`: run the pipeline locally, call the API, test the guardrail, fake an outage, clean up
- `data/`: the public dataset and some made-up requests ([where they come from](data/SOURCE.md))

## 1. Run it on your own computer

You don't need an AWS account for this part.

Use Python 3.11. The scikit-learn version is pinned to match the one inside the SageMaker container, so other Python versions may not work.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

pytest
python scripts/run_local_pipeline.py                     # GATE PASSED
python scripts/run_local_pipeline.py --algorithm dummy   # GATE FAILED, exit code 1
```

The second run uses a "dummy" model that always says "no failure". It gets 96.6% accuracy, because most machines in the data never fail. But it catches zero real failures, so the gate rejects it. This shows that the gate does not just look at accuracy.

## 2. Set up AWS

You need:

- the AWS CLI, logged in as an admin on a personal or sandbox account
- the GitHub CLI (`gh`)

Everything uses `us-east-1` by default. In that region, Nova 2 Lite is used through the `us` inference profile.

First, push this repository to GitHub. It must be public, or on a GitHub plan that allows environments in private repositories. This matters because the deployment role only trusts the `production` environment.

```bash
export AWS_REGION=us-east-1 PROJECT_NAME=pmwo

# Get the identity prefix GitHub uses for this repository. Newer repositories include numeric IDs.
SUB=$(gh api repos/{owner}/{repo}/actions/oidc/customization/sub --jq .sub_claim_prefix)
echo "$SUB"     # if this is empty, use repo:OWNER/REPO

aws cloudformation deploy --stack-name $PROJECT_NAME-foundation \
  --template-file infra/foundation.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides ProjectName=$PROJECT_NAME GitHubSubjectPrefix="$SUB"
# If your account already has the GitHub identity provider, add: CreateOidcProvider=false

aws cloudformation describe-stacks --stack-name $PROJECT_NAME-foundation \
  --query "Stacks[0].Outputs" --output table
```

Then go to the GitHub repository settings:

1. Add two variables, `AWS_TRAIN_ROLE_ARN` and `AWS_DEPLOY_ROLE_ARN`, using the values from the stack outputs. These are not secrets. No AWS keys are stored in GitHub at all.
2. Create an environment called `production`. Allow only the `main` branch, and add yourself as a required reviewer.

## 3. Train, approve and deploy a model

```bash
gh workflow run train.yml            # wait until it finishes
python deploy/registry.py list       # version 1 shows as PendingManualApproval
python deploy/registry.py approve --version 1 --reason "Meets criteria; reviewed metrics"
gh workflow run deploy.yml           # deploys the newest approved version and checks it
```

A new model is never deployed on its own. A person has to approve it first.

Want to see the gate reject a bad model in the cloud? Run `gh workflow run train.yml -f algorithm=dummy`. This run is supposed to fail, and no new version gets registered.

## 4. Deploy the work order API

```bash
BUCKET=$PROJECT_NAME-$(aws sts get-caller-identity --query Account --output text)-$AWS_REGION
aws cloudformation package --template-file infra/app.yaml \
  --s3-bucket $BUCKET --s3-prefix lambda --output-template-file packaged.yaml
aws cloudformation deploy --stack-name $PROJECT_NAME-app --template-file packaged.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides ProjectName=$PROJECT_NAME
```

Now try it out:

```bash
python scripts/call_api.py at_risk              # returns a draft written by the foundation model
python scripts/call_api.py at_risk --unsigned   # returns 403, because the request is not signed
python scripts/call_api.py unsafe_notes         # blocked by the guardrail, a plain template comes back instead
python scripts/check_guardrail.py               # runs the guardrail tests on both input and output
python scripts/fm_outage.py on                  # fakes a foundation model outage; call the API, then run it with "off"
```

## 5. Roll back to an older model

```bash
python deploy/registry.py reject --version 2 --reason "Too many false alarms"
gh workflow run deploy.yml -f model_version=1
python scripts/call_api.py at_risk              # model_variant should now say model-v1
```

The deploy script also checks that the endpoint really points to version 1 in the registry, and that the smoke tests pass.

## 6. Clean up

Save your screenshots and evidence first. Deleting cannot be undone.

```bash
python scripts/cleanup.py          # shows what would be deleted
python scripts/cleanup.py --yes    # deletes it
```

The costs are small: short `ml.t3.medium` jobs, an `ml.m5.large` endpoint while it runs, API calls, Bedrock tokens, guardrail checks and a bit of storage. Nothing keeps running in the background, but it is still a good idea to set an AWS budget alert.

## When something goes wrong

- **`Not authorized to perform sts:AssumeRoleWithWebIdentity`**: the `GitHubSubjectPrefix` is wrong, the run is not on `main`, or the `production` environment does not exist.
- **`ResourceLimitExceeded`**: new AWS accounts often have a quota of zero for every SageMaker training job instance and for `ml.m5.large` processing jobs, and AWS may refuse an increase until the account has billing history. That is why every pipeline step, training included, runs as a processing job on `ml.t3.medium`, which new accounts can use straight away. Check `ml.t3.medium for processing job usage` in Service Quotas if it still fails.
- **The first API call returns 503**: the serverless endpoint is starting up (cold start). Just try again.
- **`fallback_reason: foundation_model_unavailable`**: check that your account can use Nova 2 Lite in the Bedrock playground, and that `fm_outage.py` is turned off.

## Limits

- The dataset is synthetic. Good results here do not prove the model works on real machines.
- The guardrail and the foundation model don't always give the same answer. Now and then a good draft may get replaced by the template.
- The SageMaker Python SDK is pinned to v2, which is being phased out. Moving to v3 will need changes, because the pipeline API is different.
- The guardrail's "defeating-safety-controls" topic blocks any text that mentions lockout, including safe advice such as "apply lockout". Rewording the topic and its examples (guardrail versions 2 and 3) did not change this, and weakening it further could let real bypass requests through. It fails safe: a blocked draft is replaced by the template, which still tells the planner to apply lockout/tagout. `scripts/check_guardrail.py` records this as a known false positive.
- The personal data (PII) checks only cover the formats listed in `app/workorders/pii.py`. Formats from other countries need new rules.

## Credits and contributions

- **Dataset:** AI4I 2020, by S. Matzka (see `data/SOURCE.md`).
- **Libraries and services:** listed in `requirements-dev.txt` and in the architecture diagram.
- **Workshop:** the release process (SageMaker Pipeline → evaluation gate → Model Registry
  approval → separate GitHub Actions deployment) follows the
  [SageMaker AI Signal → Insight → Action workshop](https://github.com/rav94/sagemaker-ai-signal-to-action-workshop).
  [No code was copied directly]
- **AI assistance:** I used Claude (Anthropic) to help write the code and documents.
- **My own work:**
  - chose the use case (maintenance work orders) and the dataset
  - set the release criteria and decided why recall leads (see the decision note)
  - [deployed the stacks to my own AWS account and set up GitHub roles and the production environment]
  - [ran the training and deploy workflows, approved the model, and captured the evidence]
  - [tested the guardrail, PII masking and the outage fallback]
  - [fixed the bugs and correct my mistakes]
  - recorded the demo video
