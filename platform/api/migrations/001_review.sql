CREATE TABLE projects (
    id VARCHAR(64) PRIMARY KEY
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE project_members (
    project_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(255) NOT NULL,
    role ENUM('requester', 'reviewer', 'auditor', 'administrator') NOT NULL,
    PRIMARY KEY (project_id, user_id, role),
    FOREIGN KEY (project_id) REFERENCES projects(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE workspaces (
    project_id VARCHAR(64) NOT NULL,
    id VARCHAR(64) NOT NULL,
    runner_id VARCHAR(64) NOT NULL,
    snapshot_id VARCHAR(64) NOT NULL,
    PRIMARY KEY (project_id, id),
    FOREIGN KEY (project_id) REFERENCES projects(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE runs (
    id CHAR(32) PRIMARY KEY,
    project_id VARCHAR(64) NOT NULL,
    workspace_id VARCHAR(64) NOT NULL,
    requester_id VARCHAR(255) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_sha256 CHAR(64) NOT NULL,
    revision INT NOT NULL,
    status ENUM('pending_review', 'approved', 'declined', 'cancelled') NOT NULL,
    event_sequence INT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    FOREIGN KEY (project_id, workspace_id) REFERENCES workspaces(project_id, id),
    UNIQUE KEY submission (project_id, requester_id, idempotency_key),
    KEY review_inbox (project_id, status, created_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE run_revisions (
    run_id CHAR(32) NOT NULL,
    revision INT NOT NULL CHECK (revision > 0),
    review_bytes BLOB NOT NULL,
    review_sha256 CHAR(64) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    PRIMARY KEY (run_id, revision),
    FOREIGN KEY (run_id) REFERENCES runs(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE decisions (
    run_id CHAR(32) NOT NULL,
    revision INT NOT NULL,
    reviewer_id VARCHAR(255) NOT NULL,
    decision ENUM('approve', 'decline') NOT NULL,
    PRIMARY KEY (run_id, revision),
    FOREIGN KEY (run_id, revision) REFERENCES run_revisions(run_id, revision)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE audit_events (
    run_id CHAR(32) NOT NULL,
    sequence INT NOT NULL,
    revision INT NOT NULL,
    event ENUM('submitted', 'revised', 'approved', 'declined', 'cancelled') NOT NULL,
    actor_id VARCHAR(255) NOT NULL,
    occurred_at DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    review_sha256 CHAR(64) NOT NULL,
    outcome VARCHAR(32) NOT NULL,
    PRIMARY KEY (run_id, sequence),
    FOREIGN KEY (run_id, revision) REFERENCES run_revisions(run_id, revision)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
