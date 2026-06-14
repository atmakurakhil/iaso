# Self-Healing Automations

AI-powered n8n workflow monitoring and auto-repair system. Detects failures, diagnoses root causes with Claude, generates and deploys fixes automatically, and escalates what it can't fix.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         SCHEDULER (5 min)                           │
└────────────────────────────┬────────────────────────────────────────┘
                             │ every 5 min
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  MONITOR AGENT                                                      │
│  Poll n8n REST API → detect executions with status:error            │
│  Extract: workflow JSON, node name, error msg, stack, input data    │
│  Write: executions + errors tables in Supabase                      │
└────────────────────────────┬────────────────────────────────────────┘
                             │ for each new error
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  NOTIFIER: "🔴 Error detected"  →  Slack                           │
└────────────────────────────┬────────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│  CLASSIFIER AGENT (Claude)                                          │
│  Input: error msg + stack + input data + workflow JSON              │
│  Output: { classification, confidence_score, reasoning }            │
│  Classes: api_schema_change | auth_expired | rate_limit |           │
│           network_timeout | data_format_error | logic_error |       │
│           unknown                                                   │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                    ┌────────┴────────┐
           auth_expired             all others
                    │                    │
                    ▼                    ▼
          ┌──────────────┐   ┌─────────────────────────────────────┐
          │  ESCALATE    │   │  DIAGNOSER AGENT (Claude)           │
          │  (never      │   │  Deep RCA: cause, affected_node,    │
          │  auto-fix    │   │  proposed_fix, confidence_score,    │
          │  credentials)│   │  can_auto_fix, manual_steps         │
          └──────────────┘   └──────────────┬──────────────────────┘
                                            │
                                   ┌────────┴────────┐
                             can_auto_fix=true   can_auto_fix=false
                                   │                    │
                                   ▼                    ▼
                    ┌──────────────────────┐    ┌──────────────┐
                    │  FIXER AGENT (Claude)│    │  ESCALATE    │
                    │  Generate JSON patch │    │  with diag.  │
                    │  for n8n workflow    │    └──────────────┘
                    └──────────┬───────────┘
                               │
                    ┌──────────┴──────────┐
              confidence >= 0.85    confidence < 0.85
                    │                    │
                    ▼                    ▼
          ┌──────────────────┐  ┌───────────────────────┐
          │  DEPLOYER AGENT  │  │  NOTIFY: fix ready,   │
          │  PUT /workflows  │  │  needs approval       │
          │  Re-activate     │  │  Dashboard: approve   │
          │  Test execution  │  │  button shown         │
          └──────┬───────────┘  └───────────────────────┘
                 │
        ┌────────┴────────┐
     test passed      test failed
        │                 │
        ▼                 ▼
   ┌─────────┐      ┌──────────────┐
   │ VERIFY  │      │  ROLLBACK    │
   │ status: │      │  restore     │
   │ verified│      │  original    │
   └────┬────┘      │  JSON        │
        │           └──────┬───────┘
        ▼                  ▼
  ✅ Slack msg      🚨 Escalate
```

## What it can auto-fix

| Error Type | Auto-Fix Strategy | Confidence Needed |
|---|---|---|
| `rate_limit` | Inject Wait node with calculated delay before failing node | ≥ 0.85 |
| `data_format_error` | Inject Function node that normalizes input to expected shape | ≥ 0.85 |
| `api_schema_change` | Rewrite field mappings in the failing node to new paths | ≥ 0.85 |
| `network_timeout` | Add retry config (maxTries: 3, waitBetweenTries: 2000ms) | ≥ 0.85 |
| `logic_error` | Rewrite the failing expression/condition in the node | ≥ 0.85 |

## What it CANNOT auto-fix (always escalates)

| Error Type | Why | What you get |
|---|---|---|
| `auth_expired` | Cannot touch credentials programmatically | Slack escalation with exact credential name + n8n refresh steps |
| Any error with `can_auto_fix: false` | Claude determined fix is too risky | Full diagnosis + manual steps in escalation queue |
| Fix confidence < 0.85 | Not confident enough to auto-deploy | Slack notification + "Approve" button in dashboard |
| Test execution fails after fix | Fix didn't work | Automatic rollback + escalation |

## Setup

### 1. Clone and configure

```bash
git clone https://github.com/you/self-healing-automations
cp .env.example .env
# Edit .env with your keys
```

### 2. Supabase

1. Create a project at [supabase.com](https://supabase.com)
2. Go to SQL Editor → run `backend/db/schema.sql`
3. Copy your project URL and service role key to `.env`

### 3. n8n

1. In n8n, go to **Settings → n8n API** and generate an API key
2. Set `N8N_BASE_URL` to your n8n instance URL (e.g. `https://n8n.yourdomain.com`)
3. Set `N8N_API_KEY` to the generated key
4. (Optional) Add a webhook: `POST /api/webhooks/n8n` to get instant failure notifications instead of waiting for the poll

### 4. Slack

1. Create a Slack app at [api.slack.com](https://api.slack.com/apps)
2. Add the `chat:write` OAuth scope
3. Install to your workspace and copy the Bot Token (`xoxb-...`)
4. Invite the bot to your `#self-healing-alerts` channel
5. Set `SLACK_BOT_TOKEN` and `SLACK_CHANNEL` in `.env`

### 5. Run locally

```bash
# Backend
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev
# Open http://localhost:3000
```

### 6. Deploy to Railway

```bash
# Install Railway CLI
npm install -g @railway/cli

# Deploy backend
railway login
railway new self-healing-backend
railway up --service backend

# Deploy frontend
railway new self-healing-frontend
# Set NEXT_PUBLIC_API_URL=https://your-backend.railway.app
railway up --service frontend
```

Set all environment variables in Railway dashboard under each service's Variables tab.

## Demo Scenario

Here's a complete walkthrough of the system auto-healing a rate limit error:

**Setup:** You have an n8n workflow "Fetch CRM Contacts" that calls the HubSpot API every hour.

**1. Error occurs** (11:04 AM)
- HubSpot returns 429 Too Many Requests
- The n8n execution fails with: `Error: Request failed with status code 429`
- Monitor agent detects this on its 11:05 AM poll

**2. Classification** (11:05:03 AM)
```json
{
  "classification": "rate_limit",
  "confidence_score": 0.97,
  "reasoning": "HTTP 429 status code with 'Too Many Requests' message. Rate-Limit-Remaining header is 0."
}
```
Slack: `🔴 Error in Fetch CRM Contacts: Request failed with status code 429`

**3. Diagnosis** (11:05:06 AM)
```json
{
  "cause": "HubSpot API rate limit exceeded (100 req/10s). Workflow triggers too frequently without throttling.",
  "proposed_fix": {
    "fix_type": "inject_wait_node",
    "implementation_detail": "Insert Wait node with 12 second delay before the HTTP Request node"
  },
  "confidence_score": 0.91,
  "can_auto_fix": true
}
```

**4. Fix generated** (11:05:15 AM)
- Claude generates complete patched workflow JSON with a Wait node (12s) inserted before the HTTP node
- Confidence: 91% → above 85% threshold → auto-deploy

**5. Deploy** (11:05:18 AM)
- `PUT /api/v1/workflows/42` with patched JSON
- Workflow re-activated
- Test execution triggered with original input data

**6. Verification** (11:05:45 AM)
- Test execution succeeds ✅
- Fix marked `verified`
- Workflow status: `self-healed`

Slack: `✅ Fix Verified — Fetch CRM Contacts back online`

**Total downtime: ~41 seconds. Zero human intervention.**

## Dashboard

| Page | URL | What it shows |
|---|---|---|
| Health Board | `/` | All workflows with status, health score, error counts, error feed |
| Fix History | `/history` | Every fix with before/after JSON diff; approve pending fixes |
| Escalations | `/escalations` | Open escalations with diagnosis + manual steps; acknowledge/resolve |

## Configuration

| Variable | Default | Description |
|---|---|---|
| `CONFIDENCE_THRESHOLD` | `0.85` | Min confidence to auto-deploy a fix |
| `POLL_INTERVAL_MINUTES` | `5` | How often to poll n8n for failures |
| `TEST_EXECUTION_TIMEOUT_S` | `60` | Max seconds to wait for test execution result |
| `CLAUDE_MODEL` | `claude-sonnet-4-6` | Claude model to use for all agents |

## File Structure

```
self-healing-automations/
├── backend/
│   ├── main.py              # FastAPI app + all API routes
│   ├── scheduler.py         # APScheduler + full pipeline orchestration
│   ├── agents/
│   │   ├── monitor.py       # n8n execution poller
│   │   ├── classifier.py    # Claude error classification
│   │   ├── diagnoser.py     # Claude root cause analysis
│   │   ├── fixer.py         # Claude fix generation
│   │   ├── deployer.py      # n8n API patch + rollback + test verification
│   │   └── notifier.py      # Slack notifications
│   ├── db/
│   │   ├── schema.sql       # All Supabase tables + views + triggers
│   │   └── client.py        # Supabase client + audit log helper
│   ├── prompts/
│   │   ├── classifier.py    # Classification prompt
│   │   ├── diagnoser.py     # Root cause analysis prompt
│   │   └── fixer.py         # Fix generation prompts per error type
│   └── requirements.txt
├── frontend/
│   ├── app/
│   │   ├── page.tsx             # Health board
│   │   ├── history/page.tsx     # Fix history + approve pending fixes
│   │   └── escalations/page.tsx # Human intervention queue
│   └── components/
│       ├── NavBar.tsx
│       ├── WorkflowCard.tsx
│       ├── ErrorFeed.tsx
│       ├── FixDiff.tsx
│       └── StatsBar.tsx
├── .env.example
├── railway.json
└── README.md
```
