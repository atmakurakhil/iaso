import json
import logging
import os
import time

import anthropic

from db import get_client, log_agent_action
from prompts import build_diagnoser_prompt

logger = logging.getLogger(__name__)

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")


class DiagnoserAgent:
    """Uses Claude to perform deep root cause analysis on classified errors."""

    def __init__(self):
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    async def diagnose(self, error_record: dict, classification_result: dict) -> dict:
        t0 = time.monotonic()
        error_id = error_record["id"]

        await log_agent_action(
            "diagnoser", "diagnose_start", "started",
            entity_type="error", entity_id=error_id,
            input_summary={"classification": classification_result.get("classification")},
        )

        try:
            diagnosis = await self._run_diagnosis(error_record, classification_result)

            db = get_client()
            db.table("errors").update({
                "diagnosis": diagnosis,
                "status": "diagnosed",
            }).eq("id", error_id).execute()

            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "diagnoser", "diagnose_complete", "success",
                entity_type="error", entity_id=error_id,
                output_summary={
                    "can_auto_fix": diagnosis.get("can_auto_fix"),
                    "confidence_score": diagnosis.get("confidence_score"),
                    "fix_type": diagnosis.get("proposed_fix", {}).get("fix_type"),
                },
                duration_ms=duration,
            )
            return diagnosis

        except Exception as e:
            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "diagnoser", "diagnose_error", "error",
                entity_type="error", entity_id=error_id,
                error_detail=str(e),
                duration_ms=duration,
            )
            logger.error(f"Diagnoser failed for error {error_id}: {e}", exc_info=True)
            raise

    async def _run_diagnosis(self, error_record: dict, classification_result: dict) -> dict:
        prompt = build_diagnoser_prompt(
            workflow_name=error_record.get("workflow_name", "Unknown"),
            node_name=error_record.get("node_name", "Unknown"),
            error_message=error_record.get("error_message", ""),
            error_stack=error_record.get("error_stack"),
            input_data=error_record.get("input_data"),
            workflow_json=error_record.get("workflow_json"),
            classification=classification_result.get("classification", "unknown"),
            classification_reasoning=classification_result.get("reasoning", ""),
        )

        message = self.client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = message.content[0].text.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        diagnosis = json.loads(raw)

        required = ["cause", "confidence_score", "can_auto_fix", "proposed_fix"]
        for field in required:
            if field not in diagnosis:
                raise ValueError(f"Claude diagnosis missing field: {field}")

        # Auth errors can NEVER be auto-fixed
        if classification_result.get("classification") == "auth_expired":
            diagnosis["can_auto_fix"] = False
            diagnosis["cannot_auto_fix_reason"] = (
                "Authentication credentials cannot be automatically refreshed. "
                "Human must update the credential in n8n."
            )

        return diagnosis
