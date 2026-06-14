import json


def build_fixer_prompt(
    workflow_name: str,
    node_name: str,
    classification: str,
    diagnosis: dict,
    workflow_json: dict,
    error_message: str,
) -> str:
    workflow_str = json.dumps(workflow_json, indent=2)[:8000]
    diagnosis_str = json.dumps(diagnosis, indent=2)

    fix_type_guides = {
        "rate_limit": """
Generate a fix that injects a WAIT node immediately before the failing node.

The Wait node config in n8n JSON:
- type: "n8n-nodes-base.wait"
- parameters.amount: <calculated delay in seconds based on rate limit>
- parameters.unit: "seconds"
- The node must be inserted between the predecessor node and the failing node.
- Update the connections to route through the Wait node.

Produce the complete patched workflow JSON with the Wait node inserted.""",

        "data_format_error": """
Generate a fix that injects a FUNCTION node immediately before the failing node.
The Function node normalizes/transforms the input data to the expected shape.

n8n Function node config:
- type: "n8n-nodes-base.function" (for n8n v1) or "n8n-nodes-base.code" (for n8n v2)
- parameters.functionCode: <JavaScript that transforms input items>

The JavaScript should:
1. Access items via: items.map(item => {{ ... }})
2. Return the array of transformed items
3. Handle null/undefined fields safely with fallbacks
4. Be defensive — add try/catch with meaningful error

Produce the complete patched workflow JSON with the Function node inserted.""",

        "api_schema_change": """
Generate a fix that rewrites the field mappings in the failing node to match the new API response shape.

This involves:
- Finding the failing node in the workflow JSON by name
- Updating its parameters (field mappings, expressions, assignments) to use the new field paths
- Expressions in n8n use syntax: {{ $json.fieldName }} or {{ $node["NodeName"].json.fieldName }}

Produce the complete patched workflow JSON with updated field mappings.""",

        "network_timeout": """
Generate a fix that updates the failing node's retry configuration.

n8n nodes support retry on fail via the "onError" property and node settings:
- continueOnFail: false (keep failing loudly)
- maxTries: 3
- waitBetweenTries: 2000 (ms)

Add these to the failing node's "parameters" or node-level "retryOnFail" settings.

Produce the complete patched workflow JSON with retry config added.""",

        "logic_error": """
Generate a fix that corrects the expression, condition, or code in the failing node.

This involves:
- Finding the failing node
- Updating the specific expression/code that failed
- Ensuring the fix handles both the error case and the normal case

Produce the complete patched workflow JSON with the corrected logic.""",
    }

    guide = fix_type_guides.get(classification, """
Analyze the diagnosis and generate the most appropriate fix for this error type.
The fix must be expressed as a complete patched workflow JSON.""")

    return f"""You are a senior n8n automation engineer generating an automated fix for a failed workflow.

## Workflow: {workflow_name}
## Failed Node: {node_name}
## Error Classification: {classification}
## Error Message: {error_message}

## Root Cause Diagnosis:
{diagnosis_str}

## Fix Type Instructions:
{guide}

## Current Workflow JSON:
{workflow_str}

## Critical Requirements:
1. The output MUST be valid n8n workflow JSON that can be PUT directly to the n8n API
2. Preserve ALL existing nodes, connections, and settings — only add or modify what's needed
3. The fix must be minimal and surgical — change only what's broken
4. New nodes must have unique IDs (use format: "node-fix-<uuid_short>")
5. All connections must be valid — no dangling references
6. Preserve the workflow's id, name, and settings fields exactly

Respond with ONLY valid JSON in this exact structure, no markdown:
{{
  "patched_workflow": {{ <complete n8n workflow JSON> }},
  "changes_made": [
    "<change 1: what was changed and why>",
    "<change 2>",
    "<change 3>"
  ],
  "fix_description": "<one sentence plain-English summary of the fix>",
  "confidence_score": <float 0.0-1.0 — how confident you are this fix resolves the issue>,
  "risk_assessment": "<potential side effects or risks of this fix>",
  "test_suggestion": "<how to verify the fix worked — what to check in the test execution>"
}}"""
