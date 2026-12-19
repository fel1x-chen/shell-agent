package main

import (
	"context"
	"crypto/ed25519"
	"database/sql"
	"log"
	"net/http"
	"os"
	"time"

	"github.com/fel1x-chen/shell-agent/platform/api/internal/auth"
	"github.com/fel1x-chen/shell-agent/platform/api/internal/outbox"
	"github.com/fel1x-chen/shell-agent/platform/api/internal/quota"
	"github.com/fel1x-chen/shell-agent/platform/api/internal/team"
	"github.com/gin-gonic/gin"
	"github.com/go-sql-driver/mysql"
	"github.com/golang-jwt/jwt/v5"
	"github.com/redis/go-redis/v9"
)

func required(name string) string {
	value := os.Getenv(name)
	if value == "" {
		log.Fatalf("Missing %s", name)
	}
	return value
}

func main() {
	pem, err := os.ReadFile(required("TEAM_PUBLIC_KEY"))
	if err != nil {
		log.Fatal(err)
	}
	publicKey, err := jwt.ParseEdPublicKeyFromPEM(pem)
	if err != nil {
		log.Fatal(err)
	}
	key := publicKey.(ed25519.PublicKey)
	cfg := mysql.NewConfig()
	cfg.User, cfg.Passwd = required("MYSQL_USER"), required("MYSQL_PASSWORD")
	cfg.Net, cfg.Addr, cfg.DBName = "tcp", required("MYSQL_ADDR"), required("MYSQL_DATABASE")
	cfg.Timeout, cfg.ReadTimeout, cfg.WriteTimeout = 3*time.Second, 5*time.Second, 5*time.Second
	connector, err := mysql.NewConnector(cfg)
	if err != nil {
		log.Fatal(err)
	}
	db := sql.OpenDB(connector)
	defer db.Close()
	db.SetMaxOpenConns(16)
	db.SetMaxIdleConns(8)
	if err := db.Ping(); err != nil {
		log.Fatal(err)
	}
	router := gin.New()
	if err := router.SetTrustedProxies(nil); err != nil {
		log.Fatal(err)
	}
	router.GET("/health", func(c *gin.Context) {
		ctx, cancel := context.WithTimeout(c.Request.Context(), time.Second)
		defer cancel()
		if err := db.PingContext(ctx); err != nil {
			c.Status(http.StatusServiceUnavailable)
			return
		}
		c.Status(http.StatusOK)
	})
	issuer := required("TEAM_ISSUER")
	planner := team.Planner{Endpoint: os.Getenv("TEAM_PLANNER_URL"), Token: os.Getenv("TEAM_PLANNER_TOKEN")}
	if addr := os.Getenv("TEAM_REDIS_ADDR"); addr != "" {
		client := redis.NewClient(&redis.Options{Addr: addr, MaxRetries: -1, DialTimeout: time.Second,
			ReadTimeout: time.Second, WriteTimeout: time.Second, DialerRetries: 1})
		defer client.Close()
		planner.Limits = quota.New(client, 20, 100)
	}
	if url := os.Getenv("TEAM_AMQP_URL"); url != "" {
		go outbox.Run(context.Background(), db, url)
	}
	team.Register(router.Group("/v1", auth.Users(key, issuer, "shell-team")), db, planner)
	team.RegisterRunner(router.Group("/v1/runner", auth.Users(key, issuer, "shell-runner")), db)
	if addr := os.Getenv("TEAM_METRICS_ADDR"); addr != "" {
		metrics := &http.Server{Addr: addr, Handler: team.Metrics(db),
			ReadHeaderTimeout: 5 * time.Second, WriteTimeout: 5 * time.Second}
		go func() { log.Fatal(metrics.ListenAndServe()) }()
	}
	server := &http.Server{
		Addr: ":8080", Handler: http.MaxBytesHandler(router, 64<<10),
		ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second,
		WriteTimeout: 30 * time.Second, IdleTimeout: 60 * time.Second,
	}
	log.Fatal(server.ListenAndServe())
}
