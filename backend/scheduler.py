"""
Orchestration scheduler — runs the full self-healing pipeline every 5 minutes.
Order: Monitor → Classify → Diagnose → Fix → Deploy → Notify
"""
import asyncio
import logging
import os

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from agents import (
    ClassifierAgent,
    DeployerAgent,
    DiagnoserAgent,
    FixerAgent,
    MonitorAgent,
    NotifierAgent,
)
from db import get_client, log_agent_action

logger = logging.getLogger(__name__)

CONFIDENCE_THRESHOLD = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.85"))
POLL_INTERVAL_MINUTES = int(os.environ.get("POLL_INTERVAL_MINUTES", "5"))

_scheduler: AsyncIOScheduler | None = None


async def run_healing_cycle() -> None:
    """Single pass of the full self-healing pipeline."""
    logger.info("Starting self-healing cycle...")

    monitor = MonitorAgent()
    classifier = ClassifierAgent()
    diagnoser = DiagnoserAgent()
    fixer = FixerAgent()
    deployer = DeployerAgent()
    notifier = NotifierAgent()

    await log_agent_action("scheduler", "cycle_start", "started")

    try:
        # Phase 1: Detect new errors
        new_errors = await monitor.run()
        logger.info(f"Monitor detected {len(new_errors)} new errors")

        for error_record in new_errors:
            await _process_error(
                error_record, classifier, diagnoser, fixer, deployer, notifier
            )

        await log_agent_action(
            "scheduler", "cycle_complete", "success",
            output_summary={"errors_processed": len(new_errors)},
        )

    except Exception as e:
        await log_agent_action(
            "scheduler", "cycle_error", "error",
            error_detail=str(e),
        )
        logger.error(f"Healing cycle failed: {e}", exc_info=True)


async def _process_error(
    error_record: dict,
    classifier: ClassifierAgent,
    diagnoser: DiagnoserAgent,
    fixer: FixerAgent,
    deployer: DeployerAgent,
    notifier: NotifierAgent,
) -> None:
    workflow_name = error_record.get("workflow_name", "Unknown Workflow")
    error_id = error_record.get("id")

    logger.info(f"Processing error {error_id} in workflow '{workflow_name}'")

    # Notify: error detected
    await notifier.notify_error_detected(error_record, workflow_name)

    try:
        # Phase 2: Classify
        classification_result = await classifier.classify(error_record)
        error_record["classification"] = classification_result.get("classification")
        error_record["classification_confidence"] = classification_result.get("confidence_score")

        # Phase 3: Diagnose
        diagnosis = await diagnoser.diagnose(error_record, classification_result)
        error_record["diagnosis"] = diagnosis

        # Auth expired → always escalate immediately
        if classification_result.get("classification") == "auth_expired":
            await _escalate(error_record, workflow_name, diagnosis, notifier, reason="auth_expired")
            return

        # Cannot auto-fix → escalate
        if not diagnosis.get("can_auto_fix", False):
            reason = diagnosis.get("cannot_auto_fix_reason", "Claude determined fix cannot be automated")
            await _escalate(error_record, workflow_name, diagnosis, notifier, reason=reason)
            return

        # Phase 4: Generate fix
        workflow_json = error_record.get("workflow_json") or {}
        fix_record = await fixer.generate_fix(
            error_record,
            classification=classification_result.get("classification", "unknown"),
            diagnosis=diagnosis,
            workflow_json=workflow_json,
        )

        if not fix_record:
            await _escalate(error_record, workflow_name, diagnosis, notifier, reason="Fixer returned no fix")
            return

        confidence = fix_record.get("confidence_score", 0)

        # Below confidence threshold → notify but don't auto-deploy
        if fix_record.get("below_threshold", False):
            logger.info(
                f"Fix confidence {confidence:.2f} below threshold {CONFIDENCE_THRESHOLD} "
                f"— notifying for human approval"
            )
            await notifier.notify_below_threshold(
                fix_record, workflow_name, diagnosis, CONFIDENCE_THRESHOLD
            )
            return

        # Phase 5: Deploy
        await notifier.notify_fix_deployed(
            fix_record, workflow_name, fix_record.get("changes_made", [])
        )

        deploy_result = await deployer.deploy_and_verify(
            fix_record,
            error_record,
            original_input_data=error_record.get("input_data"),
        )

        # Phase 6: Notify result
        if deploy_result.get("success"):
            await notifier.notify_fix_verified(fix_record, workflow_name)
        elif deploy_result.get("rolled_back"):
            await notifier.notify_fix_failed_rollback(
                fix_record, workflow_name, deploy_result.get("test_result", {})
            )
            await _escalate(
                error_record, workflow_name, diagnosis, notifier,
                reason="Auto-fix deployed but test execution failed — rolled back"
            )

    except Exception as e:
        logger.error(f"Pipeline failed for error {error_id}: {e}", exc_info=True)
        # Attempt escalation so the error isn't silently dropped
        try:
            db = get_client()
            db.table("errors").update({"status": "escalated"}).eq("id", error_id).execute()
            await notifier.notify_escalation(
                error_record,
                workflow_name,
                diagnosis={"cause": f"Pipeline exception: {e}", "manual_steps": []},
                escalation_id=error_id or "",
            )
        except Exception as inner:
            logger.error(f"Escalation fallback also failed: {inner}")


async def _escalate(
    error_record: dict,
    workflow_name: str,
    diagnosis: dict,
    notifier: NotifierAgent,
    reason: str,
) -> None:
    db = get_client()
    error_id = error_record.get("id")

    escalation_payload = {
        "error_id": error_id,
        "workflow_id": error_record.get("workflow_id"),
        "n8n_workflow_id": error_record.get("n8n_workflow_id"),
        "reason": reason,
        "diagnosis": diagnosis,
        "proposed_fix": diagnosis.get("proposed_fix", {}).get("description"),
        "manual_steps": diagnosis.get("manual_steps", []),
        "status": "open",
    }
    esc_result = db.table("escalations").insert(escalation_payload).execute()
    escalation_id = esc_result.data[0]["id"] if esc_result.data else error_id or ""

    db.table("errors").update({"status": "escalated"}).eq("id", error_id).execute()
    db.table("workflows").update({"status": "down"}).eq("id", error_record.get("workflow_id")).execute()

    slack_ts = await notifier.notify_escalation(
        error_record, workflow_name, diagnosis, escalation_id
    )

    if slack_ts:
        db.table("escalations").update({"slack_message_ts": slack_ts}).eq("id", escalation_id).execute()

    await log_agent_action(
        "scheduler", "escalation_created", "success",
        entity_type="escalations", entity_id=escalation_id,
        output_summary={"reason": reason},
    )


def get_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler()
        _scheduler.add_job(
            run_healing_cycle,
            trigger=IntervalTrigger(minutes=POLL_INTERVAL_MINUTES),
            id="healing_cycle",
            name="Self-Healing Cycle",
            replace_existing=True,
            max_instances=1,  # Prevent overlapping runs
        )
    return _scheduler
