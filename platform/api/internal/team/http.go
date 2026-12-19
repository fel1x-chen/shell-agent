package team

import (
	"context"
	"database/sql"
	"encoding/json"
	"io"
	"net/http"

	"github.com/gin-gonic/gin"
)

type request struct {
	c      *gin.Context
	ctx    context.Context
	tx     *sql.Tx
	actor  string
	status int
}

type failure struct {
	status  int
	message string
}

func (e failure) Error() string { return e.message }

var (
	badInput  = failure{400, "invalid request"}
	forbidden = failure{403, "action not permitted"}
	notFound  = failure{404, "run not found"}
	conflict  = failure{409, "stale, expired or conflicting review"}
)

func Register(v1 *gin.RouterGroup, db *sql.DB) {
	handle := func(action func(*request) (any, error)) gin.HandlerFunc {
		return func(c *gin.Context) {
			q := request{c: c, ctx: c.Request.Context(), actor: c.GetString("subject"), status: http.StatusOK}
			result, err := q.execute(db, action)
			if err == nil {
				c.JSON(q.status, result)
			} else if problem, ok := err.(failure); ok {
				c.JSON(problem.status, gin.H{"error": problem.message})
			} else {
				c.Error(err)
				c.JSON(500, gin.H{"error": "internal server error"})
			}
		}
	}
	v1.POST("/projects/:project/runs", handle((*request).submit))
	v1.GET("/runs/:run", handle((*request).inspect))
	v1.POST("/runs/:run/revisions", handle((*request).revise))
	v1.POST("/runs/:run/decisions", handle((*request).decide))
	v1.POST("/runs/:run/cancel", handle((*request).cancel))
	v1.GET("/runs/:run/events", handle((*request).events))
}

func (q *request) execute(db *sql.DB, action func(*request) (any, error)) (any, error) {
	tx, err := db.BeginTx(q.ctx, nil)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	q.tx = tx
	result, err := action(q)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit()
}

func (q *request) decode(input any) error {
	d := json.NewDecoder(q.c.Request.Body)
	d.DisallowUnknownFields()
	if d.Decode(input) != nil || d.Decode(&struct{}{}) != io.EOF {
		return badInput
	}
	return nil
}
