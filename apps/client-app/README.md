# Client App

FastAPI service that starts contract-review workflows on Temporal and interacts with
them (status Queries, reviewer Signals, approve/revise Updates). It is fully decoupled
from the worker — workflows are referenced by string name and payloads are plain JSON.

## Prerequisites

1. **Install [uv](https://docs.astral.sh/uv/)** (first time only):

   ```powershell
   # Windows (PowerShell)
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   ```bash
   # macOS / Linux
   curl -H "Authorization: Bearer $REVIEW_TOKEN" -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. The **Temporal server must be running** (see the
   [root README](../../README.md)):

   ```bash
   cd ../../setup/samples-server/compose
   docker compose -f docker-compose-postgres.yml up -d
   ```

## Running

1. Create your `.env` (first time only — the defaults match the local Temporal server):

   ```bash
   cp .env.example .env
   ```

2. Start the FastAPI service:

   ```bash
   uv run uvicorn main:app --reload
   ```

The API runs at <http://localhost:8000> — interactive docs at
<http://localhost:8000/docs>.

> To actually execute workflows you also need the worker running — see
> [../ai-contract-review/README.md](../ai-contract-review/README.md).

## Private demo access

Choose a stable tenant ID (1–32 lowercase letters/digits) and a role for each caller. An operator starts reviews and assigns reviewers, a reviewer approves or requests revisions, and all three roles can read their tenant's reviews. Generate a random token per caller, share it privately, and configure the API with its SHA-256 digest. The Docker client stack binds to loopback. Use TLS before sending credentials across a network.

```bash
export REVIEW_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export REVIEW_TOKEN_DIGESTS="$(python -c 'import os,hashlib,json; print(json.dumps({hashlib.sha256(os.environ["REVIEW_TOKEN"].encode()).hexdigest(): {"tenant":"alpha","role":"operator"}}))')"
export REVIEW_S3_BUCKET=temporal-dev
```

Combine entries into one digest map for multiple callers. Put each tenant's PDFs under `s3://REVIEW_S3_BUCKET/TENANT/`. The API assigns the tenant component of each workflow ID. Existing unscoped workflow IDs require administrative access through Temporal. Changing or removing credential entries requires restarting the API. Missing configuration disables authenticated operations. Use an operator token for start/assign and a reviewer token for approve/revise.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/contract-review/start` | Start a `ContractReviewWorkflow` |
| `GET` | `/contract-review/{workflow_id}/status` | Execution status + workflow state (Query) |
| `GET` | `/contract-review/{workflow_id}/report` | Full risk report (Query) |
| `POST` | `/contract-review/{workflow_id}/assign` | Assign a reviewer (Signal) |
| `POST` | `/contract-review/{workflow_id}/revise` | Request a revision with feedback (Update) |
| `POST` | `/contract-review/{workflow_id}/approve` | Approve the report (Update) |

## Usage

Start a review:

```bash
curl -H "Authorization: Bearer $REVIEW_TOKEN" -X POST http://localhost:8000/contract-review/start \
  -H "Content-Type: application/json" \
  -d '{
    "s3_paths": [
      "s3://temporal-dev/alpha/nda-innovate-consultpro.pdf",
      "s3://temporal-dev/alpha/software-license-globalsoft.pdf"
    ],
    "max_revisions": 2
  }'
```

Check status and read the report (use the `workflow_id` from the response above):

```bash
curl -H "Authorization: Bearer $REVIEW_TOKEN" http://localhost:8000/contract-review/${WORKFLOW_ID}/status
curl -H "Authorization: Bearer $REVIEW_TOKEN" http://localhost:8000/contract-review/${WORKFLOW_ID}/report
```

Assign a reviewer, then approve or request a revision:

```bash
curl -H "Authorization: Bearer $REVIEW_TOKEN" -X POST http://localhost:8000/contract-review/${WORKFLOW_ID}/assign \
  -H "Content-Type: application/json" \
  -d '{"name": "Mahmoud"}'

# request changes
curl -H "Authorization: Bearer $REVIEW_TOKEN" -X POST http://localhost:8000/contract-review/${WORKFLOW_ID}/revise \
  -H "Content-Type: application/json" \
  -d '{"feedback": "Expand the liability section."}'

# or approve
curl -H "Authorization: Bearer $REVIEW_TOKEN" -X POST http://localhost:8000/contract-review/${WORKFLOW_ID}/approve
```
