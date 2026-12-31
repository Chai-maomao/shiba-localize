package main

import (
	"context"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

func TestPrivateDesktopLogin(t *testing.T) {
	t.Setenv("SHIBA_BOARD_DESKTOP", "1")
	t.Setenv("SHIBA_BOARD_PROFILE", t.TempDir())
	path := sessionPath()
	if _, err := loadSession(path); err == nil {
		t.Fatal("empty login")
	}
	count := 0
	server := fakeRoundTrip(func(r *http.Request) (*http.Response, error) {
		count++
		if r.URL.Scheme != "https" || r.URL.Host != serviceHost || r.URL.Path != "/auth/sign-in" || r.Method != "POST" {
			t.Fatal("wrong request")
		}
		return makeReply(r, `{"code":200,"data":{"token":"local-test-session"}}`, 200), nil
	})
	code, note := accountAction("login", strings.NewReader(`{"user":"fixture","password":"synthetic"}`), server)
	if count != 1 || code != 0 || strings.Contains(note, "local-test-session") {
		t.Fatal(note)
	}
	raw, err := os.ReadFile(path)
	if err != nil || strings.Contains(string(raw), "local-test-session") || strings.Contains(string(raw), "synthetic") {
		t.Fatal("unexpected session storage")
	}
	client, guard, err := connect(context.Background(), 1, time.Second)
	if err != nil || client.Token != "local-test-session" || guard.calls != 0 {
		t.Fatal("reuse")
	}
	failed := fakeRoundTrip(func(r *http.Request) (*http.Response, error) {
		return makeReply(r, `{"message":"invalidcredentials synthetic"}`, 400), nil
	})
	code, note = accountAction("login", strings.NewReader(`{"user":"fixture","password":"synthetic"}`), failed)
	token, err := loadSession(path)
	if code == 0 || err != nil || token != "local-test-session" || strings.Contains(note, "synthetic") {
		t.Fatal("bad switch")
	}
	if code, _ := accountAction("logout", nil, nil); code != 0 {
		t.Fatal("logout")
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("logout left a file")
	}
}
