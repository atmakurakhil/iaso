import json
import logging
import os
import time

import anthropic

from db import get_client, log_agent_action
from prompts import build_classifier_prompt

logger = logging.getLogger(__name__)

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")


class ClassifierAgent:
    """Uses Claude to classify n8n errors into a fixed taxonomy."""

    def __init__(self):
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    async def classify(self, error_record: dict) -> dict:
        t0 = time.monotonic()
        error_id = error_record["id"]

        await log_agent_action(
            "classifier", "classify_start", "started",
            entity_type="error", entity_id=error_id,
            input_summary={"error_message": error_record.get("error_message", "")[:200]},
        )

        try:
            result = await self._run_classification(error_record)

            db = get_client()
            db.table("errors").update({
                "classification": result["classification"],
                "classification_confidence": result["confidence_score"],
                "status": "classified",
            }).eq("id", error_id).execute()

            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "classifier", "classify_complete", "success",
                entity_type="error", entity_id=error_id,
                output_summary={
                    "classification": result["classification"],
                    "confidence_score": result["confidence_score"],
                },
                duration_ms=duration,
            )
            return result

        except Exception as e:
            duration = int((time.monotonic() - t0) * 1000)
            await log_agent_action(
                "classifier", "classify_error", "error",
                entity_type="error", entity_id=error_id,
                error_detail=str(e),
                duration_ms=duration,
            )
            logger.error(f"Classifier failed for error {error_id}: {e}", exc_info=True)
            raise

    async def _run_classification(self, error_record: dict) -> dict:
        prompt = build_classifier_prompt(
            workflow_name=error_record.get("workflow_name", "Unknown"),
            node_name=error_record.get("node_name", "Unknown"),
            error_message=error_record.get("error_message", ""),
            error_stack=error_record.get("error_stack"),
            input_data=error_record.get("input_data"),
            workflow_json=error_record.get("workflow_json"),
        )

        message = self.client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = message.content[0].text.strip()
        # Strip markdown code fences if Claude adds them
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        result = json.loads(raw)

        # Validate required fields
        required = ["classification", "confidence_score"]
        for field in required:
            if field not in result:
                raise ValueError(f"Claude response missing field: {field}")

        valid_classes = {
            "api_schema_change", "auth_expired", "rate_limit",
            "network_timeout", "data_format_error", "logic_error", "unknown"
        }
        if result["classification"] not in valid_classes:
            logger.warning(f"Invalid classification '{result['classification']}', defaulting to unknown")
            result["classification"] = "unknown"
            result["confidence_score"] = 0.1

        return result
