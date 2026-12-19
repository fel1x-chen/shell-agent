package team

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"slices"
	"strings"
	"time"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/quota"
)

type Planner struct {
	Endpoint string
	Token    string
	Limits   *quota.Limiter
}

type plan struct {
	Operation string    `json:"operation"`
	Argv      arguments `json:"argv,omitempty"`
	Message   string    `json:"message,omitempty"`
}

// The operator provisions these commands and one input for the count workspace.
var countTools = []string{"/usr/bin/awk", "/usr/bin/bash", "/usr/bin/grep", "/usr/bin/wc"}
var offline = failure{503, "planning unavailable"}
var invalidPlan = failure{502, "invalid planner response"}

func (p Planner) plan(ctx context.Context, project, workspace, text string) (*plan, error) {
	if p.Endpoint == "" || p.Token == "" {
		return nil, offline
	}
	payload, err := json.Marshal(map[string]any{
		"project_id": project, "workspace_id": workspace, "text": text,
		"executables": countTools, "files": []string{"app.log"},
	})
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, p.Endpoint, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+p.Token)
	req.Header.Set("Content-Type", "application/json")
	client := http.Client{Timeout: 18 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := client.Do(req)
	if err != nil {
		return nil, offline
	}
	defer resp.Body.Close()
	if resp.StatusCode == 503 {
		return nil, offline
	}
	if resp.StatusCode != 200 {
		return nil, invalidPlan
	}
	reader := io.LimitedReader{R: resp.Body, N: 64 << 10}
	d := json.NewDecoder(&reader)
	d.DisallowUnknownFields()
	var answer plan
	if d.Decode(&answer) != nil || d.Decode(&struct{}{}) != io.EOF || reader.N == 0 {
		return nil, invalidPlan
	}
	switch answer.Operation {
	case "command":
		candidate := proposal{Workspace: workspace, Argv: answer.Argv}
		if !candidate.supported() || !slices.Contains(countTools, answer.Argv[0]) || answer.Message != "" {
			return nil, invalidPlan
		}
	case "clarify", "unsupported":
		if answer.Argv != nil || strings.TrimSpace(answer.Message) == "" {
			return nil, invalidPlan
		}
	default:
		return nil, invalidPlan
	}
	return &answer, nil
}
