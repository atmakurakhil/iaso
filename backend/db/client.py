import os
from supabase import create_client, Client
from typing import Optional
import logging

logger = logging.getLogger(__name__)

_client: Optional[Client] = None


def get_client() -> Client:
    global _client
    if _client is None:
        url = os.environ["SUPABASE_URL"]
        key = os.environ["SUPABASE_SERVICE_KEY"]
        _client = create_client(url, key)
    return _client


async def log_agent_action(
    agent: str,
    action: str,
    status: str,
    entity_type: str = None,
    entity_id: str = None,
    input_summary: dict = None,
    output_summary: dict = None,
    error_detail: str = None,
    duration_ms: int = None,
) -> dict:
    """Audit log for every agent action. Never silent failures."""
    db = get_client()
    try:
        payload = {
            "agent": agent,
            "action": action,
            "status": status,
        }
        if entity_type:
            payload["entity_type"] = entity_type
        if entity_id:
            payload["entity_id"] = str(entity_id)
        if input_summary:
            payload["input_summary"] = input_summary
        if output_summary:
            payload["output_summary"] = output_summary
        if error_detail:
            payload["error_detail"] = error_detail
        if duration_ms is not None:
            payload["duration_ms"] = duration_ms

        result = db.table("agent_logs").insert(payload).execute()
        return result.data[0] if result.data else {}
    except Exception as e:
        # Log to stderr — don't let logging failures crash the system
        logger.error(f"Failed to write agent log: {e}")
        return {}
