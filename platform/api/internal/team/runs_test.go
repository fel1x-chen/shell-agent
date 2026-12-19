package team

import (
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestFixedProposal(t *testing.T) {
	const direct = `{"workspace_id":"logs","argv":["/usr/bin/awk","$1 == \"ERROR\" {n++} END {print n+0}","app.log"]}`
	for _, tc := range []struct {
		name string
		body string
		want bool
	}{
		{"direct", direct, true},
		{"extra command", direct + direct, false},
		{"client assigned runner", strings.Replace(direct, "{", `{"runner_id":"linux-01",`, 1), false},
		{"mixed input", strings.Replace(direct, "{", `{"text":"count",`, 1), false},
		{"literal shell", strings.Replace(direct, "/usr/bin/awk", "/usr/bin/bash", 1), false},
		{"changed file", strings.Replace(direct, "app.log", "other.log", 1), false},
		{"absolute workspace", strings.Replace(direct, "logs", "/logs", 1), false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			req := httptest.NewRequest("POST", "/", strings.NewReader(tc.body))
			q := request{c: &gin.Context{Request: req}}
			var p proposal
			if accepted := q.decode(&p) == nil && p.supported(); accepted != tc.want {
				t.Fatalf("accepted = %t", accepted)
			}
		})
	}
}
