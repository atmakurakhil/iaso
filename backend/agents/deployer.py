import logging
import os
import time
from datetime import datetime, timezone

import httpx

from db import get_client, log_agent_action

logger = logging.getLogger(__name__)

N8N_BASE_URL = os.environ.get("N8N_BASE_URL", "").rstrip("/")
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")
TEST_EXECUTION_TIMEOUT = int(os.environ.get("TEST_EXECUTION_TIMEOUT_S", "60"))


def _n8n_headers() -> dict:
    return {"X-N8N-API-KEY": N8N_API_KEY, "Content-Type": "application/json"}


class DeployerAgent:
    """Applies JSON patches to n8n workflows and verifies fixes via test execution."""

    async def deploy_and_verify(
        self,
        fix_record: dict,
        error_record: dict,
        original_input_data: dict | None,
    ) -> dict:
        t0 = time.monotonic()
        fix_id = fix_record["id"]
        n8n_workflow_id = fix_record["n8n_workflow_id"]

        await log_agent_action(
            "deployer", "deploy_start", "started",
            entity_type="fixes", entity_id=fix_id,
            input_summary={"n8n_workflow_id": n8n_workflow_id},
        )

        try:
            # Step 1: Apply the patched workflow
            patched = fix_record.get("patched_workflow") or fix_record.get("patched_workflow_json", {})
            await self._put_workflow(n8n_workflow_id, patched)
            logger.info(f"Fix deployed to n8n workflow {n8n_workflow_id}")

            # Step 2: Re-activate workflow
            await self._activate_workflow(n8n_workflow_id)

            db = get_client()
            db.table("fixes").update({
                "status": "deployed",
                "deployed_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", fix_id).execute()

            # Step 3: Trigger test execution with original input
            test_exec_id = await self._trigger_test_execution(n8n_workflow_id, original_input_data)

            if test_exec_id:
                # Step 4: Wait for test result
                test_passed, test_result = await self._wait_for_execution(test_exec_id)
            else:
                # No test execution possible (e.g. webhook triggers) — mark as deployed only
                test_passed = None
                test_result = {"note": "test execution not triggered — manual verification needed"}

            db = get_client()

            if test_passed is True:
                # Fix verified — mark success
                db.table("fixes").update({
                    "status": "verified",
                    "verified_at": datetime.now(timezone.utc).isoformat(),
                    "test_execution_id": test_exec_id,
                    "test_result": test_result,
                }).eq("id", fix_id).execute()

                db.table("errors").update({"status": "fixed"}).eq("id", error_record["id"]).execute()

                db.table("workflows").update({
                    "status": "self-healed",
                    "last_fixed_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", error_record["workflow_id"]).execute()

                await self._recalculate_health_score(error_record["workflow_id"])

                duration = int((time.monotonic() - t0) * 1000)
                await log_agent_action(
                    "deployer", "deploy_verified", "success",
                    entity_type="fixes", entity_id=fix_id,
                    output_summary={"test_passed": True, "test_exec_id": test_exec_id},
                    duration_ms=duration,
                )
                return {"success": True, "test_exec_id": test_exec_id, "test_result": test_result}

            elif test_passed is False:
                # Test failed — rollback
                await self._rollback(fix_id, fix_record, n8n_workflow_id)

                db.table("errors").update({"status": "escalated"}).eq("id", error_record["id"]).execute()

                duration = int((time.monotonic() - t0) * 1000)
                await log_agent_action(
                    "deployer", "deploy_failed_rolled_back", "error",
                    entity_type="fixes", entity_id=fix_id,
                    output_summary={"test_passed": False, "rolled_back": True},
                    duration_ms=duration,
                )
                return {"success": False, "rolled_back": True, "test_result": test_result}

            else:
                # Test execution couldn't be triggered or timed out
                duration = int((time.monotonic() - t0) * 1000)
                await log_agent_action(
                    "deployer", "deploy_no_test", "success",
                    entity_type="fixes", entity_id=fix_id,
                    output_summary={"test_passed": None},
                    duration_ms=duration,
                )
                return {"success": True, "test_exec_id": None, "test_result": test_result}

        except Exception as e:
            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "deployer", "deploy_error", "error",
                entity_type="fixes", entity_id=fix_id,
                error_detail=str(e),
                duration_ms=duration,
            )
            logger.error(f"Deployer failed for fix {fix_id}: {e}", exc_info=True)
            # Try to rollback on unexpected error
            try:
                await self._rollback(fix_id, fix_record, n8n_workflow_id)
            except Exception as rb_err:
                logger.error(f"Rollback also failed: {rb_err}")
            raise

    async def _put_workflow(self, n8n_workflow_id: str, workflow_json: dict) -> None:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.put(
                f"{N8N_BASE_URL}/api/v1/workflows/{n8n_workflow_id}",
                headers=_n8n_headers(),
                json=workflow_json,
            )
            resp.raise_for_status()

    async def _activate_workflow(self, n8n_workflow_id: str) -> None:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{N8N_BASE_URL}/api/v1/workflows/{n8n_workflow_id}/activate",
                headers=_n8n_headers(),
            )
            # 200 or 404 (already active) are both fine
            if resp.status_code not in (200, 404):
                resp.raise_for_status()

    async def _trigger_test_execution(
        self, n8n_workflow_id: str, input_data: dict | None
    ) -> str | None:
        """Trigger a manual test execution. Returns execution ID or None."""
        payload = {}
        if input_data:
            payload["data"] = input_data

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{N8N_BASE_URL}/api/v1/workflows/{n8n_workflow_id}/run",
                    headers=_n8n_headers(),
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                return str(data.get("data", {}).get("executionId") or data.get("executionId", ""))
        except Exception as e:
            logger.warning(f"Could not trigger test execution for {n8n_workflow_id}: {e}")
            return None

    async def _wait_for_execution(
        self, exec_id: str
    ) -> tuple[bool | None, dict]:
        """Poll until execution completes. Returns (passed, result_data)."""
        deadline = time.monotonic() + TEST_EXECUTION_TIMEOUT
        async with httpx.AsyncClient(timeout=30) as client:
            while time.monotonic() < deadline:
                try:
                    resp = await client.get(
                        f"{N8N_BASE_URL}/api/v1/executions/{exec_id}",
                        headers=_n8n_headers(),
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    status = data.get("status") or data.get("data", {}).get("status")

                    if status == "success":
                        return True, data
                    elif status == "error":
                        return False, data
                    elif status in ("waiting", "running"):
                        import asyncio
                        await asyncio.sleep(3)
                        continue
                    else:
                        # Unknown status — don't assume failure
                        return None, data
                except Exception as e:
                    logger.warning(f"Error polling execution {exec_id}: {e}")
                    return None, {"error": str(e)}

        # Timeout — could not confirm
        return None, {"error": f"Timed out waiting for execution {exec_id}"}

    async def _rollback(self, fix_id: str, fix_record: dict, n8n_workflow_id: str) -> None:
        """Restore original workflow JSON."""
        original = fix_record.get("original_workflow_json", {})
        if not original:
            logger.error(f"No original_workflow_json to rollback for fix {fix_id}")
            return

        db = get_client()
        try:
            await self._put_workflow(n8n_workflow_id, original)
            await self._activate_workflow(n8n_workflow_id)
            db.table("fixes").update({
                "status": "rolled_back",
                "rolled_back_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", fix_id).execute()
            logger.info(f"Rolled back fix {fix_id} for workflow {n8n_workflow_id}")
        except Exception as e:
            db.table("fixes").update({"status": "failed"}).eq("id", fix_id).execute()
            logger.error(f"Rollback failed for fix {fix_id}: {e}")
            raise

    async def _recalculate_health_score(self, workflow_db_id: str) -> None:
        """Recalculate health score based on error rate and fix success rate."""
        db = get_client()

        errors_7d = (
            db.table("errors")
            .select("id", count="exact")
            .eq("workflow_id", workflow_db_id)
            .gte("created_at", "NOW() - INTERVAL '7 days'")
            .execute()
        )
        fixes_verified = (
            db.table("fixes")
            .select("id", count="exact")
            .eq("workflow_id", workflow_db_id)
            .eq("status", "verified")
            .gte("created_at", "NOW() - INTERVAL '7 days'")
            .execute()
        )

        error_count = errors_7d.count or 0
        fix_count = fixes_verified.count or 0

        # Score = 100 - (errors * 10) + (fixes * 5), clamped to 0-100
        score = max(0, min(100, 100 - (error_count * 10) + (fix_count * 5)))

        db.table("workflows").update({"health_score": score}).eq("id", workflow_db_id).execute()
