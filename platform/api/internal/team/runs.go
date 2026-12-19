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
	ID             string          `json:"run_id"`
	Project        string          `json:"project_id"`
	Requester      string          `json:"requester_id"`
	Revision       int32           `json:"revision"`
	State          string          `json:"state"`
	Review         []byte          `json:"review_base64,omitempty"`
	Digest         string          `json:"review_sha256,omitempty"`
	Result         json.RawMessage `json:"result,omitempty"`
	PayloadExpired bool            `json:"payload_expired,omitempty"`

	workspace                string
	verification             string
	roles                    []string
	spec                     review.Spec
	runner, snapshot, policy string
	argv                     []string
}

type proposal struct {
	Workspace string          `json:"workspace_id"`
	Argv      arguments       `json:"argv"`
	Text      json.RawMessage `json:"text,omitempty"`
}

type arguments []string

// Decoding into []string directly would silently turn JSON null into an empty argument.
func (a *arguments) UnmarshalJSON(data []byte) error {
	var items []*string
	if err := json.Unmarshal(data, &items); err != nil {
		return err
	}
	args := make(arguments, len(items))
	for i, arg := range items {
		if arg == nil || strings.ContainsRune(*arg, 0) {
			return badInput
		}
		args[i] = *arg
	}
	*a = args
	return nil
}

var logCount = []string{"/usr/bin/awk", `$1 == "ERROR" {n++} END {print n+0}`, "app.log"}

func (p proposal) supported() bool {
	if p.Text != nil || len(p.Argv) == 0 {
		return false
	}
	if p.Workspace == "logs" {
		return slices.Equal(p.Argv, logCount)
	}
	name, ok := strings.CutPrefix(p.Argv[0], "/usr/bin/")
	if p.Workspace != "count" || !ok || name == "" || name == "." || name == ".." || strings.Contains(name, "/") {
		return false
	}
	if name == "bash" && len(p.Argv) > 1 && p.Argv[1] == "-c" {
		return len(p.Argv) == 3 && strings.Trim(p.Argv[2], " \n\t\r\v\f") != ""
	}
	return true
}

func (p proposal) initialState() string {
	if p.Workspace == "count" {
		return "preparing"
	}
	return "pending_review"
}

func newID() string {
	var random [16]byte
	rand.Read(random[:])
	return fmt.Sprintf("%x", random)
}

func digest(data []byte) string {
	return fmt.Sprintf("%x", sha256.Sum256(data))
}

func (q *request) submit(db *sql.DB, planner Planner) (any, error) {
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
	lookup := func(q *request) (any, error) { return q.prior(project, key, hash) }
	if p.Text != nil {
		var text string
		if p.Argv != nil || p.Workspace != "count" || project != "support" ||
			json.Unmarshal(p.Text, &text) != nil || strings.TrimSpace(text) == "" ||
			strings.ContainsRune(text, 0) || len([]rune(text)) > 4096 {
			return nil, badInput
		}
		// Avoid keeping a transaction open across a model call. Check grants again at insert.
		if previous, err := q.execute(db, lookup); err != nil || previous != nil {
			return previous, err
		}
		if planner.Limits != nil {
			allowed, err := planner.Limits.Allow(q.ctx, q.actor, project)
			if err != nil {
				return nil, failure{503, "planning quota unavailable"}
			}
			if !allowed {
				return nil, failure{429, "planning limit reached"}
			}
		}
		answer, err := planner.plan(q.ctx, project, p.Workspace, text)
		if err != nil {
			failedPlans.Add(1)
			return nil, err
		}
		plans.Add(1)
		if answer.Operation != "command" {
			return answer, nil
		}
		p.Text, p.Argv = nil, answer.Argv
	}
	return q.execute(db, func(q *request) (any, error) {
		if previous, err := lookup(q); err != nil || previous != nil {
			return previous, err
		}
		if !p.supported() || (p.Workspace == "count" && project != "support") {
			return nil, badInput
		}
		r := &run{ID: newID(), Project: project, Requester: q.actor,
			Revision: 1, State: p.initialState(), workspace: p.Workspace}
		_, err := q.tx.ExecContext(q.ctx, `
			INSERT INTO runs (id, project_id, workspace_id, requester_id, idempotency_key, request_sha256,
			                  revision, status, event_sequence)
			VALUES (?, ?, ?, ?, ?, ?, 1, ?, 1)`, r.ID, project, p.Workspace, q.actor, key, hash, r.State)
		if err != nil {
			return nil, err
		}
		q.status = http.StatusCreated
		return q.newRevision(r, p, "submitted")
	})
}

func (q *request) prior(project, key, hash string) (any, error) {
	// Serialize retries for this requester before looking up or inserting a key.
	var allowed int
	err := q.tx.QueryRowContext(q.ctx, `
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
	return nil, nil
}

func (q *request) newRevision(r *run, p proposal, event string) (any, error) {
	r.PayloadExpired = false
	if p.Workspace == "count" {
		r.Review, r.Digest = nil, ""
		argv, err := json.Marshal(p.Argv)
		if err != nil {
			return nil, err
		}
		_, err = q.tx.ExecContext(q.ctx, `
			INSERT INTO run_revisions (run_id, revision, candidate_argv, runner_id, snapshot_id, policy_version)
			SELECT ?, ?, ?, runner_id, snapshot_id, policy_version FROM workspaces
			WHERE project_id=? AND id=?`, r.ID, r.Revision, string(argv), r.Project, r.workspace)
		if err != nil {
			return nil, err
		}
		return q.record(r, event)
	}
	// P1 uses the synthetic P0 executable identity. It never authorizes a launch.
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
	                 r.status, v.review_bytes, COALESCE(v.review_sha256, ''), COALESCE(v.runner_id, ''),
	                 COALESCE(v.snapshot_id, ''), COALESCE(v.policy_version, ''), v.candidate_argv
	          FROM runs r JOIN run_revisions v ON v.run_id=r.id AND v.revision=r.revision
	          WHERE r.id=?`
	if lock {
		query += " FOR UPDATE"
	}
	r := new(run)
	var candidate []byte
	err := q.tx.QueryRowContext(q.ctx, query, id).Scan(&r.ID, &r.Project, &r.Requester, &r.workspace,
		&r.Revision, &r.State, &r.Review, &r.Digest, &r.runner, &r.snapshot, &r.policy, &candidate)
	if err == sql.ErrNoRows {
		return nil, notFound
	}
	if err != nil {
		return nil, err
	}
	if candidate != nil {
		if err := json.Unmarshal(candidate, &r.argv); err != nil {
			return nil, err
		}
	}
	if r.Review == nil {
		r.PayloadExpired = candidate == nil
		return r, nil
	}
	s, err := review.Verify(r.Review, r.Digest)
	if err != nil {
		return nil, err
	}
	if s.ProjectID != r.Project || s.RunID != r.ID || s.Revision != r.Revision {
		return nil, errors.New("stored review does not match run")
	}
	r.spec = s
	return r, nil
}

func (q *request) current() (*run, error) {
	r, err := q.load(q.c.Param("run"), true)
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
	if r.State == "running" || r.State == "cancelling" {
		if expired, err := q.reconcile(r.ID, ""); err != nil {
			return nil, err
		} else if expired {
			r.State = "outcome_unknown"
		}
	}
	if r.ownedBy(q.actor) && r.workspace == "count" {
		var result []byte
		err := q.tx.QueryRowContext(q.ctx, `
			SELECT result_json FROM attempts WHERE run_id=? AND revision=?`, r.ID, r.Revision).Scan(&result)
		if err != nil && err != sql.ErrNoRows {
			return nil, err
		}
		r.Result = result
	}
	return r, nil
}
