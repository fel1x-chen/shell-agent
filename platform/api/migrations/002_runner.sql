ALTER TABLE workspaces
    ADD COLUMN policy_version VARCHAR(64) NOT NULL DEFAULT 'p0';

INSERT INTO workspaces (project_id, id, runner_id, snapshot_id, policy_version)
VALUES ('support', 'count', 'linux-01',
        'ab4e534eb0f503f1142c43ec34e9802d2b4f90275c104dec28f2775122b3be8b', 'p2');

CREATE TABLE count_expectations (
    snapshot_id VARCHAR(64) PRIMARY KEY,
    expected_count INT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

INSERT INTO count_expectations (snapshot_id, expected_count)
VALUES ('ab4e534eb0f503f1142c43ec34e9802d2b4f90275c104dec28f2775122b3be8b', 3);

ALTER TABLE runs
    MODIFY status ENUM('pending_review', 'approved', 'declined', 'cancelled',
                       'preparing', 'preparation_failed', 'preflight_failed', 'running',
                       'cancelling', 'outcome_unknown', 'exited', 'timed_out', 'launch_failed') NOT NULL;

ALTER TABLE run_revisions
    ADD COLUMN candidate_argv JSON,
    ADD COLUMN runner_id VARCHAR(64),
    ADD COLUMN snapshot_id VARCHAR(64),
    ADD COLUMN policy_version VARCHAR(64),
    MODIFY review_bytes BLOB NULL,
    MODIFY review_sha256 CHAR(64) NULL,
    MODIFY expires_at DATETIME(6) NULL,
    ADD CONSTRAINT complete_review CHECK (
        (review_bytes IS NOT NULL AND review_sha256 IS NOT NULL AND expires_at IS NOT NULL)
        OR (review_bytes IS NULL AND review_sha256 IS NULL AND expires_at IS NULL)
    );

ALTER TABLE decisions ADD COLUMN review_sha256 CHAR(64);

ALTER TABLE audit_events
    ADD COLUMN verification ENUM('passed','failed','unmeasured') NULL,
    MODIFY event ENUM('submitted', 'revised', 'approved', 'declined', 'cancelled',
                      'prepared', 'preparation_failed', 'preflight_failed', 'launch_intent',
                      'cancelling', 'outcome_unknown', 'reported') NOT NULL;

CREATE TABLE attempts (
    id CHAR(32) PRIMARY KEY,
    run_id CHAR(32) NOT NULL,
    revision INT NOT NULL,
    runner_id VARCHAR(64) NOT NULL,
    claimed_at DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    result_json BLOB,
    UNIQUE KEY one_launch (run_id, revision),
    FOREIGN KEY (run_id, revision) REFERENCES run_revisions(run_id, revision),
    KEY unresolved (runner_id, claimed_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
