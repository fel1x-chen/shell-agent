package team

import "database/sql"

type inboxItem struct {
	RunID     string `json:"run_id"`
	Revision  int32  `json:"revision"`
	Requester string `json:"requester_id"`
}

func (q *request) inbox() (any, error) {
	project := q.c.Param("project")
	var allowed int
	err := q.tx.QueryRowContext(q.ctx, `
		SELECT 1 FROM project_members WHERE project_id=? AND user_id=? AND role='reviewer' FOR SHARE`,
		project, q.actor).Scan(&allowed)
	if err == sql.ErrNoRows {
		return nil, forbidden
	}
	if err != nil {
		return nil, err
	}
	rows, err := q.tx.QueryContext(q.ctx, `
		SELECT r.id, r.revision, r.requester_id
		FROM runs r JOIN run_revisions v ON r.id=v.run_id AND r.revision=v.revision
		WHERE r.project_id=? AND r.status='pending_review' AND r.requester_id<>?
		  AND v.expires_at>UTC_TIMESTAMP(6)
		ORDER BY r.created_at DESC, r.id DESC LIMIT 25`, project, q.actor)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := make([]inboxItem, 0, 25)
	for rows.Next() {
		var item inboxItem
		if err := rows.Scan(&item.RunID, &item.Revision, &item.Requester); err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return map[string]any{"runs": items}, rows.Err()
}
