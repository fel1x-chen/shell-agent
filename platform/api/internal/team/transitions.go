package team

import (
	"regexp"
	"slices"
)

func (q *request) revise() (any, error) {
	var input struct {
		Revision int32 `json:"revision"`
		proposal
	}
	if q.decode(&input) != nil || input.Revision < 1 || !input.supported() {
		return nil, badInput
	}
	r, err := q.current()
	if err != nil {
		return nil, err
	}
	if !r.ownedBy(q.actor) {
		return nil, forbidden
	}
	if r.workspace != input.Workspace || input.Revision != r.Revision {
		return nil, conflict
	}
	switch r.State {
	case "preparing", "pending_review", "approved", "declined", "preparation_failed", "preflight_failed":
	default:
		return nil, conflict
	}
	r.Revision++
	r.State = input.initialState()
	return q.newRevision(r, input.proposal, "revised")
}

var digestPattern = regexp.MustCompile("^[0-9a-f]{64}$")
var decisionStates = map[string]string{"approve": "approved", "decline": "declined"}

func (q *request) decide() (any, error) {
	var input struct {
		Revision int32  `json:"revision"`
		Digest   string `json:"review_sha256"`
		Decision string `json:"decision"`
	}
	if q.decode(&input) != nil || input.Revision < 1 || !digestPattern.MatchString(input.Digest) ||
		decisionStates[input.Decision] == "" {
		return nil, badInput
	}
	r, err := q.current()
	if err != nil {
		return nil, err
	}
	if q.actor == r.Requester || !slices.Contains(r.roles, "reviewer") {
		return nil, forbidden
	}
	if r.State != "pending_review" || r.Revision != input.Revision || r.Digest != input.Digest {
		return nil, conflict
	}
	result, err := q.tx.ExecContext(q.ctx, `
		INSERT INTO decisions (run_id, revision, reviewer_id, decision, review_sha256)
		SELECT run_id, revision, ?, ?, review_sha256 FROM run_revisions
		WHERE run_id=? AND revision=? AND expires_at > UTC_TIMESTAMP(6)`,
		q.actor, input.Decision, r.ID, r.Revision)
	if err != nil {
		return nil, err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return nil, err
	}
	if n == 0 {
		return nil, conflict
	}
	r.State = decisionStates[input.Decision]
	if r.State == "approved" && r.workspace == "count" {
		_, err := q.tx.ExecContext(q.ctx, `
			INSERT INTO outbox (run_id, revision, runner_id) VALUES (?, ?, ?)`,
			r.ID, r.Revision, r.runner)
		if err != nil {
			return nil, err
		}
	}
	return q.record(r, r.State)
}

func (q *request) cancel() (any, error) {
	var input struct {
		Revision int32 `json:"revision"`
	}
	if q.decode(&input) != nil || input.Revision < 1 {
		return nil, badInput
	}
	r, err := q.current()
	if err != nil {
		return nil, err
	}
	if !r.ownedBy(q.actor) {
		return nil, forbidden
	}
	if input.Revision != r.Revision {
		return nil, conflict
	}
	switch r.State {
	case "preparing", "pending_review", "approved":
		r.State = "cancelled"
	case "running":
		r.State = "cancelling"
	default:
		return nil, conflict
	}
	return q.record(r, r.State)
}

func (q *request) record(r *run, event string) (any, error) {
	if event != "submitted" {
		_, err := q.tx.ExecContext(q.ctx, `
			UPDATE runs SET status=?, revision=?, event_sequence=event_sequence+1 WHERE id=?`,
			r.State, r.Revision, r.ID)
		if err != nil {
			return nil, err
		}
	}
	actor := q.actor
	if event == "outcome_unknown" {
		actor = "api"
	}
	_, err := q.tx.ExecContext(q.ctx, `
		INSERT INTO audit_events (run_id, sequence, revision, event, actor_id, review_sha256, outcome, verification)
		SELECT id, event_sequence, revision, ?, ?, ?, status, NULLIF(?, '') FROM runs WHERE id=?`,
		event, actor, r.Digest, r.verification, r.ID)
	return r, err
}

type event struct {
	Sequence     int    `json:"sequence"`
	Revision     int32  `json:"revision"`
	Event        string `json:"event"`
	Actor        string `json:"actor_id"`
	Time         string `json:"occurred_at"`
	Digest       string `json:"review_sha256"`
	Outcome      string `json:"outcome"`
	Verification string `json:"verification,omitempty"`
}

func (q *request) events() (any, error) {
	r, err := q.current()
	if err != nil {
		return nil, err
	}
	if !slices.Contains(r.roles, "auditor") {
		return nil, forbidden
	}
	rows, err := q.tx.QueryContext(q.ctx, `
		SELECT sequence, revision, event, actor_id, DATE_FORMAT(occurred_at, '%Y-%m-%dT%H:%i:%s.%fZ'),
		       review_sha256, outcome, COALESCE(verification,'')
		FROM audit_events WHERE run_id=? ORDER BY sequence`, r.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var events []event
	for rows.Next() {
		var e event
		if err := rows.Scan(&e.Sequence, &e.Revision, &e.Event, &e.Actor, &e.Time,
			&e.Digest, &e.Outcome, &e.Verification); err != nil {
			return nil, err
		}
		events = append(events, e)
	}
	return map[string][]event{"events": events}, rows.Err()
}
