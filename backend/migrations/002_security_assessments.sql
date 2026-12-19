CREATE TABLE IF NOT EXISTS security_assessments (
    run_id VARCHAR(36) PRIMARY KEY REFERENCES test_runs(id) ON DELETE CASCADE,
    analysis_id VARCHAR(36) NOT NULL REFERENCES project_analyses(id),
    categories JSON NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    result JSON
);
