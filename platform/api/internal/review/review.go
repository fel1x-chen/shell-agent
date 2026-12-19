// Package review checks the runner's exact v1 review bytes before use by the API.
package review

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"path"
	"regexp"
	"strings"
)

type Spec struct {
	Version          int      `json:"version"`
	ProjectID        string   `json:"project_id"`
	RunID            string   `json:"run_id"`
	Revision         int32    `json:"revision"`
	RunnerID         string   `json:"runner_id"`
	SnapshotID       string   `json:"snapshot_id"`
	Executable       string   `json:"executable"`
	ExecutableSHA256 string   `json:"executable_sha256"`
	Args             []string `json:"args"`
	Script           *string  `json:"script"`
	Cwd              string   `json:"cwd"`
	Access           string   `json:"access"`
	Network          string   `json:"network"`
	TimeoutSeconds   int32    `json:"timeout_seconds"`
	PolicyVersion    string   `json:"policy_version"`
}

var digestPattern = regexp.MustCompile("^[0-9a-f]{64}$")

func Verify(raw []byte, expectedSHA256 string) (Spec, error) {
	if fmt.Sprintf("%x", sha256.Sum256(raw)) != expectedSHA256 {
		return Spec{}, errors.New("review digest mismatch")
	}
	var s Spec
	if err := json.Unmarshal(raw, &s); err != nil {
		return Spec{}, err
	}
	// Exact encoding rejects extra, duplicate or missing fields and lossy decoding.
	encoded, err := json.Marshal(s)
	if err != nil || !bytes.Equal(encoded, raw) {
		return Spec{}, errors.New("invalid review encoding")
	}
	if s.Version != 1 || s.Revision < 1 || s.TimeoutSeconds < 1 {
		return Spec{}, errors.New("unsupported review version, revision or timeout")
	}
	for _, id := range []string{s.ProjectID, s.RunID, s.RunnerID, s.SnapshotID, s.PolicyVersion} {
		if id == "" || strings.ContainsRune(id, 0) {
			return Spec{}, errors.New("invalid review identity")
		}
	}
	if s.Cwd != "/workspace" || s.Access != "read-only" || s.Network != "none" {
		return Spec{}, errors.New("unsupported review scope")
	}
	if !path.IsAbs(s.Executable) || s.Executable == "/" || path.Clean(s.Executable) != s.Executable ||
		strings.ContainsRune(s.Executable, 0) || !digestPattern.MatchString(s.ExecutableSHA256) {
		return Spec{}, errors.New("invalid executable identity")
	}
	if s.Args == nil {
		return Spec{}, errors.New("args must be an array")
	}
	for _, arg := range s.Args {
		if strings.ContainsRune(arg, 0) {
			return Spec{}, errors.New("NUL in argument")
		}
	}
	if s.Script != nil && (path.Base(s.Executable) != "bash" || len(s.Args) != 1 || s.Args[0] != "-c" ||
		strings.Trim(*s.Script, " \t\n\r\v\f") == "" || strings.ContainsRune(*s.Script, 0)) {
		return Spec{}, errors.New("invalid explicit Bash script")
	}
	return s, nil
}

func (s Spec) Argv() []string {
	argv := append([]string{s.Executable}, s.Args...)
	if s.Script != nil {
		argv = append(argv, *s.Script)
	}
	return argv
}
