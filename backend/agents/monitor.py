import os
import time
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from db import get_client, log_agent_action

logger = logging.getLogger(__name__)

N8N_BASE_URL = os.environ.get("N8N_BASE_URL", "").rstrip("/")
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")


def _n8n_headers() -> dict:
    return {"X-N8N-API-KEY": N8N_API_KEY, "Content-Type": "application/json"}


class MonitorAgent:
    """Polls n8n every 5 minutes for failed executions. Writes to Supabase."""

    async def run(self) -> list[dict]:
        t0 = time.monotonic()
        await log_agent_action("monitor", "poll_start", "started")

        try:
            workflows = await self._sync_workflows()
            new_errors = await self._detect_failed_executions(workflows)

            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "monitor", "poll_complete", "success",
                output_summary={
                    "workflows_synced": len(workflows),
                    "new_errors_detected": len(new_errors),
                },
                duration_ms=duration,
            )
            return new_errors

        except Exception as e:
            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "monitor", "poll_error", "error",
                error_detail=str(e),
                duration_ms=duration,
            )
            logger.error(f"Monitor agent failed: {e}", exc_info=True)
            return []

    async def _sync_workflows(self) -> list[dict]:
        """Fetch all workflows from n8n and upsert to Supabase registry."""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{N8N_BASE_URL}/api/v1/workflows",
                headers=_n8n_headers(),
            )
            resp.raise_for_status()
            data = resp.json()

        workflows = data.get("data", [])
        db = get_client()

        for wf in workflows:
            n8n_id = str(wf["id"])
            # Upsert workflow into registry
            existing = (
                db.table("workflows")
                .select("id, health_score, status")
                .eq("n8n_workflow_id", n8n_id)
                .execute()
            )

            payload = {
                "n8n_workflow_id": n8n_id,
                "name": wf.get("name", "Unnamed"),
                "is_active": wf.get("active", False),
                "workflow_json": wf,
                "last_checked_at": datetime.now(timezone.utc).isoformat(),
            }

            if existing.data:
                db.table("workflows").update(payload).eq("n8n_workflow_id", n8n_id).execute()
            else:
                payload["status"] = "healthy"
                payload["health_score"] = 100
                db.table("workflows").insert(payload).execute()

        return workflows

    async def _detect_failed_executions(self, workflows: list[dict]) -> list[dict]:
        """Check recent executions for errors. Return new error records."""
        db = get_client()
        new_errors: list[dict] = []

        async with httpx.AsyncClient(timeout=30) as client:
            # Fetch last 100 executions across all workflows
            resp = await client.get(
                f"{N8N_BASE_URL}/api/v1/executions",
                headers=_n8n_headers(),
                params={"status": "error", "limit": 100},
            )
            resp.raise_for_status()
            executions_data = resp.json()

        for exec_data in executions_data.get("data", []):
            n8n_exec_id = str(exec_data.get("id", ""))
            if not n8n_exec_id:
                continue

            # Skip already-processed executions
            existing_exec = (
                db.table("executions")
                .select("id")
                .eq("n8n_execution_id", n8n_exec_id)
                .execute()
            )
            if existing_exec.data:
                continue

            # Find the workflow record in our DB
            n8n_wf_id = str(exec_data.get("workflowId", ""))
            wf_record = (
                db.table("workflows")
                .select("id, name, workflow_json")
                .eq("n8n_workflow_id", n8n_wf_id)
                .execute()
            )
            if not wf_record.data:
                continue

            workflow_db_id = wf_record.data[0]["id"]

            # Fetch full execution detail (has error stack + node data)
            try:
                full_exec = await self._fetch_execution_detail(n8n_exec_id, client)
            except Exception as e:
                logger.warning(f"Could not fetch execution detail {n8n_exec_id}: {e}")
                continue

            # Insert execution record
            started_at = exec_data.get("startedAt")
            finished_at = exec_data.get("stoppedAt") or exec_data.get("finishedAt")
            exec_payload = {
                "n8n_execution_id": n8n_exec_id,
                "workflow_id": workflow_db_id,
                "n8n_workflow_id": n8n_wf_id,
                "status": "error",
                "started_at": started_at,
                "finished_at": finished_at,
                "raw_data": full_exec,
            }
            exec_result = db.table("executions").insert(exec_payload).execute()
            if not exec_result.data:
                continue
            execution_db_id = exec_result.data[0]["id"]

            # Extract error details from execution data
            error_info = self._extract_error_info(full_exec)

            # Create error record
            error_payload = {
                "execution_id": execution_db_id,
                "workflow_id": workflow_db_id,
                "n8n_workflow_id": n8n_wf_id,
                "n8n_execution_id": n8n_exec_id,
                "node_name": error_info.get("node_name"),
                "error_message": error_info.get("error_message", "Unknown error"),
                "error_stack": error_info.get("error_stack"),
                "input_data": error_info.get("input_data"),
                "status": "detected",
            }
            error_result = db.table("errors").insert(error_payload).execute()

            # Update workflow status
            db.table("workflows").update({
                "status": "down",
                "last_error_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", workflow_db_id).execute()

            if error_result.data:
                error_record = error_result.data[0]
                error_record["workflow_name"] = wf_record.data[0]["name"]
                error_record["workflow_json"] = wf_record.data[0]["workflow_json"]
                new_errors.append(error_record)
                logger.info(
                    f"New error detected: workflow={wf_record.data[0]['name']} "
                    f"node={error_info.get('node_name')} exec={n8n_exec_id}"
                )

        return new_errors

    async def _fetch_execution_detail(
        self, n8n_exec_id: str, client: httpx.AsyncClient
    ) -> dict:
        resp = await client.get(
            f"{N8N_BASE_URL}/api/v1/executions/{n8n_exec_id}",
            headers=_n8n_headers(),
        )
        resp.raise_for_status()
        return resp.json()

    def _extract_error_info(self, full_exec: dict) -> dict[str, Any]:
        """Extract node name, error message, stack, and input data from n8n execution."""
        result: dict[str, Any] = {
            "node_name": None,
            "error_message": "Unknown error",
            "error_stack": None,
            "input_data": None,
        }

        # n8n v1 structure: data.resultData.error
        data = full_exec.get("data", {})
        result_data = data.get("resultData", {}) if isinstance(data, dict) else {}

        # Try top-level error
        error = result_data.get("error") or full_exec.get("error") or {}
        if isinstance(error, dict):
            result["error_message"] = (
                error.get("message") or error.get("description") or "Unknown error"
            )
            result["error_stack"] = error.get("stack")
            result["node_name"] = error.get("node") or error.get("nodeName")

        # Walk run data to find the failed node
        run_data = result_data.get("runData", {})
        if isinstance(run_data, dict):
            for node_name, node_runs in run_data.items():
                if isinstance(node_runs, list):
                    for run in node_runs:
                        if isinstance(run, dict) and run.get("error"):
                            err = run["error"]
                            result["node_name"] = node_name
                            result["error_message"] = (
                                err.get("message") or err.get("description", "Unknown error")
                            )
                            result["error_stack"] = err.get("stack")
                            # Capture input data (first item, truncated)
                            input_items = run.get("data", {}).get("main", [[]])
                            if input_items and input_items[0]:
                                raw_input = input_items[0][:5]  # max 5 items
                                result["input_data"] = raw_input
                            break

        return result

    async def get_workflow_json(self, n8n_workflow_id: str) -> dict:
        """Fetch fresh workflow JSON from n8n."""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{N8N_BASE_URL}/api/v1/workflows/{n8n_workflow_id}",
                headers=_n8n_headers(),
            )
            resp.raise_for_status()
            return resp.json()
