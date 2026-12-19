-- Review inbox for bob, a distributed status lookup and the audit timeline.
EXPLAIN ANALYZE
SELECT r.id, r.revision, r.requester_id
FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
WHERE r.project_id='support' AND r.status='pending_review' AND r.requester_id<>'bob'
  AND v.expires_at>UTC_TIMESTAMP(6)
ORDER BY r.created_at DESC, r.id DESC LIMIT 25;

SET @run_id = CONCAT('beef', LPAD(50001, 28, '0'));
EXPLAIN ANALYZE
SELECT r.id, r.project_id, r.requester_id, r.workspace_id, r.revision,
       r.status, v.review_bytes, COALESCE(v.review_sha256, ''), COALESCE(v.runner_id, ''),
       COALESCE(v.snapshot_id, ''), COALESCE(v.policy_version, ''), v.candidate_argv
FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
WHERE r.id=@run_id FOR UPDATE;

EXPLAIN ANALYZE
SELECT sequence, revision, event, actor_id, DATE_FORMAT(occurred_at, '%Y-%m-%dT%H:%i:%s.%fZ'),
       review_sha256, outcome, COALESCE(verification,'')
FROM audit_events WHERE run_id=@run_id ORDER BY sequence;
