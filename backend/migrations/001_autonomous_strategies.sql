-- Apply once to an existing production database before deploying the strategy endpoints.
CREATE TABLE IF NOT EXISTS autonomous_strategies (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    analysis_id VARCHAR(36) NOT NULL,
    target_url VARCHAR(2048),
    model VARCHAR(100) NOT NULL,
    evidence JSON NOT NULL,
    proposal JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_autonomous_strategies_project_id ON autonomous_strategies (project_id);
