-- Self-Healing Automations: Supabase Schema

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Workflow registry
CREATE TABLE IF NOT EXISTS workflows (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    n8n_workflow_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'healthy' CHECK (status IN ('healthy', 'degraded', 'down', 'self-healed')),
    health_score INTEGER NOT NULL DEFAULT 100 CHECK (health_score BETWEEN 0 AND 100),
    is_active BOOLEAN NOT NULL DEFAULT true,
    last_checked_at TIMESTAMPTZ,
    last_error_at TIMESTAMPTZ,
    last_fixed_at TIMESTAMPTZ,
    workflow_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Execution log from n8n
CREATE TABLE IF NOT EXISTS executions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    n8n_execution_id TEXT UNIQUE NOT NULL,
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    n8n_workflow_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'error', 'waiting', 'running', 'unknown')),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    duration_ms INTEGER,
    raw_data JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_executions_workflow_id ON executions(workflow_id);
CREATE INDEX IF NOT EXISTS idx_executions_status ON executions(status);
CREATE INDEX IF NOT EXISTS idx_executions_started_at ON executions(started_at DESC);

-- Detected errors
CREATE TABLE IF NOT EXISTS errors (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    execution_id UUID NOT NULL REFERENCES executions(id) ON DELETE CASCADE,
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    n8n_workflow_id TEXT NOT NULL,
    n8n_execution_id TEXT NOT NULL,
    node_name TEXT,
    error_message TEXT NOT NULL,
    error_stack TEXT,
    error_type TEXT,
    input_data JSONB,
    classification TEXT CHECK (classification IN (
        'api_schema_change',
        'auth_expired',
        'rate_limit',
        'network_timeout',
        'data_format_error',
        'logic_error',
        'unknown'
    )),
    classification_confidence FLOAT,
    diagnosis JSONB,
    status TEXT NOT NULL DEFAULT 'detected' CHECK (status IN (
        'detected', 'classified', 'diagnosed', 'fixing', 'fixed', 'escalated', 'failed'
    )),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_errors_workflow_id ON errors(workflow_id);
CREATE INDEX IF NOT EXISTS idx_errors_status ON errors(status);
CREATE INDEX IF NOT EXISTS idx_errors_classification ON errors(classification);
CREATE INDEX IF NOT EXISTS idx_errors_created_at ON errors(created_at DESC);

-- Fix history
CREATE TABLE IF NOT EXISTS fixes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    error_id UUID NOT NULL REFERENCES errors(id) ON DELETE CASCADE,
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    n8n_workflow_id TEXT NOT NULL,
    fix_type TEXT NOT NULL,
    confidence_score FLOAT NOT NULL,
    original_workflow_json JSONB NOT NULL,
    patched_workflow_json JSONB NOT NULL,
    patch_diff JSONB,
    fix_description TEXT,
    fix_reasoning TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'deployed', 'verified', 'rolled_back', 'failed'
    )),
    deployed_at TIMESTAMPTZ,
    verified_at TIMESTAMPTZ,
    rolled_back_at TIMESTAMPTZ,
    test_execution_id TEXT,
    test_result JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fixes_error_id ON fixes(error_id);
CREATE INDEX IF NOT EXISTS idx_fixes_workflow_id ON fixes(workflow_id);
CREATE INDEX IF NOT EXISTS idx_fixes_status ON fixes(status);
CREATE INDEX IF NOT EXISTS idx_fixes_created_at ON fixes(created_at DESC);

-- Escalation queue (human intervention needed)
CREATE TABLE IF NOT EXISTS escalations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    error_id UUID NOT NULL REFERENCES errors(id) ON DELETE CASCADE,
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    n8n_workflow_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    diagnosis JSONB,
    proposed_fix TEXT,
    manual_steps JSONB,
    slack_message_ts TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved', 'dismissed')),
    acknowledged_by TEXT,
    acknowledged_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_escalations_status ON escalations(status);
CREATE INDEX IF NOT EXISTS idx_escalations_workflow_id ON escalations(workflow_id);
CREATE INDEX IF NOT EXISTS idx_escalations_created_at ON escalations(created_at DESC);

-- Agent action log (audit trail — never silent failures)
CREATE TABLE IF NOT EXISTS agent_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent TEXT NOT NULL CHECK (agent IN (
        'monitor', 'classifier', 'diagnoser', 'fixer', 'deployer', 'notifier', 'scheduler'
    )),
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id UUID,
    status TEXT NOT NULL CHECK (status IN ('started', 'success', 'error', 'skipped')),
    input_summary JSONB,
    output_summary JSONB,
    error_detail TEXT,
    duration_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_logs_agent ON agent_logs(agent);
CREATE INDEX IF NOT EXISTS idx_agent_logs_status ON agent_logs(status);
CREATE INDEX IF NOT EXISTS idx_agent_logs_created_at ON agent_logs(created_at DESC);

-- Materialized view for workflow health scores (refreshed by scheduler)
CREATE OR REPLACE VIEW workflow_health_summary AS
SELECT
    w.id,
    w.n8n_workflow_id,
    w.name,
    w.status,
    w.health_score,
    w.is_active,
    w.last_checked_at,
    w.last_error_at,
    w.last_fixed_at,
    COUNT(DISTINCT e.id) FILTER (WHERE e.status = 'error' AND e.started_at > NOW() - INTERVAL '7 days') AS errors_7d,
    COUNT(DISTINCT f.id) FILTER (WHERE f.status = 'verified' AND f.created_at > NOW() - INTERVAL '7 days') AS fixes_7d,
    COUNT(DISTINCT esc.id) FILTER (WHERE esc.status = 'open') AS open_escalations,
    AVG(EXTRACT(EPOCH FROM (f.verified_at - er.created_at)) * 1000) FILTER (
        WHERE f.status = 'verified' AND f.created_at > NOW() - INTERVAL '7 days'
    ) AS avg_mttr_ms
FROM workflows w
LEFT JOIN executions e ON e.workflow_id = w.id
LEFT JOIN errors er ON er.workflow_id = w.id
LEFT JOIN fixes f ON f.workflow_id = w.id
LEFT JOIN escalations esc ON esc.workflow_id = w.id
GROUP BY w.id, w.n8n_workflow_id, w.name, w.status, w.health_score, w.is_active,
         w.last_checked_at, w.last_error_at, w.last_fixed_at;

-- Global stats view
CREATE OR REPLACE VIEW global_stats AS
SELECT
    COUNT(DISTINCT e.id) FILTER (WHERE e.status = 'error') AS total_errors,
    COUNT(DISTINCT f.id) FILTER (WHERE f.status = 'verified') AS total_auto_fixed,
    COUNT(DISTINCT esc.id) AS total_escalated,
    AVG(EXTRACT(EPOCH FROM (f.verified_at - er.created_at)) * 1000) FILTER (
        WHERE f.status = 'verified'
    ) AS avg_mttr_ms,
    COUNT(DISTINCT e.id) FILTER (WHERE e.status = 'error' AND e.started_at > NOW() - INTERVAL '24 hours') AS errors_24h,
    COUNT(DISTINCT f.id) FILTER (WHERE f.status = 'verified' AND f.created_at > NOW() - INTERVAL '24 hours') AS fixes_24h
FROM executions e
FULL OUTER JOIN fixes f ON false
FULL OUTER JOIN errors er ON er.id = f.error_id
FULL OUTER JOIN escalations esc ON false;

-- Triggers for updated_at
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER workflows_updated_at BEFORE UPDATE ON workflows
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER errors_updated_at BEFORE UPDATE ON errors
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER fixes_updated_at BEFORE UPDATE ON fixes
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER escalations_updated_at BEFORE UPDATE ON escalations
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();
