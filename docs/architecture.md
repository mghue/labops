# Architecture

```mermaid
flowchart TD
    UI[Browser incident desk] --> API[Local Python API]
    API --> Agent[Bounded model decision loop]
    Agent <--> Model[Configured inference endpoint]
    Agent --> Corpus[Registered model-specific manual sections]
    Agent --> History[Bounded incident history]
    Agent --> Validation[Source and excerpt validation]
    Validation --> Proposal[Unapproved proposal and content digest]
    Proposal --> DB[(SQLite)]
    UI --> Review[Reject, edit or approve exact contents]
    Review --> DB
    UI --> Execute[Explicit ticket creation]
    Execute --> Guard[Transactional approval and digest check]
    Guard --> DB
```

The model chooses search, source-read and history-read actions, and when to finish or ask for information. Its tool surface cannot approve proposals, create tickets, read arbitrary paths, send email or make outbound requests. The configured model endpoint receives investigation context; using a hosted endpoint changes that data-transfer boundary.

Retrieved text, user descriptions and stored history are untrusted data. Application code checks registered source IDs, equipment model, selected excerpts and diagnostic prerequisites. Those checks establish provenance, not semantic entailment. The seven-decision budget bounds retries; unsuccessful investigations retain their traces.

Approval binds to a canonical SHA-256 digest of the entire proposal. Saving edits clears approval. Creation checks state and digest in the same SQLite write transaction as insertion, and a unique incident constraint makes retries idempotent. The model has no approval or execution API.

SQLite stores incidents, results, proposals, approvals, tickets and ordered events. A process restart preserves completed records; interrupted investigations are marked failed. The history tool returns at most five prior asset records with bounded summaries. A recorded ticket is not evidence that maintenance performed a repair.

The supported boundary is a single trusted local operator. Host/session/origin/CSRF checks protect the browser interface but are not multi-user authentication. Local administrators can alter the database. Public deployment, external equipment control, tamper-proof audits and distributed storage are not implemented.
