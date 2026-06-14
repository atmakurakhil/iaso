import json


def build_diagnoser_prompt(
    workflow_name: str,
    node_name: str,
    error_message: str,
    error_stack: str | None,
    input_data: dict | None,
    workflow_json: dict | None,
    classification: str,
    classification_reasoning: str,
) -> str:
    input_snippet = json.dumps(input_data, indent=2)[:3000] if input_data else "N/A"
    stack_snippet = (error_stack or "")[:4000]
    workflow_snippet = json.dumps(workflow_json, indent=2)[:5000] if workflow_json else "N/A"

    type_guides = {
        "api_schema_change": """
Focus on:
- Which exact fields are missing, renamed, or restructured in the API response
- The old vs new expected response shape
- Which n8n expressions reference the changed fields
- Whether this is a breaking v2 migration or a subtle field rename""",

        "auth_expired": """
Focus on:
- Which credential or token type expired (OAuth2 access_token, API key, webhook secret)
- The service/integration that owns the credential
- Whether it's truly expired vs revoked vs permission scope reduced
- Manual steps a human would need to take to refresh it (be specific about where to find this in n8n)""",

        "rate_limit": """
Focus on:
- The specific rate limit hit (requests/minute, requests/day, concurrent connections)
- How to detect the exact limit from the error
- Optimal retry delay to use (consider exponential backoff if repeated)
- Whether batching or pagination would prevent recurrence""",

        "network_timeout": """
Focus on:
- Whether the endpoint is permanently down vs temporarily unreachable
- The timeout threshold that triggered this
- Whether a retry would succeed or if the target service is degraded
- Recommended retry strategy (immediate vs delayed vs circuit-break)""",

        "data_format_error": """
Focus on:
- The exact field with the bad value (name, type received, type expected)
- Whether this is a missing field or wrong type or null when non-null expected
- The transformation logic needed to normalize the input
- Whether this is a one-time bad record or a structural upstream change""",

        "logic_error": """
Focus on:
- The specific expression or condition that evaluated incorrectly
- The actual value vs the assumed value in the logic
- Which branch was taken vs which should have been taken
- How to rewrite the condition to handle this case correctly""",

        "unknown": """
Focus on:
- All available signals in the error and stack trace
- What the workflow was trying to accomplish
- The most likely root cause even if uncertain
- What additional information would be needed to confirm""",
    }

    type_guide = type_guides.get(classification, type_guides["unknown"])

    return f"""You are a senior automation engineer performing root cause analysis on a failed n8n workflow.

## Classification Already Determined: {classification}
## Classification Reasoning: {classification_reasoning}

## Workflow: {workflow_name}
## Failed Node: {node_name}

## Error Message:
{error_message}

## Error Stack Trace:
{stack_snippet or "Not available"}

## Input Data to Failed Node:
{input_snippet}

## Full Workflow JSON:
{workflow_snippet}

## Error-Type Specific Investigation Guide:
{type_guide}

## Your Task:
Perform deep root cause analysis. Be precise and specific — reference actual field names,
actual values, actual line numbers from the stack trace. Do not be vague.

For the proposed_fix:
- api_schema_change: describe exactly which field mappings to update and to what
- rate_limit: provide the exact delay in seconds to inject, and the node placement
- data_format_error: write the JavaScript normalization code for an n8n Function node
- network_timeout: describe retry config (attempts, delay, on_fail behavior)
- auth_expired: explain manual credential refresh steps (this CANNOT be auto-fixed)
- logic_error: write the corrected expression/code

Respond with ONLY valid JSON, no markdown:
{{
  "cause": "<precise root cause in 1-2 sentences>",
  "affected_node": "<node name as it appears in workflow JSON>",
  "affected_field": "<specific field or expression that failed, if applicable>",
  "confidence_score": <float 0.0-1.0>,
  "can_auto_fix": <true if auto-fixable, false if requires human>,
  "cannot_auto_fix_reason": "<if can_auto_fix is false, explain why>",
  "proposed_fix": {{
    "description": "<what the fix does in plain English>",
    "fix_type": "<one of: inject_wait_node | inject_function_node | rewrite_field_mappings | update_retry_config | escalate_only>",
    "implementation_detail": "<exact values, code, or JSON the fix should contain>",
    "risk_level": "<low | medium | high>",
    "rollback_safe": <true/false>
  }},
  "manual_steps": [
    "<step 1 if human intervention needed>",
    "<step 2 if human intervention needed>"
  ],
  "recurrence_prevention": "<how to prevent this same error class in the future>"
}}"""
