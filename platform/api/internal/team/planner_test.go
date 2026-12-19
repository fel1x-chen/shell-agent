package team

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestPlanningBoundary(t *testing.T) {
	for _, tc := range []struct {
		name     string
		response string
		accepted bool
	}{
		{"command", `{"operation":"command","argv":["/usr/bin/awk","{print $1}","app.log"]}`, true},
		{"clarification", `{"operation":"clarify","message":"Which field?"}`, true},
		{"unsupported", `{"operation":"unsupported","message":"Outside snapshot"}`, true},
		{"another program", `{"operation":"command","argv":["/usr/bin/env"]}`, false},
		{"extra authority", `{"operation":"command","argv":["/usr/bin/awk"],"approved":true}`, false},
		{"unreviewed argument", `{"operation":"command","argv":["/usr/bin/awk",null]}`, false},
		{"extra response", `{"operation":"clarify","message":"Why?"}{}`, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				var input map[string]any
				if json.NewDecoder(r.Body).Decode(&input) != nil || len(input) != 5 || input["text"] != "count errors" ||
					input["workspace_id"] != "count" || input["project_id"] != "support" ||
					input["executables"] == nil || input["files"] == nil || r.Header.Get("Authorization") != "Bearer test" {
					t.Error("unexpected planner input")
				}
				io.WriteString(w, tc.response)
			}))
			defer api.Close()
			p := Planner{Endpoint: api.URL, Token: "test"}
			_, err := p.plan(context.Background(), "support", "count", "count errors")
			if (err == nil) != tc.accepted {
				t.Fatalf("response accepted = %v", err == nil)
			}
		})
	}
}
