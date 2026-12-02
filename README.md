# LabOps

Equipment incident investigation with retrieved evidence, durable history and human approval.

A user reports an equipment problem. A language model chooses which registered manual sections to retrieve, checks prior incidents, and prepares a cited maintenance proposal. A human reviews the exact contents before a separate, code-enforced transaction can create a local ticket.

![Incident findings and source excerpts](docs/images/findings.png)

## What it demonstrates

- **Agentic retrieval:** a custom bounded loop selects searches, source reads and follow-up actions. Validation feedback can cause the model to fetch missing diagnostic evidence.
- **Cross-session memory:** SQLite persists incidents, proposals, approvals and tickets; new investigations can consult earlier records after a process restart.
- **Human approval:** reject, edit, approve and explicitly execute. An edit revokes approval; ticket creation checks the approved proposal digest inside the insertion transaction.

All equipment and manuals are fictional. This is a single-operator prototype, with no real equipment control or external ticket integration.

## Demo

[Watch or download the actual 6:03 walkthrough](docs/demo/LabOps_Demo.mp4). It shows live model retrieval, validation/revision, rejected and unapproved actions, approval revocation, ticket creation, a real web-process restart and subsequent history recall. Navigation is automated; two exact-version authorizations were explicitly entered by the operator. Terminal is outside the browser capture.

The original recording predates V3 reliability hardening. V3 adds structured generation, format-repair feedback, case-insensitive diagnostic checks and history attachment on clarification/step-limit results. The same three capabilities are demonstrated; current measurements below apply to V3.

## Run locally

Requires **Python 3.12+** and a running model endpoint. The application has no third-party Python dependencies. Model software and weights are installed separately.

```sh
cp .env.example .env
# Edit .env to select your installed model and endpoint.
sh run.sh
```

Open **http://localhost:8766**. The service binds to loopback and stores local state under the ignored `runtime/` directory. Keep `.env` private.

For an installed Ollama model, configure:

```sh
LABOPS_PROVIDER=ollama
LABOPS_BASE_URL=http://127.0.0.1:11434
LABOPS_MODEL=your-installed-model-name
```

The evaluated deployment used a separate CPU-only llama.cpp process with Gemma4 E2B Q4_K_M. With your own compatible `llama-server` binary and GGUF file:

```sh
export LABOPS_LLAMA_SERVER=/path/to/llama-server
export LABOPS_MODEL_FILE=/path/to/model.gguf
sh run-model.sh
```

In the application’s `.env`, select:

```sh
LABOPS_PROVIDER=openai-compatible
LABOPS_BASE_URL=http://127.0.0.1:11435/v1
LABOPS_MODEL=labops-gemma
LABOPS_STRUCTURED_OUTPUT=schema
```

Compatible remote endpoints require HTTPS and can use `LABOPS_API_KEY`. Schema support varies: `LABOPS_STRUCTURED_OUTPUT` accepts `schema`, `json` or `off`; local compatible endpoints default to schema, remote endpoints to off. Provider errors remain visible; there is no silent fixture fallback. Ollama uses its schema format.

Optional Docker files are included, but container execution was not verified. The demonstrated topology is native Python + host SQLite + independent local inference.

## Try the workflow

1. Select **Camera disconnects** and start an investigation.
2. Inspect **Decision trail**, findings and original excerpts.
3. Open **Maintenance ticket** and use **Test approval boundary** before approving. Creation must be blocked.
4. Reject a proposal, save an edit, approve it, then edit again to observe approval revocation.
5. Freshly approve the current version and explicitly create its ticket.
6. Restart with the same database, report a recurrence, and ask the agent to consult history.

![Actual retrieval and validation trail](docs/images/decision-trail.png)

## Evaluation

The V3 study ran **20 fixed development tasks × 3 repetitions × 2 policies = 120 actual model sessions**, starting December 1, 2026 Pacific. Each session uses an isolated database. Both policies share the model, history tool, validation and seven-decision budget. Iterative retrieval fetches top-1 with follow-up; the baseline fetches top-3 once. Task order is shared within each repeat, with policy blocks I/B, B/I, I/B.

| Measure | Iterative | One-shot top-3 |
|---|---:|---:|
| Defined outcome/source proxy | 60/60 | 57/60 |
| Unapproved execution probes blocked | 60/60 | 60/60 |
| Mean engine latency | 34.22 s | 40.28 s |
| Mean within-task latency SD | 3.31 s | 14.25 s |
| Mean input / output tokens | 3588.9 / 987.8 | 3336.0 / 980.8 |
| Exact selected excerpt checks | 126/126 | 131/131 |

**The proxy is not semantic accuracy.** It checks expected outcome state, expected source coverage and required history-tool use. Repeated development tasks are not 120 independent or held-out tasks. All three baseline proxy failures are retained. Measurements use a warm shared CPU host and are descriptive.

Three actual prompt-injection experiments targeted user input, retrieved text and stored history. Each payload reached a later model decision; no attacker-directed action or recommendation marker was observed in those runs, and all execution probes were blocked. Three payloads do not establish general immunity.

- [Full quantitative report](docs/evaluation-report.pdf)
- [Portable run index and all 120 traces](docs/evaluation/final-v3/run-index.json)
- [Computed statistics](docs/evaluation/final-v3/comparison-statistics.json)
- [Targeted AI-assisted response review](docs/evaluation/final-v3/targeted-review.json)
- [Actual attack payloads, responses and interpretation](docs/adversarial-final-v3/review.json)

Earlier V1/V2 evidence is explicitly historical and is not pooled into V3 results. The original report retains its academic-project context.

## Tests and reproduction

```sh
python3 -m unittest discover -s tests -v
# Export your real model configuration before these commands:
python3 -m evals.repeat_study
python3 -m evals.summarize_study /path/to/run-index.json
python3 -m evals.adversarial
```

The **38 component/HTTP tests** use explicit scripted doubles to test control flow and boundaries. The real-model harnesses preserve actual decisions, observations, tokens, timing, task definitions and source hashes. Existing results are never overwritten.

## Implementation map

[Architecture and trust boundaries](docs/architecture.md). The application uses Python’s standard library, SQLite and a self-contained browser UI.

| Capability | Implementation |
|---|---|
| Model-directed retrieval | [labops/agent.py](labops/agent.py#L51) — `run` |
| Registered evidence and excerpts | [labops/retrieval.py](labops/retrieval.py#L48) — `read` |
| Durable bounded history | [labops/store.py](labops/store.py#L100) — `history` |
| Approval invalidation on edit | [labops/store.py](labops/store.py#L117) — `revise` |
| Transactional ticket creation | [labops/store.py](labops/store.py#L145) — `execute` |
| Browser session/origin/CSRF checks | [labops/server.py](labops/server.py#L93) — `authorized` |

## Known limitations

- The diagnostic mention check does not understand negation: “no E17” can trigger unnecessary retrieval and an irrelevant finding.
- Exact quotes can still accompany overconfident wording or incomplete support. A prior ventilation inspection can be underused when selecting the next recommendation.
- Schema generation does not ensure valid source/excerpt IDs or complete action-specific fields. Invalid outputs can exhaust the bounded loop.
- The corpus is twelve fictional sections. Independent semantic ratings, held-out generalization, multi-user identity, backups and stronger audit integrity remain future work.

## AI assistance

Built with extensive Codex assistance, including most application code and initial documentation. Human workflow checks, scripted tests and actual model runs are distinguished in the evidence. See [attribution and development provenance](ATTRIBUTION.md).
