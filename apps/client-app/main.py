'''
'''
"""
FastAPI Client App — PDF Processing via Temporal

Educational example showing how a client API submits work to Temporal
and waits for the result, without doing any heavy processing itself.

The client app is completely decoupled from the worker code — it only
needs the Temporal SDK to talk to the Temporal server. Workflows are
referenced by string name, and inputs/outputs are plain dicts (JSON).

Flow:
  POST /process-pdf
    └─► connect to Temporal server
    └─► start workflow by name (no worker code imported)
    └─► wait for result (as plain dict)
    └─► return response to caller

Request:
{
  "s3_paths": [
    "s3://temporal-dev/ContractReview/nda-innovate-consultpro.pdf",
"s3://temporal-dev/ContractReview/software-license-globalsoft.pdf",
"s3://temporal-dev/ContractReview/vendor-service-agreement.pdf"

  ],
  "max_revisions": 2
}

"""

import asyncio
import os
import uuid

from observability import RequestTelemetry
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from fastapi import Depends
from review_auth import Principal, authorize, check_sources

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.client import WorkflowExecutionStatus as WES

load_dotenv()

TEMPORAL_HOST      = os.environ["TEMPORAL_HOST"]
TEMPORAL_NAMESPACE = os.environ["TEMPORAL_NAMESPACE"]
TEMPORAL_PDF_PROCESS_TASK_QUEUE = os.environ["TEMPORAL_PDF_PROCESS_TASK_QUEUE"]
TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE = os.environ["TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE"]

app = FastAPI(
    title="PDF Extraction Client",
    description="Submits PDF processing jobs to Temporal and returns the result.",
    version="1.0.0",
)

app.add_middleware(RequestTelemetry)


class ProcessPDFRequest(BaseModel):
    s3_path: str

class ProcessPDFExecuteResponse(BaseModel):
    workflow_id: str
    results: dict

class ProcessPDFStartResponse(BaseModel):
    workflow_id: str


class StartReviewRequest(BaseModel):
    s3_paths: list[str] = Field(min_length=1)
    max_revisions: int = Field(default=2, ge=0)

class AssignRequest(BaseModel):
    name: str

class ReviseRequest(BaseModel):
    feedback: str


async def get_temporal_client() -> Client:
    return await Client.connect(
        TEMPORAL_HOST,
        namespace=TEMPORAL_NAMESPACE,
        interceptors=[tracing()] if os.getenv('REVIEW_OTEL') == '1' else [],
    )

if os.getenv("REVIEW_OTEL") == "1":
    from review_telemetry import instrument_api, tracing
    instrument_api(app, get_temporal_client, TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE, TEMPORAL_NAMESPACE)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}




@app.get("/ready")
async def ready():
    """Require a reachable Temporal frontend and the configured namespace."""
    try:
        async with asyncio.timeout(3):
            client = await get_temporal_client()
            await client.workflow_service.describe_namespace(
                DescribeNamespaceRequest(namespace=TEMPORAL_NAMESPACE)
            )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Temporal unavailable") from exc
    return {"status": "ready"}


# ====================
# CONTRACT REVIEW
# ====================

@app.post("/contract-review/start")
async def start_contract_review(request: StartReviewRequest, principal: Principal = Depends(authorize("operator"))):
    
    check_sources(request.s3_paths, principal)
    workflow_id = f"{principal.workflow_prefix}{uuid.uuid4().hex}"

    client = await get_temporal_client()

    await client.start_workflow(
        "ContractReviewWorkflow",
        args=[{
            "s3_paths": request.s3_paths,
            "max_revisions": request.max_revisions
        }],
        id=workflow_id,
        task_queue=TEMPORAL_CONTRACT_REVIEW_TASK_QUEUE,
    )

    return {"workflow_id": workflow_id}


@app.get("/contract-review/{workflow_id}/status", dependencies=[Depends(authorize("reader", "reviewer", "operator"))])
async def get_review_status(workflow_id: str):

    """Temporal execution status + brief workflow state (Query)."""
    
    client = await get_temporal_client()
    handle = client.get_workflow_handle(workflow_id)
    desc = await handle.describe()

    workflow_state = None
    if desc.status == WES.RUNNING:
        try:
            workflow_state = await handle.query("get_status", result_type=dict)
        except Exception as e:
            workflow_state = {"error": str(e)}
    elif desc.status == WES.COMPLETED:
        result = await handle.result()
        workflow_state = {
            "status":         "completed",
            "pdfs_processed": len(result["sources"]),
            "approved_by":    result["approved_by"],
        }

    return {
        "workflow_id": workflow_id,
        "execution_status": desc.status.name,
        "workflow_state": workflow_state,
    }

@app.get("/contract-review/{workflow_id}/report", dependencies=[Depends(authorize("reader", "reviewer", "operator"))])
async def get_review_report(workflow_id: str):

    """Temporal execution report + brief workflow state (Query)."""
    
    client = await get_temporal_client()
    handle = client.get_workflow_handle(workflow_id)
    desc = await handle.describe()

    workflow_report = None
    if desc.status == WES.RUNNING:
        try:
            workflow_report = await handle.query("get_report", result_type=dict)
        except Exception as e:
            workflow_report = {"error": str(e)}
    elif desc.status == WES.COMPLETED:
        # Workflow finished — its return value is stored in history.
        result = await handle.result()
        workflow_report = {
            "status":      "completed",
            "report":      result["report"],
            "approved_by": result["approved_by"],
            "sources":     result["sources"],
        }

    return {
        "workflow_id": workflow_id,
        "execution_report": desc.status.name,
        "workflow_report": workflow_report,
    }

@app.post("/contract-review/{workflow_id}/assign", dependencies=[Depends(authorize("operator"))])
async def assign_reviewer(workflow_id: str, request: AssignRequest):

    client = await get_temporal_client()
    handle = client.get_workflow_handle(workflow_id)

    await handle.signal(
        "assign_reviewer", request.name
    )

    return {"status": "ok", 
            "message": f"Reviewer '{request.name}' assigned."}


@app.post("/contract-review/{workflow_id}/revise", dependencies=[Depends(authorize("reviewer"))])
async def submit_revise(workflow_id: str, request: ReviseRequest):

    client = await get_temporal_client()
    handle = client.get_workflow_handle(workflow_id)

    result = await handle.execute_update(
        "submit_decision", args=[
            "revise", request.feedback
        ]
    )

    return {"ok": True, "message": result}


@app.post("/contract-review/{workflow_id}/approve", dependencies=[Depends(authorize("reviewer"))])
async def submit_approve(workflow_id: str):

    client = await get_temporal_client()
    handle = client.get_workflow_handle(workflow_id)

    result = await handle.execute_update(
        "submit_decision", args=[
            "approve", ""
        ]
    )

    return {"ok": True, "message": result}