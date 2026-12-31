package main

import (
	"golang.org/x/net/html"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestHotRawLimits(t *testing.T) {
	e := Entry{Work: Work{ID: "p", Language: "生肉标记", Likes: 100}, CrossCheck: "同作者首页未匹配"}
	if !e.PopularRaw() {
		t.Fatal("100 likes should qualify even with zero requests")
	}
	e.Likes = 99
	if e.PopularRaw() {
		t.Fatal("99 likes")
	}
	e.ID = "eh:2/0123456789"
	e.Favorites = 50
	e.CrossCheck = "EH 中文标题未匹配"
	if !e.PopularRaw() {
		t.Fatal("50 favorites")
	}
	e.Favorites = 49
	if e.PopularRaw() {
		t.Fatal("49 favorites")
	}
	e.Favorites = 999
	for _, s := range []string{"匹配到中文条目", "未查同作者", ""} {
		e.CrossCheck = s
		if e.PopularRaw() {
			t.Fatal(s)
		}
	}
	e.CrossCheck = "EH 中文标题未匹配"
	e.Leads = 1
	if e.PopularRaw() {
		t.Fatal("translation lead")
	}
}
func TestHotPikaWithoutRequests(t *testing.T) {
	c, _ := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if r.URL.Path == "/comics" {
			return 200, `{"code":200,"data":{"comics":{"docs":[{"_id":"raw","title":"春の小道","categories":["百合花園","生肉"],"likesCount":100}],"page":1,"pages":1,"total":1}}}`, ""
		}
		if strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, strings.ReplaceAll(pageOK, "求汉化", "喜欢"), ""
		}
		return 200, strings.ReplaceAll(detail("raw"), `"title":"山の駅"`, `"title":"春の小道","author":"A"`), ""
	})
	cfg := defaultOptions()
	cfg.Popular = true
	r := collect(c, []string{"百合花園", "生肉"}, cfg, time.Now(), func(string) {})
	if len(r.Entries) != 1 || !r.Entries[0].PopularRaw() || r.Entries[0].Strong != 0 {
		t.Fatal(r)
	}
}
func TestEHHotChineseLookup(t *testing.T) {
	calls := 0
	state, err := checkEHChinese(func(path string) (*html.Node, error) {
		calls++
		if !strings.Contains(path, "language%3Achinese%24") {
			t.Fatal(path)
		}
		s := "No hits found"
		if calls == 2 {
			s = `<a href="/g/1/0123456789/">Chinese</a>`
		}
		return html.Parse(strings.NewReader(s))
	}, "春の小道", "Spring Path")
	if err != nil || state != "匹配到中文条目" {
		t.Fatal(err, state)
	}
}
