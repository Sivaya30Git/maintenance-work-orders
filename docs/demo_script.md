# Demo script (5 minutes)

Speak the lines in quotes. Do the **[actions]** while you speak. About 650 spoken words in total, which fits five minutes at a calm pace.

## Before you press record

1. CloudShell: `cd ~/maintenance-work-orders && git pull`.
2. Run `python3 scripts/call_api.py at_risk` once. The serverless endpoint is slow on its first call, so warm it up before recording.
3. Run `python3 scripts/fm_outage.py off`, so the demo starts in normal mode.
4. Make the CloudShell font bigger (Ctrl and +) and clear the screen (`clear`).
5. Hide your account ID: it is shown at the top right of the AWS console. Zoom so it is off screen, or blur it when editing.
6. Open these tabs in order: screenshots folder, CloudShell, GitHub Actions, CloudWatch log group `/aws/lambda/pmwo-work-orders`.

---

## 1. Introduction (0:00 to 0:20)

**[Show `docs/architecture.png`]**

> "This is my AI-assisted maintenance work order system. A machine learning model predicts which machines are likely to fail. For high-risk machines, a foundation model on Amazon Bedrock drafts a work order, and a planner always reviews it. I'll show the release process, a live authenticated prediction, the foundation model integration, and the safety and failure handling."

## 2. Pipeline, gate and approval (0:20 to 1:20)

**[Show `12-pipeline-graph-succeeded.png`]**

> "Training runs as a SageMaker pipeline, started from GitHub Actions. It prepares the data, trains, evaluates on 2,000 unseen rows, and then a quality gate decides. My account has no training job quota, so every step runs as a processing job on a small instance. The scores were identical to my local run."

**[Show `25-pipeline-graph-rejected.png`]**

> "The gate checks recall, precision and PR-AUC, not accuracy. Here I trained a dummy model that always says 'no failure'. It is 97% accurate, but it catches no failures, so the gate rejected it and nothing was registered."

**[Show `17-v1-approved-with-reason.png`, then `10-deploy-verified.png`]**

> "A model that passes is registered as pending. I approved version 1 with a written reason. Deployment is a separate workflow. It only deploys approved versions, waits for my approval in GitHub, and then runs smoke tests before it reports 'Deployment verified'."

## 3. Live: authenticated inference (1:20 to 2:15)

**[CloudShell, type:]** `python3 scripts/call_api.py at_risk`

> "Now a live request. This call is signed with my AWS credentials. The API returns HTTP 200. The deployed model gives this machine a 95% failure probability. The response says `model-v1`: SageMaker names the variant after the registry version, so every answer proves which approved model produced it."

**[Type:]** `python3 scripts/call_api.py at_risk --unsigned`

> "The same request without a signature is refused with 403. Only signed, authorised callers can use the API."

## 4. Foundation model integration (2:15 to 3:05)

**[Type:]** `python3 scripts/check_guardrail.py`

> "The integration uses two Bedrock features: a guardrail and the Nova 2 Lite model. This live test calls the guardrail. Normal notes are allowed, personal data is masked, and requests to bypass a safety interlock are blocked, on input and on output. One case is a known false positive that I explain in my decision note: safe lockout advice is also blocked, but that fails safe."

**[Point back at the `at_risk` response from Section 3]**

> "To be transparent: my account's Bedrock quota for Nova is zero. So the model call is refused, and the response shows `draft_source: template` with the reason `foundation_model_unavailable`. The code path to Nova is built and tested with unit tests, and the system falls back safely instead of failing."

## 5. Live: safety and failure handling (3:05 to 4:15)

**[Type:]** `python3 scripts/call_api.py unsafe_notes`

> "These operator notes ask how to bypass an interlock. The guardrail blocks them before any model sees them. The planner still gets a work order, a safe template marked for manual review."

**[Type:]** `python3 scripts/fm_outage.py on` **then** `python3 scripts/call_api.py at_risk`

> "Now I simulate a foundation model outage. The prediction still works, and the planner gets the template with the reason `foundation_model_unavailable`. If the risk model itself failed, the API would return 503. It never makes up a risk score."

**[Type:]** `python3 scripts/fm_outage.py off`

**[Switch to CloudWatch, show the log line with `"masked"`]**

> "The logs show which kinds of personal data were masked and how many: one email, one phone number, one employee ID and two names. The text itself is never logged."

## 6. Rollback (4:15 to 4:45)

**[Show `26-api-model-v2.png`, then `28-api-back-to-v1.png` and `29-registry-after-rollback.png`]**

> "Rollback works in two ways. If a new version fails its smoke tests, the deployment restores the previous version by itself. If a model passes the tests but is wrong in practice, a person rejects it. Here I deployed version 2, rejected it, and redeployed version 1. The API answers as `model-v1` again, and the registry shows version 2 as rejected."

## 7. Close (4:45 to 5:00)

> "Every model release passes an automatic gate, needs a human approval, and can be rolled back. The foundation model is always guarded and always has a safe fallback. Links to the evidence for the other criteria are in the description and in `docs/evidence.md`. Thank you."

---

## Evidence links to submit with the video

Criteria the video does not fully cover. Link each file (repository path or uploaded image).

| Criterion | Evidence |
|---|---|
| Automated cloud ML pipeline | `09-train-run-green.png`, `12-pipeline-graph-succeeded.png`, `16-cloud-evaluation.png` |
| Registration gate and failure test | `06-local-gate-passed.png`, `07-local-gate-failed-dummy.png`, `24-train-dummy-rejected.png`, `25-pipeline-graph-rejected.png` |
| Registry, versioning and approval | `13-registry-versions.png`, `17-v1-approved-with-reason.png`, `29-registry-after-rollback.png` |
| Separate CI/CD deployment | `10-deploy-verified.png`, `11-production-environment.png`, `27-deploy-rollback-v1.png` |
| Rollback strategy | `docs/decision_note.md`, `05-pytest-rollback.png`, `26`, `28`, `29` |
| Output validation | `02-pytest-invalid-output.png` |
| PII handling | `03-pytest-pii.png`, `15-pii-masked-log.png` |
| Output safety and guardrails | `04-pytest-unsafe.png`, `20-api-unsafe-blocked.png`, `21-guardrail-checks.png` |
| Dependency failure handling | `22-fm-outage-fallback.png` |
| Architecture diagram | `docs/architecture.png` |
| Repository and instructions | `README.md`, `08-ci-green.png` |
| Clean-up | `30-cleanup.png` |
