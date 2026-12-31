package main

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	pica "github.com/niuhuan/pica-go"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func simulatedServer(fn func(req *http.Request, n int) (int, string, string)) (liveSource, *guard) {
	idx := map[string]int{}
	network := fakeRoundTrip(func(r *http.Request) (*http.Response, error) {
		key := r.URL.RequestURI()
		idx[key]++
		status, b, hint := fn(r, idx[key])
		reply := makeReply(r, b, status)
		if hint != "" {
			reply.Header.Set("Retry-After", hint)
		}
		return reply, nil
	})
	g := &guard{root: context.Background(), limit: 30, network: network, wait: func(context.Context, time.Duration) error { return nil }}
	return liveSource{&pica.Client{Client: http.Client{Transport: g}}, g}, g
}

const err503 = `{"code":503,"message":"server error","error":"4444"}`
const pageOK = `{"code":200,"data":{"comments":{"docs":[{"_id":"m","_user":{"_id":"u"},"content":"求汉化"}],"pages":1,"page":1,"total":1}}}`

func detail(id string) string {
	return fmt.Sprintf(`{"code":200,"data":{"comic":{"_id":%q,"title":"山の駅","categories":["百合花園","生肉"],"commentsCount":17}}}`, id)
}
func TestRetryOnlyRead(t *testing.T) {
	for _, code := range []int{502, 503, 504} {
		client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
			if n == 1 {
				return code, err503, "8"
			}
			return 200, pageOK, ""
		})
		var waited time.Duration
		g.wait = func(_ context.Context, d time.Duration) error { waited = max(waited, d); return nil }
		pg, err := client.ComicCommentsPage("a", 1)
		if err != nil || pg == nil || len(pg.Docs) != 1 || g.stop != nil || g.retries != 1 || g.calls != 2 || waited < 7*time.Second {
			t.Fatal(code, g.stop, g.calls, waited)
		}
	}
	for _, code := range []int{401, 403, 404, 410, 429, 503, 308} {
		for _, isLogin := range []bool{false, true} {
			client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) { return code, `{"message":"captcha required"}`, "" })
			if isLogin {
				_ = client.c.Login("fixture", "fixture")
			} else {
				_, _ = client.ComicCommentsPage("a", 1)
			}
			if g.retries != 0 || g.calls != 1 || g.stop == nil {
				t.Fatalf("code %d login %t calls %d", code, isLogin, g.calls)
			}
		}
	}
	s, g := simulatedServer(func(r *http.Request, n int) (int, string, string) { return 503, err503, "120" })
	_, _ = s.ComicCommentsPage("a", 1)
	if g.stop == nil || g.calls != 1 {
		t.Fatal("long Retry-After")
	}
	s, g = simulatedServer(func(r *http.Request, n int) (int, string, string) { return 503, err503, "" })
	g.limit = 1
	_, _ = s.ComicCommentsPage("a", 1)
	if !errors.Is(g.stop, errBudget) || g.calls != 1 {
		t.Fatal("retry must count towards budget")
	}
	s, g = simulatedServer(func(r *http.Request, n int) (int, string, string) { return 503, err503, "" })
	g.wait = func(context.Context, time.Duration) error { return context.Canceled }
	_, _ = s.ComicCommentsPage("a", 1)
	if g.stop != context.Canceled || g.calls != 1 {
		t.Fatal("retry cancellation")
	}
}

func collectFixture(s liveSource, ids ...string) *Results {
	cfg := defaultOptions()
	cfg.Explicit = ids
	cfg.CheckTranslations = 0
	return collect(s, nil, cfg, time.Now(), func(string) {})
}

func TestPerWorkFailure(t *testing.T) {
	client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		id := strings.Split(r.URL.Path, "/")[2]
		if !strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, detail(id), ""
		}
		if id == "a" {
			return 503, err503, ""
		}
		if id == "b" {
			return 404, "", ""
		}
		return 200, pageOK, ""
	})
	r := collectFixture(client, "a", "b", "c")
	if r.Stop != "" || len(r.Pending) != 2 || len(r.Entries) != 1 || r.Entries[0].ID != "c" || r.Entries[0].Strong != 1 || g.calls != 7 || g.retries != 1 {
		t.Fatal(r, g.calls, g.stop)
	}
	if !strings.Contains(r.Pending[0].Reason, "4444") {
		t.Error("missing safe diagnosis")
	}
}
func TestOutage(t *testing.T) {
	client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		id := strings.Split(r.URL.Path, "/")[2]
		if !strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, detail(id), ""
		}
		return 503, err503, ""
	})
	r := collectFixture(client, "a", "b", "c", "d", "e")
	r.Requests = g.calls
	if len(r.Pending) != 5 || len(r.Entries) != 0 || r.Stop == "" || g.calls != 11 || g.retries != 3 {
		t.Fatal(r, g.calls)
	}
	dir := t.TempDir()
	d := filepath.Join(dir, "20261227-082140.232")
	if err := writeResults(r, 3, d); err != nil {
		t.Fatal(err)
	}
	for _, fn := range []string{"待补采作品.html", "待补采作品.csv", "汇总.json"} {
		data, err := os.ReadFile(filepath.Join(d, fn))
		if err != nil || !bytes.Contains(data, []byte("山の駅")) || !bytes.Contains(data, []byte("4444")) {
			t.Fatal("lost pending rows", fn, err)
		}
	}
	if _, err := os.Stat(filepath.Join(d, "求汉化榜.html")); !os.IsNotExist(err) {
		t.Fatal("empty ranking")
	}
	file, err := latestReport(dir)
	if err != nil {
		t.Fatal(err)
	}
	prev, err := readReport(file)
	if err != nil {
		t.Fatal(err)
	}
	ids, err := pendingIDs(prev)
	if err != nil || len(ids) != 5 {
		t.Error(ids, err)
	}
	client, _ = simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, pageOK, ""
		}
		return 200, detail(strings.Split(r.URL.Path, "/")[2]), ""
	})
	updated := collectFixture(client, ids...)
	combine(prev, updated, 3)
	if len(updated.Pending) != 0 || len(updated.Entries) != 5 || updated.Stop != "" {
		t.Error(updated)
	}
}
func TestResumeDoesNotDuplicate(t *testing.T) {
	a := Entry{Work: Work{ID: "a"}, Counts: Counts{Read: 4, Strong: 2}}
	b := Entry{Work: Work{ID: "b"}, Counts: Counts{Read: 6, Strong: 3}}
	c := Entry{Work: Work{ID: "c"}, Counts: Counts{Read: 20, Strong: 5}}
	prev := &Results{Time: time.Now(), Entries: []Entry{a, b, c}, Pending: []PendingWork{{Work: b.Work, Partial: true}, {Work: c.Work, Partial: true}, {Work: Work{ID: "d"}}}, Requests: 25}
	ids, err := pendingIDs(prev)
	if err != nil || strings.Join(ids, ",") != "b,c,d" {
		t.Fatal("resume targets")
	}
	b.Read = 9
	b.Strong = 4
	c.Read = 5
	c.Strong = 1
	fresh := &Results{Entries: []Entry{b, c}, Pending: []PendingWork{{Work: c.Work, Partial: true}}}
	combine(prev, fresh, 3)
	if len(fresh.Pending) != 2 || len(fresh.Entries) != 3 || fresh.Entries[0].Strong != 5 || fresh.Entries[1].Strong != 4 || fresh.Entries[2].Strong != 2 {
		t.Fatal("merged counts", fresh)
	}
}
func TestTopAndServiceStatus(t *testing.T) {
	client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if n == 1 {
			return 200, err503, ""
		}
		return 200, `{"code":200,"data":{"comments":{"page":1,"pages":1,"docs":[{"_id":"a","_comic":"w","_user":{"_id":"u"},"content":"求汉化"}]},"topComments":[{"_id":"a","_comic":"w","_user":{"_id":"u"},"content":"求汉化"},{"_id":"b","_comic":"w","_user":{"_id":"v"},"content":"蹲个汉化"},{"_id":"c","hide":true,"_user":{"_id":"z"},"content":"蹲个汉化"},{"_id":"d","_comic":"notW","_user":{"_id":"x"},"content":"求汉化"}]}}`, ""
	})
	v, err := scanWork(client, defaultOptions(), Work{ID: "w"}, time.Now())
	if err != nil || v.Read != 2 || v.Strong != 2 || g.retries != 1 || len(g.top) != 0 {
		t.Fatal(err, v, g.retries)
	}
	client, g = simulatedServer(func(r *http.Request, n int) (int, string, string) {
		return 200, `{"code":429,"message":"not public"}`, ""
	})
	_, err = client.ComicCommentsPage("w", 1)
	if err == nil || g.stop == nil || !strings.Contains(g.stop.Error(), "429") || g.calls != 1 {
		t.Fatal("service denial", err)
	}
}

func TestNoEmptyVotesOnReadFailure(t *testing.T) {
	for _, raw := range []string{`{"code":200,"data":{}}`, `{"code":200,"data":{"comments":{"page":1,"pages":1,"docs":[]}}}`, `{"code":200,"data":{"comments":{"page":1,"docs":[{"_id":"c","content":"求汉化","hide":true}]}}}`, "<html>unavailable</html>"} {
		client, _ := simulatedServer(func(r *http.Request, n int) (int, string, string) {
			if strings.HasSuffix(r.URL.Path, "/comments") {
				return 200, raw, ""
			}
			return 200, detail("a"), ""
		})
		res := collectFixture(client, "a")
		if len(res.Entries) != 0 || len(res.Pending) != 1 || res.Stop == "" {
			t.Fatal("misleading zero", res)
		}
	}
}
func TestResumeDuringOutage(t *testing.T) {
	client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if strings.HasSuffix(r.URL.Path, "/comments") {
			return 503, err503, ""
		}
		return 200, detail(strings.Split(r.URL.Path, "/")[2]), ""
	})
	old := &Results{Time: time.Now(), Requests: 12, Entries: []Entry{{Work: Work{ID: "done"}, Counts: Counts{Read: 12, Strong: 2}}}}
	for _, v := range []string{"a", "b", "c", "d", "e"} {
		old.Pending = append(old.Pending, PendingWork{Work: Work{ID: v}})
	}
	cfg := defaultOptions()
	cfg.Resuming = true
	cfg.Explicit, _ = pendingIDs(old)
	now := collect(client, nil, cfg, time.Now(), func(string) {})
	combine(old, now, 3)
	if g.calls != 9 || len(now.Pending) != 5 || len(now.Entries) != 1 || now.Entries[0].ID != "done" {
		t.Fatal(g.calls, now)
	}
}
func TestIncompleteReplies(t *testing.T) {
	client, _ := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, strings.Replace(pageOK, `"content"`, `"commentsCount":3,"content"`, 1), ""
		}
		if strings.HasSuffix(r.URL.Path, "/childrens") {
			return 503, err503, ""
		}
		return 200, detail("a"), ""
	})
	r := collectFixture(client, "a")
	if len(r.Entries) != 1 || r.Entries[0].Strong != 1 || r.Entries[0].FinishedReplies || len(r.Pending) != 1 || !r.Pending[0].Partial {
		t.Fatal("lost main comments during child failure", r)
	}
}
