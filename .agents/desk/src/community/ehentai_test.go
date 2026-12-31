package main

import (
	"golang.org/x/net/html"
	"net/http"
	"strings"
	"testing"
	"time"
)

const ehFixture = `<h1 id="gn">Test</h1><div id="gdc">Manga</div><div id="gdd">30 pages</div>
<div id="taglist"><a id="ta_language:japanese"></a><a id="ta_female:yuri"></a></div>
<div id="cdiv"><div id="chd"></div>
<div class="c1"><div class="c3">Posted on 1 January 2026, 01:00 by: <a href="https://forums.e-hentai.org/index.php?showuser=23">A</a></div><div class="c6" id="comment_1">求汉化</div></div></div>`

func TestEHParse(t *testing.T) {
	setTestTopic(t,"gl")
	now := time.Date(2026, 1, 3, 0, 0, 0, 0, time.UTC)
	parse := func(s string) (Entry, string, error) {
		doc, _ := html.Parse(strings.NewReader(s))
		return ehEntry(doc, "eh:1/0123456789", now)
	}
	block := ehFixture[strings.Index(ehFixture, "<div class=") : len(ehFixture)-6]
	e, reason, err := parse(strings.TrimSuffix(ehFixture, "</div>") + strings.ReplaceAll(block, "comment_1", "comment_2") + strings.ReplaceAll(block, "comment_1", "comment_0") + "</div>")
	if err != nil || reason != "" || e.Read != 2 || e.Strong != 1 || e.Recent != 1 || e.Pages != 30 {
		t.Fatal(e, reason, err)
	}
	for _, s := range []string{"ta_language:translated", "ta_language:chinese", "ta_female:other"} {
		if _, skip, _ := parse(strings.ReplaceAll(ehFixture, "ta_female:yuri", s)); skip == "" {
			t.Fatal(s)
		}
	}
	if _, _, err := parse(strings.ReplaceAll(ehFixture, "cdiv", "other")); err == nil {
		t.Fatal("missing comment area")
	}
}
func TestEHPagingAndMerge(t *testing.T) {
	cfg := defaultOptions()
	cfg.Gap = 0
	now := time.Now()
	base := &Results{Time: now, Requests: 1, Entries: []Entry{{Work: Work{ID: "pica1"}}, {Work: Work{ID: "eh:1/0123456789"}}}}
	c := &http.Client{Transport: fakeRoundTrip(func(req *http.Request) (*http.Response, error) {
		if req.URL.Host != "e-hentai.org" || req.Header.Get("Cookie") != "" {
			t.Fatal(req.URL)
		}
		var s string
		switch {
		case req.URL.Path == "/" && req.URL.Query().Get("next") == "":
			s = `<a href="/g/1/0123456789/"></a><a id="unext" href="/?next=10"></a>`
		case req.URL.Query().Get("next") == "10":
			s = strings.Repeat(`<a href="/g/2/0123456789/"></a>`, 2)
		case req.URL.Path == "/g/2/0123456789/":
			s = ehFixture
		default:
			t.Fatal(req.URL)
		}
		return makeReply(req, s, 200), nil
	})}
	r := collectEH(t.Context(), c, cfg, now, base)
	if len(r.Entries) != 3 || r.Requests != 3 || r.Stop != "" || checkExpansion(r) == nil {
		t.Fatal(r)
	}
	h, err := exportHTML(r, 3)
	if err != nil || !strings.Contains(string(h), "https://e-hentai.org/g/2/0123456789/") {
		t.Fatal(err)
	}
	cfg.MaxRequests = 2
	r = collectEH(t.Context(), c, cfg, now, base)
	if r.Stop == "" || len(r.Entries) != 2 {
		t.Fatal(r)
	}
}
