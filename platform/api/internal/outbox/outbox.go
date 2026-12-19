package outbox

import (
	"context"
	"database/sql"
	"log"
	"time"
)

type notification struct {
	RunID    string `json:"run_id"`
	Revision int32  `json:"revision"`
}

// Run relays one approval at a time. A crash after confirmation can send the
// notification twice. Only a successful API claim grants a launch.
func Run(ctx context.Context, db *sql.DB, brokerURL string) error {
	for ctx.Err() == nil {
		err := relay(ctx, db, brokerURL)
		if ctx.Err() != nil {
			break
		}
		log.Printf("outbox relay interrupted (%v), retrying", err)
		select {
		case <-ctx.Done():
		case <-time.After(2 * time.Second):
		}
	}
	return ctx.Err()
}

// No transaction or row lock is held while waiting for the broker.
func (p *publisher) next(ctx context.Context, db *sql.DB) error {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	var id uint64
	var runner string
	var job notification
	err := db.QueryRowContext(ctx, `
		SELECT o.id, o.runner_id, o.run_id, o.revision
		FROM outbox o JOIN runs r ON r.id=o.run_id AND r.revision=o.revision
		JOIN run_revisions v ON v.run_id=o.run_id AND v.revision=o.revision
		WHERE o.published_at IS NULL AND r.status='approved'
		  AND v.runner_id=o.runner_id AND v.expires_at>UTC_TIMESTAMP(6)
		ORDER BY o.id LIMIT 1`).Scan(&id, &runner, &job.RunID, &job.Revision)
	if err != nil {
		return err
	}
	if err := p.publish(ctx, runner, job); err != nil {
		return err
	}
	_, err = db.ExecContext(ctx, `UPDATE outbox SET published_at=UTC_TIMESTAMP(6) WHERE id=?`, id)
	return err
}
