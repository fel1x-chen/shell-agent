package quota

import (
	"context"
	"errors"

	"github.com/redis/go-redis/v9"
)

type Limiter struct {
	client              *redis.Client
	perUser, perProject int
}

func New(client *redis.Client, perUser, perProject int) *Limiter {
	return &Limiter{client: client, perUser: perUser, perProject: perProject}
}

// Check both budgets before charging either. Each window starts on first use.
var admit = redis.NewScript(`
for i, key in ipairs(KEYS) do
    if tonumber(redis.call("GET", key) or "0") >= tonumber(ARGV[i]) then
        return 0
    end
end
for _, key in ipairs(KEYS) do
    if redis.call("INCR", key) == 1 then
        redis.call("EXPIRE", key, 60)
    end
end
return 1
`)

func (l *Limiter) Allow(ctx context.Context, user, project string) (bool, error) {
	if l == nil || l.client == nil {
		return false, errors.New("planning quota unavailable")
	}
	keys := []string{"shell:planning:user:" + user, "shell:planning:project:" + project}
	n, err := admit.Run(ctx, l.client, keys, l.perUser, l.perProject).Int()
	return n == 1 && err == nil, err
}
