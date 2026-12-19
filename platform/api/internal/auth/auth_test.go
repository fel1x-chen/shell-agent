package auth

import (
	"crypto/ed25519"
	"crypto/rand"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/golang-jwt/jwt/v5"
)

func TestUsers(t *testing.T) {
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.GET("/", Users(pub, "issuer", "team"), func(c *gin.Context) { c.String(200, c.GetString("subject")) })
	for _, tc := range []struct {
		name   string
		change func(jwt.MapClaims)
		want   int
	}{
		{"valid", func(jwt.MapClaims) {}, 200},
		{"issuer", func(c jwt.MapClaims) { c["iss"] = "other" }, 401},
		{"audience", func(c jwt.MapClaims) { c["aud"] = "runner" }, 401},
		{"expired", func(c jwt.MapClaims) { c["exp"] = 1 }, 401},
		{"future", func(c jwt.MapClaims) { c["nbf"] = time.Now().Add(time.Hour).Unix() }, 401},
		{"no expiry", func(c jwt.MapClaims) { delete(c, "exp") }, 401},
		{"no subject", func(c jwt.MapClaims) { delete(c, "sub") }, 401},
		{"wrong algorithm", func(jwt.MapClaims) {}, 401},
	} {
		t.Run(tc.name, func(t *testing.T) {
			claims := jwt.MapClaims{"iss": "issuer", "aud": "team", "sub": "alice", "exp": time.Now().Add(time.Minute).Unix()}
			tc.change(claims)
			token, err := jwt.NewWithClaims(jwt.SigningMethodEdDSA, claims).SignedString(key)
			if tc.name == "wrong algorithm" {
				token, err = jwt.NewWithClaims(jwt.SigningMethodHS256, claims).SignedString([]byte(pub))
			}
			if err != nil {
				t.Fatal(err)
			}
			req := httptest.NewRequest(http.MethodGet, "/", nil)
			req.Header.Set("Authorization", "Bearer "+token)
			response := httptest.NewRecorder()
			router.ServeHTTP(response, req)
			if response.Code != tc.want || (tc.want == 200 && response.Body.String() != "alice") {
				t.Fatalf("got %d %s", response.Code, response.Body)
			}
		})
	}
}
