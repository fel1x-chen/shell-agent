package review

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"strings"
	"testing"
)

func TestReview(t *testing.T) {
	data, err := os.ReadFile("../../../contracts/review.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixtures struct {
		Valid []struct {
			Name, Review string
			Digest       string `json:"review_sha256"`
			Argv         []string
		}
		Reject [][2]string
	}
	if err := json.Unmarshal(data, &fixtures); err != nil {
		t.Fatal(err)
	}
	original := fixtures.Valid[0]
	for _, v := range fixtures.Valid {
		t.Run(v.Name, func(t *testing.T) {
			raw := []byte(v.Review)
			s, err := Verify(raw, v.Digest)
			if err != nil {
				t.Fatal(err)
			}
			if got := s.Argv(); !slices.Equal(got, v.Argv) {
				t.Fatalf("argv = %q, want %q", got, v.Argv)
			}
			if v.Name != original.Name {
				if _, err := Verify(raw, original.Digest); err == nil {
					t.Fatal("accepted original approval for changed bytes")
				}
			}
		})
	}
	for _, change := range fixtures.Reject {
		raw := []byte(strings.Replace(original.Review, change[0], change[1], 1))
		if _, err := Verify(raw, fmt.Sprintf("%x", sha256.Sum256(raw))); err == nil {
			t.Errorf("accepted replacement %q with %q", change[0], change[1])
		}
	}
}
