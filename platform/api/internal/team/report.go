package team

import (
	"bytes"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"strings"
)

type result struct {
	Outcome      string          `json:"outcome"`
	ExitCode     json.RawMessage `json:"exit_code"`
	Stdout       *string         `json:"stdout_base64"`
	Stderr       *string         `json:"stderr_base64"`
	Truncated    *bool           `json:"truncated"`
	Verification string          `json:"verification"`
}

func stream(value *string) ([]byte, bool) {
	if value == nil || strings.ContainsAny(*value, "\r\n") {
		return nil, false
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(*value)
	return raw, err == nil && len(raw) <= 8192
}

func (v result) valid(expectedCount *uint32) bool {
	stdout, ok := stream(v.Stdout)
	if !ok || v.Truncated == nil {
		return false
	}
	if _, ok := stream(v.Stderr); !ok {
		return false
	}
	switch v.Outcome {
	case "cancelled", "timed_out", "launch_failed":
		return string(v.ExitCode) == "null" && v.Verification == "unmeasured"
	case "exited":
		var code *int
		if json.Unmarshal(v.ExitCode, &code) != nil || code == nil {
			return false
		}
		if expectedCount == nil {
			return v.Verification == "unmeasured"
		}
		expected := "failed"
		if *code == 0 && !*v.Truncated && string(stdout) == fmt.Sprintf("%d\n", *expectedCount) {
			expected = "passed"
		}
		return v.Verification == expected
	}
	return false
}

func (q *request) report() (any, error) {
	var input struct {
		Attempt  string `json:"attempt_id"`
		Revision int32  `json:"revision"`
		Digest   string `json:"review_sha256"`
		result
	}
	if q.decode(&input) != nil || input.Revision < 1 || input.Attempt == "" || !digestPattern.MatchString(input.Digest) {
		return nil, badInput
	}
	r, err := q.assigned(input.Revision)
	if err != nil {
		return nil, err
	}
	if input.Digest != r.Digest {
		return nil, conflict
	}
	var previous []byte
	var expectedCount *uint32
	err = q.tx.QueryRowContext(q.ctx, `
        SELECT result_json, (SELECT expected_count FROM count_expectations WHERE snapshot_id=?)
        FROM attempts
        WHERE id=? AND run_id=? AND revision=? AND runner_id=? FOR UPDATE`,
		r.snapshot, input.Attempt, r.ID, r.Revision, q.actor).Scan(&previous, &expectedCount)
	if err == sql.ErrNoRows {
		return nil, conflict
	}
	if err != nil {
		return nil, err
	}
	evidence, err := json.Marshal(input.result)
	if err != nil {
		return nil, err
	}
	if previous != nil {
		if !bytes.Equal(previous, evidence) {
			return nil, conflict
		}
		return r, nil
	}
	if !input.valid(expectedCount) {
		return nil, badInput
	}
	_, err = q.tx.ExecContext(q.ctx, `UPDATE attempts SET result_json=? WHERE id=?`, evidence, input.Attempt)
	if err != nil {
		return nil, err
	}
	r.State, r.verification = input.Outcome, input.Verification
	return q.record(r, "reported")
}
