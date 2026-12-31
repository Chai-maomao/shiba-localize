package main

import (
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	pica "github.com/niuhuan/pica-go"
)

func TestBoardSources(t *testing.T) {
	setTestTopic(t, "gl")
	cfg := defaultOptions()
	cfg.Popular = true
	categories := []string{"百合", "百合花園", "百合", "生肉", "日常"}
	routes := makeRoutes(categories, cfg)
	for _, key := range []route{
		{"百合花園", "生肉", pica.SortLikeMost}, {"百合花園", "", pica.SortTimeNewest},
		{"百合", "生肉", pica.SortLikeMost}, {"百合", "", pica.SortTimeNewest},
		{"生肉", "百合", pica.SortLikeMost}, {"生肉", "", pica.SortTimeNewest},
	} {
		if !slices.Contains(routes, key) {
			t.Errorf("missing %v from %v", key, routes)
		}
	}
	cfg.TopicCategory = "百合"
	for _, r := range makeRoutes(categories, cfg) {
		if r.cat != "百合" && r.cat != "生肉" {
			t.Fatalf("explicit category ignored: %v", r)
		}
	}
}

func TestTopicOverlapFetchesEachBookOnce(t *testing.T) {
	for _, tc := range []struct {
		topic  string
		routes int
	}{{"gl", 9}, {"all", 2}} {
		t.Run(tc.topic, func(t *testing.T) {
			setTestTopic(t, tc.topic)
			lists, details, comments := 0, 0, 0
			c, _ := simulatedServer(func(r *http.Request, n int) (int, string, string) {
				if n != 1 {
					t.Fatalf("duplicate call: %s", r.URL.RequestURI())
				}
				if r.URL.Path == "/comics" {
					lists++
					return 200, `{"code":200,"data":{"comics":{"docs":[{"_id":"raw","title":"山の駅","categories":["百合花園","生肉"],"likesCount":101}],"page":1,"pages":2,"total":2}}}`, ""
				}
				if strings.HasSuffix(r.URL.Path, "/comments") {
					comments++
					return 200, pageOK, ""
				}
				details++
				return 200, detail("raw"), ""
			})
			cfg := defaultOptions()
			cfg.Listing, cfg.Popular = 1, true
			res := collect(c, []string{"百合", "百合花園", "生肉", "百合"}, cfg, time.Now(), func(string) {})
			if lists != tc.routes || details != 1 || comments != 1 || res.Checked != 1 || len(res.Entries) != 1 {
				t.Fatalf("lists=%d details=%d comments=%d result=%+v", lists, details, comments, res)
			}
		})
	}
}
