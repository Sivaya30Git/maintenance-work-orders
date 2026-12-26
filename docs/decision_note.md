# Technical Decision Note: AI-assisted maintenance work orders

**How it works.** A classifier looks at the machine's data and gives a risk score for failure. Only if the risk is high, a foundation model (FM) writes a draft work order using the operator's notes. A planner checks every work order, nothing is sent out automatically.

**Architecture.** I used AWS serverless services because they cost almost nothing when nobody is using the system. It has a SageMaker serverless endpoint, Lambda, an HTTP API that needs IAM sign-in, and Amazon Nova 2 Lite on Bedrock. Training and deployment run in two separate GitHub Actions workflows. Each one has its own short-lived AWS role and neither of them can approve a model. The downside of serverless is the cold start, the first call after a quiet period is slow. I handle this by having a time limit on every call.

**Training instance.** Every pipeline step, including training, runs as a processing job on `ml.t3.medium`. The reason is quota. My account has no quota for SageMaker training jobs or for `ml.m5.large` processing jobs, but it can use a few `ml.t3.medium` processing instances. The training script is the same one I run locally, and it packs the model in the same `model.tar.gz` format that the registry expects. The cloud run gave exactly the same test scores as my local run. The downside is that SageMaker doesn't show a "training job" for the model, so the lineage view is less complete. For 10,000 rows a small instance is enough. If I had training job quota, I would move the training back to a training job.

**Registering and releasing a model.** Each model is tested on 2,000 rows it has never seen before. It only gets registered if it meets all of these: recall of at least 0.75, precision of at least 0.60, PR-AUC of at least 0.70, and at least 50 real failures in the test set. Recall matters the most, because a missed failure stops production. The precision limit is there to avoid too many false alarms, so planners keep trusting the alerts. I don't check accuracy, because a model that always says "no failure" still gets 96.6%. [The cloud gate rejected exactly that model.]

The current model has recall 0.82, precision 0.90 and PR-AUC 0.88. It missed 12 of the 68 failures and gave 6 false alarms. There are only 68 failures in the test set, so the recall could be about 9 points higher or lower. Because of that, these limits are just starting values for a prototype, and the business should agree on the final ones.

After a model passes, a person still has to approve it, and the reason is saved with that version in the registry. Only approved versions can be deployed. The deploy workflow also waits for a reviewer in GitHub.

**Keeping the FM safe.** Personal data is masked two times before the FM sees it. First, fixed rules in the app's code remove known formats, like phone numbers and employee IDs. Then a Bedrock guardrail catches things like names, which fixed rules can't know in advance. My first guardrail didn't check personal data on the input at all, because I only set the general action. I found this in testing, so now I set the input and output checks explicitly. If the guardrail is down, the notes are not sent to the FM at all. IAM also blocks any FM call that doesn't go through the guardrail.

The FM's reply is checked too. It has to follow a strict JSON format, use the same machine and priority it was given, and not include any measurement that wasn't in the input. Other checks reject replies that suggest turning off safety devices or working on a machine while it's moving. Every reply must also have a lockout step. These are pattern checks, so they can't catch every way of saying something. That's why a planner must always review the draft.

**A known guardrail limit.** The guardrail topic that blocks advice to bypass safety controls also blocks safe advice that mentions lockout, like "apply lockout". I reworded the topic two times but it didn't change anything. I decided not to weaken it more, because that could let real bypass requests through. A blocked draft still fails safe, the planner gets the template and it says to apply lockout/tagout. The guardrail test script records this as a known false positive.

**When something fails.** Every call has a timeout and gets one retry if the error looks temporary. A call is never started if there isn't enough time left for it to finish. If the FM fails, is blocked, or gives a bad reply, the planner gets a fixed template marked for manual review. If the classifier fails, the API returns a 503 error and points to the manual procedure. It never makes up a risk score.

The logs only keep details about each request, never the notes itself. They record which kinds of personal data were masked and how many, also when the template is used. An earlier version lost these counts whenever the FM failed.

During testing, my account's Bedrock quota for Nova 2 Lite was zero, so every request used the template. This showed that the fallback works, but I couldn't show a draft written by the FM.

**Rolling back a model.** There are two kinds of rollback.

*Automatic:* After every deployment, smoke tests send known machine readings to the endpoint. If the new version gives a wrong answer, the previous setup is put back on its own and the workflow fails. This catches a broken model.

*Manual:* A model can pass every test and still be wrong in practice, for example with too many false alarms, and only people can see that. In that case:

1. I mark the bad version as Rejected in the registry with a reason, so nobody can deploy it again.
2. I run the deploy workflow with the number of the last good version.
3. The deployment checks that the endpoint points to that version in the registry, the smoke tests pass, and live predictions show its name, for example `model-v1`.

The model and the code that serves it are stored together in one package, so both go back at the same time. I tested this in the cloud. Version 1 was live, then I deployed version 2, rejected it, and [redeployed version 1, and the API answered as `model-v1` again].