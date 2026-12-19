// Run from the repository root after seed.sql. Each line reports one closed-loop stage.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"math/rand/v2"
	"net/http"
	"os"
	"slices"
	"strings"
	"time"
)

type samples struct {
	times  []time.Duration
	errors int
}

func (s samples) summary(seconds float64) map[string]any {
	n := len(s.times)
	result := map[string]any{"successes": n, "errors": s.errors, "success_rps": float64(n) / seconds}
	if n > 0 {
		slices.Sort(s.times)
		for _, p := range []int{50, 95, 99} {
			latency := s.times[(p*n+99)/100-1]
			result[fmt.Sprintf("p%d_us", p)] = latency.Microseconds()
		}
	}
	return result
}

type benchmark struct {
	client  *http.Client
	baseURL string
	auth    string
}

func (b benchmark) check(inbox bool, index int) error {
	path := "/projects/support/inbox"
	id := fmt.Sprintf("beef%028d", index)
	if !inbox {
		path = "/runs/" + id
	}
	req, err := http.NewRequest(http.MethodGet, b.baseURL+path, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", b.auth)
	resp, err := b.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	var result struct {
		ID    string `json:"run_id"`
		State string `json:"state"`
		Runs  []struct {
			ID        string `json:"run_id"`
			Revision  int    `json:"revision"`
			Requester string `json:"requester_id"`
		} `json:"runs"`
	}
	if err := json.Unmarshal(data, &result); err != nil {
		return err
	}
	if inbox {
		if len(result.Runs) != 25 {
			return fmt.Errorf("expected 25 inbox entries, got %d", len(result.Runs))
		}
		for _, run := range result.Runs {
			if len(run.ID) != 32 || run.Revision < 1 || run.Requester != "alice" {
				return fmt.Errorf("unexpected reviewer inbox entry")
			}
		}
		return nil
	}
	state := "cancelled"
	if index%10 == 0 {
		state = "pending_review"
	}
	if result.ID != id || result.State != state {
		return fmt.Errorf("status does not match seed.sql")
	}
	return nil
}

func (b benchmark) stage(clients int, duration time.Duration) map[string]any {
	done := make(chan [2]samples, clients)
	start := time.Now()
	deadline := start.Add(duration)
	for i := range clients {
		go func() {
			rng := rand.New(rand.NewPCG(42, uint64(i)))
			var results [2]samples
			for turn := i; time.Now().Before(deadline); turn++ {
				target := &results[turn%2]
				begin := time.Now()
				if err := b.check(turn%2 == 0, rng.IntN(100000)); err != nil {
					target.errors++
				} else {
					target.times = append(target.times, time.Since(begin))
				}
			}
			done <- results
		}()
	}
	var totals [2]samples
	for range clients {
		results := <-done
		for i, result := range results {
			totals[i].errors += result.errors
			totals[i].times = append(totals[i].times, result.times...)
		}
	}
	elapsed := time.Since(start).Seconds()
	return map[string]any{"clients": clients, "elapsed_seconds": elapsed,
		"inbox": totals[0].summary(elapsed), "status": totals[1].summary(elapsed)}
}

func main() {
	port := flag.Int("port", 8080, "Local demo API port")
	duration := flag.Duration("duration", 5*time.Minute, "Time per concurrency level")
	flag.Parse()
	if *port < 1 || *port > 65535 || *duration <= 0 {
		log.Fatal("Invalid port or duration")
	}
	token, err := os.ReadFile("deploy/.local/bob.jwt")
	if err != nil {
		log.Fatal(err)
	}
	client := &http.Client{
		Timeout:       10 * time.Second,
		Transport:     &http.Transport{MaxIdleConnsPerHost: 100},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	b := benchmark{client, fmt.Sprintf("http://127.0.0.1:%d/v1", *port), "Bearer " + strings.TrimSpace(string(token))}
	for _, inbox := range []bool{true, false} {
		if err := b.check(inbox, 50001); err != nil {
			log.Fatalf("Check the seed data and reviewer credential: %v", err)
		}
	}
	output := json.NewEncoder(os.Stdout)
	for _, clients := range []int{10, 50, 100} {
		if err := output.Encode(b.stage(clients, *duration)); err != nil {
			log.Fatal(err)
		}
	}
}
