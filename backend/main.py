"""
Self-Healing Automations — FastAPI Backend
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db import get_client, log_agent_action
from scheduler import get_scheduler, run_healing_cycle

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = get_scheduler()
    scheduler.start()
    logger.info(f"Scheduler started — polling every {os.environ.get('POLL_INTERVAL_MINUTES', 5)} minutes")
    yield
    scheduler.shutdown()
    logger.info("Scheduler stopped")


app = FastAPI(
    title="Self-Healing Automations",
    description="AI-powered n8n workflow monitoring and auto-repair system",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Health ----------

@app.get("/health")
async def health():
    return {"status": "ok", "service": "self-healing-automations"}


# ---------- Workflows ----------

@app.get("/api/workflows")
async def list_workflows():
    db = get_client()
    result = db.table("workflow_health_summary").select("*").execute()
    return {"workflows": result.data}


@app.get("/api/workflows/{workflow_id}")
async def get_workflow(workflow_id: str):
    db = get_client()
    result = (
        db.table("workflows")
        .select("*")
        .eq("id", workflow_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return result.data[0]


# ---------- Errors ----------

@app.get("/api/errors")
async def list_errors(limit: int = 50, status: str = None):
    db = get_client()
    query = (
        db.table("errors")
        .select("*, workflows(name)")
        .order("created_at", desc=True)
        .limit(limit)
    )
    if status:
        query = query.eq("status", status)
    result = query.execute()
    return {"errors": result.data}


@app.get("/api/errors/{error_id}")
async def get_error(error_id: str):
    db = get_client()
    result = (
        db.table("errors")
        .select("*, workflows(name), fixes(*)")
        .eq("id", error_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Error not found")
    return result.data[0]


# ---------- Fixes ----------

@app.get("/api/fixes")
async def list_fixes(limit: int = 50, status: str = None):
    db = get_client()
    query = (
        db.table("fixes")
        .select("*, workflows(name), errors(error_message, classification, node_name)")
        .order("created_at", desc=True)
        .limit(limit)
    )
    if status:
        query = query.eq("status", status)
    result = query.execute()
    return {"fixes": result.data}


@app.get("/api/fixes/{fix_id}")
async def get_fix(fix_id: str):
    db = get_client()
    result = (
        db.table("fixes")
        .select("*, workflows(name), errors(error_message, classification, node_name, error_stack)")
        .eq("id", fix_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Fix not found")
    return result.data[0]


class ApproveFixRequest(BaseModel):
    approved_by: str = "human"


@app.post("/api/fixes/{fix_id}/approve")
async def approve_fix(fix_id: str, body: ApproveFixRequest, background_tasks: BackgroundTasks):
    """Approve a below-threshold fix for deployment."""
    db = get_client()
    fix_result = db.table("fixes").select("*").eq("id", fix_id).execute()
    if not fix_result.data:
        raise HTTPException(status_code=404, detail="Fix not found")

    fix_record = fix_result.data[0]
    if fix_record["status"] != "pending":
        raise HTTPException(status_code=400, detail=f"Fix is not pending (status: {fix_record['status']})")

    error_result = (
        db.table("errors")
        .select("*, workflows(name, workflow_json)")
        .eq("id", fix_record["error_id"])
        .execute()
    )
    if not error_result.data:
        raise HTTPException(status_code=404, detail="Associated error not found")

    error_record = error_result.data[0]
    workflow_data = error_record.get("workflows", {})
    error_record["workflow_name"] = workflow_data.get("name", "Unknown")

    from agents import DeployerAgent, NotifierAgent
    from scheduler import _escalate

    async def _run_approved_deploy():
        deployer = DeployerAgent()
        notifier = NotifierAgent()
        deploy_result = await deployer.deploy_and_verify(
            fix_record, error_record, error_record.get("input_data")
        )
        if deploy_result.get("success"):
            await notifier.notify_fix_verified(fix_record, error_record["workflow_name"])
        elif deploy_result.get("rolled_back"):
            await notifier.notify_fix_failed_rollback(
                fix_record, error_record["workflow_name"], deploy_result.get("test_result", {})
            )

    background_tasks.add_task(_run_approved_deploy)

    await log_agent_action(
        "scheduler", "fix_approved_by_human", "success",
        entity_type="fixes", entity_id=fix_id,
        input_summary={"approved_by": body.approved_by},
    )

    return {"message": "Fix approved and deploying in background", "fix_id": fix_id}


# ---------- Escalations ----------

@app.get("/api/escalations")
async def list_escalations(limit: int = 50, status: str = "open"):
    db = get_client()
    query = (
        db.table("escalations")
        .select("*, workflows(name), errors(error_message, classification, node_name)")
        .order("created_at", desc=True)
        .limit(limit)
    )
    if status:
        query = query.eq("status", status)
    result = query.execute()
    return {"escalations": result.data}


class AcknowledgeRequest(BaseModel):
    acknowledged_by: str
    status: str = "acknowledged"


@app.post("/api/escalations/{escalation_id}/acknowledge")
async def acknowledge_escalation(escalation_id: str, body: AcknowledgeRequest):
    from datetime import datetime, timezone
    db = get_client()
    db.table("escalations").update({
        "status": body.status,
        "acknowledged_by": body.acknowledged_by,
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", escalation_id).execute()
    return {"message": f"Escalation {body.status}"}


# ---------- Stats ----------

@app.get("/api/stats")
async def get_stats():
    db = get_client()
    stats = db.table("global_stats").select("*").execute()

    # Error trend last 7 days
    from datetime import datetime, timezone, timedelta
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

    errors_by_day = (
        db.rpc("get_errors_by_day", {"since": week_ago}).execute()
        if False  # placeholder: implement this RPC or compute client-side
        else {"data": []}
    )

    fixes_by_type = (
        db.table("fixes")
        .select("fix_type")
        .eq("status", "verified")
        .execute()
    )

    type_counts: dict[str, int] = {}
    for row in (fixes_by_type.data or []):
        t = row.get("fix_type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1

    return {
        "summary": stats.data[0] if stats.data else {},
        "fixes_by_type": type_counts,
    }


# ---------- Agent logs ----------

@app.get("/api/logs")
async def list_agent_logs(limit: int = 100, agent: str = None):
    db = get_client()
    query = (
        db.table("agent_logs")
        .select("*")
        .order("created_at", desc=True)
        .limit(limit)
    )
    if agent:
        query = query.eq("agent", agent)
    result = query.execute()
    return {"logs": result.data}


# ---------- Webhooks from n8n ----------

class N8NWebhookPayload(BaseModel):
    workflowId: str
    executionId: str
    status: str
    error: dict | None = None
    nodeName: str | None = None


@app.post("/api/webhooks/n8n")
async def n8n_webhook(payload: N8NWebhookPayload, background_tasks: BackgroundTasks):
    """Optional: receive push notifications from n8n instead of polling."""
    if payload.status != "error":
        return {"message": "ok — non-error, ignored"}

    background_tasks.add_task(_handle_webhook_error, payload.dict())
    return {"message": "error received — processing"}


async def _handle_webhook_error(payload: dict) -> None:
    """Process a webhook-triggered error through the full pipeline."""
    from agents import MonitorAgent
    monitor = MonitorAgent()

    db = get_client()
    wf_record = (
        db.table("workflows")
        .select("id, name, workflow_json")
        .eq("n8n_workflow_id", payload["workflowId"])
        .execute()
    )
    if not wf_record.data:
        logger.warning(f"Webhook: unknown workflow {payload['workflowId']}")
        return

    # Trigger a manual cycle just for this workflow
    await run_healing_cycle()


# ---------- Manual trigger ----------

@app.post("/api/trigger-cycle")
async def trigger_cycle(background_tasks: BackgroundTasks):
    """Manually trigger a healing cycle (useful for testing)."""
    background_tasks.add_task(run_healing_cycle)
    return {"message": "Healing cycle triggered"}
