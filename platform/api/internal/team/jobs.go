package team

import (
	"encoding/json"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/review"
)

type job struct {
	Action   string          `json:"action"`
	RunID    string          `json:"run_id"`
	Revision int32           `json:"revision"`
	Project  string          `json:"project_id"`
	Runner   string          `json:"runner_id"`
	Snapshot string          `json:"snapshot_id"`
	Policy   string          `json:"policy_version"`
	Timeout  int             `json:"timeout_seconds"`
	Argv     json.RawMessage `json:"argv,omitempty"`
	Review   []byte          `json:"review_base64,omitempty"`
	Digest   string          `json:"review_sha256,omitempty"`
	Attempt  string          `json:"attempt_id,omitempty"`
}

func (q *request) jobs() (any, error) {
	id := q.c.Query("run_id")
	if _, err := q.reconcile(id, q.actor); err != nil {
		return nil, err
	}
	rows, err := q.tx.QueryContext(q.ctx, `
        SELECT r.id, r.revision, r.status, r.project_id, v.snapshot_id, v.policy_version,
               v.candidate_argv, v.review_bytes, COALESCE(v.review_sha256,''), COALESCE(a.id,'')
        FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
        JOIN workspaces w ON w.project_id=r.project_id AND w.id=r.workspace_id
        LEFT JOIN project_members u ON u.project_id=r.project_id AND u.user_id=r.requester_id AND u.role='requester'
        LEFT JOIN decisions d ON d.run_id=r.id AND d.revision=r.revision AND d.decision='approve'
        LEFT JOIN project_members m ON m.project_id=r.project_id AND m.user_id=d.reviewer_id AND m.role='reviewer'
        LEFT JOIN attempts a ON a.run_id=r.id AND a.revision=r.revision
        WHERE r.project_id='support' AND r.workspace_id='count' AND v.runner_id=? AND v.policy_version='p2'
          AND (?='' OR r.id=?)
          AND (r.status='cancelling' OR (
              w.runner_id=v.runner_id AND w.snapshot_id=v.snapshot_id AND w.policy_version=v.policy_version
              AND u.user_id IS NOT NULL AND (r.status='preparing' OR (
                  r.status='approved' AND v.expires_at > UTC_TIMESTAMP(6) AND m.user_id IS NOT NULL
                  AND m.user_id<>u.user_id AND d.review_sha256=v.review_sha256
              ))
          ))
        ORDER BY r.created_at, r.id`, q.actor, id, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	jobs := []job{}
	for rows.Next() {
		j := job{Runner: q.actor, Timeout: 10}
		var state string
		var candidate []byte
		if err := rows.Scan(&j.RunID, &j.Revision, &state, &j.Project, &j.Snapshot, &j.Policy,
			&candidate, &j.Review, &j.Digest, &j.Attempt); err != nil {
			return nil, err
		}
		switch state {
		case "preparing":
			j.Action = "prepare"
			j.Argv = candidate
		case "approved":
			j.Action = "claim"
			if _, err := review.Verify(j.Review, j.Digest); err != nil {
				return nil, err
			}
		case "cancelling":
			j.Action = "cancel"
			j.Review, j.Digest = nil, ""
		}
		jobs = append(jobs, j)
	}
	return map[string][]job{"jobs": jobs}, rows.Err()
}

// An unanswered claim consumes its launch opportunity, including when the response was lost.
func (q *request) reconcile(id, runner string) (bool, error) {
	rows, err := q.tx.QueryContext(q.ctx, `
        SELECT a.run_id FROM attempts a JOIN runs r ON r.id=a.run_id AND r.revision=a.revision
        WHERE r.status IN ('running','cancelling') AND a.claimed_at <= UTC_TIMESTAMP(6) - INTERVAL 30 SECOND
          AND (?='' OR a.run_id=?) AND (?='' OR a.runner_id=?)`, id, id, runner, runner)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	var ids []string
	for rows.Next() {
		var runID string
		if err := rows.Scan(&runID); err != nil {
			return false, err
		}
		ids = append(ids, runID)
	}
	if err := rows.Err(); err != nil {
		return false, err
	}
	for _, runID := range ids {
		r, err := q.load(runID, true)
		if err != nil {
			return false, err
		}
		if r.State == "running" || r.State == "cancelling" {
			r.State = "outcome_unknown"
			if _, err := q.record(r, "outcome_unknown"); err != nil {
				return false, err
			}
		}
	}
	return len(ids) != 0, nil
}
