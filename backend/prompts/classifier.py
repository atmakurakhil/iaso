import json


def build_classifier_prompt(
    workflow_name: str,
    node_name: str,
    error_message: str,
    error_stack: str | None,
    input_data: dict | None,
    workflow_json: dict | None,
) -> str:
    input_snippet = json.dumps(input_data, indent=2)[:2000] if input_data else "N/A"
    stack_snippet = (error_stack or "")[:3000]
    workflow_snippet = json.dumps(workflow_json, indent=2)[:3000] if workflow_json else "N/A"

    return f"""You are an expert n8n workflow automation engineer analyzing a workflow failure.

Your task is to classify this error into EXACTLY ONE of the following categories:
- api_schema_change   : The external API response shape changed (new/removed/renamed fields)
- auth_expired        : A credential, token, API key, or OAuth token has expired or been revoked
- rate_limit          : The external service returned a 429 or indicated too many requests
- network_timeout     : The endpoint was unreachable, connection timed out, or DNS failed
- data_format_error   : The input data had an unexpected shape, type, or missing required field
- logic_error         : A conditional branch, expression, or function node failed due to bad logic
- unknown             : None of the above match with sufficient confidence

## Workflow: {workflow_name}
## Failed Node: {node_name}

## Error Message:
{error_message}

## Error Stack Trace:
{stack_snippet or "Not available"}

## Input Data to Failed Node:
{input_snippet}

## Workflow Definition (truncated):
{workflow_snippet}

## Instructions:
Analyze ALL available information. Look for:
- HTTP status codes (401/403 → auth_expired, 429 → rate_limit, 5xx/timeout → network_timeout)
- Field access errors (`.data.result is undefined` → api_schema_change or data_format_error)
- Expression syntax errors in n8n → logic_error
- Type errors on input data → data_format_error

Respond with ONLY valid JSON, no markdown, no explanation:
{{
  "classification": "<one of the categories above>",
  "confidence_score": <float 0.0-1.0>,
  "reasoning": "<2-3 sentences explaining why this classification fits>",
  "key_signals": ["<signal 1>", "<signal 2>", "<signal 3>"]
}}"""
