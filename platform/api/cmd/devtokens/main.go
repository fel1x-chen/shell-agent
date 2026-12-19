// Command devtokens creates short-lived credentials for the local review demo.
package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"encoding/pem"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

func main() {
	if len(os.Args) != 2 {
		log.Fatal("usage: devtokens OUTPUT_DIRECTORY")
	}
	dir := os.Args[1]
	if err := os.MkdirAll(dir, 0700); err != nil {
		log.Fatal(err)
	}
	write := func(name string, value []byte) {
		if err := os.WriteFile(filepath.Join(dir, name), value, 0600); err != nil {
			log.Fatal(err)
		}
	}
	if _, err := os.Stat(filepath.Join(dir, "database.env")); os.IsNotExist(err) {
		write("database.env", []byte(fmt.Sprintf("MYSQL_PASSWORD=%s\nMYSQL_ROOT_PASSWORD=%s\n", rand.Text(), rand.Text())))
	} else if err != nil {
		log.Fatal(err)
	}
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		log.Fatal(err)
	}
	der, err := x509.MarshalPKIXPublicKey(pub)
	if err != nil {
		log.Fatal(err)
	}
	write("issuer.pem", pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der}))
	if err := os.Chmod(filepath.Join(dir, "issuer.pem"), 0644); err != nil {
		log.Fatal(err)
	}
	now := time.Now()
	if _, err := os.Stat(filepath.Join(dir, "broker.env")); os.IsNotExist(err) {
		password := rand.Text()
		write("broker.env", []byte("RABBITMQ_DEFAULT_USER=relay\nRABBITMQ_DEFAULT_PASS="+password+"\n"))
		write("relay.env", []byte("TEAM_AMQP_URL=amqp://relay:"+password+"@rabbitmq:5672/\n"))
		write("worker.env", []byte("SHELL_TEAM_AMQP_URL=amqp://relay:"+password+"@127.0.0.1:25673/\n"))
	} else if err != nil {
		log.Fatal(err)
	}
	write("planner.env", []byte("TEAM_PLANNER_TOKEN="+rand.Text()+"\n"))
	for _, name := range []string{"alice", "bob", "carol", "admin", "auditor", "mallory", "expired", "linux-01"} {
		subject, expiry := name, now.Add(time.Hour)
		if name == "expired" {
			subject, expiry = "alice", now.Add(-time.Minute)
		}
		claims := jwt.RegisteredClaims{
			Subject: subject, Issuer: "shell-team-dev", Audience: jwt.ClaimStrings{"shell-team"},
			ExpiresAt: jwt.NewNumericDate(expiry),
		}
		if name == "linux-01" {
			claims.Audience = jwt.ClaimStrings{"shell-runner"}
		}
		token, err := jwt.NewWithClaims(jwt.SigningMethodEdDSA, claims).SignedString(key)
		if err != nil {
			log.Fatal(err)
		}
		write(name+".jwt", []byte(token))
	}
	fmt.Println("Local demo tokens created for one hour. Restart the API to load the new issuer key.")
}
