package main

import (
	"bytes"
	"encoding/json"
	pica "github.com/niuhuan/pica-go"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestWorkType(t *testing.T) {
	setTestTopic(t,"gl")
	cases := []struct{ title, tags, team, expect string }{
		{"(C102) 春の鉄道 [中国翻訳]", "百合花園", "", "中文标记"},
		{"(C104) 春の鉄道 [生肉]", "百合花園", "", "生肉标记"},
		{"[生肉] 春の鉄道", "百合|韓文", "", "其他语言或无字"},
		{"[GL] 春の鉄道 [JAPANESE]", "短篇", "", "生肉标记"},
		{"[生肉] 春の鉄道", "百合", "嵌字社", "中文标记"},
		{"春の鉄道", "百合|原版", "", "标题有假名"},
		{"[百合] 春之铁道", "同人志", "", "缺少日文依据"},
		{"[个人汉化] 春の鉄道", "百合|生肉", "", "中文标记"},
		{"[日文] 春の鉄道", "其他", "", "缺少所选类型标签"},
		{"[百合] 春の鉄道", "無漢化", "无", "生肉标记"},
		{"春の鉄道 [生肉]", "百合|繁中", "", "中文标记"},
		{"春の鉄道 [日文]", "百合|无字版", "", "其他语言或无字"},
		{"春の鉄道 [日语]", "百合|英语", "", "其他语言或无字"},
		{"春の鉄道 [無漢化]", "百合", "", "生肉标记"},
		{"春の鉄道 [日语]", "百合|熟肉", "", "中文标记"},
	}
	for _, x := range cases {
		p := pica.ComicInfo{ComicSimple: pica.ComicSimple{Title: x.title}, Tags: strings.Split(x.tags, "|"), ChineseTeam: x.team}
		v, why := identify(&p)
		if first(why, v.Language) != x.expect {
			t.Errorf("%s + %s got %s want %s", x.title, x.tags, first(why, v.Language), x.expect)
		}
	}
	k := func(a, b string) string { return editionKey(pica.ComicSimple{Title: a, Author: b}) }
	if k("雨宿りの手紙 [生肉]", "A") != k("雨宿りの手紙 [中国翻訳]", "A") {
		t.Error("missed alternate translation")
	}
	if k("雨宿りの手紙 2", "A") == k("雨宿りの手紙 1", "A") {
		t.Error("merged chapters")
	}
	if k("雨宿りの手紙", "B") == k("雨宿りの手紙", "A") {
		t.Error("merged authors")
	}
}
func TestImport(t *testing.T) {
	setTestTopic(t,"gl")
	now := time.Date(2026, 12, 25, 7, 0, 0, 0, time.UTC)
	a, e := importFile("导入样例.json", now)
	if e != nil {
		t.Fatal(e)
	}
	b, e := importFile("导入样例.csv", now)
	if e != nil {
		t.Fatal(e)
	}
	if !reflect.DeepEqual(a, b) {
		t.Fatal("JSON/CSV differ")
	}
	order(a.Entries, 3)
	if !a.Demo || a.Checked != 6 || len(a.Entries) != 4 {
		t.Fatal("bad sample or counters")
	}
	for i, want := range []string{"优先看", "先查版本", "语言待核", "继续观察"} {
		if a.Entries[i].Tier(3) != want {
			t.Fatal("order", i)
		}
	}
	if e := a.Entries[0]; e.Strong != 3 || e.Agree != 1 || e.Unknown != 1 || e.Recent != 3 || e.Weak != 1 || e.RequestLikes != 12 {
		t.Fatal("reader count", e)
	}
	tmp := t.TempDir()
	to := filepath.Join(tmp, "报表")
	if e = writeResults(a, 3, to); e != nil {
		t.Fatal(e)
	}
	if writeResults(a, 3, to) == nil {
		t.Fatal("overwrote output")
	}
	csvOut, _ := exportCSV(a, 3)
	for _, name := range []string{"选本表.csv", "求汉化榜.html", "汇总.json"} {
		raw, err := os.ReadFile(filepath.Join(to, name))
		if err != nil || bytes.Contains(raw, []byte("許願漢化")) || bytes.Contains(raw, []byte("蹲个汉化")) {
			t.Fatal("unexpected raw payload")
		}
		if name == "选本表.csv" && !bytes.Equal(raw, csvOut) {
			t.Fatal("csv mismatch")
		}
	}
}
func TestReportSafe(t *testing.T) {
	n := time.Now()
	rawID := "not-publish-user-77"
	rawText := "求汉化，想看故事的结局。"
	src := []exportBook{{ID: "sample", Title: "=1+1 <script>booktitle()</script>", Author: "+author", Tags: []string{"生肉", "百合"}, Comments: []exportComment{{UserID: rawID, Text: rawText}}}}
	r, err := localResults(src, false, n)
	if err != nil || len(r.Entries) != 1 {
		t.Fatal("cannot import")
	}
	j, _ := json.Marshal(r)
	h, err := exportHTML(r, 1)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := exportCSV(r, 1)
	for _, m := range [][]byte{j, h, b} {
		if bytes.Contains(m, []byte(rawID)) || bytes.Contains(m, []byte(rawText)) {
			t.Error("privacy leak")
		}
	}
	if bytes.Contains(h, []byte("<script>booktitle")) || !bytes.Contains(b, []byte("'=1+1")) || !bytes.Contains(b, []byte("'+author")) {
		t.Fatal("escaping")
	}
	if strings.Contains(httpDiagnosis(400, strings.NewReader(`{"message":"server output never shown"}`), true), "server output") {
		t.Fatal("error leak")
	}
}
func TestNoVotesFromEmptyUserIDs(t *testing.T) {
	r := summarize([]comment{{ID: "1", User: "", Text: "求汉化"}, {ID: "1", User: "", Text: "求汉化"}, {ID: "2", User: "", Text: "求汉化"}}, time.Now())
	if r.Strong != 0 || r.Unknown != 2 || r.Read != 2 {
		t.Fatal(r)
	}
}
