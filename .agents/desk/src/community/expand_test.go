package main

import (
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestExpandDeduplicatesAndReplaces(t *testing.T) {
	prev := &Results{Time: time.Now().Add(-time.Hour), Requests: 12, Entries: []Entry{
		{Work: Work{ID: "old", Language: "生肉标记"}, Counts: Counts{Read: 10, Strong: 3}, FinishedMain: true, FinishedReplies: true, MainPages: 1},
		{Work: Work{ID: "deep", Language: "生肉标记"}, Counts: Counts{Read: 7, Strong: 2}, MainPages: 3, AvailablePages: 8},
	}}
	if err := checkExpansion(prev); err != nil {
		t.Fatal(err)
	}
	var visits []string
	client, g := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		if r.URL.Path == "/comics" {
			return 200, `{"code":200,"data":{"comics":{"docs":[{"_id":"old","title":"山の駅","categories":["百合花園","生肉"]},{"_id":"new","title":"春の山","categories":["百合花園","生肉"]}],"page":1,"pages":1,"total":2}}}`, ""
		}
		if strings.HasSuffix(r.URL.Path, "/comments") {
			return 200, pageOK, ""
		}
		id := strings.Split(r.URL.Path, "/")[2]
		visits = append(visits, id)
		return 200, detail(id), ""
	})
	cfg := defaultOptions()
	cfg.Expand = prev
	cfg.Listing, cfg.Books, cfg.Comments, cfg.Children, cfg.CheckTranslations = 1, 2, 10, 10, 0
	result := collect(client, []string{"百合花園", "生肉"}, cfg, time.Now(), func(string) {})
	if g.stop != nil || result.Stop != "" || len(result.Warnings) != 0 || result.Checked != 3 || strings.Join(visits, ",") != "deep,new" || len(result.Entries) != 3 || result.ExpandedFrom != prev.Time.Format(time.RFC3339) {
		t.Fatal("unexpected expansion", visits, result, g.stop)
	}
	if result.Entries[0].ID != "old" || result.Entries[0].Strong != 3 || result.Entries[0].Read != 10 || result.Entries[0].Tier(3) != "优先看" {
		t.Fatal("lost earlier result")
	}
	for _, e := range result.Entries[1:] {
		if e.Read != 1 || e.Strong != 1 || !e.FinishedMain || !e.FinishedReplies {
			t.Fatal("duplicated or stale counts", e)
		}
	}
}

func TestExpandRequiresOriginalOnlineData(t *testing.T) {
	a := Entry{Work: Work{ID: "a"}, Counts: Counts{Read: 6}}
	for _, old := range []*Results{
		{Demo: true, Requests: 5, Entries: []Entry{a}},
		{Requests: 5, Entries: []Entry{a, a}},
		{Requests: 5, Entries: []Entry{a}, Pending: []PendingWork{{Work: a.Work}}},
		{Entries: []Entry{a}},
		{Requests: 5, Entries: []Entry{}},
		{Requests: 5, Entries: []Entry{{Imported: true, Work: a.Work}}},
		{Requests: 5, Entries: []Entry{{Work: Work{ID: "../path"}}}},
	} {
		if checkExpansion(old) == nil {
			t.Fatal("accepted invalid source", old)
		}
	}
}

func TestExpandKeepBestPartial(t *testing.T) {
	a := Entry{Work: Work{ID: "a", Language: "生肉标记"}, Counts: Counts{Read: 60, Strong: 5}, MainPages: 3, AvailablePages: 8}
	b := Entry{Work: Work{ID: "b"}, Counts: Counts{Read: 40, Strong: 3}, MainPages: 2, AvailablePages: 5}
	c := Entry{Work: Work{ID: "c"}, Counts: Counts{Read: 5}}
	prev := &Results{Time: time.Now(), Entries: []Entry{a, b, c}}
	now := &Results{Entries: []Entry{{Work: a.Work, Counts: Counts{Read: 20, Strong: 1}, MainPages: 1, AvailablePages: 8}}, Pending: []PendingWork{{Work: a.Work}, {Work: b.Work}}, excluded: map[string]bool{"c": true}}
	combineExpansion(prev, now, 3)
	if len(now.Entries) != 2 || now.Entries[0].Read != 60 || now.Entries[1].Read != 40 || !now.Pending[0].Partial || !now.Pending[1].Partial || now.Entries[0].Note == "" {
		t.Fatal("partial data lost", now)
	}
}

func TestExpandOnlyUnfinishedAndUnchecked(t *testing.T) {
	prev := &Results{Time: time.Now().Add(-time.Hour), Requests: 44, Entries: []Entry{
		{Work: Work{ID: "check", Title: "雨の小さな駅", Author: "作者甲", Language: "生肉标记"}, Counts: Counts{Read: 3, Strong: 3}, FinishedMain: true, FinishedReplies: true, MainPages: 1, CrossCheck: "未查同作者"},
		{Work: Work{ID: "known", Title: "山の小さな駅", Author: "作者乙", Language: "生肉标记"}, Counts: Counts{Read: 4, Strong: 2}, FinishedMain: true, FinishedReplies: true, MainPages: 1, CrossCheck: "同作者首页未匹配"},
		{Work: Work{ID: "more", Language: "生肉标记"}, Counts: Counts{Read: 40}, FinishedMain: true, MainPages: 2, ReplyThreads: 25, ReplyPages: 10, ReplyThreadsRead: 10},
	}}
	books, authors, comments := 0, 0, 0
	client, _ := simulatedServer(func(r *http.Request, n int) (int, string, string) {
		switch r.URL.Path {
		case "/comics":
			authors++
			if !strings.Contains(r.URL.Query().Get("a"), "作者甲") && !strings.Contains(r.URL.Query().Get("author"), "作者甲") {
				t.Error("wrong author or unrequested listing")
			}
			return 200, `{"code":200,"data":{"comics":{"page":1,"pages":1,"docs":[{"_id":"cn","title":"雨の小さな駅 [中文]","author":"作者甲","categories":["中文"]}]}}}`, ""
		case "/comics/more":
			books++
			return 200, detail("more"), ""
		case "/comics/more/comments":
			comments++
			return 200, pageOK, ""
		default:
			t.Fatalf("extra request: %s", r.URL.Path)
			return 404, "", ""
		}
	})
	cfg := defaultOptions()
	cfg.Expand, cfg.Listing, cfg.Children = prev, 0, 30
	res := collect(client, nil, cfg, time.Now(), func(string) {})
	if books != 1 || authors != 1 || comments != 1 || len(res.Entries) != 3 || res.Stop != "" || len(res.Pending) != 0 {
		t.Fatal(books, authors, comments, res)
	}
	for _, e := range res.Entries {
		if e.ID == "check" && (e.Strong != 3 || e.CrossCheck != "匹配到中文条目" || e.Tier(3) != "先查版本") {
			t.Fatal("missing edition check", e)
		}
		if e.ID == "known" && e.CrossCheck != "同作者首页未匹配" {
			t.Fatal("lost prior check", e)
		}
	}
}
