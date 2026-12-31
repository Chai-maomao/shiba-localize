package main

import (
	"context"
	pica "github.com/niuhuan/pica-go"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

type fakeRoundTrip func(*http.Request) (*http.Response, error)

func (f fakeRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func makeReply(r *http.Request, s string, code int) *http.Response {
	return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader(s)), Request: r, Header: make(http.Header)}
}
func TestTrust(t *testing.T) {
	ok := fakeRoundTrip(func(r *http.Request) (*http.Response, error) { return makeReply(r, "{}", 200), nil })
	for _, x := range [][2]string{{"GET", "http://picaapi.picacomic.com/categories"}, {"POST", "https://another.invalid/auth/sign-in"}, {"POST", "https://picaapi.picacomic.com/comics/test/comments"}, {"GET", "https://picaapi.picacomic.com/users/me"}, {"GET", "https://picaapi.picacomic.com/comics/aa/eps"}, {"PUT", "https://picaapi.picacomic.com/auth/sign-in"}, {"GET", "https://picaapi.picacomic.com.invalid/categories"}} {
		g := &guard{root: context.Background(), network: ok, limit: 12}
		r, _ := http.NewRequest(x[0], x[1], nil)
		_, err := g.RoundTrip(r)
		if err != errBlocked || g.calls != 0 {
			t.Fatal(x)
		}
	}
	for _, status := range []int{302, 401, 403, 429} {
		g := &guard{root: context.Background(), network: fakeRoundTrip(func(r *http.Request) (*http.Response, error) { return makeReply(r, "", status), nil }), limit: 20}
		r, _ := http.NewRequest("GET", "https://picaapi.picacomic.com/categories", nil)
		for i := 0; i < 2; i++ {
			_, err := g.RoundTrip(r)
			if err == nil {
				t.Fatal("must reject", status)
			}
		}
		if g.calls != 1 || g.stop == nil {
			t.Fatal("attempted to repeat", status)
		}
	}
	g := &guard{root: context.Background(), network: ok, limit: 2}
	r, _ := http.NewRequest("GET", "https://picaapi.picacomic.com/categories", nil)
	for i := 0; i < 3; i++ {
		if resp, err := g.RoundTrip(r); err == nil {
			resp.Body.Close()
		}
	}
	if g.calls != 2 || g.stop != errBudget {
		t.Fatal("budget")
	}
}
func TestClientOnSyntheticTransport(t *testing.T) {
	network := fakeRoundTrip(func(r *http.Request) (*http.Response, error) {
		var body string
		switch r.URL.Path {
		case "/auth/sign-in":
			body = `{"token":"synthetic-fixture-only"}`
		case "/categories":
			body = `{"categories":[{"title":"百合花園"},{"title":"生肉"}]}`
		case "/comics":
			body = `{"comics":{"docs":[{"_id":"m1","title":"山の駅","author":"A","categories":["百合花園","生肉"]}],"pages":1,"page":1,"total":1}}`
		case "/comics/m1":
			body = `{"comic":{"_id":"m1","title":"山の駅","author":"A","categories":["百合花園","生肉"],"tags":["同人志"],"commentsCount":2}}`
		case "/comics/m1/comments":
			body = `{"comments":{"docs":[{"_id":"c1","_user":{"_id":"a"},"content":"求汉化","commentsCount":1}],"pages":1,"page":1,"total":1}}`
		case "/comments/c1/childrens":
			body = `{"comments":{"docs":[{"_id":"c2","_parent":"c1","_user":{"_id":"b"},"content":"同求"}],"pages":1,"page":1,"total":1}}`
		default:
			t.Fatal("unknown endpoint")
		}
		return makeReply(r, `{"code":200,"message":"success","data":`+body+"}", 200), nil
	})
	g := &guard{root: context.Background(), network: network, limit: 24}
	c := &pica.Client{Client: http.Client{Transport: g}}
	if c.Login("demo", "fixture-data") != nil || g.calls != 1 || !g.signed {
		t.Fatal("SDK login on simulated transport", g.stop)
	}
	cats, err := categories(c, g)
	if err != nil || len(cats) != 2 {
		t.Fatal(err)
	}
	cfg := defaultOptions()
	res := collect(c, cats, cfg, time.Now(), func(string) {})
	if len(res.Entries) != 1 {
		t.Fatal(res.Checked, res.Stop, g.stop)
	}
	e := res.Entries[0]
	if e.Strong != 1 || e.Agree != 1 || e.Read != 2 || res.Stop != "" || g.stop != nil {
		t.Fatal(e, res.Stop, g.stop)
	}
	if c.Login("demo", "synthetic-again") == nil || g.stop != errBlocked {
		t.Error("second login not blocked")
	}
}
