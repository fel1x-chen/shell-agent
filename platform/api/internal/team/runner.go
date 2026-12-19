package team

import (
	"database/sql"
	"encoding/base64"
	"slices"
	"strings"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/review"
	"github.com/gin-gonic/gin"
)

func (q *request) assigned(revision int32) (*run, error) {
	r, err := q.load(q.c.Param("run"), true)
	if err != nil {
		return nil, err
	}
	if r.Project != "support" || r.workspace != "count" || r.runner != q.actor {
		return nil, notFound
	}
	if r.Revision != revision {
		return nil, conflict
	}
	return r, nil
}

func (q *request) checkWorkspace(r *run) error {
	var allowed int
	err := q.tx.QueryRowContext(q.ctx, `
        SELECT 1 FROM workspaces
        WHERE project_id=? AND id=? AND runner_id=? AND snapshot_id=? AND policy_version='p2'
        FOR SHARE`, r.Project, r.workspace, q.actor, r.snapshot).Scan(&allowed)
	if err == sql.ErrNoRows {
		return conflict
	}
	return err
}

func (r *run) matches(s review.Spec) bool {
	if s.ProjectID != r.Project || s.RunID != r.ID || s.Revision != r.Revision ||
		s.RunnerID != r.runner || s.SnapshotID != r.snapshot || s.TimeoutSeconds != 10 ||
		s.PolicyVersion != "p2" || r.policy != s.PolicyVersion {
		return false
	}
	program := r.argv[0]
	if s.Executable != program && !(program == "/usr/bin/awk" && s.Executable == "/usr/bin/mawk") {
		return false
	}
	script := program == "/usr/bin/bash" && len(r.argv) > 1 && r.argv[1] == "-c"
	return (s.Script != nil) == script && slices.Equal(s.Argv()[1:], r.argv[1:])
}

func (q *request) prepare() (any, error) {
	var input struct {
		Revision int32  `json:"revision"`
		Review   string `json:"review_base64"`
		Digest   string `json:"review_sha256"`
		Error    string `json:"error"`
	}
	if q.decode(&input) != nil || input.Revision < 1 {
		return nil, badInput
	}
	r, err := q.assigned(input.Revision)
	if err != nil {
		return nil, err
	}
	if r.State != "preparing" {
		return nil, conflict
	}
	if err := q.checkWorkspace(r); err != nil {
		return nil, err
	}
	if input.Error != "" {
		if input.Error != "preparation_failed" || input.Review != "" || input.Digest != "" {
			return nil, badInput
		}
		r.State = "preparation_failed"
		return q.record(r, r.State)
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(input.Review)
	if err != nil || strings.ContainsAny(input.Review, "\r\n") {
		return nil, badInput
	}
	spec, err := review.Verify(raw, input.Digest)
	if err != nil {
		return nil, badInput
	}
	if !r.matches(spec) {
		return nil, conflict
	}
	_, err = q.tx.ExecContext(q.ctx, `
        UPDATE run_revisions SET review_bytes=?, review_sha256=?, expires_at=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE
        WHERE run_id=? AND revision=?`, raw, input.Digest, r.ID, r.Revision)
	if err != nil {
		return nil, err
	}
	r.State, r.Review, r.Digest = "pending_review", raw, input.Digest
	return q.record(r, "prepared")
}

func (q *request) claim() (any, error) {
	var input struct {
		Revision int32  `json:"revision"`
		Digest   string `json:"review_sha256"`
		Error    string `json:"error"`
	}
	if q.decode(&input) != nil || input.Revision < 1 || !digestPattern.MatchString(input.Digest) ||
		(input.Error != "" && input.Error != "preflight_failed") {
		return nil, badInput
	}
	r, err := q.assigned(input.Revision)
	if err != nil {
		return nil, err
	}
	if r.State != "approved" || input.Digest != r.Digest || !r.matches(r.spec) {
		return nil, conflict
	}
	if err := q.checkWorkspace(r); err != nil {
		return nil, err
	}
	var authorized int
	err = q.tx.QueryRowContext(q.ctx, `
        SELECT 1 FROM decisions d
        JOIN run_revisions v ON v.run_id=d.run_id AND v.revision=d.revision
        JOIN project_members u ON u.project_id=? AND u.user_id=? AND u.role='requester'
        JOIN project_members m ON m.project_id=u.project_id AND m.user_id=d.reviewer_id AND m.role='reviewer'
        WHERE d.run_id=? AND d.revision=? AND d.decision='approve' AND d.review_sha256=?
          AND d.reviewer_id<>u.user_id AND v.expires_at>UTC_TIMESTAMP(6) FOR SHARE`,
		r.Project, r.Requester, r.ID, r.Revision, r.Digest).Scan(&authorized)
	if err == sql.ErrNoRows {
		return nil, conflict
	}
	if err != nil {
		return nil, err
	}
	if input.Error != "" {
		r.State = "preflight_failed"
		return q.record(r, r.State)
	}
	attempt := newID()
	_, err = q.tx.ExecContext(q.ctx, `
        INSERT INTO attempts (id,run_id,revision,runner_id) VALUES (?,?,?,?)`,
		attempt, r.ID, r.Revision, q.actor)
	if err != nil {
		return nil, err
	}
	r.State = "running"
	if _, err := q.record(r, "launch_intent"); err != nil {
		return nil, err
	}
	return gin.H{"attempt_id": attempt, "state": r.State}, nil
}
