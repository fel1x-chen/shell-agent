package team

import (
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/review"
)

type run struct {
	ID        string `json:"run_id"`
	Project   string `json:"project_id"`
	Requester string `json:"requester_id"`
	Revision  int32  `json:"revision"`
	State     string `json:"state"`
	Review    []byte `json:"review_base64"`
	Digest    string `json:"review_sha256"`
	workspace string
	roles     []string
}

type proposal struct {
	Workspace string          `json:"workspace_id"`
	Argv      []string        `json:"argv"`
	Text      json.RawMessage `json:"text,omitempty"`
}

var logCount = []string{"/usr/bin/awk", `$1 == "ERROR" {n++} END {print n+0}`, "app.log"}

func (p proposal) supported() bool {
	return p.Workspace == "logs" && p.Text == nil && slices.Equal(p.Argv, logCount)
}

func digest(data []byte) string {
	return fmt.Sprintf("%x", sha256.Sum256(data))
}

func (q *request) submit() (any, error) {
	project := q.c.Param("project")
	key := q.c.GetHeader("Idempotency-Key")
	var p proposal
	if len(q.c.Request.Header.Values("Idempotency-Key")) != 1 ||
		len(key) > 128 || strings.TrimSpace(key) == "" || q.decode(&p) != nil {
		return nil, badInput
	}
	payload, err := json.Marshal(p)
	if err != nil {
		return nil, err
	}
	hash := digest(payload)

	// Serialize retries for this requester before looking up or inserting a key.
	var allowed int
	err = q.tx.QueryRowContext(q.ctx, `
		SELECT 1 FROM project_members
		WHERE project_id=? AND user_id=? AND role='requester' FOR UPDATE`, project, q.actor).Scan(&allowed)
	if err == sql.ErrNoRows {
		return nil, forbidden
	}
	if err != nil {
		return nil, err
	}

	var id, previous string
	err = q.tx.QueryRowContext(q.ctx, `
		SELECT id, request_sha256 FROM runs
		WHERE project_id=? AND requester_id=? AND idempotency_key=?`, project, q.actor, key).Scan(&id, &previous)
	if err == nil {
		if previous != hash {
			return nil, failure{409, "idempotency key already used with different input"}
		}
		return q.load(id, false)
	}
	if err != sql.ErrNoRows {
		return nil, err
	}
	if !p.supported() {
		return nil, badInput
	}

	var random [16]byte
	rand.Read(random[:])
	r := &run{ID: fmt.Sprintf("%x", random), Project: project, Requester: q.actor,
		Revision: 1, State: "pending_review", workspace: p.Workspace}
	_, err = q.tx.ExecContext(q.ctx, `
		INSERT INTO runs (id, project_id, workspace_id, requester_id, idempotency_key, request_sha256,
		                  revision, status, event_sequence)
		VALUES (?, ?, ?, ?, ?, ?, 1, 'pending_review', 1)`, r.ID, project, p.Workspace, q.actor, key, hash)
	if err != nil {
		return nil, err
	}
	q.status = http.StatusCreated
	return q.prepare(r, "submitted")
}

// P1 uses the synthetic P0 executable identity. It never authorizes a launch.
func (q *request) prepare(r *run, event string) (any, error) {
	spec := review.Spec{
		Version: 1, ProjectID: r.Project, RunID: r.ID, Revision: r.Revision,
		Executable: logCount[0], ExecutableSHA256: digest([]byte("p0:" + logCount[0])),
		Args: logCount[1:], Cwd: "/workspace", Access: "read-only", Network: "none",
		TimeoutSeconds: 10, PolicyVersion: "p0",
	}
	err := q.tx.QueryRowContext(q.ctx, `
		SELECT runner_id, snapshot_id FROM workspaces WHERE project_id=? AND id=? FOR SHARE`,
		r.Project, r.workspace).Scan(&spec.RunnerID, &spec.SnapshotID)
	if err != nil {
		return nil, err
	}
	r.Review, err = json.Marshal(spec)
	if err != nil {
		return nil, err
	}
	r.Digest = digest(r.Review)
	_, err = q.tx.ExecContext(q.ctx, `
		INSERT INTO run_revisions (run_id, revision, review_bytes, review_sha256, expires_at)
		VALUES (?, ?, ?, ?, UTC_TIMESTAMP(6) + INTERVAL 15 MINUTE)`, r.ID, r.Revision, r.Review, r.Digest)
	if err != nil {
		return nil, err
	}
	return q.record(r, event)
}

func (q *request) load(id string, lock bool) (*run, error) {
	query := `SELECT r.id, r.project_id, r.requester_id, r.workspace_id, r.revision,
	                 r.status, v.review_bytes, v.review_sha256
	          FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
	          WHERE r.id=?`
	if lock {
		query += " FOR UPDATE"
	}
	r := new(run)
	err := q.tx.QueryRowContext(q.ctx, query, id).Scan(&r.ID, &r.Project, &r.Requester, &r.workspace,
		&r.Revision, &r.State, &r.Review, &r.Digest)
	if err == sql.ErrNoRows {
		return nil, notFound
	}
	if err != nil {
		return nil, err
	}
	s, err := review.Verify(r.Review, r.Digest)
	if err != nil {
		return nil, err
	}
	if s.ProjectID != r.Project || s.RunID != r.ID || s.Revision != r.Revision {
		return nil, errors.New("stored review does not match run")
	}
	return r, nil
}

func (q *request) current() (*run, error) {
	r, err := q.load(q.c.Param("run"), q.c.Request.Method == http.MethodPost)
	if err != nil {
		return nil, err
	}
	rows, err := q.tx.QueryContext(q.ctx, `
		SELECT role FROM project_members WHERE project_id=? AND user_id=? FOR SHARE`, r.Project, q.actor)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var role string
		if err := rows.Scan(&role); err != nil {
			return nil, err
		}
		r.roles = append(r.roles, role)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(r.roles) == 0 {
		return nil, notFound
	}
	return r, nil
}

func (r *run) ownedBy(actor string) bool {
	return r.Requester == actor && slices.Contains(r.roles, "requester")
}

func (q *request) inspect() (any, error) {
	r, err := q.current()
	if err != nil {
		return nil, err
	}
	if !r.ownedBy(q.actor) && !slices.Contains(r.roles, "reviewer") {
		return nil, notFound
	}
	return r, nil
}
