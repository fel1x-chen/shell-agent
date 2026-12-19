package quota

import (
	"crypto/rand"
	"os"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

func testRedis(t *testing.T) *redis.Client {
	t.Helper()
	url := os.Getenv("SHELL_TEAM_TEST_REDIS")
	if url == "" {
		t.Skip("set SHELL_TEAM_TEST_REDIS to a Redis URL")
	}
	opts, err := redis.ParseURL(url)
	if err != nil {
		t.Fatal(err)
	}
	client := redis.NewClient(opts)
	t.Cleanup(func() { client.Close() })
	return client
}

func check(t *testing.T, l *Limiter, user, project string, want bool) {
	t.Helper()
	if ok, err := l.Allow(t.Context(), user, project); err != nil || ok != want {
		t.Fatalf("Allow(%q, %q) = %v, %v, want %v", user, project, ok, err, want)
	}
}

func TestBudgets(t *testing.T) {
	l := New(testRedis(t), 2, 3)
	id := rand.Text()
	a, b, c, d := id+"a", id+"b", id+"c", id+"d"
	x, y, z := id+"x", id+"y", id+"z"
	check(t, l, a, x, true)
	check(t, l, a, y, true)
	check(t, l, a, z, false) // A is full. Z still has three slots.
	check(t, l, b, x, true)
	check(t, l, c, x, true)
	check(t, l, d, x, false) // X is full. D still has two slots.
	check(t, l, d, z, true)
	check(t, l, d, z, true)
	check(t, l, c, z, true)
	check(t, l, b, z, false)
}

func TestConcurrentLimits(t *testing.T) {
	client := testRedis(t)
	for _, l := range []*Limiter{New(client, 7, 20), New(client, 20, 7)} {
		user, project := rand.Text(), rand.Text()
		var wg sync.WaitGroup
		var admitted atomic.Int32
		for range 64 {
			wg.Go(func() {
				ok, err := l.Allow(t.Context(), user, project)
				if err != nil {
					t.Error(err)
				} else if ok {
					admitted.Add(1)
				}
			})
		}
		wg.Wait()
		if got := admitted.Load(); got != 7 {
			t.Fatalf("admitted %d of 64, want 7", got)
		}
	}
}

func TestWindowExpiry(t *testing.T) {
	client := testRedis(t)
	l := New(client, 2, 2)
	id := rand.Text()
	keys := []string{"shell:planning:user:" + id, "shell:planning:project:" + id}
	check(t, l, id, id, true)
	for _, key := range keys {
		ttl, err := client.PTTL(t.Context(), key).Result()
		if err != nil || ttl < 55*time.Second || ttl > time.Minute {
			t.Fatalf("initial TTL for %s = %v, %v", key, ttl, err)
		}
		if err := client.PExpire(t.Context(), key, 5*time.Second).Err(); err != nil {
			t.Fatal(err)
		}
	}
	check(t, l, id, id, true)
	check(t, l, id, id, false)
	for _, key := range keys {
		ttl, err := client.PTTL(t.Context(), key).Result()
		if err != nil || ttl <= 0 || ttl > 5*time.Second {
			t.Fatalf("window extended or lost for %s, TTL = %v, %v", key, ttl, err)
		}
		if err := client.PExpire(t.Context(), key, time.Millisecond).Err(); err != nil {
			t.Fatal(err)
		}
	}
	time.Sleep(10 * time.Millisecond)
	check(t, l, id, id, true)
}

func TestRedisUnavailable(t *testing.T) {
	closed := redis.NewClient(&redis.Options{})
	if err := closed.Close(); err != nil {
		t.Fatal(err)
	}
	for _, l := range []*Limiter{nil, New(nil, 1, 1), New(closed, 1, 1)} {
		if ok, err := l.Allow(t.Context(), "user", "project"); ok || err == nil {
			t.Fatalf("Allow = %v, %v, want false and an error", ok, err)
		}
	}
}
