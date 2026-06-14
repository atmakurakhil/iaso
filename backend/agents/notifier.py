import logging
import os
import time

import httpx

from db import get_client, log_agent_action

logger = logging.getLogger(__name__)

SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_CHANNEL = os.environ.get("SLACK_CHANNEL", "#alerts")
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "http://localhost:3000")


class NotifierAgent:
    """Sends structured Slack notifications for all self-healing lifecycle events."""

    async def notify_error_detected(
        self,
        error_record: dict,
        workflow_name: str,
    ) -> str | None:
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🔴 Workflow Error Detected"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {"type": "mrkdwn", "text": f"*Failed Node:*\n{error_record.get('node_name', 'Unknown')}"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Error:*\n```{error_record.get('error_message', '')[:500]}```",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"🤖 Self-healing agent is analyzing the error...",
                },
            },
            _dashboard_link(error_record.get("id"), "error"),
        ]
        return await self._send(blocks, f"🔴 Error in {workflow_name}: {error_record.get('error_message', '')[:100]}")

    async def notify_fix_deployed(
        self,
        fix_record: dict,
        workflow_name: str,
        changes_made: list[str],
    ) -> str | None:
        confidence = fix_record.get("confidence_score", 0)
        confidence_pct = f"{confidence * 100:.0f}%"
        changes_text = "\n".join(f"• {c}" for c in (changes_made or [])[:5]) or "No details available"

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🔧 Fix Deployed"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {"type": "mrkdwn", "text": f"*Confidence:*\n{confidence_pct}"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Fix:*\n{fix_record.get('fix_description', 'See dashboard for details')}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Changes Made:*\n{changes_text}",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "⏳ Running test execution to verify fix...",
                },
            },
            _dashboard_link(fix_record.get("id"), "fix"),
        ]
        return await self._send(blocks, f"🔧 Fix deployed for {workflow_name}")

    async def notify_fix_verified(
        self,
        fix_record: dict,
        workflow_name: str,
    ) -> str | None:
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "✅ Fix Verified — Workflow Back Online"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Fix Type:*\n{fix_record.get('fix_type', 'auto-patch')}",
                    },
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"✅ Test execution passed. {workflow_name} is healthy and running.",
                },
            },
            _dashboard_link(fix_record.get("id"), "fix"),
        ]
        return await self._send(blocks, f"✅ {workflow_name} self-healed successfully")

    async def notify_fix_failed_rollback(
        self,
        fix_record: dict,
        workflow_name: str,
        test_result: dict,
    ) -> str | None:
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "⚠️ Fix Failed — Rolled Back"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {"type": "mrkdwn", "text": f"*Status:*\nRolled back to original"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "The automated fix did not pass the test execution. "
                    "Original workflow restored. Escalating to human review.",
                },
            },
            _dashboard_link(fix_record.get("error_id"), "escalation"),
        ]
        return await self._send(blocks, f"⚠️ Auto-fix failed for {workflow_name} — escalating")

    async def notify_escalation(
        self,
        error_record: dict,
        workflow_name: str,
        diagnosis: dict,
        escalation_id: str,
    ) -> str | None:
        cause = diagnosis.get("cause", "Unknown cause")
        manual_steps = diagnosis.get("manual_steps", [])
        steps_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(manual_steps[:6]))

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🚨 Human Intervention Required"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Error Type:*\n{error_record.get('classification', 'Unknown')}",
                    },
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Root Cause:*\n{cause}",
                },
            },
        ]

        if steps_text:
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Recommended Steps:*\n{steps_text}",
                },
            })

        proposed_fix = diagnosis.get("proposed_fix", {})
        if proposed_fix.get("description"):
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Claude's Proposed Fix:*\n_{proposed_fix['description']}_",
                },
            })

        blocks.append(_dashboard_link(escalation_id, "escalation"))

        return await self._send(
            blocks,
            f"🚨 {workflow_name} needs human intervention: {error_record.get('classification', '')}",
        )

    async def notify_below_threshold(
        self,
        fix_record: dict,
        workflow_name: str,
        diagnosis: dict,
        threshold: float,
    ) -> str | None:
        confidence = fix_record.get("confidence_score", 0)
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🔶 Fix Ready — Awaiting Approval"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Confidence:*\n{confidence * 100:.0f}% (threshold: {threshold * 100:.0f}%)",
                    },
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"Claude generated a fix but confidence is below the auto-deploy threshold.\n"
                        f"*Fix:* {fix_record.get('fix_description', 'See dashboard')}\n"
                        f"*Diagnosis:* {diagnosis.get('cause', 'See dashboard')}"
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "Approve or reject this fix from the dashboard.",
                },
            },
            _dashboard_link(fix_record.get("id"), "fix"),
        ]
        return await self._send(
            blocks,
            f"🔶 Fix pending approval for {workflow_name} (confidence: {confidence * 100:.0f}%)",
        )

    async def _send(self, blocks: list[dict], fallback_text: str) -> str | None:
        t0 = time.monotonic()
        if not SLACK_BOT_TOKEN:
            logger.warning("SLACK_BOT_TOKEN not set — skipping Slack notification")
            return None

        payload = {
            "channel": SLACK_CHANNEL,
            "text": fallback_text,
            "blocks": blocks,
        }

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://slack.com/api/chat.postMessage",
                    headers={
                        "Authorization": f"Bearer {SLACK_BOT_TOKEN}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                data = resp.json()
                if not data.get("ok"):
                    logger.error(f"Slack error: {data.get('error')}")
                    return None

                ts = data.get("ts")
                duration = int((time.monotonic() - t0) * 1000)
                await log_agent_action(
                    "notifier", "slack_sent", "success",
                    output_summary={"channel": SLACK_CHANNEL, "ts": ts},
                    duration_ms=duration,
                )
                return ts

        except Exception as e:
            await log_agent_action(
                "notifier", "slack_error", "error",
                error_detail=str(e),
            )
            logger.error(f"Slack notification failed: {e}")
            return None


def _dashboard_link(entity_id: str | None, entity_type: str) -> dict:
    url = f"{DASHBOARD_URL}"
    if entity_type == "fix" and entity_id:
        url = f"{DASHBOARD_URL}/history?fix={entity_id}"
    elif entity_type == "escalation" and entity_id:
        url = f"{DASHBOARD_URL}/escalations?id={entity_id}"
    elif entity_type == "error" and entity_id:
        url = f"{DASHBOARD_URL}?error={entity_id}"

    return {
        "type": "actions",
        "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "View in Dashboard"},
                "url": url,
                "style": "primary",
            }
        ],
    }
