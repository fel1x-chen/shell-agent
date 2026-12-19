-- Run daily in a fresh session. Set @retention_run to a run ID to limit the sweep.
-- Keep active work and the newest 24 hours of evidence. Once a revision expires,
-- its digest remains in the audit trail but cannot authorize a claim or report.
UPDATE runs r
JOIN run_revisions v ON v.run_id=r.id
JOIN audit_events e ON e.run_id=v.run_id AND e.revision=v.revision
LEFT JOIN audit_events newer ON newer.run_id=e.run_id AND newer.revision=e.revision
    AND newer.sequence>e.sequence
LEFT JOIN attempts a ON a.run_id=v.run_id AND a.revision=v.revision
SET v.candidate_argv=NULL, v.review_bytes=NULL, v.review_sha256=NULL,
    v.expires_at=NULL, a.result_json=NULL
WHERE (@retention_run IS NULL OR r.id=@retention_run)
  AND (v.candidate_argv IS NOT NULL OR v.review_bytes IS NOT NULL)
  AND newer.sequence IS NULL AND e.occurred_at<=UTC_TIMESTAMP(6) - INTERVAL 24 HOUR
  AND (v.revision<r.revision OR (e.sequence=r.event_sequence AND (
      r.status IN ('cancelled', 'declined', 'preparation_failed', 'preflight_failed',
                   'outcome_unknown', 'exited', 'timed_out', 'launch_failed')
      OR (r.status IN ('pending_review', 'approved') AND v.expires_at<=UTC_TIMESTAMP(6))
  )));
