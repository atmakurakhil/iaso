import json
import logging
import os
import time

import anthropic

from db import get_client, log_agent_action
from prompts import build_fixer_prompt

logger = logging.getLogger(__name__)

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")
CONFIDENCE_THRESHOLD = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.85"))


class FixerAgent:
    """Generates JSON patch fixes for n8n workflows using Claude."""

    def __init__(self):
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    async def generate_fix(
        self,
        error_record: dict,
        classification: str,
        diagnosis: dict,
        workflow_json: dict,
    ) -> dict | None:
        t0 = time.monotonic()
        error_id = error_record["id"]
        workflow_id = error_record["workflow_id"]

        # Auth errors: escalate, never fix
        if classification == "auth_expired":
            await log_agent_action(
                "fixer", "skip_auth_error", "skipped",
                entity_type="error", entity_id=error_id,
                output_summary={"reason": "auth_expired is never auto-fixed"},
            )
            return None

        # If diagnosis says it cannot be auto-fixed
        if not diagnosis.get("can_auto_fix", False):
            await log_agent_action(
                "fixer", "skip_non_fixable", "skipped",
                entity_type="error", entity_id=error_id,
                output_summary={"reason": diagnosis.get("cannot_auto_fix_reason", "unknown")},
            )
            return None

        await log_agent_action(
            "fixer", "generate_fix_start", "started",
            entity_type="error", entity_id=error_id,
            input_summary={"classification": classification},
        )

        try:
            fix_result = await self._run_fix_generation(
                error_record, classification, diagnosis, workflow_json
            )

            confidence = fix_result.get("confidence_score", 0.0)
            below_threshold = confidence < CONFIDENCE_THRESHOLD

            # Store original workflow JSON for rollback
            db = get_client()
            fix_payload = {
                "error_id": error_id,
                "workflow_id": workflow_id,
                "n8n_workflow_id": error_record["n8n_workflow_id"],
                "fix_type": classification,
                "confidence_score": confidence,
                "original_workflow_json": workflow_json,
                "patched_workflow_json": fix_result.get("patched_workflow", {}),
                "patch_diff": {"changes_made": fix_result.get("changes_made", [])},
                "fix_description": fix_result.get("fix_description", ""),
                "fix_reasoning": fix_result.get("risk_assessment", ""),
                "status": "pending",
            }
            fix_result_db = db.table("fixes").insert(fix_payload).execute()

            db.table("errors").update({"status": "fixing"}).eq("id", error_id).execute()

            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "fixer", "generate_fix_complete", "success",
                entity_type="error", entity_id=error_id,
                output_summary={
                    "confidence_score": confidence,
                    "below_threshold": below_threshold,
                    "fix_description": fix_result.get("fix_description", "")[:200],
                },
                duration_ms=duration,
            )

            fix_record = fix_result_db.data[0] if fix_result_db.data else {}
            fix_record["below_threshold"] = below_threshold
            fix_record["patched_workflow"] = fix_result.get("patched_workflow", {})
            fix_record["changes_made"] = fix_result.get("changes_made", [])
            fix_record["test_suggestion"] = fix_result.get("test_suggestion", "")
            return fix_record

        except Exception as e:
            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "fixer", "generate_fix_error", "error",
                entity_type="error", entity_id=error_id,
                error_detail=str(e),
                duration_ms=duration,
            )
            logger.error(f"Fixer failed for error {error_id}: {e}", exc_info=True)
            raise

    async def _run_fix_generation(
        self,
        error_record: dict,
        classification: str,
        diagnosis: dict,
        workflow_json: dict,
    ) -> dict:
        prompt = build_fixer_prompt(
            workflow_name=error_record.get("workflow_name", "Unknown"),
            node_name=error_record.get("node_name", "Unknown"),
            classification=classification,
            diagnosis=diagnosis,
            workflow_json=workflow_json,
            error_message=error_record.get("error_message", ""),
        )

        message = self.client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=8096,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = message.content[0].text.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]

        result = json.loads(raw)

        required = ["patched_workflow", "confidence_score", "fix_description"]
        for field in required:
            if field not in result:
                raise ValueError(f"Claude fix response missing field: {field}")

        if not isinstance(result["patched_workflow"], dict):
            raise ValueError("patched_workflow must be a JSON object")

        return result
