-- Run once on a disposable MySQL 8.4 demo. The logs workspace cannot launch.
-- Keep fixture reviews live for two hours so all three load stages see the same inbox.
START TRANSACTION;
SET @start = UTC_TIMESTAMP(6);
SET @args = CONCAT('[', JSON_QUOTE('$1 == "ERROR" {n++} END {print n+0}'), ',"app.log"]');
SET @request = SHA2(CONCAT('{"workspace_id":"logs","argv":["/usr/bin/awk",', SUBSTRING(@args, 2), '}'), 256);
SET @prefix = '{"version":1,"project_id":"support","run_id":"';
SET @suffix = CONCAT('","revision":1,"runner_id":"linux-01","snapshot_id":"logs-17",',
    '"executable":"/usr/bin/awk","executable_sha256":"', SHA2('p0:/usr/bin/awk', 256),
    '","args":', @args, ',"script":null,"cwd":"/workspace","access":"read-only",',
    '"network":"none","timeout_seconds":10,"policy_version":"p0"}');

INSERT INTO runs (id, project_id, workspace_id, requester_id, idempotency_key, request_sha256,
                  revision, status, event_sequence, created_at)
WITH RECURSIVE digit (d) AS (
    SELECT 0 UNION ALL SELECT d+1 FROM digit WHERE d < 9
), numbers AS (
    SELECT a.d + 10*b.d + 100*c.d + 1000*d.d + 10000*e.d AS n
    FROM digit a CROSS JOIN digit b CROSS JOIN digit c CROSS JOIN digit d CROSS JOIN digit e
)
SELECT CONCAT('beef', LPAD(n, 28, '0')), 'support', 'logs', 'alice', CONCAT('bench-', n), @request,
       1, IF(MOD(n,10)=0, 'pending_review', 'cancelled'), IF(MOD(n,10)=0, 1, 2),
       TIMESTAMPADD(MICROSECOND, n-100000, @start)
FROM numbers ORDER BY n;

INSERT INTO run_revisions (run_id, revision, review_bytes, review_sha256, expires_at)
SELECT id, 1, CONCAT(@prefix, id, @suffix), SHA2(CONCAT(@prefix, id, @suffix), 256),
       created_at + INTERVAL 2 HOUR
FROM runs WHERE id LIKE 'beef%' AND idempotency_key LIKE 'bench-%';

INSERT INTO audit_events (run_id, sequence, revision, event, actor_id, occurred_at, review_sha256, outcome)
SELECT r.id, s.seq, 1, IF(s.seq=1, 'submitted', 'cancelled'), 'alice',
       TIMESTAMPADD(MICROSECOND, s.seq-1, r.created_at), v.review_sha256,
       IF(s.seq=1, 'pending_review', 'cancelled')
FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
JOIN (SELECT 1 AS seq UNION ALL SELECT 2) s ON s.seq<=r.event_sequence
WHERE r.id LIKE 'beef%' AND r.idempotency_key LIKE 'bench-%';
COMMIT;

ANALYZE TABLE runs, run_revisions, audit_events;
SELECT status, COUNT(*) AS synthetic_runs
FROM runs WHERE id LIKE 'beef%' AND idempotency_key LIKE 'bench-%' GROUP BY status;
