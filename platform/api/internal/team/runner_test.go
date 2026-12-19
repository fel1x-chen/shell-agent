package team

import (
	"encoding/json"
	"testing"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/review"
)

func TestCountProposal(t *testing.T) {
	for _, tc := range []struct {
		argv string
		want bool
	}{
		{`["/usr/bin/printf","%s",""]`, true},
		{`["/usr/bin/printf","%s",null]`, false},
		{`["/usr/bin/printf","\u0000"]`, false},
		{`["/usr/bin/../bin/id"]`, false},
		{`["/tmp/id"]`, false},
		{`["/usr/bin/bash","-c","echo ok","extra"]`, false},
	} {
		p := proposal{Workspace: "count"}
		if got := json.Unmarshal([]byte(tc.argv), &p.Argv) == nil && p.supported(); got != tc.want {
			t.Errorf("argv %s accepted = %v", tc.argv, got)
		}
	}
}

func TestLiteralScriptBinding(t *testing.T) {
	script := `printf "%s" "a b"`
	r := run{Project: "support", ID: "run", Revision: 1, runner: "linux-01", snapshot: "snapshot", policy: "p2",
		argv: []string{"/usr/bin/bash", "-c", script}}
	s := review.Spec{ProjectID: r.Project, RunID: r.ID, Revision: r.Revision, RunnerID: r.runner, SnapshotID: r.snapshot,
		TimeoutSeconds: 10, PolicyVersion: r.policy, Executable: r.argv[0], Args: []string{"-c"}, Script: &script}
	if !r.matches(s) {
		t.Fatal("rejected the exact script")
	}
	s.Script = nil
	s.Args = r.argv[1:]
	if r.matches(s) {
		t.Fatal("accepted a script disguised as direct arguments")
	}
	script = "printf other"
	s.Script = &script
	s.Args = []string{"-c"}
	if r.matches(s) {
		t.Fatal("accepted a changed script")
	}
}

func TestRegisteredCount(t *testing.T) {
	count := uint32(0)
	empty, output, truncated := "", "MAo=", false
	report := result{Outcome: "exited", ExitCode: json.RawMessage("0"), Stdout: &output, Stderr: &empty,
		Truncated: &truncated, Verification: "passed"}
	if !report.valid(&count) || report.valid(nil) {
		t.Fatal("verification did not require a registered expectation")
	}
	truncated = true
	if report.valid(&count) {
		t.Fatal("accepted truncated output as verified")
	}
	truncated = false
	report.ExitCode = json.RawMessage("1")
	if report.valid(&count) {
		t.Fatal("accepted nonzero exit as verified")
	}
	report.Verification = "unmeasured"
	if !report.valid(nil) || report.valid(&count) {
		t.Fatal("unmeasured exit must have no registered count")
	}
}
