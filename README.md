# Temporal AI Agent — Durable Contract Review

![Temporal AI Agent — Automated Contract Review](assets/banner.webp)

An AI contract-review pipeline built on [Temporal](https://temporal.io/) so that it **survives crashes, retries flaky LLM calls, and can wait days for a human** without holding any process open.

Give it a list of contract PDFs in S3. It summarises each one in parallel, writes a combined cross-contract risk report, then pauses until a reviewer approves it or asks for a revision with written feedback.

## Highlights

- **Fan-out / fan-in with child workflows**: one `PDFSummaryWorkflow` per PDF, all running in parallel; one failed PDF does not sink the review.
- **Durable human-in-the-loop**: the workflow waits up to 3 days on `wait_condition`; approvals and revisions arrive as a validated **Update**, reviewer assignment as a **Signal**, status and report reads as **Queries**.
- **Revision loop**: reviewer feedback goes back to the LLM to rewrite the report, up to `max_revisions` cycles.
- **Resilient activities**: exponential-backoff retries (3 s → 60 s, 4 attempts), start-to-close timeouts, and **heartbeats** that report page-by-page extraction progress.
- **Client / worker decoupling**: the FastAPI service starts workflows by name and never imports worker code.

## System design

```mermaid
flowchart LR
    R[Reviewer / client] -->|REST| API[FastAPI client-app]
    API -->|start, signal,<br/>query, update| T[(Temporal server<br/>+ PostgreSQL)]
    T <-->|task queue| W[Worker<br/>ai-contract-review]
    subgraph W2[Worker]
        PW[ContractReviewWorkflow] -->|child per PDF| CW[PDFSummaryWorkflow]
        CW --> X[extract_pdf activity]
        CW --> L1[call_llm activity]
        PW --> L2[call_llm activity<br/>synthesis / revision]
    end
    W --- W2
    X -->|download| S3[(S3 / MinIO)]
    L1 & L2 --> LLM[OpenAI-compatible LLM]
```

### One review, end to end

```mermaid
sequenceDiagram
    autonumber
    participant U as Reviewer
    participant A as FastAPI
    participant P as ContractReviewWorkflow
    participant C as PDFSummaryWorkflow (×N)
    participant L as LLM
    U->>A: POST /contract-review/start {s3_paths}
    A->>P: start_workflow
    A-->>U: workflow_id
    par for each PDF
        P->>C: start child
        C->>C: extract_pdf (heartbeats per page batch)
        C->>L: summarise + key risks (JSON)
        C-->>P: summary
    end
    P->>L: synthesise cross-contract risk report
    Note over P: status = awaiting-review (durable wait, up to 3 days)
    U->>A: POST /{id}/assign {name}
    A->>P: Signal assign_reviewer
    U->>A: GET /{id}/report
    A->>P: Query get_report
    U->>A: POST /{id}/revise {feedback}
    A->>P: Update submit_decision("revise") — validated
    P->>L: rewrite report with feedback
    U->>A: GET /{id}/approve
    A->>P: Update submit_decision("approve")
    P-->>A: completed: report, sources, approved_by
```

## Core logic (pseudocode)

```text
workflow ContractReviewWorkflow(s3_paths, max_revisions = 2):
    status = "extracting"
    children = start_child_workflows(PDFSummaryWorkflow(path) for path in s3_paths,
                                     id = "{workflow_id}-pdf-{i}", parent_close = ABANDON)
    results  = gather(children, return_exceptions = true)
    summaries = [r for r in results if r is not an exception]      # partial failure tolerated
    if summaries is empty: fail("All PDFs failed to process.")

    status = "analyzing"
    report = parse_json(activity call_llm(SYNTHESIS_PROMPT(summaries)))   # risk level, top risks, actions

    repeat up to max_revisions + 1 times:
        status = "awaiting-review"; decision = none
        wait until decision is set, timeout 3 days      # durable: no process is held open
        on timeout: break                               # auto-complete
        if decision == "approve": break
        status = "revising"
        report = parse_json(activity call_llm(REVISION_PROMPT(report, feedback)))

    status = "completed"
    return {report, sources = s3_paths of summaries, approved_by}


workflow PDFSummaryWorkflow(s3_path):
    markdown = activity extract_pdf(s3_path)           # timeout 20 min, heartbeat 30 s
    out      = parse_json(activity call_llm(SUMMARY_PROMPT(markdown[:5000])))
    return {s3_path, out.summary, out.key_risks}


activity extract_pdf(s3_path, batch_size = 2):
    heartbeat(stage = "downloading")
    download s3_path to TEMP_DIR
    for each batch of pages:
        chunks += pymupdf4llm.to_markdown(pdf, pages = batch)
        heartbeat(stage = "extracting", pages_done, total_pages, progress_pct)
    return join(chunks)


update submit_decision(decision, feedback):
    validator: decision in {"approve", "revise"}; feedback required when "revise"
    handler:   record decision and feedback          # unblocks the wait above
```

## Design decisions

| Decision | Why |
|---|---|
| Child workflow per PDF instead of activities in a loop | Each PDF gets its own history, retries and visibility in the Temporal UI; the parent only collects results |
| `return_exceptions=True` on the fan-in | One corrupt PDF should not cancel the whole review; the run fails only if every PDF fails |
| Update (not Signal) for the decision | An Update is validated before it is accepted and returns a result to the caller, so a bad decision is rejected synchronously |
| `wait_condition` with a 3-day timeout | The review can wait for a human for days at no cost, and still finishes if nobody answers |
| Heartbeats with progress payloads | Long extractions are visible, and a dead worker is detected within the heartbeat timeout |
| `ParentClosePolicy.ABANDON` | Children already summarising are allowed to finish if the parent is terminated |
| `json_repair` on LLM output | Tolerates almost-valid JSON from the model instead of failing the activity |

## API

| Method | Endpoint | Temporal primitive | Purpose |
|---|---|---|---|
| `POST` | `/contract-review/start` | start workflow | Start a review for a list of `s3_paths` |
| `GET` | `/contract-review/{id}/status` | Query `get_status` | Status, PDFs processed, report preview |
| `GET` | `/contract-review/{id}/report` | Query `get_report` | Full report and sources |
| `POST` | `/contract-review/{id}/assign` | Signal `assign_reviewer` | Record who is reviewing |
| `POST` | `/contract-review/{id}/revise` | Update `submit_decision` | Request a rewrite with feedback |
| `GET` | `/contract-review/{id}/approve` | Update `submit_decision` | Approve and complete |

Full request and response examples: [apps/client-app/README.md](apps/client-app/README.md).

## Repository layout

```text
.
├── apps/
│   ├── client-app/                  # FastAPI client (start / query / signal / update)
│   │   └── main.py
│   └── ai-contract-review/          # Temporal worker
│       ├── worker.py                # registers workflows + activities on the task queue
│       ├── parent_workflow.py       # ContractReviewWorkflow: fan-out, synthesis, HITL loop
│       ├── child_workflow.py        # PDFSummaryWorkflow: extract + summarise one PDF
│       ├── activities.py            # extract_pdf (S3 + PyMuPDF), call_llm
│       └── prompts.py               # summary, synthesis and revision prompts
└── setup/samples-server/            # local Temporal server (Docker Compose)
```

## Prerequisites

- **Python 3.12+**
- **Docker + Docker Compose** — for the local Temporal server
- Access to an **S3-compatible bucket** (AWS S3, MinIO, etc.) holding the contract PDFs
- An **OpenAI-compatible API key** for the LLM activity
- **[uv](https://docs.astral.sh/uv/)** — runs both apps and installs their dependencies
  automatically on first run. Install it once:

  ```powershell
  # Windows (PowerShell)
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

  ```bash
  # macOS / Linux
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  Verify with `uv --version` (restart your terminal if the command is not found).

## How to run

Three processes make up the running system. Start them **in this order**, each in its
own terminal — steps 2 and 3 keep running in the foreground.

### Step 1 — Start the Temporal server (Docker)

```bash
cd setup/samples-server/compose
docker compose -f docker-compose-postgres.yml up -d
```

Local endpoints once it is up:

- Temporal Frontend (gRPC): `localhost:7233`
- Temporal Web UI: <http://localhost:8080>

### Step 2 — Start the client app (FastAPI)

```bash
cd apps/client-app
cp .env.example .env        # first time only — defaults work for the local server
uv run uvicorn main:app --reload
```

The API is now available at <http://localhost:8000> (interactive docs at
<http://localhost:8000/docs>).

### Step 3 — Start the contract-review worker

```bash
cd apps/ai-contract-review
cp .env.example .env        # first time only — fill in S3 + OpenAI credentials
uv run python worker.py
```

You should see: `Worker running on: 'contract-review-queue'`

> If the Temporal UI reports *"There are no workers polling the
> contract-review-queue task queue"*, this step is not running — start it and the
> queued workflows pick up automatically.

## Triggering a review

With all three running, start a review through the client app:

```bash
curl -X POST http://localhost:8000/contract-review/start \
  -H "Content-Type: application/json" \
  -d '{
    "s3_paths": [
      "s3://temporal-dev/ContractReview/nda-innovate-consultpro.pdf",
      "s3://temporal-dev/ContractReview/software-license-globalsoft.pdf"
    ],
    "max_revisions": 2
  }'
```

Then use the returned `workflow_id` to check status, read the report, and
approve/revise — see [apps/client-app/README.md](apps/client-app/README.md) for the
full endpoint list. Watch the workflow execute live at <http://localhost:8080>.

## Configuration

Each app reads its settings from a `.env` file (copy `.env.example` in each app dir):

| Variable | Used by | Description |
|---|---|---|
| `TEMPORAL_HOST` | both | Temporal frontend, e.g. `localhost:7233` |
| `TEMPORAL_NAMESPACE` | both | e.g. `default` |
| `TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE` | client-app | e.g. `contract-review-queue` |
| `TEMPORAL_PDF_PROCESS_TASK_QUEUE` | client-app | legacy PDF queue name |
| `TEMPORAL_TASK_QUEUE` | worker | must match the client queue, e.g. `contract-review-queue` |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | worker | S3 credentials |
| `AWS_REGION` | worker | e.g. `us-west-2` |
| `AWS_S3_ENDPOINT_URL` | worker | S3 endpoint URL |
| `S3_BUCKET` | worker | Bucket holding the contract PDFs |
| `TEMP_DIR` | worker | Local scratch dir for downloads (e.g. `pdf-pipeline`) |
| `OPENAI_API_KEY` | worker | API key for the LLM |
| `OPENAI_MODEL` | worker | e.g. `gpt-4.1-mini-2025-04-14` |

> The client-app task queue (`TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE`) and the worker task
> queue (`TEMPORAL_TASK_QUEUE`) must be the same value, otherwise the worker never
> picks up the workflow.
