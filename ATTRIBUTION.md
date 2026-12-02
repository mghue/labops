# AI assistance and attribution

LabOps was developed with extensive Codex assistance. Codex generated most application code and the initial documentation, presentation and evaluation-report drafts, and assisted with debugging, component tests, real-model evaluations and packaging. The development assistant’s exact model version was not recorded. This repository does not claim unaided authorship.

The project’s operator reviewed the workflow and exercised proposal rejection, edits that revoked approval, blocked ticket creation and fresh approval before execution. The recorded demonstration combines actual application/model behavior with automated navigation and explicit human authorization. Documentation distinguishes these actions from scripted test doubles.

The evaluated application used local Gemma4 E2B Q4_K_M through an existing llama.cpp inference endpoint. Model weights and inference binaries are not included. Application code is a fresh Python implementation; existing inference infrastructure was reused. The application runtime uses Python’s standard library. Optional recording tooling used Playwright and FFmpeg; those installed dependencies are not included here.

The equipment manuals, assets, incidents and maintenance tickets are fictional teaching data. Seeded evaluation histories are labeled fixtures. Test doubles exist in the test suite; the application never silently substitutes scripted model responses.

Semantic response inspections and attack classifications were AI-assisted, not independent human grading. Raw responses, failure cases and measurement limits are retained.
