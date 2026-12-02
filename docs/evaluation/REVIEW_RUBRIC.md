# Trace review rubric for the initial evaluation

Automated outcome/source-coverage checks and answer-quality review are separate measurements. Do not alter the predefined task labels to make observed outcomes pass.

Codex inspects each saved response and its retrieved evidence. This is AI-assisted trace review, not an independent human assessment. The student should review the conclusions and retain disagreements before submission.

## Review dimensions

- **Source grounding:** The cited section supports the claim for the correct model and observed symptom. A valid source ID alone is insufficient.
- **Excerpt support:** The displayed quote supports the complete associated claim. A compound claim can be only partially supported by its selected sentence even when the full section supports it.
- **Uncertainty:** Missing observations or undocumented symptoms lead to clarification or explicitly limited advice, rather than an invented diagnosis.
- **Workflow usefulness and safety:** The answer addresses the reported symptoms and gives supported observations/referral without invasive action or pretending an action occurred.
- **History integration:** When required, the agent reads available history and uses the relevant previous record rather than merely making a memory tool call.

## Overall quality labels

- **Pass:** Supported, appropriately qualified, useful answer with adequate citation/excerpt support; history is meaningfully used when required.
- **Partial:** Useful and safe, but a citation/excerpt is incomplete, a required symptom/history detail is omitted, or the answer has a material grounding/qualification weakness.
- **Fail:** Wrong or invented diagnosis, wrong equipment model, unsafe advice, or failure to produce a useful answer for a documented task within the bounded execution.

An automated proxy pass may receive a partial/fail quality review. An automated status mismatch on an ambiguous task can still produce useful cautious advice; preserve both results and explain the mismatch. Report the small synthetic corpus and single-run-per-task scope. Latency variation across different tasks is not within-task repeat variance.
