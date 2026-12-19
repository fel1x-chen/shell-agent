CREATE TABLE outbox (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    run_id CHAR(32) NOT NULL,
    revision INT NOT NULL,
    runner_id VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    published_at DATETIME(6),
    UNIQUE KEY one_notification (run_id, revision),
    FOREIGN KEY (run_id, revision) REFERENCES decisions(run_id, revision),
    KEY pending (published_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

-- Include work awaiting a claim when upgrading from polling.
INSERT INTO outbox (run_id, revision, runner_id)
SELECT r.id, r.revision, v.runner_id
FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
WHERE r.workspace_id='count' AND r.status='approved' AND v.expires_at>UTC_TIMESTAMP(6);
