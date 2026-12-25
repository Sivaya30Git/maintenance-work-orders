# Evidence checklist

Save screenshots or logs in `docs/evidence/` and link them in the last column. Remove AWS account IDs, access keys and session tokens from every image first.

| Criterion | Marks | Implemented in | Evidence to capture | Link |
|---|---|---|---|---|
| Automated cloud ML pipeline | 10 | `ml/pipeline.py`, `train.yml` | Succeeded pipeline graph; green train run | |
| Registration gate and failure test | 10 | `ml/gate.py`, `config/release_criteria.json` | Output of `run_local_pipeline.py --algorithm dummy` showing GATE FAILED. Optional: the same rejection in the cloud | |
| Registry, versioning and approval | 10 | `deploy/registry.py` | Registry showing a version as PendingManualApproval, then Approved with a reason | |
| Separate CI/CD deployment | 10 | `deploy.yml`, `deploy/deploy_endpoint.py` | Green deploy run with "Deployment verified" | |
| Authenticated inference and verification | 7 | `infra/app.yaml`, `scripts/call_api.py` | Unsigned call returning 403; signed call returning 200 with `model_variant` | |
| Rollback strategy | 3 | `docs/decision_note.md`, `deploy.yml` | Decision note; `test_rollback_can_name_an_older_approved_version` and `test_failed_verification_restores_the_previous_version` passing | |
| Foundation model integration | 10 | `app/workorders/` | Response with `"draft_source": "foundation_model"` | |
| Output validation | 8 | `app/workorders/validation.py` | `pytest tests/test_work_orders.py -k invalid_output -v` | |
| PII handling | 8 | `app/workorders/pii.py`, guardrail | Lambda log line with masked counts and no text; `pytest -k pii -v` | |
| Output safety and guardrails | 8 | `app/workorders/safety.py`, guardrail | Output of `scripts/check_guardrail.py`; `pytest -k unsafe -v` | |
| Dependency failure handling | 6 | `app/workorders/aws.py`, `fallback.py` | Response during `fm_outage.py on` | |
| Architecture diagram | 3 | `docs/architecture.png` | Already included | |
| Repository and instructions | 3 | `README.md` | Already included | |
| Demonstration and evidence | 4 | `docs/demo_script.md` | Video link | |
| Clean-up | - | `scripts/cleanup.py` | Output of `cleanup.py --yes` | |
