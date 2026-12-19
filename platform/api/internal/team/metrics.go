package team

import (
	"context"
	"database/sql"
	"fmt"
	"net/http"
	"sync/atomic"
	"time"
)

var plans, failedPlans atomic.Uint64

// Metrics is served on a separate, unpublished listener for the local pilot.
func Metrics(db *sql.DB) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /metrics", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		var age, unknown int64
		err := db.QueryRowContext(ctx, `
			SELECT COALESCE(TIMESTAMPDIFF(SECOND, MIN(o.created_at), UTC_TIMESTAMP(6)), 0)
			FROM outbox o JOIN runs r ON r.id=o.run_id AND r.revision=o.revision
			JOIN run_revisions v ON v.run_id=o.run_id AND v.revision=o.revision
			WHERE r.status='approved' AND v.expires_at>UTC_TIMESTAMP(6)`).Scan(&age)
		if err == nil {
			err = db.QueryRowContext(ctx, `
				SELECT COUNT(*) FROM attempts a JOIN runs r ON r.id=a.run_id AND r.revision=a.revision
				WHERE r.status='outcome_unknown' OR
					(r.status IN ('running','cancelling') AND a.claimed_at<=UTC_TIMESTAMP(6)-INTERVAL 30 SECOND)`).Scan(&unknown)
		}
		if err != nil {
			http.Error(w, "measurement unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		fmt.Fprintf(w, `# TYPE shell_team_oldest_queued_seconds gauge
shell_team_oldest_queued_seconds %d
# TYPE shell_team_unknown_outcomes gauge
shell_team_unknown_outcomes %d
# TYPE shell_team_planner_requests_total counter
shell_team_planner_requests_total{outcome="success"} %d
shell_team_planner_requests_total{outcome="failure"} %d
`, age, unknown, plans.Load(), failedPlans.Load())
	})
	return mux
}
