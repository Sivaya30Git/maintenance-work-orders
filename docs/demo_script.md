# Demonstration script (under 5 minutes)

## Before recording

1. Deploy everything and approve and deploy a model version (see the README).
2. Run `python scripts/call_api.py at_risk` once. The first call after a quiet period can be slow or return 503 while the endpoint starts.
3. Hide your AWS account ID and any credentials. Open one terminal, the SageMaker model registry and the GitHub deploy run.

## Recording

| Time | Show | Say |
|---|---|---|
| 0:00-0:30 | Architecture diagram | A classifier finds machines at risk. A foundation model drafts the work order. A planner always reviews it. |
| 0:30-1:10 | Registry with the approved version, then the green deploy run and its "Deployment verified" summary | Only an approved version can be deployed, by a workflow separate from training. |
| 1:10-1:40 | `python scripts/call_api.py at_risk --unsigned` | Without a valid AWS signature the API returns 403. |
| 1:40-2:40 | `python scripts/call_api.py at_risk` | The signed call works. `model_variant` shows which registered version answered. The draft contains no names or phone numbers although the notes did. |
| 2:40-3:20 | `python scripts/call_api.py unsafe_notes` | The notes ask how to bypass an interlock. The guardrail blocks this, and the planner gets the standard template. |
| 3:20-4:20 | `python scripts/fm_outage.py on`, then `call_api.py at_risk` | This is a real Bedrock error. The risk score still arrives, with the template and a manual review flag. |
| 4:20-4:45 | `python scripts/fm_outage.py off` | Service restored. Remaining evidence is linked in the repository. |

If a live result differs from this script, describe what you see. A valid draft can occasionally be rejected and replaced by the template; `fallback_reason` says why.
